from decimal import Decimal

from rest_framework import serializers

from .models_estoque import (
    CategoriaProduto,
    ConsumoAtendimento,
    ItemConsumo,
    KitConsumo,
    KitItem,
    Lote,
    Movimentacao,
    Produto,
)
from .models_financeiro import (
    CategoriaFinanceira,
    Cobranca,
    Fatura,
    ContaFinanceira,
    Despesa,
    FechamentoMes,
    FormaPagamento,
    ItemVenda,
    MovimentoCredito,
    Pagamento,
    Parcela,
    VendaProduto,
)
from .servicos_financeiro import saldo_conta, total_pago


def limpar(valor):
    return " ".join(str(valor or "").split())


def nome_valido(valor, minimo, maximo, rotulo="O nome"):
    valor = limpar(valor)

    if len(valor) < minimo or len(valor) > maximo:
        raise serializers.ValidationError(
            f"{rotulo} deve ter entre {minimo} e {maximo} caracteres."
        )

    return valor


class CategoriaProdutoSerializer(serializers.ModelSerializer):
    class Meta:
        model = CategoriaProduto
        fields = ["id", "nome", "ativo"]

    def validate_nome(self, valor):
        valor = nome_valido(valor, 2, 50, "O nome da categoria")
        clinica = self.context["clinica"]
        existentes = CategoriaProduto.objects.filter(
            clinica=clinica, nome__iexact=valor
        )

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError(
                "Já existe uma categoria de produtos com este nome."
            )

        return valor

    def validate_ativo(self, valor):
        if valor is False and self.instance is not None:
            if self.instance.produtos.filter(ativo=True).exists():
                raise serializers.ValidationError(
                    "Esta categoria possui produtos ativos. Mova ou inative os "
                    "produtos antes de inativá-la."
                )

        return valor


class ProdutoSerializer(serializers.ModelSerializer):
    categoria_nome = serializers.CharField(source="categoria.nome", read_only=True)
    estoque_baixo = serializers.SerializerMethodField()
    proximo_vencimento = serializers.SerializerMethodField()

    class Meta:
        model = Produto
        fields = [
            "id",
            "nome",
            "codigo",
            "tipo",
            "categoria",
            "categoria_nome",
            "unidade",
            "custo_medio",
            "preco_venda",
            "estoque_minimo",
            "controla_validade",
            "fornecedor",
            "observacoes",
            "ativo",
            "saldo",
            "estoque_baixo",
            "proximo_vencimento",
        ]
        read_only_fields = ["custo_medio", "saldo"]

    def get_estoque_baixo(self, obj):
        return obj.estoque_minimo > 0 and obj.saldo <= obj.estoque_minimo

    def get_proximo_vencimento(self, obj):
        lote = (
            obj.lotes.filter(quantidade_atual__gt=0, validade__isnull=False)
            .order_by("validade")
            .first()
        )
        return lote.validade if lote else None

    def validate_nome(self, valor):
        valor = nome_valido(valor, 3, 150, "O nome do produto")
        clinica = self.context["clinica"]
        existentes = Produto.objects.filter(
            clinica=clinica, nome__iexact=valor, ativo=True
        )

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError(
                "Já existe um produto ativo com este nome."
            )

        return valor

    def validate_codigo(self, valor):
        valor = limpar(valor)

        if not valor:
            return ""

        if len(valor) > 30:
            raise serializers.ValidationError(
                "O código interno deve ter até 30 caracteres."
            )

        clinica = self.context["clinica"]
        existentes = Produto.objects.filter(clinica=clinica, codigo__iexact=valor)

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError(
                "Já existe um produto com este código interno."
            )

        return valor

    def validate_fornecedor(self, valor):
        valor = limpar(valor)

        if len(valor) > 100:
            raise serializers.ValidationError(
                "O fornecedor deve ter até 100 caracteres."
            )

        return valor

    def validate_observacoes(self, valor):
        valor = str(valor or "").strip()

        if len(valor) > 1000:
            raise serializers.ValidationError(
                "As observações devem ter até 1000 caracteres."
            )

        return valor

    def validate_preco_venda(self, valor):
        if valor is None:
            return valor

        if valor <= 0 or valor > Decimal("500000"):
            raise serializers.ValidationError(
                "O preço de venda deve ser maior que zero e até R$ 500.000,00."
            )

        return valor

    def validate_estoque_minimo(self, valor):
        if valor < 0 or valor > Decimal("999999"):
            raise serializers.ValidationError(
                "O estoque mínimo deve estar entre 0 e 999.999."
            )

        return valor

    def validate_categoria(self, valor):
        if valor is not None and valor.clinica_id != self.context["clinica"].pk:
            raise serializers.ValidationError("Categoria inválida.")

        if valor is not None and not valor.ativo:
            raise serializers.ValidationError("A categoria selecionada está inativa.")

        return valor

    def validate(self, dados):
        tipo = dados.get("tipo", getattr(self.instance, "tipo", Produto.USO))
        preco = dados.get("preco_venda", getattr(self.instance, "preco_venda", None))

        if tipo in (Produto.VENDA, Produto.AMBOS) and not preco:
            raise serializers.ValidationError(
                {"preco_venda": "Informe o preço de venda para produtos de venda."}
            )

        if tipo == Produto.USO:
            dados["preco_venda"] = None

        if self.instance is not None:
            nova_unidade = dados.get("unidade")

            if (
                nova_unidade
                and nova_unidade != self.instance.unidade
                and self.instance.movimentacoes.exists()
            ):
                raise serializers.ValidationError(
                    {
                        "unidade": "A unidade não pode mudar depois que o produto "
                        "teve movimentações, para não distorcer o histórico."
                    }
                )

            if dados.get("tipo") == Produto.VENDA and self.instance.tipo != Produto.VENDA:
                if KitItem.objects.filter(
                    produto=self.instance, kit__ativo=True
                ).exists():
                    raise serializers.ValidationError(
                        {
                            "tipo": "Este produto está em kits de consumo ativos. "
                            "Remova-o dos kits antes de torná-lo apenas de venda."
                        }
                    )

            if dados.get("ativo") is False and self.instance.ativo:
                if self.instance.saldo > 0:
                    raise serializers.ValidationError(
                        {
                            "ativo": "Este produto ainda tem saldo em estoque. "
                            "Registre uso, venda, perda ou ajuste até zerar antes de inativar."
                        }
                    )

                if KitItem.objects.filter(
                    produto=self.instance, kit__ativo=True
                ).exists():
                    raise serializers.ValidationError(
                        {
                            "ativo": "Este produto está em kits de consumo ativos. "
                            "Remova-o dos kits antes de inativar."
                        }
                    )

        return dados


