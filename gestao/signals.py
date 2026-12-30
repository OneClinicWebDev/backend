import logging

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from core.models import Auditoria, Clinica, Pacote, ProcedimentoRealizado

from .auditoria import auditar
from .models_estoque import ConsumoAtendimento, KitConsumo
from .models_financeiro import Cobranca
from .padroes import criar_padroes
from .servicos_estoque import (
    aplicar_kit,
    aplicar_kit_ao_procedimento,
    devolver_consumo,
)
from .servicos_financeiro import cancelar_cobranca, criar_cobranca, total_pago

logger = logging.getLogger(__name__)


def _valor(pacote):
    try:
        return Decimal(str(pacote.valor_total or 0))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _falha(clinica, entidade, objeto, erro):
    logger.exception("Falha na integração de gestão: %s", entidade)

    try:
        auditar(
            clinica,
            None,
            Auditoria.UPDATE,
            entidade,
            objeto,
            None,
            {"falha_integracao": str(erro)[:300]},
        )
    except Exception:
        logger.exception("Falha ao auditar a integração de gestão")


@receiver(post_save, sender=Clinica)
def criar_padroes_da_clinica(sender, instance, created, **kwargs):
    if created:
        criar_padroes(instance)


@receiver(post_save, sender=ProcedimentoRealizado)
def consumo_do_atendimento(sender, instance, created, **kwargs):
    try:
        with transaction.atomic():
            if created and instance.status == ProcedimentoRealizado.REALIZADO:
                aplicar_kit_ao_procedimento(instance)
            elif instance.status == ProcedimentoRealizado.ESTORNADO:
                consumo = ConsumoAtendimento.objects.filter(
                    procedimento=instance
                ).first()

                if consumo is not None and consumo.status != ConsumoAtendimento.DEVOLVIDO:
                    devolver_consumo(
                        consumo, instance.estornado_por, "Atendimento estornado"
                    )
    except Exception as exc:
        _falha(instance.clinica, "ProcedimentoRealizado", instance, exc)


@receiver(pre_save, sender=Pacote)
def proteger_cancelamento_do_pacote(sender, instance, **kwargs):
    if not instance.pk or instance.status != Pacote.CANCELADO:
        return

    anterior = (
        Pacote.objects.filter(pk=instance.pk).values_list("status", flat=True).first()
    )

    if anterior is None or anterior == Pacote.CANCELADO:
        return

    cobranca = Cobranca.objects.filter(
        origem_tipo=Cobranca.PACOTE, origem_id=str(instance.pk)
    ).exclude(status=Cobranca.CANCELADA).first()

    if cobranca is not None and total_pago(cobranca) > 0:
        raise ValidationError(
            "Este pacote possui pagamentos registrados. Decida o destino do "
            "valor (estornar, converter em crédito ou reter) em Financeiro "
            "antes de cancelar o pacote."
        )


@receiver(post_save, sender=Pacote)
def cobranca_do_pacote(sender, instance, created, **kwargs):
    try:
        with transaction.atomic():
            if created:
                valor = _valor(instance)

                if valor > 0:
                    nome = (
                        instance.modelo.nome
                        if instance.modelo_id
                        else f"Pacote {instance.pk}"
                    )
                    criar_cobranca(
                        instance.clinica,
                        None,
                        valor,
                        Cobranca.PACOTE,
                        f"Pacote: {nome}"[:150],
                        cliente=instance.cliente,
                        origem_id=instance.pk,
                    )

                if instance.modelo_id:
                    kit = (
                        KitConsumo.objects.filter(
                            clinica=instance.clinica,
                            modelo_pacote_id=instance.modelo_id,
                            ativo=True,
                            momento_baixa=KitConsumo.VENDA_PACOTE,
                        )
                        .prefetch_related("itens__produto")
                        .first()
                    )

                    if kit is not None and kit.itens.exists():
                        aplicar_kit(
                            instance.clinica,
                            None,
                            kit,
                            pacote=instance,
                            cliente=instance.cliente,
                        )
            elif instance.status == Pacote.CANCELADO:
                cobranca = Cobranca.objects.filter(
                    origem_tipo=Cobranca.PACOTE, origem_id=str(instance.pk)
                ).exclude(status=Cobranca.CANCELADA).first()

                if cobranca is not None and total_pago(cobranca) <= 0:
                    cancelar_cobranca(
                        cobranca, None, "Pacote cancelado", exigir_destino=False
                    )
    except Exception as exc:
        _falha(instance.clinica, "Pacote", instance, exc)
