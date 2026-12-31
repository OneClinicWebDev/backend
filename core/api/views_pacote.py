import uuid

from django.db import IntegrityError, transaction
from django.db.models import Q

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.models import (
    Agendamento,
    Auditoria,
    Cliente,
    HistoricoSessao,
    Pacote,
    SessaoPacote,
)
from .paginacao import PaginaOpcional
from .base import ClinicaContextMixin
from .permissions import (
    IsAdminOrSecretario,
    IsAdminOrSecretarioOuProfissionalAgenda,
)
from .serializers_core import MENSAGEM_PACOTE_ATIVO_DUPLICADO, PacoteSerializer


class PacoteViewSet(ClinicaContextMixin, viewsets.ModelViewSet):
    pagination_class = PaginaOpcional
    serializer_class = PacoteSerializer
    permission_classes = [IsAdminOrSecretario]

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [IsAdminOrSecretarioOuProfissionalAgenda()]
        return [IsAdminOrSecretario()]

    def get_queryset(self):
        queryset = (
            Pacote.objects.filter(clinica=self.get_clinica())
            .select_related(
                "cliente__usuario",
                "servico",
                "clinica",
                "modelo",
            )
            .prefetch_related("sessoes")
        )

        if self.action == "list":
            queryset = self._aplicar_filtros_listagem(queryset)

        return queryset

    def _aplicar_filtros_listagem(self, queryset):
        params = self.request.query_params

        cliente = params.get("cliente")
        if cliente:
            try:
                cliente = uuid.UUID(cliente)
            except ValueError:
                raise ValidationError({
                    "cliente": "Informe um identificador (UUID) válido."
                })

            queryset = queryset.filter(cliente_id=cliente)

        servico = params.get("servico")
        if servico:
            try:
                servico = int(servico)
            except ValueError:
                raise ValidationError({
                    "servico": "Informe um identificador numérico válido."
                })

            queryset = queryset.filter(servico_id=servico)

        status_filtro = params.get("status")
        if status_filtro:
            if status_filtro not in dict(Pacote.STATUS_CHOICES):
                raise ValidationError({
                    "status": "Utilize ATIVO, CONCLUIDO ou CANCELADO."
                })

            queryset = queryset.filter(status=status_filtro)

        return queryset.order_by("-created_at", "-pk")

    
    def _snapshot(self, pacote):
        return {
            "modelo_id": str(pacote.modelo_id) if pacote.modelo_id else None,
            "status": pacote.status,
            "quantidade_sessoes": pacote.quantidade_sessoes,
            "cliente_id": str(pacote.cliente_id),
            "servico_id": str(pacote.servico_id),
            "valor_total": str(pacote.valor_total),
        }

    def _registrar_auditoria(
        self,
        pacote,
        acao,
        dados_anteriores=None,
        dados_novos=None,
    ):
        ip = self.request.META.get("REMOTE_ADDR")
        if ip and "," in ip:
            ip = ip.split(",")[0].strip()

        Auditoria.objects.create(
            usuario=self.request.user,
            clinica=pacote.clinica,
            acao=acao,
            entidade="Pacote",
            objeto_id=str(pacote.pk),
            dados_anteriores=dados_anteriores,
            dados_novos=dados_novos,
            origem="USUARIO",
            ip=ip or None,
            user_agent=self.request.META.get("HTTP_USER_AGENT", ""),
        )

    
    @transaction.atomic
    def perform_create(self, serializer):
        modelo = serializer.validated_data.get("modelo")

        if modelo is None:
            raise ValidationError({
                "modelo": "Selecione um modelo ativo do catálogo."
            })

        if modelo.clinica_id != self.get_clinica().pk:
            raise ValidationError({
                "modelo": "O modelo não pertence à clínica ativa."
            })

        if not modelo.ativo:
            raise ValidationError({
                "modelo": "Não é possível vender um modelo inativo."
            })

        cliente = serializer.validated_data["cliente"]

        Cliente.objects.select_for_update().get(pk=cliente.pk)

        if Pacote.objects.filter(
            cliente=cliente,
            modelo=modelo,
            status=Pacote.ATIVO,
        ).exists():
            raise ValidationError({"modelo": MENSAGEM_PACOTE_ATIVO_DUPLICADO})

        try:
            with transaction.atomic():
                pacote = serializer.save(
                    clinica=self.get_clinica(),
                    status=Pacote.ATIVO,
                    servico=modelo.servico,
                    quantidade_sessoes=modelo.quantidade_sessoes,
                    valor_total=modelo.valor_total,
                )
        except IntegrityError:
            raise ValidationError({"modelo": MENSAGEM_PACOTE_ATIVO_DUPLICADO})

        sessoes = [
            SessaoPacote(
                pacote=pacote,
                status=SessaoPacote.DISPONIVEL,
            )
            for _ in range(pacote.quantidade_sessoes)
        ]

        SessaoPacote.objects.bulk_create(sessoes)

        sessoes_criadas = SessaoPacote.objects.filter(
            pacote=pacote
        ).only("id", "status")

        HistoricoSessao.objects.bulk_create([
            HistoricoSessao(
                sessao=sessao,
                estado_anterior="",
                estado_novo=SessaoPacote.DISPONIVEL,
                usuario_executor=self.request.user,
                motivo="CRIACAO_PACOTE",
                justificativa="Registro inicial da sessão do pacote.",
            )
            for sessao in sessoes_criadas
        ])

        self._registrar_auditoria(
            pacote,
            Auditoria.CREATE,
            dados_novos={
                **self._snapshot(pacote),
                "modelo_id": str(modelo.pk),
                "sessoes_criadas": len(sessoes),
            },
        )

    @transaction.atomic
    def perform_update(self, serializer):
        pacote = self.get_object()
        anteriores = self._snapshot(pacote)

        if pacote.status != Pacote.ATIVO:
            raise ValidationError(
                "Somente pacotes ativos podem ser editados."
            )

        dados = serializer.validated_data

        if "quantidade_sessoes" in dados:
            raise ValidationError({
                "quantidade_sessoes": (
                    "A quantidade de sessões não pode ser alterada "
                    "após a criação do pacote."
                )
            })

        for campo in ("cliente", "servico", "modelo", "valor_total", "status"):
            if campo in dados:
                atual = getattr(pacote, campo)
                if dados[campo] != atual:
                    raise ValidationError({
                        campo: (
                            "Este campo não pode ser alterado após a "
                            "venda do pacote para preservar o histórico."
                        )
                    })

        pacote = serializer.save(clinica=self.get_clinica())

        self._registrar_auditoria(
            pacote,
            Auditoria.UPDATE,
            dados_anteriores=anteriores,
            dados_novos=self._snapshot(pacote),
        )

    @action(detail=True, methods=["get"])
    def sessoes(self, request, pk=None):
        pacote = self.get_object()

        sessoes = (
            SessaoPacote.objects.filter(pacote=pacote)
            .select_related("agendamento", "agendamento__profissional__usuario")
            .prefetch_related("historico__usuario_executor")
            .order_by("pk")
        )

        resultado = []

        for indice, sessao in enumerate(sessoes, start=1):
            agendamento = sessao.agendamento
            resultado.append({
                "id": sessao.pk,
                "numero": indice,
                "status": sessao.status,
                "agendamento_id": agendamento.pk if agendamento else None,
                "agendamento_inicio": (
                    agendamento.data_hora_inicio if agendamento else None
                ),
                "profissional_nome": (
                    agendamento.profissional.usuario.nome_completo
                    if agendamento
                    else ""
                ),
                "created_at": sessao.created_at,
                "updated_at": sessao.updated_at,
                "historico": [
                    {
                        "id": item.pk,
                        "estado_anterior": item.estado_anterior,
                        "estado_novo": item.estado_novo,
                        "motivo": item.motivo,
                        "justificativa": item.justificativa,
                        "responsavel": (
                            item.usuario_executor.nome_completo
                            if item.usuario_executor
                            else "Sistema"
                        ),
                        "agendamento_id": item.agendamento_relacionado_id,
                        "data_alteracao": item.data_alteracao,
                    }
                    for item in sessao.historico.all().order_by("pk")
                ],
            })

        return Response({
            "pacote_id": pacote.pk,
            "status": pacote.status,
            "quantidade_sessoes": pacote.quantidade_sessoes,
            "sessoes": resultado,
        })

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def cancelar(self, request, pk=None):
        clinica = self.get_clinica()
        pacote = (
            Pacote.objects.select_for_update()
            .filter(clinica=clinica)
            .get(pk=self.get_object().pk)
        )

        motivo = request.data.get("motivo")

        if not isinstance(motivo, str) or not motivo.strip():
            raise ValidationError({
                "motivo": "Informe o motivo do cancelamento do pacote."
            })

        motivo = motivo.strip()

        if pacote.status != Pacote.ATIVO:
            return Response(
                {
                    "detail": (
                        "Somente pacotes ativos podem ser cancelados. "
                        f"Status atual: {pacote.status}."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        dados_anteriores = self._snapshot(pacote)

        sessoes = list(
            SessaoPacote.objects.select_for_update()
            .filter(
                pacote=pacote,
                status__in=[
                    SessaoPacote.DISPONIVEL,
                    SessaoPacote.AGENDADA,
                ],
            )
            .order_by("pk")
        )

        ids_agendamentos_sessoes = [
            sessao.agendamento_id
            for sessao in sessoes
            if sessao.agendamento_id
        ]

        
        agendamentos = list(
            Agendamento.objects.select_for_update().filter(
                clinica=clinica,
                status__in=[
                    Agendamento.PENDENTE,
                    Agendamento.CONFIRMADO,
                ],
            ).exclude(
                resultado__in=[
                    Agendamento.REALIZADO,
                    Agendamento.FALTA,
                ]
            ).filter(
                Q(pacote_origem=pacote)
                | Q(pk__in=ids_agendamentos_sessoes)
            ).order_by("pk")
        )

        agendamentos_cancelados = []

        for agendamento in agendamentos:
            agendamento.status = Agendamento.CANCELADO
            agendamento.motivo_cancelamento = "PACOTE_CANCELADO"
            agendamento.save(
                update_fields=[
                    "status",
                    "motivo_cancelamento",
                    "updated_at",
                ]
            )
            agendamentos_cancelados.append(str(agendamento.pk))

        historicos = []

        for sessao in sessoes:
            estado_anterior = sessao.status
            agendamento_id = sessao.agendamento_id

            sessao.status = SessaoPacote.CANCELADA
            sessao.agendamento = None
            sessao.save(
                update_fields=[
                    "status",
                    "agendamento",
                    "updated_at",
                ]
            )

            historicos.append(
                HistoricoSessao(
                    sessao=sessao,
                    estado_anterior=estado_anterior,
                    estado_novo=SessaoPacote.CANCELADA,
                    usuario_executor=request.user,
                    agendamento_relacionado_id=agendamento_id,
                    motivo="CANCELAMENTO_PACOTE",
                    justificativa=motivo,
                )
            )

        if historicos:
            HistoricoSessao.objects.bulk_create(historicos)

        pacote.status = Pacote.CANCELADO
        pacote.save(update_fields=["status", "updated_at"])

        self._registrar_auditoria(
            pacote,
            Auditoria.DEACTIVATE,
            dados_anteriores=dados_anteriores,
            dados_novos={
                **self._snapshot(pacote),
                "motivo": motivo,
                "sessoes_canceladas": len(sessoes),
                "agendamentos_cancelados": len(agendamentos_cancelados),
                "agendamentos_cancelados_ids": agendamentos_cancelados,
            },
        )

        return Response(
            {
                "detail": "Pacote cancelado com sucesso.",
                "pacote_id": str(pacote.pk),
                "status": pacote.status,
                "sessoes_canceladas": len(sessoes),
                "agendamentos_cancelados": len(agendamentos_cancelados),
            },
            status=status.HTTP_200_OK,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {
                "detail": (
                    "A exclusão física de pacotes não é permitida. "
                    "Utilize o endpoint de cancelamento e informe o motivo."
                )
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )