from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth import authenticate
from rest_framework import serializers

from core.models import Colaborador, Role, Usuario
from core.validators import (
    IDADE_MINIMA_ADMIN,
    IDADE_MINIMA_COLABORADOR,
    validar_cpf,
    validar_data_nascimento,
    validar_nome_pessoa,
    validar_senha_nova,
    validar_telefone_opcional,
)


class LoginSerializer(serializers.Serializer):
    cpf = serializers.CharField(
        max_length=14,
        trim_whitespace=True,
    )
    password = serializers.CharField(
        trim_whitespace=False,
        write_only=True,
        max_length=128,
    )

    def validate(self, data):
        try:
            cpf = validar_cpf(data["cpf"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                "Credenciais inválidas ou usuário inativo."
            ) from exc

        user = authenticate(
            username=cpf,
            password=data["password"],
        )

        if not user:
            raise serializers.ValidationError(
                "Credenciais inválidas ou usuário inativo."
            )

        data["cpf"] = cpf
        data["user"] = user

        return data


class PerfilSerializer(serializers.ModelSerializer):
    class Meta:
        model = Usuario
        fields = [
            "id",
            "cpf",
            "nome_completo",
            "data_nascimento",
            "telefone",
        ]
        read_only_fields = ["id", "cpf"]

    def validate_nome_completo(self, value):
        try:
            return validar_nome_pessoa(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_data_nascimento(self, value):
        eh_admin = (
            self.instance is not None
            and Colaborador.objects.filter(
                usuario=self.instance,
                ativo=True,
                role__nome=Role.ADMIN,
            ).exists()
        )
        minimo = IDADE_MINIMA_ADMIN if eh_admin else IDADE_MINIMA_COLABORADOR

        try:
            return validar_data_nascimento(value, minimo)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_telefone(self, value):
        try:
            return validar_telefone_opcional(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc


class AlterarSenhaSerializer(serializers.Serializer):
    senha_atual = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
    )
    nova_senha = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
    )

    def validate_senha_atual(self, value):
        user = self.context["request"].user

        if not user.check_password(value):
            raise serializers.ValidationError("A senha atual está incorreta.")

        return value

    def validate(self, attrs):
        user = self.context["request"].user

        if attrs["senha_atual"] == attrs["nova_senha"]:
            raise serializers.ValidationError({
                "nova_senha": "A nova senha deve ser diferente da atual."
            })

        try:
            validar_senha_nova(attrs["nova_senha"], user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "nova_senha": list(exc.messages)
            }) from exc

        return attrs