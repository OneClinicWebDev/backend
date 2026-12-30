from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from core.models import Auditoria

from .auditoria import auditar
from .erros import EstoqueInsuficienteError, RegraGestaoError
from .models_estoque import (
    ConsumoAtendimento,
    ItemConsumo,
    KitConsumo,
    Lote,
    Movimentacao,
    Produto,
)

ZERO = Decimal("0")
TRES = Decimal("0.001")
QUATRO = Decimal("0.0001")
LIMITE_QUANTIDADE = Decimal("999999.000")
LIMITE_CUSTO = Decimal("500000")


def q3(valor):
    return Decimal(valor).quantize(TRES, rounding=ROUND_HALF_UP)


def fmt(valor):
    texto = format(Decimal(valor).quantize(TRES).normalize(), "f")
    return texto.replace(".", ",")


def q4(valor):
    return Decimal(valor).quantize(QUATRO, rounding=ROUND_HALF_UP)


def validar_quantidade(valor, rotulo="A quantidade", maximo=LIMITE_QUANTIDADE):
    try:
        valor = q3(valor)
    except Exception as exc:
        raise RegraGestaoError(f"{rotulo} é inválida.") from exc

    if valor <= 0:
        raise RegraGestaoError(f"{rotulo} deve ser maior que zero.")

    if valor > maximo:
        raise RegraGestaoError(f"{rotulo} não pode passar de {fmt(maximo)}.")

    return valor


def travar_produto(produto_id, clinica):
    try:
        return Produto.objects.select_for_update().get(
            pk=produto_id, clinica=clinica
        )
    except Produto.DoesNotExist as exc:
        raise RegraGestaoError("Produto não encontrado nesta clínica.") from exc


def _registrar(produto, lote, tipo, quantidade, custo, usuario, origem_tipo, origem_id, motivo):
    return Movimentacao.objects.create(
        clinica=produto.clinica,
        produto=produto,
        lote=lote,
        tipo=tipo,
        quantidade=quantidade,
        custo_unitario=custo,
        saldo_apos=produto.saldo,
        origem_tipo=origem_tipo,
        origem_id=str(origem_id or ""),
        motivo=(motivo or "")[:500],
        usuario=usuario,
    )


def registrar_entrada(
    produto,
    usuario,
    quantidade,
    custo_unitario,
    validade=None,
    numero_lote="",
    motivo="",
    origem_tipo="MANUAL",
    origem_id="",
    tipo=Movimentacao.ENTRADA,
    request=None,
):
    with transaction.atomic():
        produto = travar_produto(produto.pk, produto.clinica)

        if not produto.ativo:
            raise RegraGestaoError("Produto inativo não recebe entradas.")

        quantidade = validar_quantidade(quantidade)

        try:
            custo = q4(custo_unitario)
        except Exception as exc:
            raise RegraGestaoError("O custo unitário é inválido.") from exc

        if custo < 0 or custo > LIMITE_CUSTO:
            raise RegraGestaoError(
                "O custo unitário deve estar entre 0 e 500.000,00."
            )

        hoje = timezone.localdate()

        if produto.controla_validade and validade is None:
            raise RegraGestaoError(
                "Este produto controla validade: informe a validade do lote."
            )

        if validade is not None:
            if validade < hoje:
                raise RegraGestaoError("A validade informada já passou.")

            if validade > hoje + timedelta(days=3650):
                raise RegraGestaoError(
                    "A validade não pode passar de 10 anos a partir de hoje."
                )

        numero_lote = str(numero_lote or "").strip()

        if len(numero_lote) > 40:
            raise RegraGestaoError("O número do lote deve ter até 40 caracteres.")

        total_antes = produto.saldo * produto.custo_medio
        novo_saldo = produto.saldo + quantidade
        custo_medio_anterior = produto.custo_medio

        if produto.saldo + quantidade > LIMITE_QUANTIDADE:
            raise RegraGestaoError("O saldo do produto ficaria acima do limite permitido.")

        lote = Lote.objects.create(
            produto=produto,
            numero=numero_lote,
            validade=validade,
            quantidade_atual=quantidade,
            custo_unitario=custo,
        )

        produto.custo_medio = q4((total_antes + quantidade * custo) / novo_saldo)
        produto.saldo = novo_saldo
        produto.save(update_fields=["custo_medio", "saldo", "updated_at"])

        mov = _registrar(
            produto, lote, tipo, quantidade, custo, usuario, origem_tipo, origem_id, motivo
        )

        auditar(
            produto.clinica,
            usuario,
            Auditoria.UPDATE,
            "Produto",
            produto,
            {"saldo": str(novo_saldo - quantidade), "custo_medio": str(custo_medio_anterior)},
            {
                "saldo": str(produto.saldo),
                "custo_medio": str(produto.custo_medio),
                "movimentacao": mov.pk,
                "tipo": tipo,
                "quantidade": str(quantidade),
                "lote": lote.pk,
            },
            request,
        )

        return mov


