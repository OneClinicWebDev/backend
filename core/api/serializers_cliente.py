from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from core.models import Cliente, Role, Usuario
from .identidade import motivo_identidade_bloqueada
from core.usuarios import DATA_NASCIMENTO_PADRAO
from core.validators import (
    IDADE_MINIMA_CLIENTE,
    validar_cep,
    validar_cpf,
    validar_data_nascimento,
    validar_nome_pessoa,
    validar_telefone,
)

UFS = (
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
)

CAMPOS_OBRIGATORIOS = (
    ("telefone", "Telefone"),
    ("data_nascimento", "Data de nascimento"),
    ("cep", "CEP"),
    ("logradouro", "Logradouro"),
    ("numero_endereco", "Número"),
    ("bairro", "Bairro"),
    ("cidade", "Cidade"),
    ("uf", "UF"),
)

CAMPOS_TEXTO = (
    "logradouro",
    "numero_endereco",
    "complemento",
    "bairro",
    "cidade",
)


def _texto(valor):
    return " ".join(str(valor or "").split())


def calcular_pendencias(cliente):
    pendencias = []

    for campo, rotulo in CAMPOS_OBRIGATORIOS:
        if campo == "data_nascimento":
            valor = cliente.usuario.data_nascimento
            ausente = valor is None or valor == DATA_NASCIMENTO_PADRAO
        else:
            ausente = not str(getattr(cliente, campo, "") or "").strip()

        if ausente:
            pendencias.append(rotulo)

    return pendencias


