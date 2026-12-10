from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from core.models import Cliente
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
            "created_at",
            "updated_at",
        ]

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
            return self.instance.usuario.cpf

        try:
            return validar_cpf(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_nome_completo(self, value):
        if self.instance is not None:
            return value

        try:
            return validar_nome_pessoa(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_data_nascimento(self, value):
        if value is None or self.instance is not None:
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

    def update(self, instance, validated_data):
        validated_data.pop("cpf", None)
        validated_data.pop("nome_completo", None)
        validated_data.pop("data_nascimento", None)
        return super().update(instance, validated_data)