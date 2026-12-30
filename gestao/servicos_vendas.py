from decimal import Decimal

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from core.models import Auditoria, Role

from .auditoria import auditar
from .erros import RegraGestaoError
from .models_estoque import Movimentacao, Produto
from .models_financeiro import Cobranca, ItemVenda, Pagamento, VendaProduto
from .servicos_estoque import baixar, devolver, q3, validar_quantidade
from .servicos_financeiro import (
    ZERO,
    cancelar_cobranca,
    criar_cobranca,
    q2,
    registrar_pagamento,
    validar_valor,
)

LIMITE_DESCONTO_SECRETARIO = Decimal("10")


def _assinatura(clinica, usuario, itens, total):
    base = "|".join(
        f"{i['produto'].pk}:{q3(i['quantidade'])}" for i in itens
    )
    return f"venda:{clinica.pk}:{getattr(usuario, 'pk', 0)}:{total}:{base}"


def criar_venda(
    clinica,
    usuario,
    papel,
    itens,
    cliente=None,
    vendedor=None,
    desconto_total=ZERO,
    pagamentos=None,
    observacoes="",
    request=None,
    parcelas=1,
    primeiro_vencimento=None,
    fatura=None,
    descricao_cobranca="",
):
    if not itens:
        raise RegraGestaoError("Inclua ao menos um produto na venda.")

    if len(itens) > 50:
        raise RegraGestaoError("Uma venda pode ter no máximo 50 itens.")

    observacoes = str(observacoes or "").strip()

    if len(observacoes) > 1000:
        raise RegraGestaoError("As observações devem ter até 1000 caracteres.")

    if cliente is not None:
        if cliente.clinica_id != clinica.pk:
            raise RegraGestaoError("O cliente não pertence a esta clínica.")

        if cliente.status_cadastro != "ATIVO":
            raise RegraGestaoError("O cliente informado está inativo.")

    if vendedor is not None and (
        vendedor.clinica_id != clinica.pk or not vendedor.ativo
    ):
        raise RegraGestaoError("O vendedor informado é inválido ou está inativo.")

    vistos = set()
    linhas = []
    bruto = ZERO
    desconto_itens = ZERO

    for dado in itens:
        produto = dado["produto"]

        if produto.pk in vistos:
            raise RegraGestaoError(
                f"O produto {produto.nome} aparece mais de uma vez na venda."
            )

        vistos.add(produto.pk)

        if produto.clinica_id != clinica.pk or not produto.ativo:
            raise RegraGestaoError(f"O produto {produto.nome} está inativo ou indisponível.")

        if not produto.vendavel:
            raise RegraGestaoError(f"{produto.nome} não é um produto de venda.")

        if produto.preco_venda is None:
            raise RegraGestaoError(f"{produto.nome} está sem preço de venda.")

        quantidade = validar_quantidade(dado["quantidade"], "A quantidade", Decimal("9999"))
        preco = q2(produto.preco_venda)
        bruto_item = q2(quantidade * preco)
        desconto_item = validar_valor(
            dado.get("desconto") or ZERO, "O desconto do item", permitir_zero=True
        )

        if desconto_item > bruto_item:
            raise RegraGestaoError(
                f"O desconto de {produto.nome} não pode passar do valor do item."
            )

        bruto += bruto_item
        desconto_itens += desconto_item
        linhas.append(
            {
                "produto": produto,
                "quantidade": quantidade,
                "preco": preco,
                "desconto": desconto_item,
                "total": bruto_item - desconto_item,
            }
        )

    subtotal = sum((l["total"] for l in linhas), ZERO)
    desconto_total = validar_valor(
        desconto_total or ZERO, "O desconto total", permitir_zero=True
    )

    if desconto_total > subtotal:
        raise RegraGestaoError("O desconto total não pode passar do subtotal.")

    total = subtotal - desconto_total

    if bruto > 0:
        percentual = (desconto_itens + desconto_total) * Decimal("100") / bruto

        if percentual > LIMITE_DESCONTO_SECRETARIO and papel != Role.ADMIN:
            raise RegraGestaoError(
                "Descontos acima de 10% do valor da venda só podem ser "
                "concedidos por um administrador."
            )

    if total > Decimal("500000"):
        raise RegraGestaoError("O total da venda não pode passar de R$ 500.000,00.")

    pagamentos = pagamentos or []
    soma_pagamentos = sum((q2(p["valor"]) for p in pagamentos), ZERO)

    if soma_pagamentos > total:
        raise RegraGestaoError(
            "A soma dos pagamentos é maior que o total da venda."
        )

    chave = _assinatura(clinica, usuario, itens, total)

    if not cache.add(chave, 1, timeout=5):
        raise RegraGestaoError(
            "Esta venda acabou de ser registrada. Aguarde alguns segundos para "
            "repetir a mesma venda."
        )

    try:
        with transaction.atomic():
            venda = VendaProduto.objects.create(
                clinica=clinica,
                cliente=cliente,
                vendedor=vendedor,
                subtotal=subtotal,
                desconto=desconto_itens + desconto_total,
                total=total,
                observacoes=observacoes,
                created_by=usuario,
            )

            for linha in linhas:
                produto = Produto.objects.get(pk=linha["produto"].pk)
                _, custo, _ = baixar(
                    produto,
                    usuario,
                    linha["quantidade"],
                    Movimentacao.SAIDA_VENDA,
                    origem_tipo="VENDA",
                    origem_id=venda.pk,
                    request=request,
                )
                ItemVenda.objects.create(
                    venda=venda,
                    produto=produto,
                    quantidade=linha["quantidade"],
                    preco_unitario=linha["preco"],
                    desconto=linha["desconto"],
                    total=linha["total"],
                    custo_unitario=custo,
                )

            if total > 0:
                cobranca = criar_cobranca(
                    clinica,
                    usuario,
                    total,
                    Cobranca.VENDA,
                    descricao_cobranca or f"Venda de produtos #{venda.pk}",
                    cliente=cliente,
                    origem_id=venda.pk,
                    parcelas=parcelas,
                    primeiro_vencimento=primeiro_vencimento,
                    request=request,
                    fatura=fatura,
                )
                venda.cobranca = cobranca
                venda.save(update_fields=["cobranca", "updated_at"])

                for pagamento in pagamentos:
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

            auditar(
                clinica,
                usuario,
                Auditoria.CREATE,
                "VendaProduto",
                venda,
                None,
                {
                    "total": str(total),
                    "desconto": str(venda.desconto),
                    "itens": len(linhas),
                    "cliente": cliente.pk if cliente else None,
                },
                request,
            )
            return venda
    except Exception:
        cache.delete(chave)
        raise


