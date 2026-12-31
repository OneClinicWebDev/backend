from django.conf import settings


class IpRealMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        saltos = getattr(settings, "NUM_PROXIES_EFETIVO", 0)
        encaminhado = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if saltos and encaminhado:
            enderecos = [e.strip() for e in encaminhado.split(",") if e.strip()]
            if enderecos:
                request.META["REMOTE_ADDR"] = enderecos[-min(saltos, len(enderecos))][:45]
        return self.get_response(request)