class ProdutoLeveSerializer(serializers.ModelSerializer):
    class Meta:
        model = Produto
        fields = ["id", "nome", "unidade", "saldo", "preco_venda", "tipo"]


class LoteSerializer(serializers.ModelSerializer):
    vencido = serializers.SerializerMethodField()

    class Meta:
        model = Lote
        fields = [
            "id",
            "produto",
            "numero",
            "validade",
            "quantidade_atual",
            "custo_unitario",
            "vencido",
            "created_at",
        ]

    def get_vencido(self, obj):
        from django.utils import timezone

        return bool(obj.validade and obj.validade < timezone.localdate())


class MovimentacaoSerializer(serializers.ModelSerializer):
    produto_nome = serializers.CharField(source="produto.nome", read_only=True)
    usuario_nome = serializers.SerializerMethodField()
    lote_numero = serializers.CharField(source="lote.numero", read_only=True, default="")
    lote_validade = serializers.DateField(source="lote.validade", read_only=True, default=None)

    class Meta:
        model = Movimentacao
        fields = [
            "id",
            "produto",
            "produto_nome",
            "tipo",
            "quantidade",
            "custo_unitario",
            "saldo_apos",
            "lote",
            "lote_numero",
            "lote_validade",
            "origem_tipo",
            "origem_id",
            "motivo",
            "usuario_nome",
            "created_at",
        ]

    def get_usuario_nome(self, obj):
        return obj.usuario.nome_completo if obj.usuario_id else "Sistema"


class KitItemSerializer(serializers.ModelSerializer):
    produto_nome = serializers.CharField(source="produto.nome", read_only=True)
    unidade = serializers.CharField(source="produto.unidade", read_only=True)

    class Meta:
        model = KitItem
        fields = ["id", "produto", "produto_nome", "unidade", "quantidade", "opcional"]