def _lotes_para_baixa(produto, permitir_vencido):
    hoje = timezone.localdate()
    lotes = Lote.objects.select_for_update().filter(
        produto=produto, quantidade_atual__gt=0
    )

    if not permitir_vencido:
        lotes = lotes.filter(Q(validade__isnull=True) | Q(validade__gte=hoje))

    return list(
        lotes.order_by(F("validade").asc(nulls_last=True), "created_at", "id")
    )


def disponivel_para_uso(produto):
    hoje = timezone.localdate()
    lotes = Lote.objects.filter(produto=produto, quantidade_atual__gt=0)
    total = lotes.aggregate(t=Sum("quantidade_atual"))["t"] or ZERO
    vencido = (
        lotes.filter(validade__lt=hoje).aggregate(t=Sum("quantidade_atual"))["t"]
        or ZERO
    )
    return total - vencido, vencido


def baixar(
    produto,
    usuario,
    quantidade,
    tipo,
    origem_tipo="",
    origem_id="",
    motivo="",
    permitir_parcial=False,
    permitir_vencido=False,
    request=None,
    auditar_baixa=True,
):
    with transaction.atomic():
        produto = travar_produto(produto.pk, produto.clinica)
        quantidade = validar_quantidade(quantidade)
        lotes = _lotes_para_baixa(produto, permitir_vencido)
        disponivel = sum((l.quantidade_atual for l in lotes), ZERO)

        if disponivel < quantidade and not permitir_parcial:
            vencido = disponivel_para_uso(produto)[1]
            detalhe = (
                f" ({fmt(vencido)} vencido e bloqueado para uso)"
                if vencido > 0 and not permitir_vencido
                else ""
            )
            raise EstoqueInsuficienteError(
                f"Saldo insuficiente de {produto.nome}: disponível "
                f"{fmt(disponivel)}{detalhe}, solicitado {fmt(quantidade)}."
            )

        alvo = min(quantidade, disponivel)
        restante = alvo
        custo_total = ZERO
        movimentos = []

        for lote in lotes:
            if restante <= 0:
                break

            retirar = min(lote.quantidade_atual, restante)
            lote.quantidade_atual -= retirar
            lote.save(update_fields=["quantidade_atual"])
            produto.saldo -= retirar
            produto.save(update_fields=["saldo", "updated_at"])
            restante -= retirar
            custo_total += retirar * lote.custo_unitario
            movimentos.append(
                _registrar(
                    produto,
                    lote,
                    tipo,
                    -retirar,
                    lote.custo_unitario,
                    usuario,
                    origem_tipo,
                    origem_id,
                    motivo,
                )
            )

        custo_unitario = q4(custo_total / alvo) if alvo > 0 else produto.custo_medio

        if auditar_baixa and alvo > 0:
            auditar(
                produto.clinica,
                usuario,
                Auditoria.UPDATE,
                "Produto",
                produto,
                {"saldo": str(produto.saldo + alvo)},
                {
                    "saldo": str(produto.saldo),
                    "tipo": tipo,
                    "quantidade": str(-alvo),
                    "origem": f"{origem_tipo}:{origem_id}",
                    "motivo": motivo,
                },
                request,
            )

        return alvo, custo_unitario, movimentos


def registrar_perda(produto, usuario, quantidade, motivo, request=None):
    if not str(motivo or "").strip():
        raise RegraGestaoError("Informe o motivo da perda.")

    if len(motivo) > 500:
        raise RegraGestaoError("O motivo deve ter até 500 caracteres.")

    baixado, _, movs = baixar(
        produto,
        usuario,
        quantidade,
        Movimentacao.PERDA,
        origem_tipo="MANUAL",
        motivo=motivo,
        permitir_vencido=True,
        request=request,
    )
    return movs


