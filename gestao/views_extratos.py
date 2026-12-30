from django.http import HttpResponse
from django.utils import timezone
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from core.models import Auditoria, Cliente

from .auditoria import auditar
from .base_views import GestaoMixin
from .erros import RegraGestaoError
from .extratos import documento_clinica, documento_cliente
from .permissoes import ADMIN, ADMIN_SEC
from .render_extrato import FORMATOS


class LimiteExtratos(SimpleRateThrottle):
    scope = "extratos"

    def get_rate(self):
        return "10/min"

    def get_cache_key(self, request, view):
        identificador = getattr(getattr(request, "user", None), "pk", None)

        if not identificador:
            return None

        return self.cache_format % {"scope": self.scope, "ident": identificador}


class BaseExtratoView(GestaoMixin, APIView):
    throttle_classes = [LimiteExtratos]
    prefixo = "extrato"

    def periodo(self):
        hoje = timezone.localdate()
        inicio = self.parametro_data("de") or hoje.replace(day=1)
        fim = self.parametro_data("ate") or hoje

        if inicio > fim:
            raise RegraGestaoError("A data inicial não pode ser maior que a final.")

        if (fim - inicio).days > 366:
            raise RegraGestaoError("O período do extrato pode ter no máximo 12 meses.")

        if inicio < hoje.replace(year=hoje.year - 5):
            raise RegraGestaoError("O extrato só pode consultar os últimos 5 anos.")

        return inicio, fim

    def formato(self):
        valor = str(self.request.query_params.get("formato", "pdf")).lower()

        if valor not in FORMATOS:
            raise RegraGestaoError("Formato inválido. Use pdf, png ou txt.")

        return valor

    def resposta(self, documento, formato, nome, inline):
        renderizar, tipo = FORMATOS[formato]
        conteudo = renderizar(documento)
        resposta = HttpResponse(conteudo, content_type=tipo)
        disposicao = "inline" if inline else "attachment"
        resposta["Content-Disposition"] = f'{disposicao}; filename="{nome}.{formato}"'
        resposta["Cache-Control"] = "no-store"
        resposta["X-Content-Type-Options"] = "nosniff"
        resposta["Access-Control-Expose-Headers"] = "Content-Disposition"
        return resposta

    def inline(self):
        return self.request.query_params.get("inline") == "1"


class ExtratoClinicaView(BaseExtratoView):
    papeis = {"*": ADMIN}

    def get(self, request):
        clinica = self.get_clinica()
        inicio, fim = self.periodo()
        formato = self.formato()
        documento = documento_clinica(clinica, request.user.nome_completo, inicio, fim)
        auditar(
            clinica,
            request.user,
            Auditoria.CREATE,
            "Extrato",
            clinica,
            None,
            {"tipo": "CLINICA", "formato": formato, "de": inicio.isoformat(), "ate": fim.isoformat()},
            request,
        )
        return self.resposta(documento, formato, f"extrato-clinica-{inicio}_a_{fim}", self.inline())


class ExtratoClienteView(BaseExtratoView):
    papeis = {"*": ADMIN_SEC}

    def get(self, request):
        clinica = self.get_clinica()
        identificador = self.parametro_uuid("cliente", obrigatorio=True)
        cliente = Cliente.objects.filter(pk=identificador, clinica=clinica).first()

        if cliente is None:
            raise RegraGestaoError("Cliente não encontrado nesta clínica.")

        inicio, fim = self.periodo()
        formato = self.formato()
        documento = documento_cliente(clinica, cliente, request.user.nome_completo, inicio, fim)
        auditar(
            clinica,
            request.user,
            Auditoria.CREATE,
            "Extrato",
            cliente,
            None,
            {"tipo": "CLIENTE", "cliente": cliente.pk, "formato": formato, "de": inicio.isoformat(), "ate": fim.isoformat()},
            request,
        )
        return self.resposta(documento, formato, f"extrato-cliente-{cliente.pk}-{inicio}_a_{fim}", self.inline())
