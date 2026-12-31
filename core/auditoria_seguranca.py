import logging

from core.models import Auditoria, Colaborador

logger = logging.getLogger(__name__)


def _vinculos(usuario):
    return list(
        Colaborador.objects.filter(usuario=usuario)
        .select_related("clinica")
        .order_by("-ativo", "clinica_id")[:5]
    )


def registrar_seguranca(request, acao, usuario=None, cpf="", detalhe=None):
    try:
        ip = request.META.get("REMOTE_ADDR") or None
        agente = (request.META.get("HTTP_USER_AGENT") or "")[:500]
        digitos = "".join(c for c in str(cpf or "") if c.isdigit())
        referencia = str(usuario.pk) if usuario is not None else f"cpf-final-{digitos[-2:]}"
        clinicas = [v.clinica for v in _vinculos(usuario)] if usuario is not None else []

        for clinica in clinicas or [None]:
            Auditoria.objects.create(
                clinica=clinica,
                usuario=usuario,
                acao=acao,
                entidade="Seguranca",
                objeto_id=referencia,
                dados_anteriores=None,
                dados_novos=detalhe,
                origem="USUARIO" if usuario is not None else "SISTEMA",
                ip=ip,
                user_agent=agente,
            )
    except Exception:
        logger.exception("Falha ao registrar evento de segurança")