def ajustar_contagem(produto, usuario, quantidade_contada, motivo, request=None):
    if not str(motivo or "").strip():
        raise RegraGestaoError("Informe o motivo do ajuste de contagem.")

    if len(motivo) > 500:
        raise RegraGestaoError("O motivo deve ter até 500 caracteres.")

    try:
        contada = q3(quantidade_contada)
    except Exception as exc:
        raise RegraGestaoError("A quantidade contada é inválida.") from exc

    if contada < 0 or contada > LIMITE_QUANTIDADE:
        raise RegraGestaoError("A quantidade contada está fora do limite permitido.")

    with transaction.atomic():
        produto = travar_produto(produto.pk, produto.clinica)
        diferenca = contada - produto.saldo

        if diferenca == 0:
            return []

        if diferenca > 0:
            return [
                registrar_entrada(
                    produto,
                    usuario,
                    diferenca,
                    produto.custo_medio,
                    motivo=motivo,
                    origem_tipo="CONTAGEM",
                    tipo=Movimentacao.AJUSTE_POSITIVO,
                    request=request,
                )
            ]

        _, _, movs = baixar(
            produto,
            usuario,
            -diferenca,
            Movimentacao.AJUSTE_NEGATIVO,
            origem_tipo="CONTAGEM",
            motivo=motivo,
            permitir_vencido=True,
            request=request,
        )
        return movs


def devolver(
    produto,
    usuario,
    quantidade,
    origem_tipo,
    origem_id,
    tipo,
    motivo="",
    request=None,
):
    with transaction.atomic():
        produto = travar_produto(produto.pk, produto.clinica)
        quantidade = validar_quantidade(quantidade)

        saidas = (
            Movimentacao.objects.filter(
                produto=produto,
                origem_tipo=origem_tipo,
                origem_id=str(origem_id),
                quantidade__lt=0,
            )
            .values("lote")
            .annotate(total=Sum("quantidade"))
        )
        devolvidos = {
            linha["lote"]: linha["total"]
            for linha in Movimentacao.objects.filter(
                produto=produto,
                origem_tipo=origem_tipo,
                origem_id=str(origem_id),
                quantidade__gt=0,
                tipo__in=[Movimentacao.DEVOLUCAO_USO, Movimentacao.DEVOLUCAO_VENDA],
            )
            .values("lote")
            .annotate(total=Sum("quantidade"))
        }

        capacidade = []

        for linha in saidas:
            livre = -linha["total"] - (devolvidos.get(linha["lote"]) or ZERO)

            if livre > 0:
                capacidade.append((linha["lote"], livre))

        total_livre = sum((c[1] for c in capacidade), ZERO)

        if quantidade > total_livre:
            raise RegraGestaoError(
                "A quantidade a devolver é maior que a quantidade baixada."
            )

        restante = quantidade
        movs = []

        for lote_id, livre in reversed(capacidade):
            if restante <= 0:
                break

            voltar = min(livre, restante)
            lote = Lote.objects.select_for_update().get(pk=lote_id)
            lote.quantidade_atual += voltar
            lote.save(update_fields=["quantidade_atual"])
            produto.saldo += voltar
            produto.save(update_fields=["saldo", "updated_at"])
            restante -= voltar
            movs.append(
                _registrar(
                    produto,
                    lote,
                    tipo,
                    voltar,
                    lote.custo_unitario,
                    usuario,
                    origem_tipo,
                    origem_id,
                    motivo,
                )
            )

        auditar(
            produto.clinica,
            usuario,
            Auditoria.UPDATE,
            "Produto",
            produto,
            {"saldo": str(produto.saldo - quantidade)},
            {
                "saldo": str(produto.saldo),
                "tipo": tipo,
                "quantidade": str(quantidade),
                "origem": f"{origem_tipo}:{origem_id}",
                "motivo": motivo,
            },
            request,
        )
        return movs


def kit_para_procedimento(procedimento):
    pacote = procedimento.pacote

    if pacote is not None and pacote.modelo_id:
        kit = (
            KitConsumo.objects.filter(
                clinica=procedimento.clinica,
                modelo_pacote_id=pacote.modelo_id,
                ativo=True,
            )
            .prefetch_related("itens__produto")
            .first()
        )

        if kit is not None:
            return kit

    return (
        KitConsumo.objects.filter(
            clinica=procedimento.clinica,
            servico_id=procedimento.servico_id,
            ativo=True,
        )
        .prefetch_related("itens__produto")
        .first()
    )


