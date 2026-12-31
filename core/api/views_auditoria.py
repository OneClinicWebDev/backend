from datetime import datetime, time, timedelta

from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination

from core.models import Auditoria

from .base import ClinicaContextMixin
from .permissions import IsAdmin


class PaginaAuditoria(PageNumberPagination):
    page_size = 50
    page_size_query_param = "tamanho"
    max_page_size = 200


class AuditoriaSerializer(serializers.ModelSerializer):
    usuario_nome = serializers.SerializerMethodField()

    class Meta:
        model = Auditoria
        fields = [
            "id",
            "data_hora",
            "acao",
            "entidade",
            "objeto_id",
            "usuario",
            "usuario_nome",
            "origem",
            "ip",
            "user_agent",
            "dados_anteriores",
            "dados_novos",
        ]
        read_only_fields = fields

    def get_usuario_nome(self, obj):
        return obj.usuario.nome_completo if obj.usuario_id else None


def _data(valor, rotulo):
    try:
        return datetime.strptime(valor, "%Y-%m-%d").date()
    except ValueError:
        raise ValidationError(f"{rotulo} inválida. Use o formato AAAA-MM-DD.")


class AuditoriaViewSet(ClinicaContextMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AuditoriaSerializer
    permission_classes = [IsAdmin]
    pagination_class = PaginaAuditoria

    def get_queryset(self):
        queryset = Auditoria.objects.filter(clinica=self.get_clinica()).select_related(
            "usuario"
        )
        parametros = self.request.query_params

        if self.action != "list":
            return queryset

        entidade = parametros.get("entidade", "").strip()[:50]
        if entidade:
            queryset = queryset.filter(entidade__iexact=entidade)

        acao = parametros.get("acao", "").strip().upper()
        if acao:
            if acao not in dict(Auditoria.ACAO_CHOICES):
                raise ValidationError("Ação desconhecida.")
            queryset = queryset.filter(acao=acao)

        objeto = parametros.get("objeto", "").strip()[:255]
        if objeto:
            queryset = queryset.filter(objeto_id=objeto)

        usuario = parametros.get("usuario", "").strip()
        if usuario:
            try:
                queryset = queryset.filter(usuario_id=usuario)
            except (ValueError, TypeError, Exception):
                raise ValidationError("Usuário inválido.")

        origem = parametros.get("origem", "").strip().upper()
        if origem in ("USUARIO", "SISTEMA"):
            queryset = queryset.filter(origem=origem)

        fuso = timezone.get_current_timezone()
        de = parametros.get("de", "").strip()
        ate = parametros.get("ate", "").strip()
        inicio = _data(de, "A data inicial") if de else None
        fim = _data(ate, "A data final") if ate else None

        if inicio and fim and fim < inicio:
            raise ValidationError("A data final não pode ser anterior à inicial.")

        if inicio:
            queryset = queryset.filter(
                data_hora__gte=timezone.make_aware(datetime.combine(inicio, time.min), fuso)
            )
        if fim:
            queryset = queryset.filter(
                data_hora__lt=timezone.make_aware(
                    datetime.combine(fim + timedelta(days=1), time.min), fuso
                )
            )

        return queryset.order_by("-data_hora", "-pk")
