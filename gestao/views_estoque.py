from datetime import timedelta
from django.db.models import F, Q
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.models import Auditoria, ProcedimentoRealizado, Role

from .auditoria import auditar
from .base_views import GestaoMixin
from .erros import RegraGestaoError
from .models_estoque import (
    CategoriaProduto,
    ConsumoAtendimento,
    KitConsumo,
    Movimentacao,
    Produto,
)
from .permissoes import ADMIN, ADMIN_SEC, TODOS
from .serializers import (
    CategoriaProdutoSerializer,
    ConsumoSerializer,
    KitSerializer,
    LoteSerializer,
    MovimentacaoSerializer,
    ProdutoLeveSerializer,
    ProdutoSerializer,
)
from .servicos_estoque import (
    ajustar_consumo,
    ajustar_contagem,
    aplicar_kit_manual,
    registrar_entrada,
    registrar_perda,
    regularizar_pendencias,
)


class EntradaIn(serializers.Serializer):
    quantidade = serializers.DecimalField(max_digits=14, decimal_places=3)
    custo_unitario = serializers.DecimalField(max_digits=14, decimal_places=4)
    validade = serializers.DateField(required=False, allow_null=True)
    numero_lote = serializers.CharField(required=False, allow_blank=True, max_length=40)
    motivo = serializers.CharField(required=False, allow_blank=True, max_length=500)


class PerdaIn(serializers.Serializer):
    quantidade = serializers.DecimalField(max_digits=14, decimal_places=3)
    motivo = serializers.CharField(max_length=500)


class AjusteIn(serializers.Serializer):
    quantidade_contada = serializers.DecimalField(max_digits=14, decimal_places=3)
    motivo = serializers.CharField(max_length=500)


class ItemAjusteIn(serializers.Serializer):
    produto = serializers.PrimaryKeyRelatedField(queryset=Produto.objects.all())
    quantidade = serializers.DecimalField(max_digits=14, decimal_places=3)


class AjusteConsumoIn(serializers.Serializer):
    itens = ItemAjusteIn(many=True)
    motivo = serializers.CharField(required=False, allow_blank=True, max_length=500)


class AplicarKitIn(serializers.Serializer):
    kit = serializers.PrimaryKeyRelatedField(queryset=KitConsumo.objects.all())
    procedimento = serializers.PrimaryKeyRelatedField(
        queryset=ProcedimentoRealizado.objects.all(), required=False
    )


class CategoriaProdutoViewSet(GestaoMixin, viewsets.ModelViewSet):
    serializer_class = CategoriaProdutoSerializer
    papeis = {"*": ADMIN_SEC}
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = CategoriaProduto.objects.filter(clinica=self.get_clinica()).order_by("nome")
        ativo = self.request.query_params.get("ativo")

        if ativo in ("true", "false"):
            qs = qs.filter(ativo=ativo == "true")

        return qs

    def perform_create(self, serializer):
        obj = serializer.save(clinica=self.get_clinica())
        auditar(obj.clinica, self.request.user, Auditoria.CREATE, "CategoriaProduto", obj, None, {"nome": obj.nome}, self.request)

    def perform_update(self, serializer):
        antes = {"nome": serializer.instance.nome, "ativo": serializer.instance.ativo}
        obj = serializer.save()
        auditar(obj.clinica, self.request.user, Auditoria.UPDATE, "CategoriaProduto", obj, antes, {"nome": obj.nome, "ativo": obj.ativo}, self.request)


