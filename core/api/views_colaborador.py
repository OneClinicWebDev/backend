import logging
from django.db import IntegrityError, transaction
from django.utils import timezone

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.response import Response

from core.models import Colaborador, Role, Agendamento, Auditoria, Usuario
from core.servicos_primeiro_acesso import (
    PrimeiroAcessoIndisponivel,
    gerar_codigo_primeiro_acesso,
)
from core.validators import (
    idade_minima_do_papel,
    validar_data_nascimento,
    validar_telefone,
)
from .paginacao import PaginaOpcional
from .base import ClinicaContextMixin
from .permissions import (
    HasClinicaContext,
    IsAdminOrSecretario,
    IsAdminOrSecretarioOuProfissionalAgenda,
)
from .serializers_primeiro_acesso import ColaboradorComPrimeiroAcessoSerializer

logger = logging.getLogger(__name__)


class ColaboradorViewSet(ClinicaContextMixin, viewsets.ModelViewSet):
    pagination_class = PaginaOpcional
    serializer_class = ColaboradorComPrimeiroAcessoSerializer
    permission_classes = [IsAdminOrSecretario]

    def get_permissions(self):
        if getattr(self, "action", None) == "meu_vinculo":
            return [HasClinicaContext()]
        if self.request.method in ['GET', 'HEAD', 'OPTIONS']:
            return [IsAdminOrSecretarioOuProfissionalAgenda()]
        return [IsAdminOrSecretario()]

    def get_queryset(self):
        return (
            Colaborador.objects.filter(clinica=self.get_clinica())
            .select_related("usuario", "clinica", "role")
            .prefetch_related("especialidades")
        )

    def _snapshot(self, colaborador):
        return {
            "usuario_id": str(colaborador.usuario_id),
            "role": colaborador.role.nome,
            "ativo": colaborador.ativo,
            "pode_editar_agenda": colaborador.pode_editar_agenda,
            "telefone": colaborador.telefone,
        }

    def _registrar_auditoria(
        self,
        colaborador,
        acao,
        dados_anteriores=None,
        dados_novos=None,
    ):
        ip = self.request.META.get("REMOTE_ADDR")
        if ip and "," in ip:
            ip = ip.split(",")[0].strip()

        Auditoria.objects.create(
            usuario=self.request.user,
            clinica=colaborador.clinica,
            acao=acao,
            entidade="Colaborador",
            objeto_id=str(colaborador.id),
            dados_anteriores=dados_anteriores,
            dados_novos=dados_novos,
            origem="USUARIO",
            ip=ip or None,
            user_agent=self.request.META.get("HTTP_USER_AGENT", ""),
        )

    def _validar_permissao_sobre_alvo(self, alvo, novo_role, novo_ativo):
        logado = self.request.colaborador
        papel = logado.role.nome
        eh_proprio = alvo.pk == logado.pk

        if alvo.role.nome == Role.ADMIN and not eh_proprio:
            raise PermissionDenied(
                "Administradores só podem ser alterados por eles mesmos."
            )

        if papel == Role.SECRETARIO:
            if eh_proprio and (
                novo_role.pk != alvo.role_id or novo_ativo != alvo.ativo
            ):
                raise PermissionDenied(
                    "Somente administradores podem alterar o próprio papel "
                    "ou se desativar."
                )

            if novo_role.nome not in (Role.PROFISSIONAL, Role.SECRETARIO):
                raise PermissionDenied(
                    "Secretários só podem definir os papéis Profissional "
                    "ou Secretário em colaboradores existentes."
                )

    def _validar_desativacao_profissional(self, colaborador):
        if colaborador.role.nome != Role.PROFISSIONAL:
            return

        possui_agendamentos_futuros = Agendamento.objects.filter(
            clinica=colaborador.clinica,
            profissional=colaborador,
            status__in=[
                Agendamento.PENDENTE,
                Agendamento.CONFIRMADO,
            ],
            data_hora_inicio__gt=timezone.now(),
        ).exists()

        if possui_agendamentos_futuros:
            raise ValidationError(
                "O profissional possui agendamentos futuros. "
                "Reatribua ou cancele os compromissos afetados antes "
                "de desativá-lo ou alterar sua função."
            )

    def _validar_regras_administrador(
        self,
        colaborador,
        novo_role,
        novo_ativo,
    ):
        if colaborador.role.nome != Role.ADMIN:
            return

        alterando_funcao = novo_role.nome != Role.ADMIN
        desativando = not novo_ativo

        if not alterando_funcao and not desativando:
            return

        eh_proprio_vinculo = (
            colaborador.usuario_id == self.request.user.id
        )

        if not eh_proprio_vinculo:
            raise PermissionDenied(
                "Um administrador não pode desativar ou alterar "
                "a função de outro administrador."
            )

        existe_outro_admin_ativo = Colaborador.objects.filter(
            clinica=colaborador.clinica,
            role__nome=Role.ADMIN,
            ativo=True,
        ).exclude(pk=colaborador.pk).exists()

        if not existe_outro_admin_ativo:
            raise PermissionDenied(
                "Não é possível remover ou rebaixar o último "
                "administrador ativo da clínica."
            )

    def create(self, request, *args, **kwargs):
        if request.colaborador.role.nome != Role.ADMIN:
            raise PermissionDenied(
                "Somente administradores podem cadastrar colaboradores."
            )
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self._primeiro_acesso_gerado = None
        self.perform_create(serializer)
        dados = dict(serializer.data)
        dados["primeiro_acesso"] = self._primeiro_acesso_gerado
        headers = self.get_success_headers(serializer.data)
        return Response(dados, status=status.HTTP_201_CREATED, headers=headers)

    @transaction.atomic
    def perform_create(self, serializer):
        if self.request.colaborador.role.nome != Role.ADMIN:
            raise PermissionDenied(
                "Somente administradores podem cadastrar colaboradores."
            )

        clinica = self.get_clinica()
        cpf = serializer.validated_data.pop("cpf", None)
        nome = serializer.validated_data.pop("nome_completo", "")
        nascimento = serializer.validated_data.pop("data_nascimento", None)

        if not cpf:
            raise ValidationError({"cpf": "O CPF é obrigatório para cadastrar o colaborador."})

        usuario = Usuario.objects.filter(cpf=cpf).first()
        usuario_existia = usuario is not None

        if usuario is None:
            if not nome:
                raise ValidationError({
                    "nome_completo": "Informe o nome completo do colaborador."
                })

            try:
                nascimento = validar_data_nascimento(
                    nascimento,
                    idade_minima_do_papel(
                        serializer.validated_data["role"].nome
                    ),
                )
            except DjangoValidationError as exc:
                raise ValidationError({"data_nascimento": exc.messages})

            usuario = Usuario.objects.create_user(
                cpf=cpf,
                nome_completo=nome,
                data_nascimento=nascimento,
                password=None,
            )
        else:
            vinculo = Colaborador.objects.filter(
                usuario=usuario,
                clinica=clinica,
            ).first()

            if vinculo is not None:
                if vinculo.ativo:
                    raise ValidationError({
                        "usuario": (
                            "Este usuário já possui vínculo de colaborador "
                            "ativo nesta clínica."
                        )
                    })

                raise ValidationError({
                    "usuario": (
                        "Este usuário possui um vínculo inativo nesta "
                        "clínica. Reative o colaborador existente."
                    )
                })

        try:
            with transaction.atomic():
                colaborador = serializer.save(
                    clinica=clinica,
                    usuario=usuario,
                    ativo=True,
                )
        except IntegrityError as exc:
            logger.exception("Falha de integridade ao criar colaborador")
            raise ValidationError({
                "detail": (
                    "Não foi possível salvar o colaborador. Confira se ele já "
                    "está cadastrado e tente novamente."
                )
            })
        except APIException:
            raise
        except Exception as exc:
            logger.exception("Erro inesperado ao criar colaborador")
            raise ValidationError({
                "detail": (
                    "Não foi possível salvar o colaborador agora. "
                    "Tente novamente em instantes."
                )
            })

        primeiro_acesso = None

        if not usuario.has_usable_password():
            try:
                codigo, registro = gerar_codigo_primeiro_acesso(
                    colaborador,
                    self.request.user,
                )
            except PrimeiroAcessoIndisponivel as exc:
                raise ValidationError({"detail": str(exc)})

            primeiro_acesso = {
                "codigo": codigo,
                "expira_em": registro.expira_em.isoformat(),
            }

        self._primeiro_acesso_gerado = primeiro_acesso

        dados_auditoria = self._snapshot(colaborador)
        dados_auditoria["codigo_primeiro_acesso_gerado"] = (
            primeiro_acesso is not None
        )
        dados_auditoria["vinculou_usuario_existente"] = usuario_existia

        self._registrar_auditoria(
            colaborador,
            Auditoria.CREATE,
            dados_novos=dados_auditoria,
        )

    @action(detail=False, methods=["get", "patch"], url_path="meu-vinculo")
    @transaction.atomic
    def meu_vinculo(self, request):
        colaborador = request.colaborador

        if request.method == "PATCH":
            if "telefone" not in request.data:
                raise ValidationError({
                    "telefone": "Informe o telefone profissional."
                })

            valor = str(request.data.get("telefone") or "").strip()

            if valor:
                try:
                    valor = validar_telefone(valor)
                except DjangoValidationError as exc:
                    raise ValidationError({"telefone": exc.messages})

            anteriores = self._snapshot(colaborador)
            colaborador.telefone = valor
            colaborador.save(update_fields=["telefone", "updated_at"])
            self._registrar_auditoria(
                colaborador,
                Auditoria.UPDATE,
                dados_anteriores=anteriores,
                dados_novos=self._snapshot(colaborador),
            )

        return Response({
            "colaborador_id": str(colaborador.pk),
            "clinica_id": str(colaborador.clinica_id),
            "telefone": colaborador.telefone,
        })

    @transaction.atomic
    def perform_update(self, serializer):
        colaborador = self.get_object()
        dados = serializer.validated_data

        if "usuario" in dados:
            raise ValidationError({
                "usuario": "Não é permitido trocar o usuário de um vínculo existente."
            })

        if colaborador.clinica_id != self.get_clinica().pk:
            raise PermissionDenied(
                "O colaborador não pertence à clínica ativa."
            )

        if (
            "telefone" in dados
            and dados["telefone"] != colaborador.telefone
            and self.request.colaborador.role.nome != Role.ADMIN
            and colaborador.usuario_id != self.request.user.pk
        ):
            raise PermissionDenied(
                "Somente administradores ou o próprio colaborador podem "
                "alterar o telefone profissional."
            )

        novo_role = dados.get("role", colaborador.role)
        novo_ativo = dados.get("ativo", colaborador.ativo)

        self._validar_permissao_sobre_alvo(colaborador, novo_role, novo_ativo)

        self._validar_regras_administrador(
            colaborador,
            novo_role,
            novo_ativo,
        )

        esta_deixando_de_ser_profissional = (
            colaborador.role.nome == Role.PROFISSIONAL
            and novo_role.nome != Role.PROFISSIONAL
        )
        esta_sendo_desativado = colaborador.ativo and not novo_ativo

        if esta_deixando_de_ser_profissional or esta_sendo_desativado:
            self._validar_desativacao_profissional(colaborador)

        anteriores = self._snapshot(colaborador)

        try:
            with transaction.atomic():
                colaborador = serializer.save(clinica=self.get_clinica())
                self._registrar_auditoria(
                    colaborador,
                    Auditoria.UPDATE,
                    dados_anteriores=anteriores,
                    dados_novos=self._snapshot(colaborador),
                )
        except IntegrityError as exc:
            logger.exception("Falha de integridade ao atualizar colaborador")
            raise ValidationError({
                "detail": (
                    "Não foi possível atualizar o colaborador. Confira se ele já "
                    "está cadastrado e tente novamente."
                )
            })
        except APIException:
            raise
        except Exception as exc:
            logger.exception("Erro inesperado ao atualizar colaborador")
            raise ValidationError({
                "detail": (
                    "Não foi possível atualizar o colaborador agora. "
                    "Tente novamente em instantes."
                )
            })

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        colaborador = self.get_object()

        if not colaborador.ativo:
            return Response(
                {"detail": "O colaborador já está inativo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if colaborador.clinica_id != self.get_clinica().pk:
            raise PermissionDenied(
                "O colaborador não pertence à clínica ativa."
            )

        self._validar_permissao_sobre_alvo(
            colaborador,
            colaborador.role,
            False,
        )

        if colaborador.role.nome == Role.ADMIN:
            if colaborador.usuario_id != request.user.id:
                raise PermissionDenied(
                    "Um administrador não pode remover outro administrador."
                )

            existe_outro_admin_ativo = Colaborador.objects.filter(
                clinica=colaborador.clinica,
                role__nome=Role.ADMIN,
                ativo=True,
            ).exclude(pk=colaborador.pk).exists()

            if not existe_outro_admin_ativo:
                raise PermissionDenied(
                    "Não é possível remover o último administrador ativo "
                    "da clínica."
                )

        self._validar_desativacao_profissional(colaborador)

        anteriores = self._snapshot(colaborador)

        colaborador.ativo = False
        colaborador.save(update_fields=["ativo", "updated_at"])

        self._registrar_auditoria(
            colaborador,
            Auditoria.DEACTIVATE,
            dados_anteriores=anteriores,
            dados_novos=self._snapshot(colaborador),
        )

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=True,
        methods=["post"],
        url_path="novo-codigo-primeiro-acesso",
    )
    @transaction.atomic
    def novo_codigo_primeiro_acesso(self, request, pk=None):
        colaborador = self.get_object()

        try:
            codigo, registro = gerar_codigo_primeiro_acesso(
                colaborador,
                request.user,
            )
        except PrimeiroAcessoIndisponivel as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expira_em = registro.expira_em.isoformat()

        self._registrar_auditoria(
            colaborador,
            Auditoria.UPDATE,
            dados_novos={
                "codigo_primeiro_acesso_gerado": True,
                "expira_em": expira_em,
            },
        )

        return Response(
            {
                "primeiro_acesso": {
                    "codigo": codigo,
                    "expira_em": expira_em,
                }
            },
            status=status.HTTP_201_CREATED,
        )