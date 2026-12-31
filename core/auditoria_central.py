import contextvars
import json
import logging
import re

from django.apps import apps
from django.db import transaction
from django.db.models.signals import post_save, pre_delete, pre_save

logger = logging.getLogger(__name__)

_contexto = contextvars.ContextVar("auditoria_contexto", default=None)

MODELOS_IGNORADOS = {"Auditoria", "PrimeiroAcessoCodigo"}
CAMPOS_RUIDO = {"updated_at", "last_login"}
PADRAO_SENSIVEL = re.compile(r"password|senha|hash|token|secret|segredo", re.I)


class Contexto:
    def __init__(self, request):
        self.request = request
        self.pendentes = []
        self.explicitos = set()


def contexto_atual():
    return _contexto.get()


def _campo_sensivel(nome):
    return bool(PADRAO_SENSIVEL.search(nome))


def _campos(modelo):
    return [
        f
        for f in modelo._meta.concrete_fields
        if not _campo_sensivel(f.name) and f.name not in CAMPOS_RUIDO
    ]


def _valor(instancia, campo):
    return getattr(instancia, campo.attname, None)


def _limpo(dados):
    if dados is None:
        return None
    return json.loads(json.dumps(dados, default=str))


def _usuario_da_requisicao(request):
    usuario = getattr(request, "user", None)
    if usuario is not None and getattr(usuario, "is_authenticated", False):
        return usuario
    return None


def _clinica_da_requisicao(request):
    clinica = getattr(request, "clinica", None)
    if clinica is not None:
        return clinica

    usuario = _usuario_da_requisicao(request)
    clinica_id = request.headers.get("X-Clinica-ID") if usuario else None

    if not clinica_id:
        return None

    from core.models import Colaborador

    try:
        vinculo = (
            Colaborador.objects.select_related("clinica")
            .filter(usuario=usuario, clinica_id=clinica_id, ativo=True)
            .first()
        )
    except Exception:
        return None

    return vinculo.clinica if vinculo else None


def _clinica_do_objeto(instancia, request):
    from core.models import Clinica

    if isinstance(instancia, Clinica):
        return instancia

    if hasattr(instancia, "clinica_id") and instancia.clinica_id:
        return instancia.clinica

    return _clinica_da_requisicao(request)


def _registrar(contexto, acao, instancia, antes, depois):
    request = contexto.request
    nome = type(instancia).__name__
    usuario = _usuario_da_requisicao(request)

    try:
        clinica = _clinica_do_objeto(instancia, request)
    except Exception:
        clinica = None

    ip = request.META.get("REMOTE_ADDR") or None
    agente = (request.META.get("HTTP_USER_AGENT") or "")[:500]

    entrada = {
        "clinica": clinica,
        "usuario": usuario,
        "acao": acao,
        "entidade": nome,
        "objeto_id": str(instancia.pk),
        "dados_anteriores": _limpo(antes),
        "dados_novos": _limpo(depois),
        "origem": "USUARIO" if usuario is not None else "SISTEMA",
        "ip": ip,
        "user_agent": agente,
    }

    transaction.on_commit(lambda: contexto.pendentes.append(entrada))


def _antes_de_salvar(sender, instance, raw=False, **kwargs):
    contexto = contexto_atual()
    if contexto is None or raw or not instance.pk:
        return

    campos = _campos(sender)
    nomes = [f.attname for f in campos]
    try:
        atual = sender._base_manager.filter(pk=instance.pk).values(*nomes).first()
    except Exception:
        atual = None
    instance._auditoria_antes = atual


def _depois_de_salvar(sender, instance, created, raw=False, **kwargs):
    contexto = contexto_atual()
    if contexto is None or raw:
        return

    campos = _campos(sender)

    if created:
        depois = {f.attname: _valor(instance, f) for f in campos}
        _registrar(contexto, "CREATE", instance, None, depois)
        return

    antes_total = getattr(instance, "_auditoria_antes", None)
    if antes_total is None:
        return

    antes, depois = {}, {}
    for f in campos:
        novo = _valor(instance, f)
        velho = antes_total.get(f.attname)
        if novo != velho:
            antes[f.attname] = velho
            depois[f.attname] = novo

    if not depois:
        return

    _registrar(contexto, "UPDATE", instance, antes, depois)


def _antes_de_excluir(sender, instance, **kwargs):
    contexto = contexto_atual()
    if contexto is None or not instance.pk:
        return

    antes = {f.attname: _valor(instance, f) for f in _campos(sender)}
    _registrar(contexto, "DELETE", instance, antes, None)


def _auditoria_explicita(sender, instance, created, **kwargs):
    contexto = contexto_atual()
    if contexto is not None and created:
        contexto.explicitos.add((instance.entidade, instance.objeto_id))


def conectar():
    from core.models import Auditoria

    for rotulo in ("core", "gestao"):
        for modelo in apps.get_app_config(rotulo).get_models():
            if modelo.__name__ in MODELOS_IGNORADOS:
                continue
            uid = f"auditoria_central_{modelo._meta.label_lower}"
            pre_save.connect(_antes_de_salvar, sender=modelo, dispatch_uid=f"{uid}_pre")
            post_save.connect(_depois_de_salvar, sender=modelo, dispatch_uid=f"{uid}_post")
            pre_delete.connect(_antes_de_excluir, sender=modelo, dispatch_uid=f"{uid}_del")

    post_save.connect(
        _auditoria_explicita, sender=Auditoria, dispatch_uid="auditoria_central_explicita"
    )


def descarregar(contexto):
    from core.models import Auditoria

    for entrada in contexto.pendentes:
        if (entrada["entidade"], entrada["objeto_id"]) in contexto.explicitos:
            continue
        if entrada["clinica"] is None:
            continue
        try:
            Auditoria.objects.create(**entrada)
        except Exception:
            logger.exception("Falha ao gravar auditoria automática")

    contexto.pendentes.clear()


class AuditoriaCentralMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        contexto = Contexto(request)
        token = _contexto.set(contexto)
        try:
            resposta = self.get_response(request)
        finally:
            _contexto.reset(token)

        descarregar(contexto)

        return resposta
