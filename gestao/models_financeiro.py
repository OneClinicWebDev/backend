from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from core.models import Clinica, Cliente, Colaborador

from .models_estoque import Produto


class CategoriaFinanceira(models.Model):
    RECEITA = "RECEITA"
    DESPESA = "DESPESA"
    TIPO_CHOICES = [(RECEITA, "Receita"), (DESPESA, "Despesa")]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="categorias_financeiras"
    )
    nome = models.CharField(max_length=50)
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES)
    ativo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_categoria_financeira"
        ordering = ["tipo", "nome"]
        constraints = [
            models.UniqueConstraint(
                F("clinica"),
                Lower("nome"),
                F("tipo"),
                name="uniq_categoria_financeira",
            ),
        ]


class ContaFinanceira(models.Model):
    CAIXA = "CAIXA"
    BANCO = "BANCO"
    TIPO_CHOICES = [(CAIXA, "Caixa"), (BANCO, "Banco")]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="contas_financeiras"
    )
    nome = models.CharField(max_length=60)
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES, default=CAIXA)
    saldo_inicial = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0")
    )
    ativa = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_conta_financeira"
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(
                F("clinica"), Lower("nome"), name="uniq_conta_financeira_nome"
            ),
            models.CheckConstraint(
                condition=Q(saldo_inicial__gte=0, saldo_inicial__lte=500000),
                name="chk_conta_saldo_inicial",
            ),
        ]


class FormaPagamento(models.Model):
    DINHEIRO = "DINHEIRO"
    PIX = "PIX"
    DEBITO = "DEBITO"
    CREDITO = "CREDITO"
    BOLETO = "BOLETO"
    TRANSFERENCIA = "TRANSFERENCIA"
    CREDITO_CLIENTE = "CREDITO_CLIENTE"
    OUTRO = "OUTRO"
    TIPO_CHOICES = [
        (DINHEIRO, "Dinheiro"),
        (PIX, "PIX"),
        (DEBITO, "Cartão de débito"),
        (CREDITO, "Cartão de crédito"),
        (BOLETO, "Boleto"),
        (TRANSFERENCIA, "Transferência"),
        (CREDITO_CLIENTE, "Crédito do cliente"),
        (OUTRO, "Outro"),
    ]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="formas_pagamento"
    )
    nome = models.CharField(max_length=60)
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    taxa_percentual = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0")
    )
    prazo_recebimento_dias = models.PositiveIntegerField(default=0)
    max_parcelas = models.PositiveIntegerField(default=1)
    ativa = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_forma_pagamento"
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(
                F("clinica"), Lower("nome"), name="uniq_forma_pagamento_nome"
            ),
            models.CheckConstraint(
                condition=Q(taxa_percentual__gte=0, taxa_percentual__lte=30),
                name="chk_forma_taxa",
            ),
            models.CheckConstraint(
                condition=Q(max_parcelas__gte=1, max_parcelas__lte=12),
                name="chk_forma_parcelas",
            ),
        ]


