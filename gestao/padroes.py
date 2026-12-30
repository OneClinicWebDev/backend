from .models_financeiro import (
    CategoriaFinanceira,
    ContaFinanceira,
    FormaPagamento,
)

FORMAS = [
    ("Dinheiro", FormaPagamento.DINHEIRO, "0", 0, 1),
    ("PIX", FormaPagamento.PIX, "0", 0, 1),
    ("Cartão de débito", FormaPagamento.DEBITO, "0", 1, 1),
    ("Cartão de crédito", FormaPagamento.CREDITO, "0", 30, 12),
    ("Boleto", FormaPagamento.BOLETO, "0", 2, 1),
    ("Transferência", FormaPagamento.TRANSFERENCIA, "0", 0, 1),
    ("Crédito do cliente", FormaPagamento.CREDITO_CLIENTE, "0", 0, 1),
]

CATEGORIAS = [
    ("Serviços", CategoriaFinanceira.RECEITA),
    ("Pacotes", CategoriaFinanceira.RECEITA),
    ("Produtos", CategoriaFinanceira.RECEITA),
    ("Aluguel", CategoriaFinanceira.DESPESA),
    ("Insumos", CategoriaFinanceira.DESPESA),
    ("Salários", CategoriaFinanceira.DESPESA),
    ("Impostos", CategoriaFinanceira.DESPESA),
    ("Marketing", CategoriaFinanceira.DESPESA),
    ("Outras despesas", CategoriaFinanceira.DESPESA),
]


def criar_padroes(clinica):
    ContaFinanceira.objects.get_or_create(
        clinica=clinica, nome="Caixa", defaults={"tipo": ContaFinanceira.CAIXA}
    )

    for nome, tipo, taxa, prazo, parcelas in FORMAS:
        FormaPagamento.objects.get_or_create(
            clinica=clinica,
            nome=nome,
            defaults={
                "tipo": tipo,
                "taxa_percentual": taxa,
                "prazo_recebimento_dias": prazo,
                "max_parcelas": parcelas,
            },
        )

    for nome, tipo in CATEGORIAS:
        CategoriaFinanceira.objects.get_or_create(
            clinica=clinica, nome=nome, tipo=tipo
        )
