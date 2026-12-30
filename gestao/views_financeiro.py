from django.db.models import CharField, Exists, F, OuterRef, Q
from django.db.models.functions import Cast
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Auditoria, Cliente, Colaborador, ProcedimentoRealizado

from .alertas import alertas_do_papel
from .auditoria import auditar
from .base_views import GestaoMixin
from .erros import RegraGestaoError
from .models_estoque import Produto
from .models_financeiro import (
    CategoriaFinanceira,
    Cobranca,
    ContaFinanceira,
    Despesa,
    Fatura,
    FechamentoMes,
    FormaPagamento,
    MovimentoCredito,
    Pagamento,
    VendaProduto,
)
from .permissoes import ADMIN, ADMIN_SEC, TODOS
from .resumo import caixa_do_dia, resumo_periodo
from .serializers import (
    CategoriaFinanceiraSerializer,
    CobrancaSerializer,
    ContaFinanceiraSerializer,
    DespesaSerializer,
    FaturaSerializer,
    FechamentoSerializer,
    FormaPagamentoSerializer,
    MovimentoCreditoSerializer,
    PagamentoSerializer,
    VendaSerializer,
)
from .servicos_financeiro import (
    cancelar_cobranca,
    cancelar_despesa,
    criar_cobranca,
    criar_despesa,
    estornar_despesa,
    estornar_pagamento,
    fechar_mes,
    pagar_despesa,
    registrar_pagamento,
    saldo_credito,
)
from .servicos_faturas import criar_fatura
from .servicos_vendas import cancelar_venda, criar_venda


class PagamentoIn(serializers.Serializer):
    forma = serializers.PrimaryKeyRelatedField(queryset=FormaPagamento.objects.all())
    conta = serializers.PrimaryKeyRelatedField(queryset=ContaFinanceira.objects.all())
    valor = serializers.DecimalField(max_digits=12, decimal_places=2)
    data_pagamento = serializers.DateField(required=False, allow_null=True)
    parcelas_cartao = serializers.IntegerField(required=False, min_value=1, max_value=12, default=1)
    observacoes = serializers.CharField(required=False, allow_blank=True, max_length=500)


class MotivoIn(serializers.Serializer):
    motivo = serializers.CharField(min_length=3, max_length=500)


class CancelarCobrancaIn(serializers.Serializer):
    motivo = serializers.CharField(min_length=3, max_length=500)
    destino = serializers.ChoiceField(choices=Cobranca.DESTINO_CHOICES, required=False, allow_blank=True)
    valor_credito = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)


class CobrancaAvulsaIn(serializers.Serializer):
    cliente = serializers.PrimaryKeyRelatedField(queryset=Cliente.objects.all(), required=False, allow_null=True)
    descricao = serializers.CharField(min_length=3, max_length=150)
    valor = serializers.DecimalField(max_digits=12, decimal_places=2)
    parcelas = serializers.IntegerField(min_value=1, max_value=24, default=1)
    primeiro_vencimento = serializers.DateField(required=False, allow_null=True)


class PagarDespesaIn(serializers.Serializer):
    conta = serializers.PrimaryKeyRelatedField(queryset=ContaFinanceira.objects.all())
    forma = serializers.PrimaryKeyRelatedField(queryset=FormaPagamento.objects.all())
    data_pagamento = serializers.DateField(required=False, allow_null=True)


class FecharMesIn(serializers.Serializer):
    ano = serializers.IntegerField(min_value=2000, max_value=2100)
    mes = serializers.IntegerField(min_value=1, max_value=12)


class ItemVendaIn(serializers.Serializer):
    produto = serializers.PrimaryKeyRelatedField(queryset=Produto.objects.all())
    quantidade = serializers.DecimalField(max_digits=14, decimal_places=3)
    desconto = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=0)


