import re

from django.core.cache import cache
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle


def liberar_cpf(cpf):
    digitos = re.sub(r"[^0-9]", "", str(cpf or ""))
    cache.delete(
        SimpleRateThrottle.cache_format % {"scope": "cpf", "ident": digitos}
    )


class LimitePorCPF(SimpleRateThrottle):
    scope = "cpf"
    rate = "10/min"

    def get_cache_key(self, request, view):
        dados = request.data

        if not hasattr(dados, "get"):
            return None

        cpf = re.sub(r"[^0-9]", "", str(dados.get("cpf") or ""))

        if len(cpf) != 11:
            return None

        return self.cache_format % {"scope": self.scope, "ident": cpf}


class LimitePrimeiroAcesso(AnonRateThrottle):
    scope = "primeiro_acesso"
    rate = "10/min"


class LimiteCadastroGeral(SimpleRateThrottle):
    scope = "cadastro_geral"
    rate = "60/hour"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": "todos"}


class LimiteConfirmacaoSenha(SimpleRateThrottle):
    scope = "confirmacao_senha"
    rate = "5/min"

    def get_cache_key(self, request, view):
        usuario = getattr(request, "user", None)
        identificador = getattr(usuario, "pk", None)

        if not identificador:
            return None

        return self.cache_format % {
            "scope": self.scope,
            "ident": str(identificador),
        }
