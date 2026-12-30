from calendar import monthrange
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.models import Auditoria

from .auditoria import auditar
from .erros import RegraGestaoError
from .models_financeiro import (
    Cobranca,
    Despesa,
    FechamentoMes,
    FormaPagamento,
    MovimentoCredito,
    Pagamento,
    Parcela,
)

ZERO = Decimal("0.00")
CENTAVO = Decimal("0.01")
LIMITE_VALOR = Decimal("500000.00")


def q2(valor):
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def validar_valor(valor, rotulo="O valor", permitir_zero=False):
    try:
        valor = q2(valor)
    except Exception as exc:
        raise RegraGestaoError(f"{rotulo} é inválido.") from exc

    if valor < 0 or (valor == 0 and not permitir_zero):
        raise RegraGestaoError(f"{rotulo} deve ser maior que zero.")

    if valor > LIMITE_VALOR:
        raise RegraGestaoError(f"{rotulo} não pode passar de R$ 500.000,00.")

    return valor


def somar_meses(data, meses):
    indice = data.month - 1 + meses
    ano = data.year + indice // 12
    mes = indice % 12 + 1
    dia = min(data.day, monthrange(ano, mes)[1])
    return date(ano, mes, dia)


def validar_data_janela(data, rotulo, passado_meses=12, futuro_meses=12):
    hoje = timezone.localdate()

    if data < somar_meses(hoje, -passado_meses):
        raise RegraGestaoError(
            f"{rotulo} não pode ser anterior a {passado_meses} meses."
        )

    if data > somar_meses(hoje, futuro_meses):
        raise RegraGestaoError(
            f"{rotulo} não pode passar de {futuro_meses} meses à frente."
        )

    return data


def mes_fechado(clinica, data):
    return FechamentoMes.objects.filter(
        clinica=clinica, ano=data.year, mes=data.month
    ).exists()


def exigir_mes_aberto(clinica, data, rotulo="O lançamento"):
    if mes_fechado(clinica, data):
        raise RegraGestaoError(
            f"{rotulo} pertence a {data.month:02d}/{data.year}, que já está "
            "fechado. Lançamentos de meses fechados não podem ser criados ou alterados."
        )


def saldo_credito(cliente):
    return (
        MovimentoCredito.objects.filter(cliente=cliente).aggregate(
            t=Sum("valor")
        )["t"]
        or ZERO
    )


def total_pago(cobranca):
    return (
        cobranca.pagamentos.filter(status=Pagamento.CONFIRMADO).aggregate(
            t=Sum("valor")
        )["t"]
        or ZERO
    )


def recalcular_cobranca(cobranca):
    if cobranca.status == Cobranca.CANCELADA:
        return cobranca

    restante = total_pago(cobranca)

    for parcela in cobranca.parcelas.order_by("numero"):
        aplicado = min(parcela.valor, restante)
        restante -= aplicado

        if parcela.valor_pago != aplicado:
            parcela.valor_pago = aplicado
            parcela.save(update_fields=["valor_pago"])

    pago = total_pago(cobranca)

    if pago <= 0:
        status = Cobranca.ABERTA
    elif pago >= cobranca.valor_total:
        status = Cobranca.PAGA
    else:
        status = Cobranca.PARCIAL

    if cobranca.status != status:
        cobranca.status = status
        cobranca.save(update_fields=["status", "updated_at"])

    return cobranca


