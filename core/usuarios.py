from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError

from core.models import Usuario
from core.validators import validar_cpf

DATA_NASCIMENTO_PADRAO = date(1900, 1, 1)


def normalizar_nome(nome):
    return " ".join(str(nome or "").split())


def normalizar_cpf(valor):
    try:
        return validar_cpf(valor)
    except DjangoValidationError as exc:
        raise ValidationError({"cpf": exc.messages}) from exc


def obter_ou_criar_usuario(cpf, nome, data_nascimento=None):
    cpf = normalizar_cpf(cpf)
    usuario = Usuario.objects.filter(cpf=cpf).first()

    if usuario is not None:
        return usuario

    nome = normalizar_nome(nome)

    if not nome:
        raise ValidationError({
            "nome_completo": "O nome completo é obrigatório."
        })

    return Usuario.objects.create_user(
        cpf=cpf,
        nome_completo=nome,
        data_nascimento=data_nascimento or DATA_NASCIMENTO_PADRAO,
        password=None,
    )