class ClienteSerializer(serializers.ModelSerializer):
    usuario_nome = serializers.CharField(
        source="usuario.nome_completo",
        read_only=True,
    )
    usuario_cpf = serializers.SerializerMethodField()
    cpf = serializers.CharField(write_only=True, required=False, max_length=14)
    nome_completo = serializers.CharField(
        write_only=True,
        required=False,
        max_length=300,
    )
    data_nascimento = serializers.DateField(
        write_only=True,
        required=False,
        allow_null=True,
    )
    email = serializers.EmailField(
        required=False,
        allow_blank=True,
        max_length=254,
    )
    cadastro_completo = serializers.SerializerMethodField()
    pendencias = serializers.SerializerMethodField()
    identidade_editavel = serializers.SerializerMethodField()
    cpf_editavel = serializers.SerializerMethodField()
    identidade_motivo = serializers.SerializerMethodField()

    class Meta:
        model = Cliente
        fields = [
            "id",
            "usuario",
            "usuario_nome",
            "usuario_cpf",
            "clinica",
            "telefone",
            "email",
            "cep",
            "logradouro",
            "numero_endereco",
            "complemento",
            "bairro",
            "cidade",
            "uf",
            "status_cadastro",
            "cpf",
            "nome_completo",
            "data_nascimento",
            "cadastro_completo",
            "pendencias",
            "identidade_editavel",
            "cpf_editavel",
            "identidade_motivo",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "usuario",
            "usuario_nome",
            "usuario_cpf",
            "clinica",
            "cadastro_completo",
            "pendencias",
            "identidade_editavel",
            "cpf_editavel",
            "identidade_motivo",
            "created_at",
            "updated_at",
        ]

    def _eh_admin(self):
        request = self.context.get("request")
        colaborador = getattr(request, "colaborador", None)
        return bool(colaborador and colaborador.role.nome == Role.ADMIN)

    def get_identidade_motivo(self, obj):
        return motivo_identidade_bloqueada(obj)

    def get_identidade_editavel(self, obj):
        return not motivo_identidade_bloqueada(obj)

    def get_cpf_editavel(self, obj):
        return self._eh_admin() and not motivo_identidade_bloqueada(obj)

    def get_usuario_cpf(self, obj):
        cpf = getattr(obj.usuario, "cpf", None)
        if cpf and len(cpf) == 11:
            return f"***.{cpf[3:6]}.{cpf[6:9]}-**"
        return cpf

    def get_pendencias(self, obj):
        return calcular_pendencias(obj)

    def get_cadastro_completo(self, obj):
        return not calcular_pendencias(obj)

    def to_representation(self, instance):
        dados = super().to_representation(instance)
        nascimento = instance.usuario.data_nascimento
        dados["data_nascimento"] = (
            None
            if nascimento is None or nascimento == DATA_NASCIMENTO_PADRAO
            else nascimento.isoformat()
        )
        return dados

    def validate_cpf(self, value):
        if self.instance is not None:
            atual = self.instance.usuario.cpf

            if "*" in str(value) or str(value).strip() == "":
                return atual

            if "".join(filter(str.isdigit, str(value))) == atual:
                return atual

        try:
            return validar_cpf(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_nome_completo(self, value):
        if self.instance is not None:
            atual = self.instance.usuario.nome_completo

            if " ".join(str(value or "").split()) == atual:
                return atual

        try:
            return validar_nome_pessoa(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_data_nascimento(self, value):
        if value is None:
            return value

        if self.instance is not None and value == self.instance.usuario.data_nascimento:
            return value

        try:
            return validar_data_nascimento(value, IDADE_MINIMA_CLIENTE)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_telefone(self, value):
        try:
            return validar_telefone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_email(self, value):
        return str(value or "").strip().lower()

    def validate_cep(self, value):
        if not value or not value.strip():
            return ""

        try:
            return validar_cep(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_uf(self, value):
        uf = str(value or "").strip().upper()

        if uf and uf not in UFS:
            raise serializers.ValidationError("Informe uma UF válida.")

        return uf

    def validate(self, attrs):
        for campo in CAMPOS_TEXTO:
            if campo in attrs:
                attrs[campo] = _texto(attrs[campo])

        return attrs

    def _aplicar_identidade(self, instance, cpf, nome, nascimento):
        usuario = instance.usuario
        mudancas = {}

        if cpf is not None and cpf != usuario.cpf:
            mudancas["cpf"] = cpf

        if nome is not None and nome != usuario.nome_completo:
            mudancas["nome_completo"] = nome

        if (
            nascimento is not None
            and nascimento != usuario.data_nascimento
            and not (
                nascimento == DATA_NASCIMENTO_PADRAO
                and usuario.data_nascimento == DATA_NASCIMENTO_PADRAO
            )
        ):
            mudancas["data_nascimento"] = nascimento

        if not mudancas:
            return

        motivo = motivo_identidade_bloqueada(instance)

        if motivo:
            raise serializers.ValidationError(
                {campo: motivo for campo in mudancas}
            )

        if "cpf" in mudancas:
            if not self._eh_admin():
                raise serializers.ValidationError({
                    "cpf": "Somente administradores podem corrigir o CPF."
                })

            if Usuario.objects.filter(cpf=mudancas["cpf"]).exclude(
                pk=usuario.pk
            ).exists():
                raise serializers.ValidationError({
                    "cpf": "Já existe uma pessoa cadastrada com este CPF."
                })

        if "data_nascimento" in mudancas:
            try:
                validar_data_nascimento(
                    mudancas["data_nascimento"],
                    IDADE_MINIMA_CLIENTE,
                )
            except DjangoValidationError as exc:
                raise serializers.ValidationError({
                    "data_nascimento": exc.messages
                }) from exc

        for campo, valor in mudancas.items():
            setattr(usuario, campo, valor)

        usuario.save(update_fields=[*mudancas.keys(), "updated_at"])

    def update(self, instance, validated_data):
        cpf = validated_data.pop("cpf", None)
        nome = validated_data.pop("nome_completo", None)
        nascimento = validated_data.pop("data_nascimento", None)

        with transaction.atomic():
            self._aplicar_identidade(instance, cpf, nome, nascimento)
            return super().update(instance, validated_data)