def criar_cobranca(
    clinica,
    usuario,
    valor,
    origem_tipo,
    descricao,
    cliente=None,
    origem_id="",
    parcelas=1,
    primeiro_vencimento=None,
    request=None,
    fatura=None,
):
    valor = validar_valor(valor, "O valor da cobrança")
    descricao = " ".join(str(descricao or "").split())

    if len(descricao) < 3 or len(descricao) > 150:
        raise RegraGestaoError("A descrição deve ter entre 3 e 150 caracteres.")

    if not isinstance(parcelas, int) or parcelas < 1 or parcelas > 24:
        raise RegraGestaoError("O número de parcelas deve ficar entre 1 e 24.")

    hoje = timezone.localdate()
    primeiro_vencimento = primeiro_vencimento or hoje

    if primeiro_vencimento < somar_meses(hoje, -12):
        raise RegraGestaoError("O vencimento não pode ser anterior a 12 meses.")

    if primeiro_vencimento > somar_meses(hoje, 24):
        raise RegraGestaoError("O vencimento não pode passar de 24 meses à frente.")

    if cliente is not None and cliente.clinica_id != clinica.pk:
        raise RegraGestaoError("O cliente não pertence a esta clínica.")

    with transaction.atomic():
        cobranca = Cobranca.objects.create(
            clinica=clinica,
            cliente=cliente,
            origem_tipo=origem_tipo,
            origem_id=str(origem_id or ""),
            descricao=descricao,
            valor_total=valor,
            fatura=fatura,
            created_by=usuario,
        )

        base = q2(valor / parcelas)
        resto = valor - base * parcelas

        for numero in range(1, parcelas + 1):
            Parcela.objects.create(
                cobranca=cobranca,
                numero=numero,
                valor=base + (resto if numero == 1 else ZERO),
                vencimento=somar_meses(primeiro_vencimento, numero - 1),
            )

        auditar(
            clinica,
            usuario,
            Auditoria.CREATE,
            "Cobranca",
            cobranca,
            None,
            {
                "valor": str(valor),
                "origem": origem_tipo,
                "origem_id": str(origem_id or ""),
                "parcelas": parcelas,
            },
            request,
        )
        return cobranca


def registrar_pagamento(
    cobranca,
    usuario,
    forma,
    conta,
    valor,
    data_pagamento=None,
    parcelas_cartao=1,
    observacoes="",
    request=None,
):
    with transaction.atomic():
        cobranca = Cobranca.objects.select_for_update().get(pk=cobranca.pk)
        clinica = cobranca.clinica

        if cobranca.status == Cobranca.CANCELADA:
            raise RegraGestaoError("Esta cobrança está cancelada.")

        if cobranca.status == Cobranca.PAGA:
            raise RegraGestaoError("Esta cobrança já está totalmente paga.")

        valor = validar_valor(valor, "O valor do pagamento")
        saldo = cobranca.valor_total - total_pago(cobranca)

        if valor > saldo:
            raise RegraGestaoError(
                f"O pagamento (R$ {valor}) é maior que o saldo da cobrança (R$ {saldo})."
            )

        if forma.clinica_id != clinica.pk or not forma.ativa:
            raise RegraGestaoError("Forma de pagamento inválida ou inativa.")

        if conta.clinica_id != clinica.pk or not conta.ativa:
            raise RegraGestaoError("Conta inválida ou inativa.")

        hoje = timezone.localdate()
        data_pagamento = data_pagamento or hoje

        if data_pagamento > hoje:
            raise RegraGestaoError("A data do pagamento não pode estar no futuro.")

        validar_data_janela(data_pagamento, "A data do pagamento", 12, 0)
        exigir_mes_aberto(clinica, data_pagamento, "O pagamento")

        if not isinstance(parcelas_cartao, int) or parcelas_cartao < 1:
            raise RegraGestaoError("O número de parcelas do cartão é inválido.")

        if forma.tipo != FormaPagamento.CREDITO and parcelas_cartao != 1:
            raise RegraGestaoError("Parcelamento só vale para cartão de crédito.")

        if parcelas_cartao > forma.max_parcelas:
            raise RegraGestaoError(
                f"Esta forma aceita no máximo {forma.max_parcelas}x."
            )

        observacoes = str(observacoes or "").strip()

        if len(observacoes) > 500:
            raise RegraGestaoError("As observações devem ter até 500 caracteres.")

        taxa = forma.taxa_percentual
        valor_taxa = q2(valor * taxa / Decimal("100"))

        if forma.tipo == FormaPagamento.CREDITO_CLIENTE:
            if cobranca.cliente_id is None:
                raise RegraGestaoError(
                    "Crédito do cliente só pode ser usado em cobrança com cliente."
                )

            disponivel = saldo_credito(cobranca.cliente)

            if valor > disponivel:
                raise RegraGestaoError(
                    f"O cliente tem apenas R$ {disponivel} de crédito disponível."
                )

            taxa = ZERO
            valor_taxa = ZERO

        pagamento = Pagamento.objects.create(
            clinica=clinica,
            cobranca=cobranca,
            forma=forma,
            conta=conta,
            valor=valor,
            data_pagamento=data_pagamento,
            parcelas_cartao=parcelas_cartao,
            taxa_percentual=taxa,
            valor_taxa=valor_taxa,
            valor_liquido=valor - valor_taxa,
            observacoes=observacoes,
            created_by=usuario,
        )

        if forma.tipo == FormaPagamento.CREDITO_CLIENTE:
            MovimentoCredito.objects.create(
                clinica=clinica,
                cliente=cobranca.cliente,
                valor=-valor,
                tipo=MovimentoCredito.USO,
                origem_tipo="PAGAMENTO",
                origem_id=str(pagamento.pk),
                created_by=usuario,
            )

        recalcular_cobranca(cobranca)

        auditar(
            clinica,
            usuario,
            Auditoria.CREATE,
            "Pagamento",
            pagamento,
            None,
            {
                "cobranca": cobranca.pk,
                "valor": str(valor),
                "forma": forma.nome,
                "conta": conta.nome,
                "status_cobranca": cobranca.status,
            },
            request,
        )
        return pagamento