class Fatura(models.Model):
    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="faturas"
    )
    cliente = models.ForeignKey(
        Cliente, on_delete=models.PROTECT, related_name="faturas"
    )
    descricao = models.CharField(max_length=150, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="faturas_criadas",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_fatura"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["clinica", "cliente"])]


class Cobranca(models.Model):
    ABERTA = "ABERTA"
    PARCIAL = "PARCIAL"
    PAGA = "PAGA"
    CANCELADA = "CANCELADA"
    STATUS_CHOICES = [
        (ABERTA, "Aberta"),
        (PARCIAL, "Parcial"),
        (PAGA, "Paga"),
        (CANCELADA, "Cancelada"),
    ]

    PACOTE = "PACOTE"
    VENDA = "VENDA"
    ATENDIMENTO = "ATENDIMENTO"
    AVULSA = "AVULSA"
    ORIGEM_CHOICES = [
        (PACOTE, "Pacote"),
        (VENDA, "Venda de produtos"),
        (ATENDIMENTO, "Atendimento"),
        (AVULSA, "Avulsa"),
    ]

    DESTINO_ESTORNO = "ESTORNO"
    DESTINO_CREDITO = "CREDITO"
    DESTINO_RETIDO = "RETIDO"
    DESTINO_CHOICES = [
        (DESTINO_ESTORNO, "Estornar tudo"),
        (DESTINO_CREDITO, "Converter em crédito"),
        (DESTINO_RETIDO, "Reter o valor"),
    ]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="cobrancas"
    )
    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cobrancas",
    )
    fatura = models.ForeignKey(
        "Fatura",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cobrancas",
    )
    origem_tipo = models.CharField(max_length=15, choices=ORIGEM_CHOICES)
    origem_id = models.CharField(max_length=40, blank=True, default="")
    descricao = models.CharField(max_length=150)
    valor_total = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=ABERTA
    )
    destino_cancelamento = models.CharField(
        max_length=10, choices=DESTINO_CHOICES, blank=True, default=""
    )
    valor_credito_gerado = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0")
    )
    motivo_cancelamento = models.CharField(max_length=500, blank=True, default="")
    cancelada_em = models.DateTimeField(null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cobrancas_canceladas",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cobrancas_criadas",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_cobranca"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["clinica", "status"]),
            models.Index(fields=["origem_tipo", "origem_id"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(valor_total__gte=0, valor_total__lte=500000),
                name="chk_cobranca_valor",
            ),
        ]


class Parcela(models.Model):
    cobranca = models.ForeignKey(
        Cobranca, on_delete=models.CASCADE, related_name="parcelas"
    )
    numero = models.PositiveIntegerField()
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    vencimento = models.DateField()
    valor_pago = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0")
    )

    class Meta:
        db_table = "gestao_parcela"
        ordering = ["numero"]
        constraints = [
            models.UniqueConstraint(
                fields=["cobranca", "numero"], name="uniq_parcela_numero"
            ),
        ]

    @property
    def saldo(self):
        return self.valor - self.valor_pago


class Pagamento(models.Model):
    CONFIRMADO = "CONFIRMADO"
    ESTORNADO = "ESTORNADO"
    STATUS_CHOICES = [(CONFIRMADO, "Confirmado"), (ESTORNADO, "Estornado")]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="pagamentos"
    )
    cobranca = models.ForeignKey(
        Cobranca, on_delete=models.PROTECT, related_name="pagamentos"
    )
    forma = models.ForeignKey(
        FormaPagamento, on_delete=models.PROTECT, related_name="pagamentos"
    )
    conta = models.ForeignKey(
        ContaFinanceira, on_delete=models.PROTECT, related_name="pagamentos"
    )
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    data_pagamento = models.DateField()
    parcelas_cartao = models.PositiveIntegerField(default=1)
    taxa_percentual = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0")
    )
    valor_taxa = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0")
    )
    valor_liquido = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=CONFIRMADO
    )
    observacoes = models.CharField(max_length=500, blank=True, default="")
    estornado_em = models.DateTimeField(null=True, blank=True)
    estornado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pagamentos_estornados",
    )
    motivo_estorno = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pagamentos_registrados",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "gestao_pagamento"
        ordering = ["-data_pagamento", "-id"]
        indexes = [models.Index(fields=["clinica", "data_pagamento"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(valor__gt=0, valor__lte=500000),
                name="chk_pagamento_valor",
            ),
        ]


class MovimentoCredito(models.Model):
    GERADO = "GERADO"
    USO = "USO"
    ESTORNO_USO = "ESTORNO_USO"
    AJUSTE = "AJUSTE"
    TIPO_CHOICES = [
        (GERADO, "Gerado por cancelamento"),
        (USO, "Uso em pagamento"),
        (ESTORNO_USO, "Estorno de uso"),
        (AJUSTE, "Ajuste"),
    ]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="movimentos_credito"
    )
    cliente = models.ForeignKey(
        Cliente, on_delete=models.PROTECT, related_name="movimentos_credito"
    )
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    tipo = models.CharField(max_length=15, choices=TIPO_CHOICES)
    origem_tipo = models.CharField(max_length=15, blank=True, default="")
    origem_id = models.CharField(max_length=40, blank=True, default="")
    motivo = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movimentos_credito",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "gestao_movimento_credito"
        ordering = ["-created_at", "-id"]


