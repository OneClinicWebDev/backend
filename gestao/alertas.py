from datetime import timedelta
from decimal import Decimal

from django.db.models import F, Sum
from django.utils import timezone

from core.models import Role

from .models_estoque import ConsumoAtendimento, Lote, Produto
from .models_financeiro import Cobranca, Despesa, FechamentoMes, Parcela
from .servicos_financeiro import somar_meses


def _item(codigo, nivel, titulo, detalhe, quantidade, destino):
    return {
        "codigo": codigo,
        "nivel": nivel,
        "titulo": titulo,
        "detalhe": detalhe,
        "quantidade": quantidade,
        "destino": destino,
    }


def alertas_estoque(clinica):
    hoje = timezone.localdate()
    itens = []

    baixos = Produto.objects.filter(
        clinica=clinica, ativo=True, estoque_minimo__gt=0, saldo__lte=F("estoque_minimo")
    )
    total = baixos.count()

    if total:
        nomes = ", ".join(baixos.order_by("saldo").values_list("nome", flat=True)[:3])
        itens.append(
            _item(
                "ESTOQUE_BAIXO",
                "ATENCAO",
                "Estoque baixo",
                f"{total} produto(s) no mínimo ou abaixo: {nomes}.",
                total,
                "/app/estoque",
            )
        )

    lotes = Lote.objects.filter(
        produto__clinica=clinica, produto__ativo=True, quantidade_atual__gt=0
    )
    vencidos = lotes.filter(validade__lt=hoje).count()

    if vencidos:
        itens.append(
            _item(
                "LOTE_VENCIDO",
                "CRITICO",
                "Lotes vencidos com saldo",
                f"{vencidos} lote(s) vencido(s) ainda no estoque. Registre a perda para tirá-los do saldo.",
                vencidos,
                "/app/estoque",
            )
        )

    a_vencer = lotes.filter(
        validade__gte=hoje, validade__lte=hoje + timedelta(days=30)
    ).count()

    if a_vencer:
        itens.append(
            _item(
                "LOTE_A_VENCER",
                "ATENCAO",
                "Lotes perto do vencimento",
                f"{a_vencer} lote(s) vencem em até 30 dias.",
                a_vencer,
                "/app/estoque",
            )
        )

    pendentes = ConsumoAtendimento.objects.filter(
        clinica=clinica, status=ConsumoAtendimento.PENDENTE
    ).count()

    if pendentes:
        itens.append(
            _item(
                "BAIXA_PENDENTE",
                "CRITICO",
                "Baixas de insumos pendentes",
                f"{pendentes} atendimento(s) concluído(s) sem estoque suficiente. Dê entrada no produto e regularize.",
                pendentes,
                "/app/estoque",
            )
        )

    return itens


def _parcelas_abertas(clinica):
    return Parcela.objects.filter(
        cobranca__clinica=clinica,
        cobranca__status__in=[Cobranca.ABERTA, Cobranca.PARCIAL],
        valor_pago__lt=F("valor"),
    )


def alertas_financeiro_basico(clinica):
    hoje = timezone.localdate()
    itens = []
    atrasadas = _parcelas_abertas(clinica).filter(vencimento__lt=hoje)
    quantidade = atrasadas.values("cobranca").distinct().count()

    if quantidade:
        valor = atrasadas.aggregate(t=Sum(F("valor") - F("valor_pago")))["t"] or Decimal("0")
        itens.append(
            _item(
                "COBRANCA_ATRASADA",
                "CRITICO",
                "Cobranças em atraso",
                f"{quantidade} cobrança(s) vencida(s), somando R$ {valor:.2f}.".replace(".", ","),
                quantidade,
                "/app/financeiro",
            )
        )

    vencendo = (
        _parcelas_abertas(clinica)
        .filter(vencimento__gte=hoje, vencimento__lte=hoje + timedelta(days=3))
        .values("cobranca")
        .distinct()
        .count()
    )

    if vencendo:
        itens.append(
            _item(
                "COBRANCA_A_VENCER",
                "ATENCAO",
                "Cobranças vencendo",
                f"{vencendo} cobrança(s) vencem em até 3 dias.",
                vencendo,
                "/app/financeiro",
            )
        )

    return itens


def alertas_financeiro_admin(clinica):
    hoje = timezone.localdate()
    itens = []
    abertas = Despesa.objects.filter(clinica=clinica, status=Despesa.ABERTA)
    atrasadas = abertas.filter(vencimento__lt=hoje).count()

    if atrasadas:
        itens.append(
            _item(
                "DESPESA_ATRASADA",
                "CRITICO",
                "Despesas vencidas",
                f"{atrasadas} despesa(s) vencida(s) sem pagamento.",
                atrasadas,
                "/app/financeiro",
            )
        )

    vencendo = abertas.filter(
        vencimento__gte=hoje, vencimento__lte=hoje + timedelta(days=7)
    ).count()

    if vencendo:
        itens.append(
            _item(
                "DESPESA_A_VENCER",
                "ATENCAO",
                "Despesas vencendo",
                f"{vencendo} despesa(s) vencem em até 7 dias.",
                vencendo,
                "/app/financeiro",
            )
        )

    primeiro = hoje.replace(day=1)
    anterior = somar_meses(primeiro, -1)

    if (
        not FechamentoMes.objects.filter(
            clinica=clinica, ano=anterior.year, mes=anterior.month
        ).exists()
        and hoje.day >= 5
    ):
        itens.append(
            _item(
                "MES_A_FECHAR",
                "INFO",
                "Mês anterior em aberto",
                f"O mês {anterior.month:02d}/{anterior.year} ainda não foi fechado.",
                1,
                "/app/financeiro",
            )
        )

    return itens


def alertas_do_papel(clinica, papel):
    if papel == Role.ADMIN:
        return (
            alertas_estoque(clinica)
            + alertas_financeiro_basico(clinica)
            + alertas_financeiro_admin(clinica)
        )

    if papel == Role.SECRETARIO:
        return alertas_estoque(clinica) + alertas_financeiro_basico(clinica)

    return [
        a
        for a in alertas_estoque(clinica)
        if a["codigo"] in ("ESTOQUE_BAIXO", "LOTE_VENCIDO")
    ]