def _atualizar_status_consumo(consumo):
    itens = list(consumo.itens.all())

    if itens and all(i.quantidade_liquida <= 0 for i in itens) and any(
        i.quantidade_devolvida > 0 for i in itens
    ):
        status = ConsumoAtendimento.DEVOLVIDO
    elif any(i.quantidade_pendente > 0 for i in itens):
        status = ConsumoAtendimento.PENDENTE
    else:
        status = ConsumoAtendimento.APLICADO

    if consumo.status != status:
        consumo.status = status
        consumo.save(update_fields=["status", "updated_at"])

    return status


def _baixar_item_consumo(item, usuario, quantidade, origem_id, request=None):
    baixado, custo, _ = baixar(
        item.produto,
        usuario,
        quantidade,
        Movimentacao.SAIDA_USO,
        origem_tipo="CONSUMO",
        origem_id=origem_id,
        permitir_parcial=True,
        request=request,
    ) if quantidade > 0 else (ZERO, ZERO, [])

    if baixado > 0:
        total_antes = item.quantidade_baixada * item.custo_unitario
        item.quantidade_baixada += baixado
        item.custo_unitario = q4(
            (total_antes + baixado * custo) / item.quantidade_baixada
        )
        item.save(update_fields=["quantidade_baixada", "custo_unitario"])

    return baixado


def aplicar_kit(clinica, usuario, kit, procedimento=None, pacote=None, cliente=None, request=None, observacao=""):
    with transaction.atomic():
        consumo = ConsumoAtendimento.objects.create(
            clinica=clinica,
            procedimento=procedimento,
            pacote=pacote,
            cliente=cliente or (procedimento.cliente if procedimento else None),
            kit=kit,
            observacao=(observacao or "")[:500],
        )

        for kit_item in kit.itens.select_related("produto"):
            if kit_item.opcional:
                continue

            item = ItemConsumo.objects.create(
                consumo=consumo,
                produto=kit_item.produto,
                quantidade_prevista=kit_item.quantidade,
                custo_unitario=kit_item.produto.custo_medio,
            )
            _baixar_item_consumo(item, usuario, kit_item.quantidade, consumo.pk, request)

        status = _atualizar_status_consumo(consumo)

        auditar(
            clinica,
            usuario,
            Auditoria.CREATE,
            "ConsumoAtendimento",
            consumo,
            None,
            {
                "kit": kit.pk,
                "procedimento": procedimento.pk if procedimento else None,
                "pacote": pacote.pk if pacote else None,
                "status": status,
            },
            request,
        )
        return consumo


def aplicar_kit_ao_procedimento(procedimento, usuario=None):
    if ConsumoAtendimento.objects.filter(procedimento=procedimento).exists():
        return None

    kit = kit_para_procedimento(procedimento)

    if kit is None or kit.momento_baixa != KitConsumo.CONCLUIR:
        return None

    if not kit.itens.exists():
        return None

    return aplicar_kit(
        procedimento.clinica,
        usuario or procedimento.registrado_por,
        kit,
        procedimento=procedimento,
    )


def devolver_consumo(consumo, usuario, motivo="Atendimento estornado", request=None):
    with transaction.atomic():
        consumo = ConsumoAtendimento.objects.select_for_update().get(pk=consumo.pk)

        for item in consumo.itens.select_related("produto"):
            if item.quantidade_liquida > 0:
                devolver(
                    item.produto,
                    usuario,
                    item.quantidade_liquida,
                    "CONSUMO",
                    consumo.pk,
                    Movimentacao.DEVOLUCAO_USO,
                    motivo,
                    request,
                )
                item.quantidade_devolvida += item.quantidade_liquida
                item.save(update_fields=["quantidade_devolvida"])

        return _atualizar_status_consumo(consumo)


