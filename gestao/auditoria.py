import json

from core.models import Auditoria


def _limpo(dados):
    if dados is None:
        return None

    return json.loads(json.dumps(dados, default=str))


def auditar(clinica, usuario, acao, entidade, objeto, antes=None, depois=None, request=None):
    ip = None
    agente = ""

    if request is not None:
        ip = request.META.get("REMOTE_ADDR") or None
        agente = (request.META.get("HTTP_USER_AGENT") or "")[:500]

    return Auditoria.objects.create(
        clinica=clinica,
        usuario=usuario,
        acao=acao,
        entidade=entidade,
        objeto_id=str(getattr(objeto, "pk", objeto)),
        dados_anteriores=_limpo(antes),
        dados_novos=_limpo(depois),
        origem="USUARIO" if usuario is not None else "SISTEMA",
        ip=ip,
        user_agent=agente,
    )