def estornar_pagamento(pagamento, usuario, motivo, request=None, auto=False):
    motivo = str(motivo or "").strip()

    if len(motivo) < 3 or len(motivo) > 500:
        raise RegraGestaoError("Informe o motivo do estorno (3 a 500 caracteres).")

    with transaction.atomic():
        pagamento = Pagamento.objects.select_for_update().get(pk=pagamento.pk)

        if pagamento.status == Pagamento.ESTORNADO:
            raise RegraGestaoError("Este pagamento já foi estornado.")

        exigir_mes_aberto(
            pagamento.clinica, timezone.localdate(), "O estorno"
        )

        pagamento.status = Pagamento.ESTORNADO
        pagamento.estornado_em = timezone.now()
        pagamento.estornado_por = usuario
        pagamento.motivo_estorno = motivo
        pagamento.save(
            update_fields=["status", "estornado_em", "estornado_por", "motivo_estorno"]
        )

        if pagamento.forma.tipo == FormaPagamento.CREDITO_CLIENTE:
            MovimentoCredito.objects.create(
                clinica=pagamento.clinica,
                cliente=pagamento.cobranca.cliente,
                valor=pagamento.valor,
                tipo=MovimentoCredito.ESTORNO_USO,
                origem_tipo="PAGAMENTO",
                origem_id=str(pagamento.pk),
                motivo=motivo,
                created_by=usuario,
            )

        cobranca = pagamento.cobranca

        if cobranca.status != Cobranca.CANCELADA:
            recalcular_cobranca(cobranca)

        auditar(
            pagamento.clinica,
            usuario,
            Auditoria.UPDATE,
            "Pagamento",
            pagamento,
            {"status": Pagamento.CONFIRMADO},
            {"status": Pagamento.ESTORNADO, "motivo": motivo},
            request,
        )
        return pagamento


def cancelar_cobranca(
    cobranca,
    usuario,
    motivo,
    destino="",
    valor_credito=None,
    request=None,
    exigir_destino=True,
):
    motivo = str(motivo or "").strip()

    if len(motivo) < 3 or len(motivo) > 500:
        raise RegraGestaoError("Informe o motivo (3 a 500 caracteres).")

    with transaction.atomic():
        cobranca = Cobranca.objects.select_for_update().get(pk=cobranca.pk)

        if cobranca.status == Cobranca.CANCELADA:
            raise RegraGestaoError("Esta cobrança já está cancelada.")

        pago = total_pago(cobranca)
        anterior = cobranca.status
        credito = ZERO

        if pago > 0:
            if destino not in dict(Cobranca.DESTINO_CHOICES):
                raise RegraGestaoError(
                    "Esta cobrança tem pagamentos. Informe o destino do valor: "
                    "estornar tudo, converter em crédito ou reter."
                )

            if destino == Cobranca.DESTINO_ESTORNO:
                for pagamento in cobranca.pagamentos.filter(status=Pagamento.CONFIRMADO):
                    estornar_pagamento(
                        pagamento, usuario, f"Cancelamento: {motivo}"[:500], request
                    )
            elif destino == Cobranca.DESTINO_CREDITO:
                if cobranca.cliente_id is None:
                    raise RegraGestaoError(
                        "Crédito só pode ser gerado para cobrança com cliente."
                    )

                credito = validar_valor(
                    pago if valor_credito is None else valor_credito,
                    "O valor do crédito",
                )

                if credito > pago:
                    raise RegraGestaoError(
                        f"O crédito não pode passar do valor pago (R$ {pago})."
                    )

                MovimentoCredito.objects.create(
                    clinica=cobranca.clinica,
                    cliente=cobranca.cliente,
                    valor=credito,
                    tipo=MovimentoCredito.GERADO,
                    origem_tipo="COBRANCA",
                    origem_id=str(cobranca.pk),
                    motivo=motivo,
                    created_by=usuario,
                )
        else:
            destino = ""

        cobranca.status = Cobranca.CANCELADA
        cobranca.destino_cancelamento = destino
        cobranca.valor_credito_gerado = credito
        cobranca.motivo_cancelamento = motivo
        cobranca.cancelada_em = timezone.now()
        cobranca.cancelada_por = usuario
        cobranca.save(
            update_fields=[
                "status",
                "destino_cancelamento",
                "valor_credito_gerado",
                "motivo_cancelamento",
                "cancelada_em",
                "cancelada_por",
                "updated_at",
            ]
        )

        auditar(
            cobranca.clinica,
            usuario,
            Auditoria.UPDATE,
            "Cobranca",
            cobranca,
            {"status": anterior},
            {
                "status": Cobranca.CANCELADA,
                "destino": destino,
                "credito": str(credito),
                "pago": str(pago),
                "motivo": motivo,
            },
            request,
        )
        return cobranca


