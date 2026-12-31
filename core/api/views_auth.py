import uuid

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from django.db import transaction
from core.auditoria_seguranca import registrar_seguranca
from core.models import Auditoria, Colaborador, Usuario
from rest_framework.exceptions import ValidationError as ErroValidacaoDRF
from core.validators import senha_e_fraca
from .limites import LimitePorCPF, liberar_cpf
from .serializers_auth import (
    AlterarSenhaSerializer,
    LoginSerializer,
    PerfilSerializer,
)

def _dados_usuario(user):
    return {
        "id": str(user.id),
        "cpf": user.cpf,
        "nome": user.nome_completo,
        "data_nascimento": (
            user.data_nascimento.isoformat() if user.data_nascimento else ""
        ),
        "telefone": user.telefone,
    }


def _vinculos_do_usuario(user):
    vinculos = (
        Colaborador.objects.filter(
            usuario=user,
            ativo=True,
            clinica__ativo=True,
        )
        .select_related("clinica", "role")
        .order_by("clinica__nome_fantasia", "clinica_id")
    )

    return [
        {
            "clinica_id": str(v.clinica.id),
            "clinica_nome": v.clinica.nome_fantasia,
            "role": v.role.nome,
            "colaborador_id": str(v.id),
            "pode_editar_agenda": v.pode_editar_agenda,
            "profissionais_podem_editar_agenda": (
                v.clinica.profissionais_podem_editar_agenda
            ),
        }
        for v in vinculos
    ]


def _usuario_pelo_cpf(request):
    digitos = "".join(c for c in str(request.data.get("cpf") or "") if c.isdigit())
    if len(digitos) != 11:
        return None, digitos
    return Usuario.objects.filter(cpf=digitos).first(), digitos


def _falha_de_login(request):
    try:
        usuario, digitos = _usuario_pelo_cpf(request)
        registrar_seguranca(
            request,
            Auditoria.LOGIN_FALHA,
            usuario=usuario,
            cpf=digitos,
            detalhe={"motivo": "credenciais inválidas ou usuário inativo"},
        )
    except Exception:
        pass


def _sucesso_de_login(request):
    try:
        usuario, digitos = _usuario_pelo_cpf(request)
        if usuario is not None:
            registrar_seguranca(
                request, Auditoria.LOGIN, usuario=usuario, detalhe={"via": "token"}
            )
    except Exception:
        pass


class TokenProtegidoView(TokenObtainPairView):
    throttle_classes = [AnonRateThrottle, LimitePorCPF]

    def post(self, request, *args, **kwargs):
        try:
            resposta = super().post(request, *args, **kwargs)
        except Exception:
            _falha_de_login(request)
            raise

        if resposta.status_code == status.HTTP_200_OK:
            liberar_cpf(request.data.get("cpf"))
            _sucesso_de_login(request)

        return resposta


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [AnonRateThrottle, LimitePorCPF]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)

        try:
            serializer.is_valid(raise_exception=True)
        except ErroValidacaoDRF:
            _falha_de_login(request)
            raise

        user = serializer.validated_data["user"]
        registrar_seguranca(request, Auditoria.LOGIN, usuario=user, detalhe={"via": "login"})
        liberar_cpf(serializer.validated_data["cpf"])
        refresh = RefreshToken.for_user(user)

        return Response({
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "usuario": _dados_usuario(user),
            "vinculos": _vinculos_do_usuario(user),
            "senha_fraca": senha_e_fraca(request.data.get("password")),
        })


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            "usuario": _dados_usuario(request.user),
            "vinculos": _vinculos_do_usuario(request.user),
        })


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from rest_framework_simplejwt.exceptions import TokenError

        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"detail": "O refresh token é obrigatório."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            token = RefreshToken(refresh_token)

            if str(token["user_id"]) != str(request.user.pk):
                return Response(
                    {"detail": "Token inválido para este usuário."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            token.blacklist()
            registrar_seguranca(request, Auditoria.LOGOUT, usuario=request.user)

        except (TokenError, KeyError, TypeError, ValueError):
            return Response(
                {"detail": "Refresh token inválido ou expirado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(status=status.HTTP_205_RESET_CONTENT)


class PerfilView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(PerfilSerializer(request.user).data)

    @transaction.atomic
    def patch(self, request):
        user = request.user
        anteriores = PerfilSerializer(user).data

        serializer = PerfilSerializer(
            user,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()

        vinculo = None

        try:
            clinica_id = uuid.UUID(request.headers.get("X-Clinica-ID", ""))
        except (ValueError, AttributeError, TypeError):
            clinica_id = None

        if clinica_id is not None:
            vinculo = (
                Colaborador.objects.select_related("clinica")
                .filter(usuario=user, clinica_id=clinica_id, ativo=True)
                .first()
            )

        if vinculo is not None:
            Auditoria.objects.create(
                usuario=user,
                clinica=vinculo.clinica,
                acao=Auditoria.UPDATE,
                entidade="Usuario",
                objeto_id=str(user.id),
                dados_anteriores=dict(anteriores),
                dados_novos=dict(serializer.data),
                origem="USUARIO",
                ip=request.META.get("REMOTE_ADDR"),
                user_agent=request.META.get("HTTP_USER_AGENT", ""),
            )

        return Response(serializer.data)


class AlterarSenhaView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        serializer = AlterarSenhaSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        user = request.user
        user.set_password(serializer.validated_data["nova_senha"])
        user.save(update_fields=["password", "updated_at"])

        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)

        registrar_seguranca(request, Auditoria.SENHA_ALTERADA, usuario=user)

        refresh = RefreshToken.for_user(user)

        return Response({
            "detail": "Senha alterada com sucesso.",
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        })