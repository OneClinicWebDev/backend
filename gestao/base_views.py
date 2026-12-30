from rest_framework import status
from rest_framework.response import Response

from core.api.base import ClinicaContextMixin

from .erros import RegraGestaoError
from .permissoes import PaginaPadrao, PorPapel


class GestaoMixin(ClinicaContextMixin):
    permission_classes = [PorPapel]
    pagination_class = PaginaPadrao
    papeis = {}

    def handle_exception(self, exc):
        if isinstance(exc, RegraGestaoError):
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )

        return super().handle_exception(exc)

    def get_serializer_context(self):
        contexto = super().get_serializer_context()
        contexto["clinica"] = self.get_clinica()
        return contexto

    def termo_busca(self):
        termo = " ".join(str(self.request.query_params.get("busca", "")).split())
        return termo[:100]

    def parametro_uuid(self, nome, obrigatorio=False):
        from uuid import UUID

        valor = str(self.request.query_params.get(nome, "")).strip()

        if not valor:
            if obrigatorio:
                raise RegraGestaoError("Informe o cliente.")

            return None

        try:
            return UUID(valor)
        except ValueError:
            raise RegraGestaoError("O identificador informado no filtro é inválido.")

    def parametro_data(self, nome):
        from datetime import date

        valor = self.request.query_params.get(nome)

        if not valor:
            return None

        try:
            return date.fromisoformat(valor)
        except ValueError:
            raise RegraGestaoError(
                f"A data do filtro '{nome}' é inválida. Use o formato AAAA-MM-DD."
            )
