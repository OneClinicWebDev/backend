from decimal import Decimal

from django.db import transaction

from core.models import Auditoria, ProcedimentoRealizado

from .auditoria import auditar
from .erros import RegraGestaoError
from .models_financeiro import Cobranca, Fatura
from .servicos_financeiro import (
    ZERO,
    criar_cobranca,
    registrar_pagamento,
    validar_valor,
)
from .servicos_vendas import criar_venda

TIPO_PROCEDIMENTO = "PROCEDIMENTO"
TIPO_PRODUTOS = "PRODUTOS"
MAX_PARTES = 10
LIMITE_TOTAL = Decimal("500000")


def _conferir_cliente(clinica, cliente):
    if cliente is None:
        raise RegraGestaoError("Informe o cliente da fatura.")

    if cliente.clinica_id != clinica.pk:
        raise RegraGestaoError("O cliente não pertence a esta clínica.")

    if cliente.status_cadastro != "ATIVO":
        raise RegraGestaoError(
            "Este cliente está inativo. Reative o cadastro antes de lançar uma fatura."
        )


def _conferir_procedimento(clinica, cliente, procedimento):
    if procedimento is None:
        return

    if procedimento.clinica_id != clinica.pk:
        raise RegraGestaoError("O procedimento não pertence a esta clínica.")

    if procedimento.cliente_id != cliente.pk:
        raise RegraGestaoError(
            "O procedimento informado pertence a outro cliente."
        )

    if procedimento.status != ProcedimentoRealizado.REALIZADO:
        raise RegraGestaoError(
            "Este procedimento foi estornado e não pode ser cobrado."
        )

    if procedimento.pacote_id is not None:
        raise RegraGestaoError(
            "Este procedimento faz parte de um pacote, que já tem a sua própria "
            "cobrança. Não é possível cobrá-lo novamente."
        )

    ja_cobrado = (
        Cobranca.objects.filter(
            clinica=clinica,
            origem_tipo=Cobranca.ATENDIMENTO,
            origem_id=str(procedimento.pk),
        )
        .exclude(status=Cobranca.CANCELADA)
        .exists()
    )

    if ja_cobrado:
        raise RegraGestaoError(
            "Este procedimento já possui uma cobrança ativa. Cancele a anterior "
            "antes de lançar outra."
        )


def _pagar(cobranca, usuario, pagamentos, request):
    for pagamento in pagamentos or []:
        registrar_pagamento(
            cobranca,
            usuario,
            pagamento["forma"],
            pagamento["conta"],
            pagamento["valor"],
            pagamento.get("data_pagamento"),
            pagamento.get("parcelas_cartao", 1),
            pagamento.get("observacoes", ""),
            request,
        )


def _parte_procedimento(clinica, usuario, cliente, fatura, parte, request):
    procedimento = parte.get("procedimento")
    _conferir_procedimento(clinica, cliente, procedimento)
    descricao = " ".join(str(parte.get("descricao") or "").split())

    if not descricao and procedimento is not None:
        descricao = procedimento.servico_nome

    valor = validar_valor(parte.get("valor"), "O valor do procedimento")
    pagamentos = parte.get("pagamentos") or []
    soma = sum((validar_valor(p["valor"], "O valor do pagamento") for p in pagamentos), ZERO)

    if soma > valor:
        raise RegraGestaoError(
            "Os pagamentos do procedimento somam mais que o valor dele."
        )

    cobranca = criar_cobranca(
        clinica,
        usuario,
        valor,
        Cobranca.ATENDIMENTO,
        f"Fatura #{fatura.pk} · {descricao}"[:150],
        cliente=cliente,
        origem_id=procedimento.pk if procedimento is not None else "",
        parcelas=parte.get("parcelas", 1),
        primeiro_vencimento=parte.get("primeiro_vencimento"),
        request=request,
        fatura=fatura,
    )
    _pagar(cobranca, usuario, pagamentos, request)
    return valor


def _parte_produtos(clinica, usuario, papel, cliente, fatura, parte, request):
    venda = criar_venda(
        clinica,
        usuario,
        papel,
        [dict(i) for i in parte.get("itens") or []],
        cliente=cliente,
        vendedor=parte.get("vendedor"),
        desconto_total=parte.get("desconto_total") or ZERO,
        pagamentos=[dict(p) for p in parte.get("pagamentos") or []],
        observacoes=parte.get("observacoes", ""),
        request=request,
        parcelas=parte.get("parcelas", 1),
        primeiro_vencimento=parte.get("primeiro_vencimento"),
        fatura=fatura,
        descricao_cobranca=f"Fatura #{fatura.pk} · Produtos",
    )
    return venda.total


def criar_fatura(clinica, usuario, papel, cliente, partes, descricao="", request=None):
    _conferir_cliente(clinica, cliente)
    descricao = " ".join(str(descricao or "").split())

    if len(descricao) > 150:
        raise RegraGestaoError("A descrição deve ter até 150 caracteres.")

    if not partes:
        raise RegraGestaoError("Inclua ao menos um procedimento ou produto na fatura.")

    if len(partes) > MAX_PARTES:
        raise RegraGestaoError(f"Uma fatura pode ter no máximo {MAX_PARTES} partes.")

    for parte in partes:
        if parte.get("tipo") not in (TIPO_PROCEDIMENTO, TIPO_PRODUTOS):
            raise RegraGestaoError("Cada parte da fatura deve ser procedimento ou produtos.")

    procedimentos = [
        p["procedimento"].pk
        for p in partes
        if p.get("tipo") == TIPO_PROCEDIMENTO and p.get("procedimento") is not None
    ]

    if len(procedimentos) != len(set(procedimentos)):
        raise RegraGestaoError("O mesmo procedimento foi informado mais de uma vez.")

    with transaction.atomic():
        fatura = Fatura.objects.create(
            clinica=clinica,
            cliente=cliente,
            descricao=descricao,
            created_by=usuario,
        )
        total = ZERO

        for parte in partes:
            if parte["tipo"] == TIPO_PROCEDIMENTO:
                total += _parte_procedimento(
                    clinica, usuario, cliente, fatura, parte, request
                )
            else:
                total += _parte_produtos(
                    clinica, usuario, papel, cliente, fatura, parte, request
                )

        if total > LIMITE_TOTAL:
            raise RegraGestaoError(
                "O total da fatura não pode passar de R$ 500.000,00."
            )

        auditar(
            clinica,
            usuario,
            Auditoria.CREATE,
            "Fatura",
            fatura,
            None,
            {
                "cliente": cliente.pk,
                "partes": len(partes),
                "total": str(total),
            },
            request,
        )
        return fatura
