from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from .models_financeiro import (
    Cobranca,
    Despesa,
    MovimentoCredito,
    Pagamento,
)
from .resumo import resumo_periodo
from .servicos_financeiro import saldo_credito, total_pago

ZERO = Decimal("0.00")
LIMITE_LINHAS = 400

ORIGENS = {
    "PACOTE": "Pacote",
    "VENDA": "Venda de produtos",
    "ATENDIMENTO": "Atendimento",
    "AVULSA": "Avulsa",
}
STATUS_COBRANCA = {
    "ABERTA": "Aberta",
    "PARCIAL": "Parcial",
    "PAGA": "Paga",
    "CANCELADA": "Cancelada",
}
TIPOS_CREDITO = {
    "GERADO": "Crédito gerado",
    "USO": "Crédito utilizado",
    "ESTORNO_USO": "Uso estornado",
    "AJUSTE": "Ajuste",
}


def moeda(valor):
    numero = Decimal(str(valor or 0)).quantize(Decimal("0.01"))
    texto = f"{abs(numero):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {texto}" if numero < 0 else f"R$ {texto}"


def data_br(valor):
    if not valor:
        return "-"

    return valor.strftime("%d/%m/%Y")


def data_hora_br(valor):
    if not valor:
        return "-"

    return timezone.localtime(valor).strftime("%d/%m/%Y %H:%M")


def _aparar(linhas):
    if len(linhas) > LIMITE_LINHAS:
        return linhas[:LIMITE_LINHAS], (
            f"Exibindo as primeiras {LIMITE_LINHAS} linhas. Reduza o período para ver o restante."
        )

    return linhas, ""


def _secao(titulo, colunas, linhas, nota=""):
    linhas, aviso = _aparar(linhas)
    return {
        "titulo": titulo,
        "colunas": colunas,
        "linhas": linhas,
        "nota": nota or aviso,
    }


def documento_clinica(clinica, usuario_nome, inicio, fim):
    r = resumo_periodo(clinica, inicio, fim)
    at = r["atendimentos"]

    pagamentos = (
        Pagamento.objects.filter(
            clinica=clinica,
            status=Pagamento.CONFIRMADO,
            data_pagamento__gte=inicio,
            data_pagamento__lte=fim,
        )
        .select_related("forma", "cobranca__cliente__usuario")
        .order_by("data_pagamento", "id")
    )
    despesas = (
        Despesa.objects.filter(
            clinica=clinica, status=Despesa.PAGA, pago_em__gte=inicio, pago_em__lte=fim
        )
        .select_related("categoria")
        .order_by("pago_em", "id")
    )

    resumo = [
        ("Receita recebida", moeda(r["receita_bruta"]), "neutro"),
        ("Taxas de pagamento", moeda(r["taxas"]), "neutro"),
        ("Receita líquida", moeda(r["receita_liquida"]), "neutro"),
        ("Despesas pagas", moeda(r["despesas_pagas"]), "neutro"),
        ("Resultado", moeda(r["resultado"]), "positivo" if r["resultado"] >= 0 else "negativo"),
        ("Faturado em atendimentos", moeda(at["total"]), "neutro"),
        ("Vendas de produtos", moeda(r["vendas_produtos"]), "neutro"),
        ("A receber no período", moeda(r["a_receber_no_periodo"]), "neutro"),
    ]

    secoes = [
        _secao(
            "Receita por forma de pagamento",
            [("Forma", "l", 3), ("Valor", "r", 2)],
            [[i["forma"], moeda(i["total"])] for i in r["por_forma"]],
        ),
        _secao(
            "Receita por origem",
            [("Origem", "l", 3), ("Valor", "r", 2)],
            [[ORIGENS.get(i["origem"], i["origem"]), moeda(i["total"])] for i in r["por_origem"]],
        ),
        _secao(
            "Despesas por categoria",
            [("Categoria", "l", 3), ("Valor", "r", 2)],
            [[i["categoria"], moeda(i["total"])] for i in r["despesas_por_categoria"]],
        ),
        _secao(
            "Atendimentos por profissional",
            [("Profissional", "l", 3), ("Atendimentos", "r", 1), ("Faturado", "r", 2)],
            [[i["profissional"], str(i["quantidade"]), moeda(i["total"])] for i in at["por_profissional"]],
        ),
        _secao(
            "Atendimentos por procedimento",
            [("Procedimento", "l", 3), ("Atendimentos", "r", 1), ("Faturado", "r", 2)],
            [[i["servico"], str(i["quantidade"]), moeda(i["total"])] for i in at["por_servico"]],
        ),
        _secao(
            "Recebimentos do período",
            [("Data", "l", 1.2), ("Descrição", "l", 3.5), ("Forma", "l", 2), ("Valor", "r", 1.6)],
            [
                [
                    data_br(p.data_pagamento),
                    p.cobranca.descricao,
                    p.forma.nome,
                    moeda(p.valor),
                ]
                for p in pagamentos[: LIMITE_LINHAS + 1]
            ],
        ),
        _secao(
            "Despesas pagas no período",
            [("Data", "l", 1.2), ("Descrição", "l", 3.5), ("Categoria", "l", 2), ("Valor", "r", 1.6)],
            [
                [
                    data_br(d.pago_em),
                    d.descricao,
                    d.categoria.nome if d.categoria_id else "Sem categoria",
                    moeda(d.valor),
                ]
                for d in despesas[: LIMITE_LINHAS + 1]
            ],
        ),
    ]

    return {
        "titulo": "Extrato financeiro da clínica",
        "clinica": clinica.nome_fantasia or clinica.razao_social,
        "periodo": f"{data_br(inicio)} a {data_br(fim)}",
        "gerado_por": usuario_nome,
        "gerado_em": data_hora_br(timezone.now()),
        "resumo": resumo,
        "secoes": [s for s in secoes if s["linhas"]],
        "rodape": "Valores recebidos consideram a data de cada pagamento. Faturado em atendimentos considera a data de conclusão. Gerado em " + data_hora_br(timezone.now()) + " por " + usuario_nome + ".",
    }