class VendaIn(serializers.Serializer):
    parcelas = serializers.IntegerField(min_value=1, max_value=24, default=1)
    primeiro_vencimento = serializers.DateField(required=False, allow_null=True)
    cliente = serializers.PrimaryKeyRelatedField(queryset=Cliente.objects.all(), required=False, allow_null=True)
    vendedor = serializers.PrimaryKeyRelatedField(queryset=Colaborador.objects.all(), required=False, allow_null=True)
    itens = ItemVendaIn(many=True)
    desconto_total = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=0)
    pagamentos = PagamentoIn(many=True, required=False)
    observacoes = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class PartePagamentoMixin(serializers.Serializer):
    parcelas = serializers.IntegerField(min_value=1, max_value=24, default=1)
    primeiro_vencimento = serializers.DateField(required=False, allow_null=True)
    pagamentos = PagamentoIn(many=True, required=False)


class ParteProcedimentoIn(PartePagamentoMixin):
    procedimento = serializers.PrimaryKeyRelatedField(
        queryset=ProcedimentoRealizado.objects.all(), required=False, allow_null=True
    )
    descricao = serializers.CharField(required=False, allow_blank=True, max_length=150)
    valor = serializers.DecimalField(max_digits=12, decimal_places=2)


class ParteProdutosIn(PartePagamentoMixin):
    itens = ItemVendaIn(many=True)
    vendedor = serializers.PrimaryKeyRelatedField(queryset=Colaborador.objects.all(), required=False, allow_null=True)
    desconto_total = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=0)
    observacoes = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class FaturaIn(serializers.Serializer):
    cliente = serializers.PrimaryKeyRelatedField(queryset=Cliente.objects.all())
    descricao = serializers.CharField(required=False, allow_blank=True, max_length=150)
    procedimentos = ParteProcedimentoIn(many=True, required=False)
    produtos = ParteProdutosIn(many=True, required=False)


def _conferir_clinica(clinica, *objetos):
    for obj in objetos:
        if obj is not None and getattr(obj, "clinica_id", clinica.pk) != clinica.pk:
            raise RegraGestaoError("Um dos registros informados não pertence a esta clínica.")


class CadastroBaseViewSet(GestaoMixin, viewsets.ModelViewSet):
    http_method_names = ["get", "post", "patch", "head", "options"]
    modelo = None
    nome_entidade = ""
    papeis = {"*": ADMIN}

    def get_queryset(self):
        qs = self.modelo.objects.filter(clinica=self.get_clinica()).order_by("nome")
        campo = "ativa" if hasattr(self.modelo, "ativa") else "ativo"
        valor = self.request.query_params.get("ativo")

        if valor in ("true", "false"):
            qs = qs.filter(**{campo: valor == "true"})

        return qs

    def perform_create(self, serializer):
        obj = serializer.save(clinica=self.get_clinica())
        auditar(obj.clinica, self.request.user, Auditoria.CREATE, self.nome_entidade, obj, None, {"nome": obj.nome}, self.request)

    def perform_update(self, serializer):
        antes = {c: str(getattr(serializer.instance, c)) for c in serializer.fields if hasattr(serializer.instance, c) and c != "saldo"}
        obj = serializer.save()
        depois = {c: str(getattr(obj, c)) for c in antes}
        auditar(obj.clinica, self.request.user, Auditoria.UPDATE, self.nome_entidade, obj, antes, depois, self.request)


class CategoriaFinanceiraViewSet(CadastroBaseViewSet):
    serializer_class = CategoriaFinanceiraSerializer
    modelo = CategoriaFinanceira
    nome_entidade = "CategoriaFinanceira"

    def get_queryset(self):
        qs = super().get_queryset()
        tipo = self.request.query_params.get("tipo")

        if tipo in (CategoriaFinanceira.RECEITA, CategoriaFinanceira.DESPESA):
            qs = qs.filter(tipo=tipo)

        return qs


class ContaViewSet(CadastroBaseViewSet):
    serializer_class = ContaFinanceiraSerializer
    modelo = ContaFinanceira
    nome_entidade = "ContaFinanceira"
    papeis = {"*": ADMIN, "list": ADMIN_SEC, "retrieve": ADMIN_SEC}
    pagination_class = None


