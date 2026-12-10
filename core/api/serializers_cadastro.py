from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from core.models import Clinica
from core.validators import (
    validar_cpf,
    validar_cnpj,
    validar_data_nascimento,
    validar_nome_pessoa,
    validar_telefone,
    validar_texto_com_letras,
    IDADE_MINIMA_ADMIN,
)


class CadastroClinicaSerializer(serializers.Serializer):
    cpf = serializers.CharField(max_length=14, trim_whitespace=True)
    nome_completo = serializers.CharField(max_length=300)
    data_nascimento = serializers.DateField()
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
    )
    confirmar_senha = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
        required=False,
    )
    cnpj = serializers.CharField(max_length=18, trim_whitespace=True)
    razao_social = serializers.CharField(max_length=300)
    nome_fantasia = serializers.CharField(max_length=300)
    telefone = serializers.CharField(max_length=20, trim_whitespace=True)
    profissionais_podem_editar_agenda = serializers.BooleanField(
        default=False
    )

    def validate_cpf(self, value):
        try:
            return validar_cpf(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_cnpj(self, value):
        try:
            cnpj = validar_cnpj(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

        if Clinica.objects.filter(cnpj=cnpj).exists():
            raise serializers.ValidationError(
                "Já existe uma clínica cadastrada com este CNPJ."
            )

        return cnpj

    def validate_telefone(self, value):
        try:
            return validar_telefone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_nome_completo(self, value):
        try:
            return validar_nome_pessoa(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_razao_social(self, value):
        try:
            return validar_texto_com_letras(value, "A razão social", 3, 150)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_nome_fantasia(self, value):
        try:
            return validar_texto_com_letras(value, "O nome fantasia", 2, 100)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_data_nascimento(self, value):
        try:
            return validar_data_nascimento(value, IDADE_MINIMA_ADMIN)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate(self, attrs):
        confirmacao = attrs.pop("confirmar_senha", None)

        if confirmacao is not None and confirmacao != attrs["password"]:
            raise serializers.ValidationError({
                "confirmar_senha": "As senhas não são iguais."
            })

        return attrs