def cancelar_venda(venda, usuario, motivo, request=None):
    motivo = str(motivo or "").strip()

    if len(motivo) < 3 or len(motivo) > 500:
        raise RegraGestaoError("Informe o motivo (3 a 500 caracteres).")

    with transaction.atomic():
        venda = VendaProduto.objects.select_for_update().get(pk=venda.pk)

        if venda.cancelada:
            raise RegraGestaoError("Esta venda já está cancelada.")

        if venda.cobranca_id is not None:
            cobranca = venda.cobranca

            if cobranca.pagamentos.filter(status=Pagamento.CONFIRMADO).exists():
                cancelar_cobranca(
                    cobranca,
                    usuario,
                    f"Venda cancelada: {motivo}"[:500],
                    destino=Cobranca.DESTINO_ESTORNO,
                    request=request,
                )
            else:
                cancelar_cobranca(
                    cobranca,
                    usuario,
                    f"Venda cancelada: {motivo}"[:500],
                    request=request,
                )

        for item in venda.itens.select_related("produto"):
            devolver(
                item.produto,
                usuario,
                item.quantidade,
                "VENDA",
                venda.pk,
                Movimentacao.DEVOLUCAO_VENDA,
                f"Venda cancelada: {motivo}"[:500],
                request,
            )

        venda.cancelada = True
        venda.motivo_cancelamento = motivo
        venda.cancelada_em = timezone.now()
        venda.cancelada_por = usuario
        venda.save(
            update_fields=[
                "cancelada",
                "motivo_cancelamento",
                "cancelada_em",
                "cancelada_por",
                "updated_at",
            ]
        )

        auditar(
            venda.clinica,
            usuario,
            Auditoria.UPDATE,
            "VendaProduto",
            venda,
            {"cancelada": False},
            {"cancelada": True, "motivo": motivo},
            request,
        )
        return venda
