from django.db import IntegrityError, transaction
from django.utils import timezone

from rest_framework import serializers, viewsets

from core.categorias import normalizar_nome_categoria
from core.models import Auditoria, Categoria, ModeloPacote, Servico
from .base import ClinicaContextMixin
from .permissions import IsAdminOrSecretario


MENSAGEM_CATEGORIA_DUPLICADA = "Já existe uma categoria com este nome."


class CategoriaSerializer(serializers.ModelSerializer):
    nome = serializers.CharField()

    class Meta:
        model = Categoria
        fields = ["id", "nome", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_nome(self, value):
        nome = normalizar_nome_categoria(value)

        if not 2 <= len(nome) <= 100:
            raise serializers.ValidationError(
                "A categoria deve ter entre 2 e 100 caracteres."
            )

        clinica = self.context["request"].clinica
        existentes = Categoria.objects.filter(
            clinica=clinica,
            nome__iexact=nome,
        )

        if self.instance is not None:
            existentes = existentes.exclude(pk=self.instance.pk)

        if existentes.exists():
            raise serializers.ValidationError(MENSAGEM_CATEGORIA_DUPLICADA)

        return nome


class CategoriaViewSet(ClinicaContextMixin, viewsets.ModelViewSet):
    serializer_class = CategoriaSerializer
    permission_classes = [IsAdminOrSecretario]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return Categoria.objects.filter(
            clinica=self.get_clinica()
        ).select_related("clinica")

    def _salvar(self, serializer, **extras):
        try:
            with transaction.atomic():
                return serializer.save(**extras)
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"nome": [MENSAGEM_CATEGORIA_DUPLICADA]}
            ) from exc

    def _registrar_auditoria(
        self,
        categoria,
        acao,
        dados_anteriores=None,
        dados_novos=None,
    ):
        ip = self.request.META.get("REMOTE_ADDR")
        if ip and "," in ip:
            ip = ip.split(",")[0].strip()

        Auditoria.objects.create(
            usuario=self.request.user,
            clinica=categoria.clinica,
            acao=acao,
            entidade="Categoria",
            objeto_id=str(categoria.pk),
            dados_anteriores=dados_anteriores,
            dados_novos=dados_novos,
            origem="USUARIO",
            ip=ip or None,
            user_agent=self.request.META.get("HTTP_USER_AGENT", ""),
        )

    @transaction.atomic
    def perform_create(self, serializer):
        categoria = self._salvar(serializer, clinica=self.get_clinica())

        self._registrar_auditoria(
            categoria,
            Auditoria.CREATE,
            dados_novos={"nome": categoria.nome},
        )

    @transaction.atomic
    def perform_update(self, serializer):
        clinica = self.get_clinica()
        nome_anterior = (
            Categoria.objects.select_for_update()
            .values_list("nome", flat=True)
            .get(pk=serializer.instance.pk, clinica=clinica)
        )

        categoria = self._salvar(serializer)

        if categoria.nome == nome_anterior:
            return

        totais = {}
        for chave, modelo in (
            ("procedimentos", Servico),
            ("pacotes", ModeloPacote),
        ):
            totais[chave] = modelo.objects.filter(
                clinica=clinica,
                categoria__iexact=nome_anterior,
            ).update(categoria=categoria.nome, updated_at=timezone.now())

        self._registrar_auditoria(
            categoria,
            Auditoria.UPDATE,
            dados_anteriores={"nome": nome_anterior},
            dados_novos={"nome": categoria.nome, "itens_atualizados": totais},
        )