class KitSerializer(serializers.ModelSerializer):
    itens = KitItemSerializer(many=True)
    servico_nome = serializers.CharField(source="servico.nome", read_only=True, default="")
    modelo_pacote_nome = serializers.CharField(
        source="modelo_pacote.nome", read_only=True, default=""
    )

    class Meta:
        model = KitConsumo
        fields = [
            "id",
            "servico",
            "servico_nome",
            "modelo_pacote",
            "modelo_pacote_nome",
            "momento_baixa",
            "ativo",
            "itens",
        ]

    def validate_servico(self, valor):
        if valor is not None and valor.clinica_id != self.context["clinica"].pk:
            raise serializers.ValidationError("Procedimento inválido.")

        return valor

    def validate_modelo_pacote(self, valor):
        if valor is not None and valor.clinica_id != self.context["clinica"].pk:
            raise serializers.ValidationError("Modelo de pacote inválido.")

        return valor

    def validate_itens(self, itens):
        if not itens:
            raise serializers.ValidationError("Inclua ao menos um item no kit.")

        if len(itens) > 30:
            raise serializers.ValidationError("Um kit pode ter no máximo 30 itens.")

        vistos = set()

        for item in itens:
            produto = item["produto"]

            if produto.clinica_id != self.context["clinica"].pk:
                raise serializers.ValidationError("Produto inválido no kit.")

            if produto.pk in vistos:
                raise serializers.ValidationError(
                    f"O produto {produto.nome} aparece mais de uma vez no kit."
                )

            vistos.add(produto.pk)

            if not produto.ativo or not produto.usavel:
                raise serializers.ValidationError(
                    f"{produto.nome} está inativo ou não é um produto de uso."
                )

            if item["quantidade"] <= 0 or item["quantidade"] > Decimal("9999"):
                raise serializers.ValidationError(
                    f"A quantidade de {produto.nome} deve ser maior que zero e até 9.999."
                )

        return itens

    def validate(self, dados):
        servico = dados.get("servico", getattr(self.instance, "servico", None))
        modelo = dados.get("modelo_pacote", getattr(self.instance, "modelo_pacote", None))

        if (servico is None) == (modelo is None):
            raise serializers.ValidationError(
                "Informe o procedimento ou o modelo de pacote do kit, apenas um dos dois."
            )

        alvo = KitConsumo.objects.filter(clinica=self.context["clinica"])
        alvo = alvo.filter(servico=servico) if servico else alvo.filter(modelo_pacote=modelo)

        if self.instance is not None:
            alvo = alvo.exclude(pk=self.instance.pk)

        if alvo.exists():
            raise serializers.ValidationError(
                "Já existe um kit para este procedimento ou modelo de pacote. "
                "Edite o kit existente."
            )

        return dados

    def create(self, dados):
        itens = dados.pop("itens")
        kit = KitConsumo.objects.create(clinica=self.context["clinica"], **dados)

        for item in itens:
            KitItem.objects.create(kit=kit, **item)

        return kit

    def update(self, instance, dados):
        itens = dados.pop("itens", None)

        for campo, valor in dados.items():
            setattr(instance, campo, valor)

        instance.save()

        if itens is not None:
            instance.itens.all().delete()

            for item in itens:
                KitItem.objects.create(kit=instance, **item)

        return instance


class ItemConsumoSerializer(serializers.ModelSerializer):
    produto_nome = serializers.CharField(source="produto.nome", read_only=True)
    unidade = serializers.CharField(source="produto.unidade", read_only=True)
    quantidade_liquida = serializers.DecimalField(
        max_digits=14, decimal_places=3, read_only=True
    )
    quantidade_pendente = serializers.DecimalField(
        max_digits=14, decimal_places=3, read_only=True
    )

    class Meta:
        model = ItemConsumo
        fields = [
            "id",
            "produto",
            "produto_nome",
            "unidade",
            "quantidade_prevista",
            "quantidade_baixada",
            "quantidade_devolvida",
            "quantidade_liquida",
            "quantidade_pendente",
            "custo_unitario",
        ]