class FormaPagamentoViewSet(CadastroBaseViewSet):
    serializer_class = FormaPagamentoSerializer
    modelo = FormaPagamento
    nome_entidade = "FormaPagamento"
    papeis = {"*": ADMIN, "list": ADMIN_SEC, "retrieve": ADMIN_SEC}
    pagination_class = None


class CobrancaViewSet(GestaoMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = CobrancaSerializer
    papeis = {"*": ADMIN_SEC, "cancelar": ADMIN}

    def get_queryset(self):
        qs = (
            Cobranca.objects.filter(clinica=self.get_clinica())
            .select_related("cliente__usuario", "venda")
            .prefetch_related("parcelas", "pagamentos__forma", "pagamentos__conta")
            .order_by("-created_at", "-id")
        )
        p = self.request.query_params
        hoje = timezone.localdate()

        if p.get("status") in dict(Cobranca.STATUS_CHOICES):
            qs = qs.filter(status=p["status"])

        if p.get("origem") in dict(Cobranca.ORIGEM_CHOICES):
            qs = qs.filter(origem_tipo=p["origem"])

        cliente_filtro = self.parametro_uuid("cliente")

        if cliente_filtro:
            qs = qs.filter(cliente_id=cliente_filtro)

        if p.get("situacao") == "atrasadas":
            qs = qs.filter(
                status__in=[Cobranca.ABERTA, Cobranca.PARCIAL],
                parcelas__vencimento__lt=hoje,
                parcelas__valor_pago__lt=F("parcelas__valor"),
            ).distinct()

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(created_at__date__gte=de)

        if ate:
            qs = qs.filter(created_at__date__lte=ate)

        termo = self.termo_busca()

        if termo:
            qs = qs.filter(Q(descricao__icontains=termo) | Q(cliente__usuario__nome_completo__icontains=termo))

        return qs

    def create(self, request, *args, **kwargs):
        dados = CobrancaAvulsaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        clinica = self.get_clinica()
        _conferir_clinica(clinica, v.get("cliente"))
        cobranca = criar_cobranca(
            clinica,
            request.user,
            v["valor"],
            Cobranca.AVULSA,
            v["descricao"],
            cliente=v.get("cliente"),
            parcelas=v["parcelas"],
            primeiro_vencimento=v.get("primeiro_vencimento"),
            request=request,
        )
        return Response(self.get_serializer(cobranca).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def pagar(self, request, pk=None):
        cobranca = self.get_object()
        dados = PagamentoIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        _conferir_clinica(self.get_clinica(), v["forma"], v["conta"])
        registrar_pagamento(
            cobranca,
            request.user,
            v["forma"],
            v["conta"],
            v["valor"],
            v.get("data_pagamento"),
            v.get("parcelas_cartao", 1),
            v.get("observacoes", ""),
            request,
        )
        return Response(self.get_serializer(self.get_queryset().get(pk=cobranca.pk)).data)

    @action(detail=True, methods=["post"])
    def cancelar(self, request, pk=None):
        cobranca = self.get_object()

        if getattr(cobranca, "venda", None) is not None:
            raise RegraGestaoError(
                "Esta cobrança pertence a uma venda de produtos. Cancele a venda "
                "para que o estoque também seja devolvido."
            )

        dados = CancelarCobrancaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        cancelar_cobranca(
            cobranca,
            request.user,
            v["motivo"],
            destino=v.get("destino", ""),
            valor_credito=v.get("valor_credito"),
            request=request,
        )
        return Response(self.get_serializer(self.get_queryset().get(pk=cobranca.pk)).data)


class FaturaViewSet(GestaoMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = FaturaSerializer
    papeis = {"*": ADMIN_SEC}

    def get_queryset(self):
        qs = (
            Fatura.objects.filter(clinica=self.get_clinica())
            .select_related("cliente__usuario")
            .prefetch_related(
                "cobrancas__parcelas",
                "cobrancas__pagamentos__forma",
                "cobrancas__pagamentos__conta",
                "cobrancas__venda",
                "cobrancas__cliente__usuario",
            )
            .order_by("-created_at", "-id")
        )
        cliente_filtro = self.parametro_uuid("cliente")

        if cliente_filtro:
            qs = qs.filter(cliente_id=cliente_filtro)

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(created_at__date__gte=de)

        if ate:
            qs = qs.filter(created_at__date__lte=ate)

        termo = self.termo_busca()

        if termo:
            qs = qs.filter(Q(descricao__icontains=termo) | Q(cliente__usuario__nome_completo__icontains=termo))

        return qs

    @action(detail=False, methods=["get"], url_path="a-cobrar")
    def a_cobrar(self, request):
        clinica = self.get_clinica()
        cobrado = Cobranca.objects.filter(
            clinica=clinica,
            origem_tipo=Cobranca.ATENDIMENTO,
            origem_id=Cast(OuterRef("pk"), CharField()),
        ).exclude(status=Cobranca.CANCELADA)
        qs = (
            ProcedimentoRealizado.objects.filter(
                clinica=clinica,
                status=ProcedimentoRealizado.REALIZADO,
                pacote__isnull=True,
            )
            .annotate(ja_cobrado=Exists(cobrado))
            .filter(ja_cobrado=False)
            .order_by("-realizado_em", "-id")
        )
        cliente_filtro = self.parametro_uuid("cliente")

        if cliente_filtro:
            qs = qs.filter(cliente_id=cliente_filtro)

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(realizado_em__date__gte=de)

        if ate:
            qs = qs.filter(realizado_em__date__lte=ate)

        termo = self.termo_busca()

        if termo:
            qs = qs.filter(Q(cliente_nome__icontains=termo) | Q(servico_nome__icontains=termo) | Q(profissional_nome__icontains=termo))

        pagina = self.paginate_queryset(qs)
        dados = [
            {
                "id": p.pk,
                "cliente": str(p.cliente_id),
                "cliente_nome": p.cliente_nome,
                "servico_nome": p.servico_nome,
                "profissional_nome": p.profissional_nome,
                "valor": str(p.valor),
                "realizado_em": p.realizado_em.isoformat(),
            }
            for p in pagina
        ]
        return self.get_paginated_response(dados)

    def create(self, request, *args, **kwargs):
        dados = FaturaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        clinica = self.get_clinica()
        _conferir_clinica(clinica, v["cliente"])
        partes = []

        for proc in v.get("procedimentos", []):
            _conferir_clinica(clinica, proc.get("procedimento"))

            for pag in proc.get("pagamentos", []):
                _conferir_clinica(clinica, pag["forma"], pag["conta"])

            partes.append({**dict(proc), "tipo": "PROCEDIMENTO"})

        for prod in v.get("produtos", []):
            _conferir_clinica(clinica, prod.get("vendedor"))

            for pag in prod.get("pagamentos", []):
                _conferir_clinica(clinica, pag["forma"], pag["conta"])

            partes.append({**dict(prod), "tipo": "PRODUTOS"})

        fatura = criar_fatura(
            clinica,
            request.user,
            request.role,
            v["cliente"],
            partes,
            descricao=v.get("descricao", ""),
            request=request,
        )
        return Response(
            self.get_serializer(self.get_queryset().get(pk=fatura.pk)).data,
            status=status.HTTP_201_CREATED,
        )


class PagamentoViewSet(GestaoMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = PagamentoSerializer
    papeis = {"*": ADMIN_SEC, "estornar": ADMIN}

    def get_queryset(self):
        qs = Pagamento.objects.filter(clinica=self.get_clinica()).select_related(
            "forma", "conta", "cobranca__cliente"
        ).order_by("-data_pagamento", "-id")
        p = self.request.query_params

        if p.get("status") in (Pagamento.CONFIRMADO, Pagamento.ESTORNADO):
            qs = qs.filter(status=p["status"])

        if p.get("forma", "").isdigit():
            qs = qs.filter(forma_id=int(p["forma"]))

        if p.get("conta", "").isdigit():
            qs = qs.filter(conta_id=int(p["conta"]))

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(data_pagamento__gte=de)

        if ate:
            qs = qs.filter(data_pagamento__lte=ate)

        return qs

    @action(detail=True, methods=["post"])
    def estornar(self, request, pk=None):
        pagamento = self.get_object()
        dados = MotivoIn(data=request.data)
        dados.is_valid(raise_exception=True)
        estornar_pagamento(pagamento, request.user, dados.validated_data["motivo"], request)
        pagamento.refresh_from_db()
        return Response(self.get_serializer(pagamento).data)


class DespesaViewSet(GestaoMixin, viewsets.ModelViewSet):
    serializer_class = DespesaSerializer
    papeis = {"*": ADMIN}
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = Despesa.objects.filter(clinica=self.get_clinica()).select_related(
            "categoria", "conta", "forma"
        ).order_by("vencimento", "id")
        p = self.request.query_params

        if p.get("status") in dict(Despesa.STATUS_CHOICES):
            qs = qs.filter(status=p["status"])

        if p.get("situacao") == "atrasadas":
            qs = qs.filter(status=Despesa.ABERTA, vencimento__lt=timezone.localdate())

        if p.get("categoria", "").isdigit():
            qs = qs.filter(categoria_id=int(p["categoria"]))

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(vencimento__gte=de)

        if ate:
            qs = qs.filter(vencimento__lte=ate)

        termo = self.termo_busca()

        if termo:
            qs = qs.filter(Q(descricao__icontains=termo) | Q(fornecedor__icontains=termo))

        return qs

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        despesa = criar_despesa(self.get_clinica(), request.user, dict(serializer.validated_data), request)
        return Response(self.get_serializer(despesa).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        i = serializer.instance
        antes = {"descricao": i.descricao, "valor": str(i.valor), "vencimento": i.vencimento.isoformat()}
        dados = serializer.validated_data

        if "valor" in dados or "vencimento" in dados:
            from .servicos_financeiro import (
                exigir_mes_aberto,
                validar_data_janela,
                validar_valor,
            )

            if "valor" in dados:
                validar_valor(dados["valor"], "O valor da despesa")

            if "vencimento" in dados:
                validar_data_janela(dados["vencimento"], "O vencimento", 12, 24)
                exigir_mes_aberto(i.clinica, dados["vencimento"], "A despesa")

        obj = serializer.save()
        auditar(obj.clinica, self.request.user, Auditoria.UPDATE, "Despesa", obj, antes, {"descricao": obj.descricao, "valor": str(obj.valor), "vencimento": obj.vencimento.isoformat()}, self.request)

    @action(detail=True, methods=["post"])
    def pagar(self, request, pk=None):
        despesa = self.get_object()
        dados = PagarDespesaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        _conferir_clinica(self.get_clinica(), v["conta"], v["forma"])
        pagar_despesa(despesa, request.user, v["conta"], v["forma"], v.get("data_pagamento"), request)
        despesa.refresh_from_db()
        return Response(self.get_serializer(despesa).data)

    @action(detail=True, methods=["post"])
    def estornar(self, request, pk=None):
        despesa = self.get_object()
        dados = MotivoIn(data=request.data)
        dados.is_valid(raise_exception=True)
        estornar_despesa(despesa, request.user, dados.validated_data["motivo"], request)
        despesa.refresh_from_db()
        return Response(self.get_serializer(despesa).data)

    @action(detail=True, methods=["post"])
    def cancelar(self, request, pk=None):
        despesa = self.get_object()
        dados = MotivoIn(data=request.data)
        dados.is_valid(raise_exception=True)
        cancelar_despesa(despesa, request.user, dados.validated_data["motivo"], request)
        despesa.refresh_from_db()
        return Response(self.get_serializer(despesa).data)


class CreditoViewSet(GestaoMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = MovimentoCreditoSerializer
    papeis = {"*": ADMIN_SEC}

    def get_queryset(self):
        qs = MovimentoCredito.objects.filter(clinica=self.get_clinica()).select_related("cliente__usuario").order_by("-created_at", "-id")
        cliente = self.parametro_uuid("cliente")

        if cliente:
            qs = qs.filter(cliente_id=cliente)

        return qs

    @action(detail=False, methods=["get"])
    def saldo(self, request):
        cliente = self.parametro_uuid("cliente", obrigatorio=True)
        obj = Cliente.objects.filter(pk=cliente, clinica=self.get_clinica()).first()

        if obj is None:
            raise RegraGestaoError("Cliente não encontrado nesta clínica.")

        return Response({"cliente": obj.pk, "saldo": saldo_credito(obj)})


class FechamentoViewSet(GestaoMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = FechamentoSerializer
    papeis = {"*": ADMIN}

    def get_queryset(self):
        return FechamentoMes.objects.filter(clinica=self.get_clinica()).select_related("fechado_por").order_by("-ano", "-mes")

    @action(detail=False, methods=["post"])
    def fechar(self, request):
        dados = FecharMesIn(data=request.data)
        dados.is_valid(raise_exception=True)
        obj = fechar_mes(self.get_clinica(), request.user, dados.validated_data["ano"], dados.validated_data["mes"], request)
        return Response(self.get_serializer(obj).data, status=status.HTTP_201_CREATED)


class VendaViewSet(GestaoMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = VendaSerializer
    papeis = {"*": ADMIN_SEC, "cancelar": ADMIN}

    def get_queryset(self):
        qs = (
            VendaProduto.objects.filter(clinica=self.get_clinica())
            .select_related("cliente__usuario", "vendedor__usuario", "cobranca")
            .prefetch_related("itens__produto")
            .order_by("-created_at", "-id")
        )
        p = self.request.query_params

        cliente_filtro = self.parametro_uuid("cliente")

        if cliente_filtro:
            qs = qs.filter(cliente_id=cliente_filtro)

        if p.get("cancelada") in ("true", "false"):
            qs = qs.filter(cancelada=p["cancelada"] == "true")

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(created_at__date__gte=de)

        if ate:
            qs = qs.filter(created_at__date__lte=ate)

        return qs

    def create(self, request, *args, **kwargs):
        dados = VendaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        clinica = self.get_clinica()
        _conferir_clinica(clinica, v.get("cliente"), v.get("vendedor"))

        for pag in v.get("pagamentos", []):
            _conferir_clinica(clinica, pag["forma"], pag["conta"])

        venda = criar_venda(
            clinica,
            request.user,
            request.role,
            [dict(i) for i in v["itens"]],
            cliente=v.get("cliente"),
            vendedor=v.get("vendedor"),
            desconto_total=v.get("desconto_total", 0),
            pagamentos=[dict(p) for p in v.get("pagamentos", [])],
            observacoes=v.get("observacoes", ""),
            request=request,
            parcelas=v.get("parcelas", 1),
            primeiro_vencimento=v.get("primeiro_vencimento"),
        )
        venda = self.get_queryset().get(pk=venda.pk)
        return Response(self.get_serializer(venda).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def cancelar(self, request, pk=None):
        venda = self.get_object()
        dados = MotivoIn(data=request.data)
        dados.is_valid(raise_exception=True)
        cancelar_venda(venda, request.user, dados.validated_data["motivo"], request)
        return Response(self.get_serializer(self.get_queryset().get(pk=venda.pk)).data)


class ResumoView(GestaoMixin, APIView):
    papeis = {"*": ADMIN}

    def get(self, request):
        hoje = timezone.localdate()
        inicio = self.parametro_data("de") or hoje.replace(day=1)
        fim = self.parametro_data("ate") or hoje

        if inicio > fim:
            raise RegraGestaoError("A data inicial não pode ser maior que a final.")

        if (fim - inicio).days > 800:
            raise RegraGestaoError("O período máximo da consulta é de aproximadamente 2 anos.")

        return Response(resumo_periodo(self.get_clinica(), inicio, fim))


class CaixaDiaView(GestaoMixin, APIView):
    papeis = {"*": ADMIN_SEC}

    def get(self, request):
        dia = self.parametro_data("data") or timezone.localdate()
        return Response(caixa_do_dia(self.get_clinica(), dia))


class AlertasView(GestaoMixin, APIView):
    papeis = {"*": TODOS}

    def get(self, request):
        return Response({"results": alertas_do_papel(self.get_clinica(), request.role)})
