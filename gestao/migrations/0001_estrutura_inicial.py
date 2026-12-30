import django.db.models.deletion
import django.db.models.functions.text
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0023_cnpj_alfanumerico_constraint"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Lote",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("numero", models.CharField(blank=True, default="", max_length=40)),
                ("validade", models.DateField(blank=True, null=True)),
                (
                    "quantidade_atual",
                    models.DecimalField(
                        decimal_places=3, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "custo_unitario",
                    models.DecimalField(
                        decimal_places=4, default=Decimal("0"), max_digits=14
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "db_table": "gestao_lote",
                "ordering": ["validade", "created_at"],
            },
        ),
        migrations.CreateModel(
            name="CategoriaFinanceira",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("nome", models.CharField(max_length=50)),
                (
                    "tipo",
                    models.CharField(
                        choices=[("RECEITA", "Receita"), ("DESPESA", "Despesa")],
                        max_length=10,
                    ),
                ),
                ("ativo", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="categorias_financeiras",
                        to="core.clinica",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_categoria_financeira",
                "ordering": ["tipo", "nome"],
            },
        ),
        migrations.CreateModel(
            name="CategoriaProduto",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("nome", models.CharField(max_length=50)),
                ("ativo", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="categorias_produto",
                        to="core.clinica",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_categoria_produto",
                "ordering": ["nome"],
            },
        ),
        migrations.CreateModel(
            name="Cobranca",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "origem_tipo",
                    models.CharField(
                        choices=[
                            ("PACOTE", "Pacote"),
                            ("VENDA", "Venda de produtos"),
                            ("ATENDIMENTO", "Atendimento"),
                            ("AVULSA", "Avulsa"),
                        ],
                        max_length=15,
                    ),
                ),
                ("origem_id", models.CharField(blank=True, default="", max_length=40)),
                ("descricao", models.CharField(max_length=150)),
                ("valor_total", models.DecimalField(decimal_places=2, max_digits=12)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("ABERTA", "Aberta"),
                            ("PARCIAL", "Parcial"),
                            ("PAGA", "Paga"),
                            ("CANCELADA", "Cancelada"),
                        ],
                        default="ABERTA",
                        max_length=10,
                    ),
                ),
                (
                    "destino_cancelamento",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("ESTORNO", "Estornar tudo"),
                            ("CREDITO", "Converter em crédito"),
                            ("RETIDO", "Reter o valor"),
                        ],
                        default="",
                        max_length=10,
                    ),
                ),
                (
                    "valor_credito_gerado",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=12
                    ),
                ),
                (
                    "motivo_cancelamento",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("cancelada_em", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "cancelada_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="cobrancas_canceladas",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "cliente",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cobrancas",
                        to="core.cliente",
                    ),
                ),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cobrancas",
                        to="core.clinica",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="cobrancas_criadas",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "gestao_cobranca",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="ContaFinanceira",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("nome", models.CharField(max_length=60)),
                (
                    "tipo",
                    models.CharField(
                        choices=[("CAIXA", "Caixa"), ("BANCO", "Banco")],
                        default="CAIXA",
                        max_length=10,
                    ),
                ),
                (
                    "saldo_inicial",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=12
                    ),
                ),
                ("ativa", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="contas_financeiras",
                        to="core.clinica",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_conta_financeira",
                "ordering": ["nome"],
            },
        ),
        migrations.CreateModel(
            name="FechamentoMes",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("ano", models.PositiveIntegerField()),
                ("mes", models.PositiveIntegerField()),
                ("fechado_em", models.DateTimeField(auto_now_add=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fechamentos",
                        to="core.clinica",
                    ),
                ),
                (
                    "fechado_por",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="fechamentos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "gestao_fechamento_mes",
                "ordering": ["-ano", "-mes"],
            },
        ),
        migrations.CreateModel(
            name="FormaPagamento",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("nome", models.CharField(max_length=60)),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("DINHEIRO", "Dinheiro"),
                            ("PIX", "PIX"),
                            ("DEBITO", "Cartão de débito"),
                            ("CREDITO", "Cartão de crédito"),
                            ("BOLETO", "Boleto"),
                            ("TRANSFERENCIA", "Transferência"),
                            ("CREDITO_CLIENTE", "Crédito do cliente"),
                            ("OUTRO", "Outro"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "taxa_percentual",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=5
                    ),
                ),
                ("prazo_recebimento_dias", models.PositiveIntegerField(default=0)),
                ("max_parcelas", models.PositiveIntegerField(default=1)),
                ("ativa", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="formas_pagamento",
                        to="core.clinica",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_forma_pagamento",
                "ordering": ["nome"],
            },
        ),
        migrations.CreateModel(
            name="Despesa",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("descricao", models.CharField(max_length=150)),
                (
                    "fornecedor",
                    models.CharField(blank=True, default="", max_length=100),
                ),
                ("valor", models.DecimalField(decimal_places=2, max_digits=12)),
                ("vencimento", models.DateField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("ABERTA", "Aberta"),
                            ("PAGA", "Paga"),
                            ("CANCELADA", "Cancelada"),
                        ],
                        default="ABERTA",
                        max_length=10,
                    ),
                ),
                ("pago_em", models.DateField(blank=True, null=True)),
                (
                    "recorrencia",
                    models.CharField(
                        choices=[
                            ("NENHUMA", "Sem recorrência"),
                            ("MENSAL", "Mensal"),
                            ("ANUAL", "Anual"),
                        ],
                        default="NENHUMA",
                        max_length=10,
                    ),
                ),
                (
                    "observacoes",
                    models.CharField(blank=True, default="", max_length=1000),
                ),
                (
                    "motivo_cancelamento",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "categoria",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="despesas",
                        to="gestao.categoriafinanceira",
                    ),
                ),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="despesas",
                        to="core.clinica",
                    ),
                ),
                (
                    "conta",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="despesas",
                        to="gestao.contafinanceira",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="despesas_criadas",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "despesa_origem",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="geradas",
                        to="gestao.despesa",
                    ),
                ),
                (
                    "forma",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="despesas",
                        to="gestao.formapagamento",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_despesa",
                "ordering": ["vencimento", "id"],
            },
        ),
        migrations.CreateModel(
            name="KitConsumo",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "momento_baixa",
                    models.CharField(
                        choices=[
                            ("CONCLUIR", "Ao concluir o atendimento"),
                            ("MANUAL", "Manual"),
                            ("VENDA_PACOTE", "Na venda do pacote"),
                        ],
                        default="CONCLUIR",
                        max_length=20,
                    ),
                ),
                ("ativo", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="kits_consumo",
                        to="core.clinica",
                    ),
                ),
                (
                    "modelo_pacote",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="kits_consumo",
                        to="core.modelopacote",
                    ),
                ),
                (
                    "servico",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="kits_consumo",
                        to="core.servico",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_kit_consumo",
            },
        ),
        migrations.CreateModel(
            name="ConsumoAtendimento",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("APLICADO", "Aplicado"),
                            ("PENDENTE", "Baixa pendente"),
                            ("DEVOLVIDO", "Devolvido"),
                        ],
                        default="APLICADO",
                        max_length=12,
                    ),
                ),
                (
                    "observacao",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "cliente",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="consumos",
                        to="core.cliente",
                    ),
                ),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="consumos",
                        to="core.clinica",
                    ),
                ),
                (
                    "pacote",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="consumos",
                        to="core.pacote",
                    ),
                ),
                (
                    "procedimento",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="consumo",
                        to="core.procedimentorealizado",
                    ),
                ),
                (
                    "kit",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="consumos",
                        to="gestao.kitconsumo",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_consumo",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="MovimentoCredito",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("valor", models.DecimalField(decimal_places=2, max_digits=12)),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("GERADO", "Gerado por cancelamento"),
                            ("USO", "Uso em pagamento"),
                            ("ESTORNO_USO", "Estorno de uso"),
                            ("AJUSTE", "Ajuste"),
                        ],
                        max_length=15,
                    ),
                ),
                (
                    "origem_tipo",
                    models.CharField(blank=True, default="", max_length=15),
                ),
                ("origem_id", models.CharField(blank=True, default="", max_length=40)),
                ("motivo", models.CharField(blank=True, default="", max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "cliente",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movimentos_credito",
                        to="core.cliente",
                    ),
                ),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movimentos_credito",
                        to="core.clinica",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="movimentos_credito",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "gestao_movimento_credito",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="Pagamento",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("valor", models.DecimalField(decimal_places=2, max_digits=12)),
                ("data_pagamento", models.DateField()),
                ("parcelas_cartao", models.PositiveIntegerField(default=1)),
                (
                    "taxa_percentual",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=5
                    ),
                ),
                (
                    "valor_taxa",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=12
                    ),
                ),
                ("valor_liquido", models.DecimalField(decimal_places=2, max_digits=12)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("CONFIRMADO", "Confirmado"),
                            ("ESTORNADO", "Estornado"),
                        ],
                        default="CONFIRMADO",
                        max_length=10,
                    ),
                ),
                (
                    "observacoes",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("estornado_em", models.DateTimeField(blank=True, null=True)),
                (
                    "motivo_estorno",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pagamentos",
                        to="core.clinica",
                    ),
                ),
                (
                    "cobranca",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pagamentos",
                        to="gestao.cobranca",
                    ),
                ),
                (
                    "conta",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pagamentos",
                        to="gestao.contafinanceira",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="pagamentos_registrados",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "estornado_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="pagamentos_estornados",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "forma",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pagamentos",
                        to="gestao.formapagamento",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_pagamento",
                "ordering": ["-data_pagamento", "-id"],
            },
        ),
        migrations.CreateModel(
            name="Parcela",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("numero", models.PositiveIntegerField()),
                ("valor", models.DecimalField(decimal_places=2, max_digits=12)),
                ("vencimento", models.DateField()),
                (
                    "valor_pago",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=12
                    ),
                ),
                (
                    "cobranca",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="parcelas",
                        to="gestao.cobranca",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_parcela",
                "ordering": ["numero"],
            },
        ),
        migrations.CreateModel(
            name="Produto",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("nome", models.CharField(max_length=150)),
                ("codigo", models.CharField(blank=True, default="", max_length=30)),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("USO", "Uso"),
                            ("VENDA", "Venda"),
                            ("AMBOS", "Uso e venda"),
                        ],
                        default="USO",
                        max_length=10,
                    ),
                ),
                (
                    "unidade",
                    models.CharField(
                        choices=[
                            ("UN", "UN"),
                            ("ML", "ML"),
                            ("G", "G"),
                            ("KG", "KG"),
                            ("L", "L"),
                            ("CX", "CX"),
                            ("AMP", "AMP"),
                            ("FR", "FR"),
                            ("PAR", "PAR"),
                        ],
                        default="UN",
                        max_length=5,
                    ),
                ),
                (
                    "custo_medio",
                    models.DecimalField(
                        decimal_places=4, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "preco_venda",
                    models.DecimalField(
                        blank=True, decimal_places=2, max_digits=12, null=True
                    ),
                ),
                (
                    "estoque_minimo",
                    models.DecimalField(
                        decimal_places=3, default=Decimal("0"), max_digits=14
                    ),
                ),
                ("controla_validade", models.BooleanField(default=False)),
                (
                    "fornecedor",
                    models.CharField(blank=True, default="", max_length=100),
                ),
                ("observacoes", models.TextField(blank=True, default="")),
                ("ativo", models.BooleanField(default=True)),
                (
                    "saldo",
                    models.DecimalField(
                        decimal_places=3, default=Decimal("0"), max_digits=14
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "categoria",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="produtos",
                        to="gestao.categoriaproduto",
                    ),
                ),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="produtos",
                        to="core.clinica",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_produto",
                "ordering": ["nome"],
            },
        ),
        migrations.CreateModel(
            name="Movimentacao",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("ENTRADA", "Entrada"),
                            ("SAIDA_USO", "Saída por uso"),
                            ("SAIDA_VENDA", "Saída por venda"),
                            ("AJUSTE_POSITIVO", "Ajuste positivo"),
                            ("AJUSTE_NEGATIVO", "Ajuste negativo"),
                            ("PERDA", "Perda"),
                            ("DEVOLUCAO_USO", "Devolução de uso"),
                            ("DEVOLUCAO_VENDA", "Devolução de venda"),
                        ],
                        max_length=20,
                    ),
                ),
                ("quantidade", models.DecimalField(decimal_places=3, max_digits=14)),
                (
                    "custo_unitario",
                    models.DecimalField(
                        decimal_places=4, default=Decimal("0"), max_digits=14
                    ),
                ),
                ("saldo_apos", models.DecimalField(decimal_places=3, max_digits=14)),
                (
                    "origem_tipo",
                    models.CharField(blank=True, default="", max_length=20),
                ),
                ("origem_id", models.CharField(blank=True, default="", max_length=40)),
                ("motivo", models.CharField(blank=True, default="", max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movimentacoes_estoque",
                        to="core.clinica",
                    ),
                ),
                (
                    "lote",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movimentacoes",
                        to="gestao.lote",
                    ),
                ),
                (
                    "usuario",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="movimentacoes_estoque",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "produto",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movimentacoes",
                        to="gestao.produto",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_movimentacao",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.AddField(
            model_name="lote",
            name="produto",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="lotes",
                to="gestao.produto",
            ),
        ),
        migrations.CreateModel(
            name="KitItem",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("quantidade", models.DecimalField(decimal_places=3, max_digits=14)),
                ("opcional", models.BooleanField(default=False)),
                (
                    "kit",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="itens",
                        to="gestao.kitconsumo",
                    ),
                ),
                (
                    "produto",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="itens_kit",
                        to="gestao.produto",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_kit_item",
            },
        ),
        migrations.CreateModel(
            name="ItemConsumo",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "quantidade_prevista",
                    models.DecimalField(
                        decimal_places=3, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "quantidade_baixada",
                    models.DecimalField(
                        decimal_places=3, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "quantidade_devolvida",
                    models.DecimalField(
                        decimal_places=3, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "custo_unitario",
                    models.DecimalField(
                        decimal_places=4, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "consumo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="itens",
                        to="gestao.consumoatendimento",
                    ),
                ),
                (
                    "produto",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="itens_consumo",
                        to="gestao.produto",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_item_consumo",
            },
        ),
        migrations.CreateModel(
            name="VendaProduto",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("subtotal", models.DecimalField(decimal_places=2, max_digits=12)),
                (
                    "desconto",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=12
                    ),
                ),
                ("total", models.DecimalField(decimal_places=2, max_digits=12)),
                ("cancelada", models.BooleanField(default=False)),
                (
                    "motivo_cancelamento",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("cancelada_em", models.DateTimeField(blank=True, null=True)),
                (
                    "observacoes",
                    models.CharField(blank=True, default="", max_length=1000),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "cancelada_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="vendas_canceladas",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "cliente",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="vendas_produto",
                        to="core.cliente",
                    ),
                ),
                (
                    "clinica",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="vendas_produto",
                        to="core.clinica",
                    ),
                ),
                (
                    "cobranca",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="venda",
                        to="gestao.cobranca",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="vendas_registradas",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "vendedor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="vendas_produto",
                        to="core.colaborador",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_venda_produto",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="ItemVenda",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("quantidade", models.DecimalField(decimal_places=3, max_digits=14)),
                (
                    "preco_unitario",
                    models.DecimalField(decimal_places=2, max_digits=12),
                ),
                (
                    "desconto",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0"), max_digits=12
                    ),
                ),
                ("total", models.DecimalField(decimal_places=2, max_digits=12)),
                (
                    "custo_unitario",
                    models.DecimalField(
                        decimal_places=4, default=Decimal("0"), max_digits=14
                    ),
                ),
                (
                    "produto",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="itens_venda",
                        to="gestao.produto",
                    ),
                ),
                (
                    "venda",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="itens",
                        to="gestao.vendaproduto",
                    ),
                ),
            ],
            options={
                "db_table": "gestao_item_venda",
            },
        ),
        migrations.AddConstraint(
            model_name="categoriafinanceira",
            constraint=models.UniqueConstraint(
                models.F("clinica"),
                django.db.models.functions.text.Lower("nome"),
                models.F("tipo"),
                name="uniq_categoria_financeira",
            ),
        ),
        migrations.AddConstraint(
            model_name="categoriaproduto",
            constraint=models.UniqueConstraint(
                models.F("clinica"),
                django.db.models.functions.text.Lower("nome"),
                name="uniq_categoria_produto_nome",
            ),
        ),
        migrations.AddIndex(
            model_name="cobranca",
            index=models.Index(
                fields=["clinica", "status"], name="gestao_cobr_clinica_8bb97a_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="cobranca",
            index=models.Index(
                fields=["origem_tipo", "origem_id"],
                name="gestao_cobr_origem__13b162_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="cobranca",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("valor_total__gte", 0), ("valor_total__lte", 500000)
                ),
                name="chk_cobranca_valor",
            ),
        ),
        migrations.AddConstraint(
            model_name="contafinanceira",
            constraint=models.UniqueConstraint(
                models.F("clinica"),
                django.db.models.functions.text.Lower("nome"),
                name="uniq_conta_financeira_nome",
            ),
        ),
        migrations.AddConstraint(
            model_name="contafinanceira",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("saldo_inicial__gte", 0), ("saldo_inicial__lte", 500000)
                ),
                name="chk_conta_saldo_inicial",
            ),
        ),
        migrations.AddConstraint(
            model_name="fechamentomes",
            constraint=models.UniqueConstraint(
                fields=("clinica", "ano", "mes"), name="uniq_fechamento_mes"
            ),
        ),
        migrations.AddConstraint(
            model_name="fechamentomes",
            constraint=models.CheckConstraint(
                condition=models.Q(("mes__gte", 1), ("mes__lte", 12)),
                name="chk_fechamento_mes",
            ),
        ),
        migrations.AddConstraint(
            model_name="formapagamento",
            constraint=models.UniqueConstraint(
                models.F("clinica"),
                django.db.models.functions.text.Lower("nome"),
                name="uniq_forma_pagamento_nome",
            ),
        ),
        migrations.AddConstraint(
            model_name="formapagamento",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("taxa_percentual__gte", 0), ("taxa_percentual__lte", 30)
                ),
                name="chk_forma_taxa",
            ),
        ),
        migrations.AddConstraint(
            model_name="formapagamento",
            constraint=models.CheckConstraint(
                condition=models.Q(("max_parcelas__gte", 1), ("max_parcelas__lte", 12)),
                name="chk_forma_parcelas",
            ),
        ),
        migrations.AddIndex(
            model_name="despesa",
            index=models.Index(
                fields=["clinica", "status", "vencimento"],
                name="gestao_desp_clinica_8b3f0e_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="despesa",
            constraint=models.CheckConstraint(
                condition=models.Q(("valor__gt", 0), ("valor__lte", 500000)),
                name="chk_despesa_valor",
            ),
        ),
        migrations.AddConstraint(
            model_name="kitconsumo",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("modelo_pacote__isnull", True), ("servico__isnull", False)
                    ),
                    models.Q(
                        ("modelo_pacote__isnull", False), ("servico__isnull", True)
                    ),
                    _connector="OR",
                ),
                name="chk_kit_um_alvo",
            ),
        ),
        migrations.AddConstraint(
            model_name="kitconsumo",
            constraint=models.UniqueConstraint(
                condition=models.Q(("servico__isnull", False)),
                fields=("clinica", "servico"),
                name="uniq_kit_servico",
            ),
        ),
        migrations.AddConstraint(
            model_name="kitconsumo",
            constraint=models.UniqueConstraint(
                condition=models.Q(("modelo_pacote__isnull", False)),
                fields=("clinica", "modelo_pacote"),
                name="uniq_kit_modelo_pacote",
            ),
        ),
        migrations.AddIndex(
            model_name="pagamento",
            index=models.Index(
                fields=["clinica", "data_pagamento"],
                name="gestao_paga_clinica_77f7e2_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="pagamento",
            constraint=models.CheckConstraint(
                condition=models.Q(("valor__gt", 0), ("valor__lte", 500000)),
                name="chk_pagamento_valor",
            ),
        ),
        migrations.AddConstraint(
            model_name="parcela",
            constraint=models.UniqueConstraint(
                fields=("cobranca", "numero"), name="uniq_parcela_numero"
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.UniqueConstraint(
                models.F("clinica"),
                django.db.models.functions.text.Lower("nome"),
                condition=models.Q(("ativo", True)),
                name="uniq_produto_nome_ativo",
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.UniqueConstraint(
                models.F("clinica"),
                django.db.models.functions.text.Lower("codigo"),
                condition=models.Q(("codigo", ""), _negated=True),
                name="uniq_produto_codigo",
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.CheckConstraint(
                condition=models.Q(("saldo__gte", 0)), name="chk_produto_saldo_positivo"
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.CheckConstraint(
                condition=models.Q(("estoque_minimo__gte", 0)),
                name="chk_produto_minimo_positivo",
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("preco_venda__isnull", True),
                    models.Q(("preco_venda__gte", 0), ("preco_venda__lte", 500000)),
                    _connector="OR",
                ),
                name="chk_produto_preco_limite",
            ),
        ),
        migrations.AddIndex(
            model_name="movimentacao",
            index=models.Index(
                fields=["clinica", "produto", "-created_at"],
                name="gestao_movi_clinica_4cc46a_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="movimentacao",
            index=models.Index(
                fields=["origem_tipo", "origem_id"],
                name="gestao_movi_origem__d3ca49_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="lote",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantidade_atual__gte", 0)),
                name="chk_lote_quantidade_positiva",
            ),
        ),
        migrations.AddConstraint(
            model_name="kititem",
            constraint=models.UniqueConstraint(
                fields=("kit", "produto"), name="uniq_kit_item_produto"
            ),
        ),
        migrations.AddConstraint(
            model_name="kititem",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantidade__gt", 0)),
                name="chk_kit_item_quantidade",
            ),
        ),
        migrations.AddConstraint(
            model_name="itemconsumo",
            constraint=models.UniqueConstraint(
                fields=("consumo", "produto"), name="uniq_item_consumo_produto"
            ),
        ),
        migrations.AddIndex(
            model_name="vendaproduto",
            index=models.Index(
                fields=["clinica", "-created_at"], name="gestao_vend_clinica_cb94c2_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="vendaproduto",
            constraint=models.CheckConstraint(
                condition=models.Q(("total__gte", 0), ("total__lte", 500000)),
                name="chk_venda_total",
            ),
        ),
        migrations.AddConstraint(
            model_name="itemvenda",
            constraint=models.UniqueConstraint(
                fields=("venda", "produto"), name="uniq_item_venda_produto"
            ),
        ),
    ]