def criar_despesa(clinica, usuario, dados, request=None):
    descricao = " ".join(str(dados.get("descricao") or "").split())

    if len(descricao) < 3 or len(descricao) > 150:
        raise RegraGestaoError("A descrição deve ter entre 3 e 150 caracteres.")

    valor = validar_valor(dados.get("valor"), "O valor da despesa")
    vencimento = dados.get("vencimento")

    if vencimento is None:
        raise RegraGestaoError("Informe o vencimento.")

    validar_data_janela(vencimento, "O vencimento", 12, 24)
    exigir_mes_aberto(clinica, vencimento, "A despesa")

    with transaction.atomic():
        despesa = Despesa.objects.create(
            clinica=clinica,
            descricao=descricao,
            categoria=dados.get("categoria"),
            fornecedor=str(dados.get("fornecedor") or "")[:100],
            valor=valor,
            vencimento=vencimento,
            recorrencia=dados.get("recorrencia") or Despesa.NENHUMA,
            observacoes=str(dados.get("observacoes") or "")[:1000],
            created_by=usuario,
        )

        auditar(
            clinica,
            usuario,
            Auditoria.CREATE,
            "Despesa",
            despesa,
            None,
            {"valor": str(valor), "vencimento": vencimento.isoformat()},
            request,
        )
        return despesa


def pagar_despesa(despesa, usuario, conta, forma, data_pagamento=None, request=None):
    with transaction.atomic():
        despesa = Despesa.objects.select_for_update().get(pk=despesa.pk)

        if despesa.status != Despesa.ABERTA:
            raise RegraGestaoError("Somente despesas abertas podem ser pagas.")

        clinica = despesa.clinica

        if conta.clinica_id != clinica.pk or not conta.ativa:
            raise RegraGestaoError("Conta inválida ou inativa.")

        if forma.clinica_id != clinica.pk or not forma.ativa:
            raise RegraGestaoError("Forma de pagamento inválida ou inativa.")

        hoje = timezone.localdate()
        data_pagamento = data_pagamento or hoje

        if data_pagamento > hoje:
            raise RegraGestaoError("A data do pagamento não pode estar no futuro.")

        validar_data_janela(data_pagamento, "A data do pagamento", 12, 0)
        exigir_mes_aberto(clinica, data_pagamento, "O pagamento da despesa")

        despesa.status = Despesa.PAGA
        despesa.pago_em = data_pagamento
        despesa.conta = conta
        despesa.forma = forma
        despesa.save(
            update_fields=["status", "pago_em", "conta", "forma", "updated_at"]
        )

        proxima = None

        if despesa.recorrencia != Despesa.NENHUMA:
            meses = 1 if despesa.recorrencia == Despesa.MENSAL else 12
            novo_venc = somar_meses(despesa.vencimento, meses)

            if novo_venc <= somar_meses(hoje, 24):
                proxima = Despesa.objects.create(
                    clinica=clinica,
                    descricao=despesa.descricao,
                    categoria=despesa.categoria,
                    fornecedor=despesa.fornecedor,
                    valor=despesa.valor,
                    vencimento=novo_venc,
                    recorrencia=despesa.recorrencia,
                    despesa_origem=despesa.despesa_origem or despesa,
                    observacoes=despesa.observacoes,
                    created_by=usuario,
                )

        auditar(
            clinica,
            usuario,
            Auditoria.UPDATE,
            "Despesa",
            despesa,
            {"status": Despesa.ABERTA},
            {
                "status": Despesa.PAGA,
                "pago_em": data_pagamento.isoformat(),
                "conta": conta.nome,
                "proxima": proxima.pk if proxima else None,
            },
            request,
        )
        return despesa, proxima


