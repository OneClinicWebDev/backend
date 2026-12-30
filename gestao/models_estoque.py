from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from core.models import (
    Cliente,
    Clinica,
    ModeloPacote,
    Pacote,
    ProcedimentoRealizado,
    Servico,
)

LIMITE_VALOR = Decimal("500000.00")
LIMITE_QUANTIDADE = Decimal("999999.000")


class CategoriaProduto(models.Model):
    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="categorias_produto"
    )
    nome = models.CharField(max_length=50)
    ativo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_categoria_produto"
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(
                F("clinica"), Lower("nome"), name="uniq_categoria_produto_nome"
            ),
        ]

    def __str__(self):
        return self.nome


class Produto(models.Model):
    USO = "USO"
    VENDA = "VENDA"
    AMBOS = "AMBOS"
    TIPO_CHOICES = [(USO, "Uso"), (VENDA, "Venda"), (AMBOS, "Uso e venda")]

    UNIDADES = ["UN", "ML", "G", "KG", "L", "CX", "AMP", "FR", "PAR"]
    UNIDADE_CHOICES = [(u, u) for u in UNIDADES]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="produtos"
    )
    nome = models.CharField(max_length=150)
    codigo = models.CharField(max_length=30, blank=True, default="")
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES, default=USO)
    categoria = models.ForeignKey(
        CategoriaProduto,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="produtos",
    )
    unidade = models.CharField(
        max_length=5, choices=UNIDADE_CHOICES, default="UN"
    )
    custo_medio = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0")
    )
    preco_venda = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    estoque_minimo = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0")
    )
    controla_validade = models.BooleanField(default=False)
    fornecedor = models.CharField(max_length=100, blank=True, default="")
    observacoes = models.TextField(blank=True, default="")
    ativo = models.BooleanField(default=True)
    saldo = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0")
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_produto"
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(
                F("clinica"),
                Lower("nome"),
                condition=Q(ativo=True),
                name="uniq_produto_nome_ativo",
            ),
            models.UniqueConstraint(
                F("clinica"),
                Lower("codigo"),
                condition=~Q(codigo=""),
                name="uniq_produto_codigo",
            ),
            models.CheckConstraint(
                condition=Q(saldo__gte=0), name="chk_produto_saldo_positivo"
            ),
            models.CheckConstraint(
                condition=Q(estoque_minimo__gte=0),
                name="chk_produto_minimo_positivo",
            ),
            models.CheckConstraint(
                condition=Q(preco_venda__isnull=True)
                | Q(preco_venda__gte=0, preco_venda__lte=500000),
                name="chk_produto_preco_limite",
            ),
        ]

    def __str__(self):
        return self.nome

    @property
    def vendavel(self):
        return self.tipo in (self.VENDA, self.AMBOS)

    @property
    def usavel(self):
        return self.tipo in (self.USO, self.AMBOS)


class Lote(models.Model):
    produto = models.ForeignKey(
        Produto, on_delete=models.PROTECT, related_name="lotes"
    )
    numero = models.CharField(max_length=40, blank=True, default="")
    validade = models.DateField(null=True, blank=True)
    quantidade_atual = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0")
    )
    custo_unitario = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0")
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "gestao_lote"
        ordering = ["validade", "created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantidade_atual__gte=0),
                name="chk_lote_quantidade_positiva",
            ),
        ]


class MovimentacaoQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Movimentações de estoque não podem ser alteradas.")

    def delete(self):
        raise ValidationError("Movimentações de estoque não podem ser excluídas.")


