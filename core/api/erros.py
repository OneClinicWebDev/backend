import logging

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


def _resposta(mensagem, codigo):
    return Response({"detail": mensagem}, status=codigo)


def tratar_erro(exc, context):
    if isinstance(exc, (Http404, ObjectDoesNotExist, exceptions.NotFound)):
        return _resposta(
            "Registro não encontrado. Atualize a página e tente novamente.",
            status.HTTP_404_NOT_FOUND,
        )

    if isinstance(exc, DjangoValidationError):
        return _resposta(" ".join(exc.messages), status.HTTP_400_BAD_REQUEST)

    if isinstance(exc, ProtectedError):
        return _resposta(
            "Este registro está em uso e não pode ser removido.",
            status.HTTP_409_CONFLICT,
        )

    if isinstance(exc, IntegrityError):
        logger.error("Falha de integridade", exc_info=exc)
        return _resposta(
            "Não foi possível salvar porque os dados entram em conflito "
            "com um registro existente. Atualize a página e confira.",
            status.HTTP_409_CONFLICT,
        )

    resposta = exception_handler(exc, context)

    if resposta is None:
        logger.error("Erro não tratado na API", exc_info=exc)
        return _resposta(
            "Não foi possível concluir agora. Tente novamente em instantes.",
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    if isinstance(exc, exceptions.Throttled):
        espera = int(exc.wait or 60) + 1
        resposta.data = {
            "detail": (
                "Muitas tentativas em sequência. Aguarde "
                f"{espera} segundos e tente novamente."
            )
        }
    elif isinstance(exc, exceptions.ParseError):
        resposta.data = {
            "detail": "Não foi possível ler os dados enviados. Revise e tente novamente."
        }
    elif isinstance(
        exc,
        (exceptions.MethodNotAllowed, exceptions.UnsupportedMediaType),
    ):
        resposta.data = {"detail": "Esta ação não é permitida."}

    return resposta