def ajustar_consumo(consumo, usuario, itens, motivo, request=None):
    if not itens:
        raise RegraGestaoError("Informe ao menos um item para ajustar.")

    with transaction.atomic():
        consumo = ConsumoAtendimento.objects.select_for_update().get(pk=consumo.pk)

        if consumo.status == ConsumoAtendimento.DEVOLVIDO:
            raise RegraGestaoError(
                "Este consumo já foi devolvido ao estoque e não pode ser ajustado."
            )

        antes = {
            str(i.produto_id): str(i.quantidade_liquida)
            for i in consumo.itens.all()
        }
        precisa_motivo = False

        for dado in itens:
            produto = travar_produto(dado["produto"].pk, consumo.clinica)

            if not produto.usavel:
                raise RegraGestaoError(
                    f"{produto.nome} não é um produto de uso."
                )

            final = q3(dado["quantidade"])

            if final < 0 or final > Decimal("9999"):
                raise RegraGestaoError(
                    "A quantidade de cada item deve ficar entre 0 e 9.999."
                )

            item = ItemConsumo.objects.filter(consumo=consumo, produto=produto).first()

            if item is None:
                if final == 0:
                    continue

                item = ItemConsumo.objects.create(
                    consumo=consumo,
                    produto=produto,
                    quantidade_prevista=ZERO,
                    custo_unitario=produto.custo_medio,
                )
                precisa_motivo = True

            previsto = item.quantidade_prevista

            if previsto > 0 and abs(final - previsto) / previsto > Decimal("0.5"):
                precisa_motivo = True

            atual = item.quantidade_liquida
            delta = final - atual

            if delta > 0:
                item.quantidade_prevista = final
                item.save(update_fields=["quantidade_prevista"])
                _baixar_item_consumo(item, usuario, delta, consumo.pk, request)
            elif delta < 0:
                devolver(
                    produto,
                    usuario,
                    -delta,
                    "CONSUMO",
                    consumo.pk,
                    Movimentacao.DEVOLUCAO_USO,
                    motivo or "Ajuste do consumo",
                    request,
                )
                item.quantidade_devolvida += -delta
                item.quantidade_prevista = final
                item.save(update_fields=["quantidade_devolvida", "quantidade_prevista"])
            else:
                item.quantidade_prevista = final
                item.save(update_fields=["quantidade_prevista"])

        motivo = str(motivo or "").strip()

        if precisa_motivo and not motivo:
            raise RegraGestaoError(
                "Informe o motivo: houve item novo ou desvio acima de 50% do kit."
            )

        if len(motivo) > 500:
            raise RegraGestaoError("O motivo deve ter até 500 caracteres.")

        _atualizar_status_consumo(consumo)

        auditar(
            consumo.clinica,
            usuario,
            Auditoria.UPDATE,
            "ConsumoAtendimento",
            consumo,
            {"itens": antes},
            {
                "itens": {
                    str(i.produto_id): str(i.quantidade_liquida)
                    for i in consumo.itens.all()
                },
                "motivo": motivo,
            },
            request,
        )
        return consumo


def regularizar_pendencias(consumo, usuario, request=None):
    with transaction.atomic():
        consumo = ConsumoAtendimento.objects.select_for_update().get(pk=consumo.pk)

        if consumo.status == ConsumoAtendimento.DEVOLVIDO:
            raise RegraGestaoError("Este consumo já foi devolvido ao estoque.")

        for item in consumo.itens.select_related("produto"):
            if item.quantidade_pendente > 0:
                _baixar_item_consumo(
                    item, usuario, item.quantidade_pendente, consumo.pk, request
                )

        status = _atualizar_status_consumo(consumo)

        auditar(
            consumo.clinica,
            usuario,
            Auditoria.UPDATE,
            "ConsumoAtendimento",
            consumo,
            None,
            {"regularizado": True, "status": status},
            request,
        )
        return consumo


def aplicar_kit_manual(clinica, usuario, kit, procedimento=None, pacote=None, cliente=None, request=None):
    if procedimento is not None and ConsumoAtendimento.objects.filter(
        procedimento=procedimento
    ).exists():
        raise RegraGestaoError("Este atendimento já possui consumo registrado.")

    if not kit.ativo:
        raise RegraGestaoError("O kit selecionado está inativo.")

    if not kit.itens.exists():
        raise RegraGestaoError("O kit selecionado não possui itens.")

    return aplicar_kit(
        clinica,
        usuario,
        kit,
        procedimento=procedimento,
        pacote=pacote,
        cliente=cliente,
        request=request,
    )