class ProdutoViewSet(GestaoMixin, viewsets.ModelViewSet):
    serializer_class = ProdutoSerializer
    papeis = {
        "*": ADMIN_SEC,
        "leves": TODOS,
        "ajuste": ADMIN,
    }
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = Produto.objects.filter(clinica=self.get_clinica()).select_related("categoria")
        p = self.request.query_params
        termo = self.termo_busca()
        hoje = timezone.localdate()

        if termo:
            qs = qs.filter(Q(nome__icontains=termo) | Q(codigo__icontains=termo))

        if p.get("tipo") in (Produto.USO, Produto.VENDA, Produto.AMBOS):
            qs = qs.filter(tipo=p["tipo"])

        if p.get("categoria", "").isdigit():
            qs = qs.filter(categoria_id=int(p["categoria"]))

        if p.get("ativo") in ("true", "false"):
            qs = qs.filter(ativo=p["ativo"] == "true")
        elif self.action == "list":
            qs = qs.filter(ativo=True)

        situacao = p.get("situacao")

        if situacao == "baixo":
            qs = qs.filter(estoque_minimo__gt=0, saldo__lte=F("estoque_minimo"))
        elif situacao == "zerado":
            qs = qs.filter(saldo=0)
        elif situacao == "vencido":
            qs = qs.filter(
                lotes__quantidade_atual__gt=0, lotes__validade__lt=hoje
            ).distinct()
        elif situacao == "vencendo":
            qs = qs.filter(
                lotes__quantidade_atual__gt=0,
                lotes__validade__gte=hoje,
                lotes__validade__lte=hoje + timedelta(days=30),
            ).distinct()

        return qs.order_by("nome")

    def perform_create(self, serializer):
        obj = serializer.save(clinica=self.get_clinica())
        auditar(obj.clinica, self.request.user, Auditoria.CREATE, "Produto", obj, None, {"nome": obj.nome, "tipo": obj.tipo}, self.request)

    def perform_update(self, serializer):
        i = serializer.instance
        antes = {
            "nome": i.nome,
            "tipo": i.tipo,
            "preco_venda": str(i.preco_venda) if i.preco_venda is not None else None,
            "estoque_minimo": str(i.estoque_minimo),
            "ativo": i.ativo,
        }
        obj = serializer.save()
        depois = {
            "nome": obj.nome,
            "tipo": obj.tipo,
            "preco_venda": str(obj.preco_venda) if obj.preco_venda is not None else None,
            "estoque_minimo": str(obj.estoque_minimo),
            "ativo": obj.ativo,
        }
        auditar(obj.clinica, self.request.user, Auditoria.UPDATE, "Produto", obj, antes, depois, self.request)

    @action(detail=False, methods=["get"])
    def leves(self, request):
        qs = Produto.objects.filter(
            clinica=self.get_clinica(), ativo=True, tipo__in=[Produto.USO, Produto.AMBOS]
        ).order_by("nome")
        termo = self.termo_busca()

        if termo:
            qs = qs.filter(nome__icontains=termo)

        return Response(ProdutoLeveSerializer(qs[:100], many=True).data)

    @action(detail=True, methods=["post"])
    def entrada(self, request, pk=None):
        produto = self.get_object()

        if not produto.ativo:
            raise RegraGestaoError("Produto inativo. Reative-o para dar entrada.")

        dados = EntradaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        registrar_entrada(
            produto,
            request.user,
            v["quantidade"],
            v["custo_unitario"],
            validade=v.get("validade"),
            numero_lote=v.get("numero_lote", ""),
            motivo=v.get("motivo", ""),
            request=request,
        )
        produto.refresh_from_db()
        return Response(ProdutoSerializer(produto, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def perda(self, request, pk=None):
        produto = self.get_object()
        dados = PerdaIn(data=request.data)
        dados.is_valid(raise_exception=True)
        registrar_perda(
            produto,
            request.user,
            dados.validated_data["quantidade"],
            dados.validated_data["motivo"],
            request=request,
        )
        produto.refresh_from_db()
        return Response(ProdutoSerializer(produto, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"])
    def ajuste(self, request, pk=None):
        produto = self.get_object()
        dados = AjusteIn(data=request.data)
        dados.is_valid(raise_exception=True)
        ajustar_contagem(
            produto,
            request.user,
            dados.validated_data["quantidade_contada"],
            dados.validated_data["motivo"],
            request=request,
        )
        produto.refresh_from_db()
        return Response(ProdutoSerializer(produto, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["get"])
    def lotes(self, request, pk=None):
        produto = self.get_object()
        qs = produto.lotes.filter(quantidade_atual__gt=0).order_by(F("validade").asc(nulls_last=True), "created_at")
        return Response(LoteSerializer(qs, many=True).data)

    @action(detail=True, methods=["get"])
    def movimentacoes(self, request, pk=None):
        produto = self.get_object()
        qs = produto.movimentacoes.select_related("lote", "usuario", "produto").order_by("-created_at", "-id")
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(MovimentacaoSerializer(pagina, many=True).data)


class MovimentacaoViewSet(GestaoMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = MovimentacaoSerializer
    papeis = {"*": ADMIN_SEC}

    def get_queryset(self):
        qs = Movimentacao.objects.filter(clinica=self.get_clinica()).select_related(
            "produto", "lote", "usuario"
        )
        p = self.request.query_params

        if p.get("produto", "").isdigit():
            qs = qs.filter(produto_id=int(p["produto"]))

        if p.get("tipo") in dict(Movimentacao.TIPO_CHOICES):
            qs = qs.filter(tipo=p["tipo"])

        de = self.parametro_data("de")
        ate = self.parametro_data("ate")

        if de:
            qs = qs.filter(created_at__date__gte=de)

        if ate:
            qs = qs.filter(created_at__date__lte=ate)

        termo = self.termo_busca()

        if termo:
            qs = qs.filter(produto__nome__icontains=termo)

        return qs.order_by("-created_at", "-id")


class KitViewSet(GestaoMixin, viewsets.ModelViewSet):
    serializer_class = KitSerializer
    papeis = {"*": ADMIN, "list": ADMIN_SEC, "retrieve": ADMIN_SEC}
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = (
            KitConsumo.objects.filter(clinica=self.get_clinica())
            .select_related("servico", "modelo_pacote")
            .prefetch_related("itens__produto")
            .order_by("-id")
        )
        p = self.request.query_params

        if p.get("servico", "").isdigit():
            qs = qs.filter(servico_id=int(p["servico"]))

        if p.get("modelo_pacote", "").isdigit():
            qs = qs.filter(modelo_pacote_id=int(p["modelo_pacote"]))

        if p.get("ativo") in ("true", "false"):
            qs = qs.filter(ativo=p["ativo"] == "true")

        return qs

    def perform_create(self, serializer):
        obj = serializer.save()
        auditar(obj.clinica, self.request.user, Auditoria.CREATE, "KitConsumo", obj, None, {"itens": obj.itens.count(), "momento": obj.momento_baixa}, self.request)

    def perform_update(self, serializer):
        antes = {"momento": serializer.instance.momento_baixa, "ativo": serializer.instance.ativo, "itens": serializer.instance.itens.count()}
        obj = serializer.save()
        auditar(obj.clinica, self.request.user, Auditoria.UPDATE, "KitConsumo", obj, antes, {"momento": obj.momento_baixa, "ativo": obj.ativo, "itens": obj.itens.count()}, self.request)


class ConsumoViewSet(GestaoMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ConsumoSerializer
    papeis = {
        "*": ADMIN_SEC,
        "ajustar": (Role.ADMIN, Role.PROFISSIONAL),
        "do_procedimento": TODOS,
        "por_agendamento": TODOS,
        "aplicar_kit": (Role.ADMIN, Role.SECRETARIO, Role.PROFISSIONAL),
    }

    def get_queryset(self):
        qs = (
            ConsumoAtendimento.objects.filter(clinica=self.get_clinica())
            .select_related("cliente__usuario", "procedimento__servico", "kit")
            .prefetch_related("itens__produto")
            .order_by("-created_at", "-id")
        )
        p = self.request.query_params

        if p.get("status") in dict(ConsumoAtendimento.STATUS_CHOICES):
            qs = qs.filter(status=p["status"])

        cliente_filtro = self.parametro_uuid("cliente")

        if cliente_filtro:
            qs = qs.filter(cliente_id=cliente_filtro)

        return qs

    def _consumo_acessivel(self, consumo):
        if self.request.role == Role.PROFISSIONAL:
            proc = consumo.procedimento

            if proc is None or proc.profissional_id != self.request.colaborador.pk:
                raise RegraGestaoError(
                    "Você só pode ajustar o consumo dos seus próprios atendimentos."
                )

    @action(detail=False, methods=["get"], url_path="do-procedimento")
    def do_procedimento(self, request):
        valor = request.query_params.get("procedimento", "")

        if not valor.isdigit():
            raise RegraGestaoError("Informe o atendimento.")

        consumo = (
            ConsumoAtendimento.objects.filter(
                clinica=self.get_clinica(), procedimento_id=int(valor)
            )
            .prefetch_related("itens__produto")
            .first()
        )

        if consumo is None:
            return Response(None)

        self._consumo_acessivel(consumo)
        return Response(self.get_serializer(consumo).data)

    @action(detail=False, methods=["get"], url_path="por-agendamento")
    def por_agendamento(self, request):
        valor = request.query_params.get("agendamento", "")

        if not valor.isdigit():
            raise RegraGestaoError("Informe o atendimento.")

        clinica = self.get_clinica()
        proc = (
            ProcedimentoRealizado.objects.filter(
                clinica=clinica, agendamento_id=int(valor)
            )
            .select_related("servico")
            .first()
        )

        if proc is None:
            return Response(
                {"procedimento": None, "consumo": None, "kits": [], "detalhe": "O atendimento ainda não foi concluído."}
            )

        if (
            request.role == Role.PROFISSIONAL
            and proc.profissional_id != request.colaborador.pk
        ):
            raise RegraGestaoError(
                "Você só pode ver o consumo dos seus próprios atendimentos."
            )

        consumo = (
            ConsumoAtendimento.objects.filter(clinica=clinica, procedimento=proc)
            .select_related("cliente__usuario", "procedimento__servico")
            .prefetch_related("itens__produto")
            .first()
        )
        kits = []

        if consumo is None and proc.status == ProcedimentoRealizado.REALIZADO:
            for kit in (
                KitConsumo.objects.filter(clinica=clinica, ativo=True)
                .select_related("servico", "modelo_pacote")
                .prefetch_related("itens__produto")
                .order_by("id")[:100]
            ):
                kits.append(
                    {
                        "id": kit.pk,
                        "nome": (kit.servico.nome if kit.servico_id else kit.modelo_pacote.nome if kit.modelo_pacote_id else f"Kit {kit.pk}"),
                        "sugerido": kit.servico_id == proc.servico_id,
                        "itens": [
                            {
                                "produto_nome": i.produto.nome,
                                "unidade": i.produto.unidade,
                                "quantidade": str(i.quantidade),
                            }
                            for i in kit.itens.all()
                        ],
                    }
                )

            kits.sort(key=lambda k: (not k["sugerido"], k["nome"]))

        return Response(
            {
                "procedimento": proc.pk,
                "status": proc.status,
                "servico_nome": proc.servico_nome,
                "consumo": self.get_serializer(consumo).data if consumo else None,
                "kits": kits,
            }
        )

    @action(detail=True, methods=["post"])
    def ajustar(self, request, pk=None):
        consumo = self.get_object()
        self._consumo_acessivel(consumo)
        dados = AjusteConsumoIn(data=request.data)
        dados.is_valid(raise_exception=True)
        itens = dados.validated_data["itens"]

        for item in itens:
            if item["produto"].clinica_id != self.get_clinica().pk:
                raise RegraGestaoError("Produto inválido.")

        ajustar_consumo(
            consumo,
            request.user,
            itens,
            dados.validated_data.get("motivo", ""),
            request=request,
        )
        consumo.refresh_from_db()
        return Response(self.get_serializer(consumo).data)

    @action(detail=True, methods=["post"])
    def regularizar(self, request, pk=None):
        consumo = self.get_object()
        regularizar_pendencias(consumo, request.user, request=request)
        consumo.refresh_from_db()
        return Response(self.get_serializer(consumo).data)

    @action(detail=False, methods=["post"], url_path="aplicar-kit")
    def aplicar_kit(self, request):
        dados = AplicarKitIn(data=request.data)
        dados.is_valid(raise_exception=True)
        kit = dados.validated_data["kit"]
        procedimento = dados.validated_data.get("procedimento")
        clinica = self.get_clinica()

        if kit.clinica_id != clinica.pk:
            raise RegraGestaoError("Kit inválido.")

        if procedimento is None or procedimento.clinica_id != clinica.pk:
            raise RegraGestaoError("Informe um atendimento válido desta clínica.")

        if procedimento.status != ProcedimentoRealizado.REALIZADO:
            raise RegraGestaoError(
                "O consumo só pode ser aplicado a atendimentos realizados."
            )

        if (
            request.role == Role.PROFISSIONAL
            and procedimento.profissional_id != request.colaborador.pk
        ):
            raise RegraGestaoError(
                "Você só pode aplicar kits nos seus próprios atendimentos."
            )

        consumo = aplicar_kit_manual(
            clinica, request.user, kit, procedimento=procedimento, request=request
        )
        return Response(self.get_serializer(consumo).data, status=status.HTTP_201_CREATED)