def estornar_despesa(despesa, usuario, motivo, request=None):
    motivo = str(motivo or "").strip()

    if len(motivo) < 3 or len(motivo) > 500:
        raise RegraGestaoError("Informe o motivo (3 a 500 caracteres).")

    with transaction.atomic():
        despesa = Despesa.objects.select_for_update().get(pk=despesa.pk)

        if despesa.status != Despesa.PAGA:
            raise RegraGestaoError("Somente despesas pagas podem ser estornadas.")

        exigir_mes_aberto(despesa.clinica, timezone.localdate(), "O estorno")

        despesa.status = Despesa.ABERTA
        despesa.pago_em = None
        despesa.conta = None
        despesa.forma = None
        despesa.observacoes = (
            f"{despesa.observacoes} | Estornada: {motivo}".strip(" |")[:1000]
        )
        despesa.save(
            update_fields=[
                "status",
                "pago_em",
                "conta",
                "forma",
                "observacoes",
                "updated_at",
            ]
        )

        auditar(
            despesa.clinica,
            usuario,
            Auditoria.UPDATE,
            "Despesa",
            despesa,
            {"status": Despesa.PAGA},
            {"status": Despesa.ABERTA, "motivo": motivo},
            request,
        )
        return despesa


def cancelar_despesa(despesa, usuario, motivo, request=None):
    motivo = str(motivo or "").strip()

    if len(motivo) < 3 or len(motivo) > 500:
        raise RegraGestaoError("Informe o motivo (3 a 500 caracteres).")

    with transaction.atomic():
        despesa = Despesa.objects.select_for_update().get(pk=despesa.pk)

        if despesa.status != Despesa.ABERTA:
            raise RegraGestaoError("Somente despesas abertas podem ser canceladas.")

        despesa.status = Despesa.CANCELADA
        despesa.motivo_cancelamento = motivo
        despesa.save(update_fields=["status", "motivo_cancelamento", "updated_at"])

        auditar(
            despesa.clinica,
            usuario,
            Auditoria.UPDATE,
            "Despesa",
            despesa,
            {"status": Despesa.ABERTA},
            {"status": Despesa.CANCELADA, "motivo": motivo},
            request,
        )
        return despesa


def fechar_mes(clinica, usuario, ano, mes, request=None):
    hoje = timezone.localdate()

    if not isinstance(ano, int) or not isinstance(mes, int) or not 1 <= mes <= 12:
        raise RegraGestaoError("Mês ou ano inválido.")

    if (ano, mes) >= (hoje.year, hoje.month):
        raise RegraGestaoError("Só é possível fechar meses que já terminaram.")

    if ano < hoje.year - 2:
        raise RegraGestaoError("O ano informado está fora do limite permitido.")

    with transaction.atomic():
        if FechamentoMes.objects.filter(clinica=clinica, ano=ano, mes=mes).exists():
            raise RegraGestaoError("Este mês já está fechado.")

        fechamento = FechamentoMes.objects.create(
            clinica=clinica, ano=ano, mes=mes, fechado_por=usuario
        )

        auditar(
            clinica,
            usuario,
            Auditoria.CREATE,
            "FechamentoMes",
            fechamento,
            None,
            {"ano": ano, "mes": mes},
            request,
        )
        return fechamento


def saldo_conta(conta):
    entradas = (
        conta.pagamentos.filter(status=Pagamento.CONFIRMADO)
        .exclude(forma__tipo=FormaPagamento.CREDITO_CLIENTE)
        .aggregate(
            t=Sum("valor_liquido")
        )["t"]
        or ZERO
    )
    saidas = (
        conta.despesas.filter(status=Despesa.PAGA).aggregate(t=Sum("valor"))["t"]
        or ZERO
    )
    return conta.saldo_inicial + entradas - saidas