class Despesa(models.Model):
    ABERTA = "ABERTA"
    PAGA = "PAGA"
    CANCELADA = "CANCELADA"
    STATUS_CHOICES = [
        (ABERTA, "Aberta"),
        (PAGA, "Paga"),
        (CANCELADA, "Cancelada"),
    ]

    NENHUMA = "NENHUMA"
    MENSAL = "MENSAL"
    ANUAL = "ANUAL"
    RECORRENCIA_CHOICES = [
        (NENHUMA, "Sem recorrência"),
        (MENSAL, "Mensal"),
        (ANUAL, "Anual"),
    ]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="despesas"
    )
    descricao = models.CharField(max_length=150)
    categoria = models.ForeignKey(
        CategoriaFinanceira,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="despesas",
    )
    fornecedor = models.CharField(max_length=100, blank=True, default="")
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    vencimento = models.DateField()
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=ABERTA
    )
    pago_em = models.DateField(null=True, blank=True)
    conta = models.ForeignKey(
        ContaFinanceira,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="despesas",
    )
    forma = models.ForeignKey(
        FormaPagamento,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="despesas",
    )
    recorrencia = models.CharField(
        max_length=10, choices=RECORRENCIA_CHOICES, default=NENHUMA
    )
    despesa_origem = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="geradas",
    )
    observacoes = models.CharField(max_length=1000, blank=True, default="")
    motivo_cancelamento = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="despesas_criadas",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_despesa"
        ordering = ["vencimento", "id"]
        indexes = [models.Index(fields=["clinica", "status", "vencimento"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(valor__gt=0, valor__lte=500000),
                name="chk_despesa_valor",
            ),
        ]


class FechamentoMes(models.Model):
    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="fechamentos"
    )
    ano = models.PositiveIntegerField()
    mes = models.PositiveIntegerField()
    fechado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="fechamentos",
    )
    fechado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "gestao_fechamento_mes"
        ordering = ["-ano", "-mes"]
        constraints = [
            models.UniqueConstraint(
                fields=["clinica", "ano", "mes"], name="uniq_fechamento_mes"
            ),
            models.CheckConstraint(
                condition=Q(mes__gte=1, mes__lte=12), name="chk_fechamento_mes"
            ),
        ]


class VendaProduto(models.Model):
    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="vendas_produto"
    )
    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vendas_produto",
    )
    vendedor = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vendas_produto",
    )
    cobranca = models.OneToOneField(
        Cobranca,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="venda",
    )
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    desconto = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0")
    )
    total = models.DecimalField(max_digits=12, decimal_places=2)
    cancelada = models.BooleanField(default=False)
    motivo_cancelamento = models.CharField(max_length=500, blank=True, default="")
    cancelada_em = models.DateTimeField(null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vendas_canceladas",
    )
    observacoes = models.CharField(max_length=1000, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vendas_registradas",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_venda_produto"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["clinica", "-created_at"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(total__gte=0, total__lte=500000),
                name="chk_venda_total",
            ),
        ]

    @property
    def status(self):
        if self.cancelada:
            return "CANCELADA"
        if self.cobranca_id is None:
            return "PENDENTE"
        return {
            Cobranca.PAGA: "PAGA",
            Cobranca.PARCIAL: "PARCIAL",
        }.get(self.cobranca.status, "PENDENTE")


class ItemVenda(models.Model):
    venda = models.ForeignKey(
        VendaProduto, on_delete=models.CASCADE, related_name="itens"
    )
    produto = models.ForeignKey(
        Produto, on_delete=models.PROTECT, related_name="itens_venda"
    )
    quantidade = models.DecimalField(max_digits=14, decimal_places=3)
    preco_unitario = models.DecimalField(max_digits=12, decimal_places=2)
    desconto = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0")
    )
    total = models.DecimalField(max_digits=12, decimal_places=2)
    custo_unitario = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0")
    )

    class Meta:
        db_table = "gestao_item_venda"
        constraints = [
            models.UniqueConstraint(
                fields=["venda", "produto"], name="uniq_item_venda_produto"
            ),
        ]