def documento_cliente(clinica, cliente, usuario_nome, inicio, fim):
    cobrancas = list(
        Cobranca.objects.filter(clinica=clinica, cliente=cliente)
        .prefetch_related("pagamentos")
        .order_by("created_at", "id")
    )
    abertas = [c for c in cobrancas if c.status in (Cobranca.ABERTA, Cobranca.PARCIAL)]
    em_aberto = sum((c.valor_total - total_pago(c) for c in abertas), ZERO)

    no_periodo = [c for c in cobrancas if inicio <= timezone.localtime(c.created_at).date() <= fim]
    cobrado = sum((c.valor_total for c in no_periodo if c.status != Cobranca.CANCELADA), ZERO)

    pagamentos = (
        Pagamento.objects.filter(
            clinica=clinica,
            cobranca__cliente=cliente,
            data_pagamento__gte=inicio,
            data_pagamento__lte=fim,
        )
        .select_related("forma", "cobranca")
        .order_by("data_pagamento", "id")
    )
    pago = pagamentos.filter(status=Pagamento.CONFIRMADO).aggregate(t=Sum("valor"))["t"] or ZERO

    creditos = MovimentoCredito.objects.filter(
        clinica=clinica,
        cliente=cliente,
        created_at__date__gte=inicio,
        created_at__date__lte=fim,
    ).order_by("created_at", "id")

    resumo = [
        ("Cobrado no período", moeda(cobrado), "neutro"),
        ("Pago no período", moeda(pago), "positivo"),
        ("Em aberto (total)", moeda(em_aberto), "negativo" if em_aberto > 0 else "neutro"),
        ("Crédito disponível", moeda(saldo_credito(cliente)), "neutro"),
    ]

    secoes = [
        _secao(
            "Cobranças",
            [("Data", "l", 1.2), ("Descrição", "l", 3.4), ("Total", "r", 1.5), ("Pago", "r", 1.5), ("Situação", "l", 1.3)],
            [
                [
                    data_br(timezone.localtime(c.created_at).date()),
                    c.descricao,
                    moeda(c.valor_total),
                    moeda(total_pago(c)),
                    STATUS_COBRANCA.get(c.status, c.status),
                ]
                for c in no_periodo
            ],
        ),
        _secao(
            "Pagamentos",
            [("Data", "l", 1.2), ("Descrição", "l", 3.4), ("Forma", "l", 2), ("Valor", "r", 1.5), ("Situação", "l", 1.3)],
            [
                [
                    data_br(p.data_pagamento),
                    p.cobranca.descricao,
                    p.forma.nome,
                    moeda(p.valor),
                    "Confirmado" if p.status == Pagamento.CONFIRMADO else "Estornado",
                ]
                for p in pagamentos[: LIMITE_LINHAS + 1]
            ],
        ),
        _secao(
            "Movimentos de crédito",
            [("Data", "l", 1.2), ("Tipo", "l", 2.2), ("Motivo", "l", 3.4), ("Valor", "r", 1.5)],
            [
                [
                    data_br(timezone.localtime(m.created_at).date()),
                    TIPOS_CREDITO.get(m.tipo, m.tipo),
                    m.motivo or "-",
                    moeda(m.valor),
                ]
                for m in creditos[: LIMITE_LINHAS + 1]
            ],
        ),
    ]

    return {
        "titulo": "Extrato do cliente",
        "clinica": clinica.nome_fantasia or clinica.razao_social,
        "cliente": cliente.usuario.nome_completo,
        "periodo": f"{data_br(inicio)} a {data_br(fim)}",
        "gerado_por": usuario_nome,
        "gerado_em": data_hora_br(timezone.now()),
        "resumo": resumo,
        "secoes": [s for s in secoes if s["linhas"]],
        "rodape": "Este extrato lista apenas movimentações deste cliente nesta clínica. Gerado em " + data_hora_br(timezone.now()) + " por " + usuario_nome + ".",
    }