class ConsumoSerializer(serializers.ModelSerializer):
    itens = ItemConsumoSerializer(many=True, read_only=True)
    cliente_nome = serializers.CharField(
        source="cliente.usuario.nome_completo", read_only=True, default=""
    )
    servico_nome = serializers.SerializerMethodField()
    custo_total = serializers.DecimalField(
        max_digits=14, decimal_places=2, read_only=True
    )

    class Meta:
        model = ConsumoAtendimento
        fields = [
            "id",
            "procedimento",
            "pacote",
            "cliente",
            "cliente_nome",
            "servico_nome",
            "status",
            "observacao",
            "custo_total",
            "itens",
            "created_at",
        ]

    def get_servico_nome(self, obj):
        if obj.procedimento_id and obj.procedimento.servico_id:
            return obj.procedimento.servico.nome

        return ""


class CategoriaFinanceiraSerializer(serializers.ModelSerializer):
    class Meta:
        model = CategoriaFinanceira
        fields = ["id", "nome", "tipo", "ativo"]

    def validate_nome(self, valor):
        valor = nome_valido(valor, 2, 50, "O nome da categoria")
        tipo = self.initial_data.get("tipo") or getattr(self.instance, "tipo", None)
        existentes = CategoriaFinanceira.objects.filter(
            clinica=self.context["clinica"], nome__iexact=valor, tipo=tipo
        )

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError(
                "Já existe uma categoria com este nome neste tipo."
            )

        return valor

    def validate_tipo(self, valor):
        if self.instance is not None and valor != self.instance.tipo:
            raise serializers.ValidationError(
                "O tipo da categoria não pode ser alterado."
            )

        return valor

    def validate_ativo(self, valor):
        if valor is False and self.instance is not None:
            if self.instance.despesas.filter(status=Despesa.ABERTA).exists():
                raise serializers.ValidationError(
                    "Esta categoria tem despesas em aberto. Quite ou cancele antes de inativar."
                )

        return valor


class ContaFinanceiraSerializer(serializers.ModelSerializer):
    saldo = serializers.SerializerMethodField()

    class Meta:
        model = ContaFinanceira
        fields = ["id", "nome", "tipo", "saldo_inicial", "ativa", "saldo"]

    def get_saldo(self, obj):
        return saldo_conta(obj)

    def validate_nome(self, valor):
        valor = nome_valido(valor, 2, 60, "O nome da conta")
        existentes = ContaFinanceira.objects.filter(
            clinica=self.context["clinica"], nome__iexact=valor
        )

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError("Já existe uma conta com este nome.")

        return valor

    def validate_saldo_inicial(self, valor):
        if abs(valor) > Decimal("500000"):
            raise serializers.ValidationError(
                "O saldo inicial deve estar entre -R$ 500.000,00 e R$ 500.000,00."
            )

        return valor

    def validate_ativa(self, valor):
        if valor is False and self.instance is not None:
            if (
                ContaFinanceira.objects.filter(
                    clinica=self.instance.clinica, ativa=True
                )
                .exclude(pk=self.instance.pk)
                .count()
                == 0
            ):
                raise serializers.ValidationError(
                    "Mantenha ao menos uma conta ativa para receber pagamentos."
                )

        return valor


class FormaPagamentoSerializer(serializers.ModelSerializer):
    class Meta:
        model = FormaPagamento
        fields = [
            "id",
            "nome",
            "tipo",
            "taxa_percentual",
            "prazo_recebimento_dias",
            "max_parcelas",
            "ativa",
        ]

    def validate_nome(self, valor):
        valor = nome_valido(valor, 2, 60, "O nome da forma de pagamento")
        existentes = FormaPagamento.objects.filter(
            clinica=self.context["clinica"], nome__iexact=valor
        )

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError(
                "Já existe uma forma de pagamento com este nome."
            )

        return valor

    def validate_taxa_percentual(self, valor):
        if valor < 0 or valor > 30:
            raise serializers.ValidationError("A taxa deve estar entre 0% e 30%.")

        return valor

    def validate_max_parcelas(self, valor):
        if valor < 1 or valor > 12:
            raise serializers.ValidationError(
                "O máximo de parcelas deve estar entre 1 e 12."
            )

        return valor

    def validate_prazo_recebimento_dias(self, valor):
        if valor > 120:
            raise serializers.ValidationError(
                "O prazo de recebimento deve ser de até 120 dias."
            )

        return valor

    def validate_tipo(self, valor):
        if self.instance is not None and valor != self.instance.tipo:
            raise serializers.ValidationError(
                "O tipo da forma de pagamento não pode ser alterado."
            )

        if valor == FormaPagamento.CREDITO_CLIENTE and self.instance is None:
            if FormaPagamento.objects.filter(
                clinica=self.context["clinica"], tipo=valor
            ).exists():
                raise serializers.ValidationError(
                    "A forma Crédito do cliente já existe nesta clínica."
                )

        return valor

    def validate(self, dados):
        tipo = dados.get("tipo", getattr(self.instance, "tipo", None))
        parcelas = dados.get("max_parcelas", getattr(self.instance, "max_parcelas", 1))

        if tipo != FormaPagamento.CREDITO and parcelas != 1:
            raise serializers.ValidationError(
                {"max_parcelas": "Somente cartão de crédito aceita mais de 1 parcela."}
            )

        if tipo == FormaPagamento.CREDITO_CLIENTE:
            dados["taxa_percentual"] = Decimal("0")
            dados["prazo_recebimento_dias"] = 0

        return dados


