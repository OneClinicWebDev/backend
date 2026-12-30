from rest_framework.pagination import PageNumberPagination

from core.api.permissions import HasClinicaContext
from core.models import Role

ADMIN = (Role.ADMIN,)
ADMIN_SEC = (Role.ADMIN, Role.SECRETARIO)
TODOS = (Role.ADMIN, Role.SECRETARIO, Role.PROFISSIONAL)


class PorPapel(HasClinicaContext):
    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False

        mapa = getattr(view, "papeis", {})
        acao = getattr(view, "action", None) or request.method.lower()
        permitidos = mapa.get(acao, mapa.get("*", ADMIN))
        return request.role in permitidos


class PaginaPadrao(PageNumberPagination):
    page_size = 25
    page_size_query_param = "tamanho"
    max_page_size = 100
