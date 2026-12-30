from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone

from core.models import ProcedimentoRealizado

from .models_estoque import Produto
from .models_financeiro import (
    Cobranca,
    Despesa,
    ItemVenda,
    Pagamento,
    Parcela,
)

ZERO = Decimal("0.00")


def _soma(qs, campo):
    return qs.aggregate(t=Sum(campo))["t"] or ZERO


def caixa_do_dia(clinica, dia=None):
    dia = dia or timezone.localdate()
    pagamentos = Pagamento.objects.filter(
        clinica=clinica, data_pagamento=dia, status=Pagamento.CONFIRMADO
    )
    por_forma = list(
        pagamentos.values("forma__nome")
        .annotate(total=Sum("valor"), quantidade=Count("id"))
        .order_by("-total")
    )
    atrasadas = Parcela.objects.filter(
        cobranca__clinica=clinica,
        cobranca__status__in=[Cobranca.ABERTA, Cobranca.PARCIAL],
        valor_pago__lt=F("valor"),
        vencimento__lt=dia,
    )
    saldo_atraso = atrasadas.aggregate(
        t=Sum(
            ExpressionWrapper(
                F("valor") - F("valor_pago"),
                output_field=DecimalField(max_digits=14, decimal_places=2),
            )
        )
    )["t"] or ZERO

    return {
        "data": dia,
        "recebido": _soma(pagamentos, "valor"),
        "quantidade_pagamentos": pagamentos.count(),
        "por_forma": [
            {
                "forma": i["forma__nome"],
                "total": i["total"],
                "quantidade": i["quantidade"],
            }
            for i in por_forma
        ],
        "em_atraso_valor": saldo_atraso,
        "em_atraso_cobrancas": atrasadas.values("cobranca").distinct().count(),
    }


def faturamento_atendimentos(clinica, inicio, fim):
    base = ProcedimentoRealizado.objects.filter(
        clinica=clinica,
        status=ProcedimentoRealizado.REALIZADO,
        realizado_em__date__gte=inicio,
        realizado_em__date__lte=fim,
    )
    total = _soma(base, "valor")
    quantidade = base.count()
    por_servico = list(
        base.values("servico_nome")
        .annotate(total=Sum("valor"), quantidade=Count("id"))
        .order_by("-total")[:10]
    )
    por_profissional = list(
        base.values("profissional_nome")
        .annotate(total=Sum("valor"), quantidade=Count("id"))
        .order_by("-total")[:10]
    )

    return {
        "total": total,
        "quantidade": quantidade,
        "ticket_medio": (total / quantidade).quantize(Decimal("0.01")) if quantidade else ZERO,
        "por_servico": [
            {"servico": i["servico_nome"], "total": i["total"], "quantidade": i["quantidade"]}
            for i in por_servico
        ],
        "por_profissional": [
            {"profissional": i["profissional_nome"], "total": i["total"], "quantidade": i["quantidade"]}
            for i in por_profissional
        ],
    }


def resumo_periodo(clinica, inicio, fim):
    pagamentos = Pagamento.objects.filter(
        clinica=clinica,
        status=Pagamento.CONFIRMADO,
        data_pagamento__gte=inicio,
        data_pagamento__lte=fim,
    )
    receita_bruta = _soma(pagamentos, "valor")
    taxas = _soma(pagamentos, "valor_taxa")
    receita_liquida = _soma(pagamentos, "valor_liquido")

    despesas_pagas = Despesa.objects.filter(
        clinica=clinica,
        status=Despesa.PAGA,
        pago_em__gte=inicio,
        pago_em__lte=fim,
    )
    total_despesas = _soma(despesas_pagas, "valor")

    despesas_abertas = Despesa.objects.filter(
        clinica=clinica,
        status=Despesa.ABERTA,
        vencimento__gte=inicio,
        vencimento__lte=fim,
    )

    custo_produtos = (
        ItemVenda.objects.filter(
            venda__clinica=clinica,
            venda__cancelada=False,
            venda__created_at__date__gte=inicio,
            venda__created_at__date__lte=fim,
        ).aggregate(
            t=Sum(
                ExpressionWrapper(
                    F("quantidade") * F("custo_unitario"),
                    output_field=DecimalField(max_digits=16, decimal_places=4),
                )
            )
        )["t"]
        or ZERO
    )
    vendas_produtos = (
        ItemVenda.objects.filter(
            venda__clinica=clinica,
            venda__cancelada=False,
            venda__created_at__date__gte=inicio,
            venda__created_at__date__lte=fim,
        ).aggregate(t=Sum("total"))["t"]
        or ZERO
    )

    por_origem = list(
        pagamentos.values("cobranca__origem_tipo")
        .annotate(total=Sum("valor"))
        .order_by("-total")
    )
    por_forma = list(
        pagamentos.values("forma__nome")
        .annotate(total=Sum("valor"))
        .order_by("-total")
    )
    por_categoria = list(
        despesas_pagas.values("categoria__nome")
        .annotate(total=Sum("valor"))
        .order_by("-total")
    )

    a_receber = _soma(
        Parcela.objects.filter(
            cobranca__clinica=clinica,
            cobranca__status__in=[Cobranca.ABERTA, Cobranca.PARCIAL],
            vencimento__gte=inicio,
            vencimento__lte=fim,
        ).annotate(
            falta=ExpressionWrapper(
                F("valor") - F("valor_pago"),
                output_field=DecimalField(max_digits=14, decimal_places=2),
            )
        ),
        "falta",
    )

    estoque = Produto.objects.filter(clinica=clinica, ativo=True).aggregate(
        t=Sum(
            ExpressionWrapper(
                F("saldo") * F("custo_medio"),
                output_field=DecimalField(max_digits=18, decimal_places=4),
            )
        )
    )["t"] or ZERO

    resultado = receita_liquida - total_despesas

    return {
        "inicio": inicio,
        "fim": fim,
        "receita_bruta": receita_bruta,
        "taxas": taxas,
        "receita_liquida": receita_liquida,
        "despesas_pagas": total_despesas,
        "resultado": resultado,
        "margem_percentual": (
            (resultado * Decimal("100") / receita_liquida).quantize(Decimal("0.1"))
            if receita_liquida > 0
            else None
        ),
        "a_receber_no_periodo": a_receber,
        "a_pagar_no_periodo": _soma(despesas_abertas, "valor"),
        "vendas_produtos": vendas_produtos,
        "custo_produtos_vendidos": custo_produtos.quantize(Decimal("0.01")),
        "valor_em_estoque": estoque.quantize(Decimal("0.01")),
        "atendimentos": faturamento_atendimentos(clinica, inicio, fim),
        "por_origem": [
            {"origem": i["cobranca__origem_tipo"], "total": i["total"]}
            for i in por_origem
        ],
        "por_forma": [
            {"forma": i["forma__nome"], "total": i["total"]} for i in por_forma
        ],
        "despesas_por_categoria": [
            {"categoria": i["categoria__nome"] or "Sem categoria", "total": i["total"]}
            for i in por_categoria
        ],
    }