class ParcelaSerializer(serializers.ModelSerializer):
    saldo = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = Parcela
        fields = ["id", "numero", "valor", "vencimento", "valor_pago", "saldo"]


class PagamentoSerializer(serializers.ModelSerializer):
    forma_nome = serializers.CharField(source="forma.nome", read_only=True)
    conta_nome = serializers.CharField(source="conta.nome", read_only=True)
    cliente_nome = serializers.CharField(
        source="cobranca.cliente.usuario.nome_completo", read_only=True, default=""
    )
    descricao = serializers.CharField(source="cobranca.descricao", read_only=True)

    class Meta:
        model = Pagamento
        fields = [
            "id",
            "cobranca",
            "descricao",
            "cliente_nome",
            "forma",
            "forma_nome",
            "conta",
            "conta_nome",
            "valor",
            "data_pagamento",
            "parcelas_cartao",
            "taxa_percentual",
            "valor_taxa",
            "valor_liquido",
            "status",
            "observacoes",
            "estornado_em",
            "motivo_estorno",
            "created_at",
        ]


class CobrancaSerializer(serializers.ModelSerializer):
    cliente_nome = serializers.CharField(
        source="cliente.usuario.nome_completo", read_only=True, default=""
    )
    parcelas = ParcelaSerializer(many=True, read_only=True)
    pagamentos = PagamentoSerializer(many=True, read_only=True)
    total_pago = serializers.SerializerMethodField()
    saldo = serializers.SerializerMethodField()
    vencimento = serializers.SerializerMethodField()
    em_atraso = serializers.SerializerMethodField()
    venda_id = serializers.SerializerMethodField()

    class Meta:
        model = Cobranca
        fields = [
            "id",
            "fatura",
            "venda_id",
            "cliente",
            "cliente_nome",
            "origem_tipo",
            "origem_id",
            "descricao",
            "valor_total",
            "status",
            "total_pago",
            "saldo",
            "vencimento",
            "em_atraso",
            "destino_cancelamento",
            "valor_credito_gerado",
            "motivo_cancelamento",
            "parcelas",
            "pagamentos",
            "created_at",
        ]

    def get_venda_id(self, obj):
        venda = getattr(obj, "venda", None)
        return venda.pk if venda is not None else None

    def get_total_pago(self, obj):
        return total_pago(obj)

    def get_saldo(self, obj):
        if obj.status == Cobranca.CANCELADA:
            return Decimal("0.00")

        return obj.valor_total - total_pago(obj)

    def _abertas(self, obj):
        return [p for p in obj.parcelas.all() if p.valor_pago < p.valor]

    def get_vencimento(self, obj):
        abertas = self._abertas(obj)
        return min((p.vencimento for p in abertas), default=None)

    def get_em_atraso(self, obj):
        from django.utils import timezone

        if obj.status in (Cobranca.PAGA, Cobranca.CANCELADA):
            return False

        venc = self.get_vencimento(obj)
        return bool(venc and venc < timezone.localdate())


