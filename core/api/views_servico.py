from django.db import transaction
from django.utils import timezone

from rest_framework import status, viewsets
from rest_framework.response import Response

from core.categorias import obter_ou_criar_categoria
from core.models import Agendamento, Auditoria, Pacote, Servico
from .paginacao import PaginaOpcional
from .base import ClinicaContextMixin
from .permissions import (
    IsAdminOrSecretario,
    IsAdminOrSecretarioOuProfissionalAgenda,
)
from .serializers_core import ServicoSerializer


class ServicoViewSet(ClinicaContextMixin, viewsets.ModelViewSet):
    pagination_class = PaginaOpcional
    serializer_class = ServicoSerializer
    permission_classes = [IsAdminOrSecretario]

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [IsAdminOrSecretarioOuProfissionalAgenda()]
        return [IsAdminOrSecretario()]

    def get_queryset(self):
        return Servico.objects.filter(
            clinica=self.get_clinica()
        ).select_related("clinica")

    def _snapshot(self, servico):
        return {
            "nome": servico.nome,
            "duracao_padrao_minutos": servico.duracao_padrao_minutos,
            "ativo": servico.ativo,
        }

    def _registrar_auditoria(
        self,
        servico,
        acao,
        dados_anteriores=None,
        dados_novos=None,
    ):
        ip = self.request.META.get("REMOTE_ADDR")
        if ip and "," in ip:
            ip = ip.split(",")[0].strip()

        Auditoria.objects.create(
            usuario=self.request.user,
            clinica=servico.clinica,
            acao=acao,
            entidade="Servico",
            objeto_id=str(servico.id),
            dados_anteriores=dados_anteriores,
            dados_novos=dados_novos,
            origem="USUARIO",
            ip=ip or None,
            user_agent=self.request.META.get("HTTP_USER_AGENT", ""),
        )

    def _dados_extras(self, serializer):
        clinica = self.get_clinica()
        extras = {"clinica": clinica}

        if "categoria" in serializer.validated_data:
            extras["categoria"] = obter_ou_criar_categoria(
                clinica,
                serializer.validated_data["categoria"],
            )

        return extras

    @transaction.atomic
    def perform_create(self, serializer):
        servico = serializer.save(**self._dados_extras(serializer))

        self._registrar_auditoria(
            servico,
            Auditoria.CREATE,
            dados_novos=self._snapshot(servico),
        )

    @transaction.atomic
    def perform_update(self, serializer):
        servico = self.get_object()
        anteriores = self._snapshot(servico)

        servico = serializer.save(**self._dados_extras(serializer))

        self._registrar_auditoria(
            servico,
            Auditoria.UPDATE,
            dados_anteriores=anteriores,
            dados_novos=self._snapshot(servico),
        )

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        servico = self.get_object()

        if not servico.ativo:
            return Response(
                {"detail": "O serviço já está inativo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if Agendamento.objects.filter(
            clinica=servico.clinica,
            servico=servico,
            status__in=[Agendamento.PENDENTE, Agendamento.CONFIRMADO],
            data_hora_inicio__gt=timezone.now(),
        ).exists():
            return Response(
                {"detail": "Este procedimento possui agendamentos futuros. Reagende ou cancele esses agendamentos antes de desativá-lo, para não deixar clientes com horários sem serviço."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if Pacote.objects.filter(
            clinica=servico.clinica, servico=servico, status=Pacote.ATIVO
        ).exists():
            return Response(
                {"detail": "Este procedimento faz parte de pacotes ativos de clientes. Conclua ou cancele esses pacotes antes de desativá-lo, para que as sessões já pagas não fiquem sem atendimento."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        anteriores = self._snapshot(servico)

        servico.ativo = False
        servico.save(update_fields=["ativo", "updated_at"])

        self._registrar_auditoria(
            servico,
            Auditoria.DEACTIVATE,
            dados_anteriores=anteriores,
            dados_novos=self._snapshot(servico),
        )

        return Response(status=status.HTTP_204_NO_CONTENT)