class Movimentacao(models.Model):
    ENTRADA = "ENTRADA"
    SAIDA_USO = "SAIDA_USO"
    SAIDA_VENDA = "SAIDA_VENDA"
    AJUSTE_POSITIVO = "AJUSTE_POSITIVO"
    AJUSTE_NEGATIVO = "AJUSTE_NEGATIVO"
    PERDA = "PERDA"
    DEVOLUCAO_USO = "DEVOLUCAO_USO"
    DEVOLUCAO_VENDA = "DEVOLUCAO_VENDA"
    TIPO_CHOICES = [
        (ENTRADA, "Entrada"),
        (SAIDA_USO, "Saída por uso"),
        (SAIDA_VENDA, "Saída por venda"),
        (AJUSTE_POSITIVO, "Ajuste positivo"),
        (AJUSTE_NEGATIVO, "Ajuste negativo"),
        (PERDA, "Perda"),
        (DEVOLUCAO_USO, "Devolução de uso"),
        (DEVOLUCAO_VENDA, "Devolução de venda"),
    ]

    objects = MovimentacaoQuerySet.as_manager()

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="movimentacoes_estoque"
    )
    produto = models.ForeignKey(
        Produto, on_delete=models.PROTECT, related_name="movimentacoes"
    )
    lote = models.ForeignKey(
        Lote,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="movimentacoes",
    )
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    quantidade = models.DecimalField(max_digits=14, decimal_places=3)
    custo_unitario = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0")
    )
    saldo_apos = models.DecimalField(max_digits=14, decimal_places=3)
    origem_tipo = models.CharField(max_length=20, blank=True, default="")
    origem_id = models.CharField(max_length=40, blank=True, default="")
    motivo = models.CharField(max_length=500, blank=True, default="")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movimentacoes_estoque",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "gestao_movimentacao"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["clinica", "produto", "-created_at"]),
            models.Index(fields=["origem_tipo", "origem_id"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Movimentações de estoque são imutáveis.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Movimentações de estoque não podem ser excluídas.")


class KitConsumo(models.Model):
    CONCLUIR = "CONCLUIR"
    MANUAL = "MANUAL"
    VENDA_PACOTE = "VENDA_PACOTE"
    MOMENTO_CHOICES = [
        (CONCLUIR, "Ao concluir o atendimento"),
        (MANUAL, "Manual"),
        (VENDA_PACOTE, "Na venda do pacote"),
    ]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="kits_consumo"
    )
    servico = models.ForeignKey(
        Servico,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="kits_consumo",
    )
    modelo_pacote = models.ForeignKey(
        ModeloPacote,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="kits_consumo",
    )
    momento_baixa = models.CharField(
        max_length=20, choices=MOMENTO_CHOICES, default=CONCLUIR
    )
    ativo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_kit_consumo"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(servico__isnull=False, modelo_pacote__isnull=True)
                    | Q(servico__isnull=True, modelo_pacote__isnull=False)
                ),
                name="chk_kit_um_alvo",
            ),
            models.UniqueConstraint(
                fields=["clinica", "servico"],
                condition=Q(servico__isnull=False),
                name="uniq_kit_servico",
            ),
            models.UniqueConstraint(
                fields=["clinica", "modelo_pacote"],
                condition=Q(modelo_pacote__isnull=False),
                name="uniq_kit_modelo_pacote",
            ),
        ]


class KitItem(models.Model):
    kit = models.ForeignKey(
        KitConsumo, on_delete=models.CASCADE, related_name="itens"
    )
    produto = models.ForeignKey(
        Produto, on_delete=models.PROTECT, related_name="itens_kit"
    )
    quantidade = models.DecimalField(max_digits=14, decimal_places=3)
    opcional = models.BooleanField(default=False)

    class Meta:
        db_table = "gestao_kit_item"
        constraints = [
            models.UniqueConstraint(
                fields=["kit", "produto"], name="uniq_kit_item_produto"
            ),
            models.CheckConstraint(
                condition=Q(quantidade__gt=0), name="chk_kit_item_quantidade"
            ),
        ]


class ConsumoAtendimento(models.Model):
    APLICADO = "APLICADO"
    PENDENTE = "PENDENTE"
    DEVOLVIDO = "DEVOLVIDO"
    STATUS_CHOICES = [
        (APLICADO, "Aplicado"),
        (PENDENTE, "Baixa pendente"),
        (DEVOLVIDO, "Devolvido"),
    ]

    clinica = models.ForeignKey(
        Clinica, on_delete=models.PROTECT, related_name="consumos"
    )
    procedimento = models.OneToOneField(
        ProcedimentoRealizado,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consumo",
    )
    pacote = models.ForeignKey(
        Pacote,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consumos",
    )
    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consumos",
    )
    kit = models.ForeignKey(
        KitConsumo,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="consumos",
    )
    status = models.CharField(
        max_length=12, choices=STATUS_CHOICES, default=APLICADO
    )
    observacao = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gestao_consumo"
        ordering = ["-created_at"]

    @property
    def custo_total(self):
        return sum(
            (
                (i.quantidade_baixada - i.quantidade_devolvida)
                * i.custo_unitario
                for i in self.itens.all()
            ),
            Decimal("0"),
        )


class ItemConsumo(models.Model):
    consumo = models.ForeignKey(
        ConsumoAtendimento, on_delete=models.CASCADE, related_name="itens"
    )
    produto = models.ForeignKey(
        Produto, on_delete=models.PROTECT, related_name="itens_consumo"
    )
    quantidade_prevista = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0")
    )
    quantidade_baixada = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0")
    )
    quantidade_devolvida = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0")
    )
    custo_unitario = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0")
    )

    class Meta:
        db_table = "gestao_item_consumo"
        constraints = [
            models.UniqueConstraint(
                fields=["consumo", "produto"], name="uniq_item_consumo_produto"
            ),
        ]

    @property
    def quantidade_liquida(self):
        return self.quantidade_baixada - self.quantidade_devolvida

    @property
    def quantidade_pendente(self):
        pendente = self.quantidade_prevista - self.quantidade_liquida
        return pendente if pendente > 0 else Decimal("0")