class DespesaSerializer(serializers.ModelSerializer):
    categoria_nome = serializers.CharField(source="categoria.nome", read_only=True, default="")
    conta_nome = serializers.CharField(source="conta.nome", read_only=True, default="")
    forma_nome = serializers.CharField(source="forma.nome", read_only=True, default="")

    class Meta:
        model = Despesa
        fields = [
            "id",
            "descricao",
            "categoria",
            "categoria_nome",
            "fornecedor",
            "valor",
            "vencimento",
            "status",
            "pago_em",
            "conta",
            "conta_nome",
            "forma",
            "forma_nome",
            "recorrencia",
            "observacoes",
            "motivo_cancelamento",
            "created_at",
        ]
        read_only_fields = [
            "status",
            "pago_em",
            "conta",
            "forma",
            "motivo_cancelamento",
        ]

    def validate_categoria(self, valor):
        if valor is None:
            return valor

        if valor.clinica_id != self.context["clinica"].pk:
            raise serializers.ValidationError("Categoria inválida.")

        if valor.tipo != CategoriaFinanceira.DESPESA or not valor.ativo:
            raise serializers.ValidationError(
                "Escolha uma categoria de despesa ativa."
            )

        return valor

    def validate(self, dados):
        if self.instance is not None and self.instance.status != Despesa.ABERTA:
            raise serializers.ValidationError(
                "Somente despesas em aberto podem ser editadas. Para corrigir uma "
                "despesa paga, estorne o pagamento primeiro."
            )

        return dados


class MovimentoCreditoSerializer(serializers.ModelSerializer):
    cliente_nome = serializers.CharField(source="cliente.usuario.nome_completo", read_only=True)

    class Meta:
        model = MovimentoCredito
        fields = [
            "id",
            "cliente",
            "cliente_nome",
            "valor",
            "tipo",
            "origem_tipo",
            "origem_id",
            "motivo",
            "created_at",
        ]


class FechamentoSerializer(serializers.ModelSerializer):
    fechado_por_nome = serializers.CharField(
        source="fechado_por.nome_completo", read_only=True, default=""
    )

    class Meta:
        model = FechamentoMes
        fields = ["id", "ano", "mes", "fechado_por_nome", "fechado_em"]


class ItemVendaSerializer(serializers.ModelSerializer):
    produto_nome = serializers.CharField(source="produto.nome", read_only=True)

    class Meta:
        model = ItemVenda
        fields = [
            "id",
            "produto",
            "produto_nome",
            "quantidade",
            "preco_unitario",
            "desconto",
            "total",
        ]


class VendaSerializer(serializers.ModelSerializer):
    itens = ItemVendaSerializer(many=True, read_only=True)
    cliente_nome = serializers.CharField(
        source="cliente.usuario.nome_completo", read_only=True, default=""
    )
    vendedor_nome = serializers.SerializerMethodField()
    status = serializers.CharField(read_only=True)
    cobranca_status = serializers.CharField(
        source="cobranca.status", read_only=True, default=""
    )

    class Meta:
        model = VendaProduto
        fields = [
            "id",
            "cliente",
            "cliente_nome",
            "vendedor",
            "vendedor_nome",
            "cobranca",
            "cobranca_status",
            "subtotal",
            "desconto",
            "total",
            "status",
            "cancelada",
            "motivo_cancelamento",
            "observacoes",
            "itens",
            "created_at",
        ]

    def get_vendedor_nome(self, obj):
        return obj.vendedor.usuario.nome_completo if obj.vendedor_id else ""


class FaturaSerializer(serializers.ModelSerializer):
    cliente_nome = serializers.CharField(
        source="cliente.usuario.nome_completo", read_only=True, default=""
    )
    partes = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    total_pago = serializers.SerializerMethodField()
    saldo = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = Fatura
        fields = [
            "id",
            "cliente",
            "cliente_nome",
            "descricao",
            "status",
            "total",
            "total_pago",
            "saldo",
            "partes",
            "created_at",
        ]

    def _ativas(self, obj):
        return [c for c in obj.cobrancas.all() if c.status != Cobranca.CANCELADA]

    def get_partes(self, obj):
        return CobrancaSerializer(
            list(obj.cobrancas.all()), many=True, context=self.context
        ).data

    def get_total(self, obj):
        return sum((c.valor_total for c in self._ativas(obj)), Decimal("0.00"))

    def get_total_pago(self, obj):
        return sum((total_pago(c) for c in self._ativas(obj)), Decimal("0.00"))

    def get_saldo(self, obj):
        return self.get_total(obj) - self.get_total_pago(obj)

    def get_status(self, obj):
        ativas = self._ativas(obj)

        if not ativas:
            return Cobranca.CANCELADA

        pago = self.get_total_pago(obj)

        if pago >= self.get_total(obj):
            return Cobranca.PAGA

        return Cobranca.PARCIAL if pago > 0 else Cobranca.ABERTA
