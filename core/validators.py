import re
from datetime import date

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError


def somente_digitos(value):
    return re.sub(r"[^0-9]", "", str(value or ""))


def _normalizar_campo(value, campo, padroes):
    valor = str(value or "").strip()

    if not valor:
        raise ValidationError(f"{campo} é obrigatório.")

    if not any(re.fullmatch(padrao, valor) for padrao in padroes):
        raise ValidationError(
            f"{campo} contém caracteres inválidos ou está em formato incorreto."
        )

    return somente_digitos(valor)


def validar_cpf(value):
    cpf = _normalizar_campo(
        value,
        "CPF",
        (
            r"[0-9]{11}",
            r"[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}",
        ),
    )

    if len(cpf) != 11 or len(set(cpf)) == 1:
        raise ValidationError(
            "CPF inválido. Informe os 11 dígitos corretamente."
        )

    soma = sum(
        int(cpf[indice]) * (10 - indice)
        for indice in range(9)
    )
    resto = soma % 11
    primeiro_digito = 0 if resto < 2 else 11 - resto

    soma = sum(
        int(cpf[indice]) * (11 - indice)
        for indice in range(9)
    ) + primeiro_digito * 2

    resto = soma % 11
    segundo_digito = 0 if resto < 2 else 11 - resto

    if cpf[-2:] != f"{primeiro_digito}{segundo_digito}":
        raise ValidationError(
            "CPF inválido. Informe os 11 dígitos corretamente."
        )

    return cpf


def validar_cnpj(value):
    bruto = str(value or "").strip().upper()

    if not bruto:
        raise ValidationError("CNPJ é obrigatório.")

    formatos = (
        r"[0-9A-Z]{14}",
        r"[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-[0-9]{2}",
    )

    if not any(re.fullmatch(formato, bruto) for formato in formatos):
        raise ValidationError(
            "CNPJ contém caracteres inválidos ou está em formato incorreto."
        )

    cnpj = re.sub(r"[./-]", "", bruto)

    if (
        not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", cnpj)
        or len(set(cnpj)) == 1
    ):
        raise ValidationError(
            "CNPJ inválido. Informe os 14 caracteres corretamente."
        )

    pesos1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    pesos2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)

    valores = [ord(caractere) - 48 for caractere in cnpj[:12]]
    resto1 = sum(v * p for v, p in zip(valores, pesos1)) % 11
    digito1 = 0 if resto1 < 2 else 11 - resto1

    resto2 = sum(
        v * p for v, p in zip(valores + [digito1], pesos2)
    ) % 11
    digito2 = 0 if resto2 < 2 else 11 - resto2

    if cnpj[-2:] != f"{digito1}{digito2}":
        raise ValidationError(
            "CNPJ inválido. Informe os 14 caracteres corretamente."
        )

    return cnpj


DDDS_VALIDOS = frozenset(
    {str(n) for n in range(11, 20)}
    | {"21", "22", "24", "27", "28", "31", "32", "33", "34", "35", "37", "38"}
    | {str(n) for n in range(41, 50)}
    | {"51", "53", "54", "55"}
    | {str(n) for n in range(61, 70)}
    | {"71", "73", "74", "75", "77", "79"}
    | {str(n) for n in range(81, 90)}
    | {str(n) for n in range(91, 100)}
)


def validar_telefone(value):
    telefone = _normalizar_campo(
        value,
        "Telefone",
        (
            r"[0-9]{10,11}",
            r"\([0-9]{2}\) ?[0-9]{4,5}-?[0-9]{4}",
            r"[0-9]{2} ?[0-9]{4,5}-?[0-9]{4}",
        ),
    )

    if len(telefone) not in (10, 11):
        raise ValidationError(
            "Telefone inválido. Informe o DDD e um número com 10 ou 11 dígitos."
        )

    ddd = telefone[:2]
    numero = telefone[2:]

    if ddd not in DDDS_VALIDOS:
        raise ValidationError("Telefone inválido. O DDD informado não existe.")

    if len(telefone) == 11 and numero[0] != "9":
        raise ValidationError(
            "Celular inválido. Depois do DDD, o número deve começar com 9."
        )

    if len(telefone) == 10 and numero[0] not in "2345":
        raise ValidationError(
            "Telefone fixo inválido. Para celular, informe 11 dígitos "
            "(DDD + 9 + número)."
        )

    if len(set(numero)) == 1:
        raise ValidationError("Telefone inválido. Informe um número real.")

    return telefone


def validar_telefone_opcional(value):
    if not str(value or "").strip():
        return ""

    return validar_telefone(value)


def validar_cep(value):
    cep = _normalizar_campo(
        value,
        "CEP",
        (
            r"[0-9]{8}",
            r"[0-9]{5}-[0-9]{3}",
        ),
    )

    if len(cep) != 8:
        raise ValidationError(
            "CEP inválido. Informe os 8 dígitos corretamente."
        )

    return cep


DATA_NASCIMENTO_MINIMA = date(1900, 1, 1)
IDADE_MINIMA_CLIENTE = 13
IDADE_MINIMA_COLABORADOR = 16
IDADE_MINIMA_ADMIN = 18

_MENSAGEM_IDADE = {
    IDADE_MINIMA_CLIENTE: "A idade mínima para clientes é 13 anos.",
    IDADE_MINIMA_COLABORADOR: (
        "A idade mínima para colaboradores é 16 anos (inclui estagiários)."
    ),
    IDADE_MINIMA_ADMIN: (
        "A idade mínima para administrar uma clínica é 18 anos."
    ),
}

_LETRA = "A-Za-zÀ-ÖØ-öø-ÿ"
_PALAVRA_NOME = rf"[{_LETRA}]+(?:['\-][{_LETRA}]+)*"


def idade_minima_do_papel(nome_do_papel):
    if str(nome_do_papel or "").strip().upper() == "ADMIN":
        return IDADE_MINIMA_ADMIN

    return IDADE_MINIMA_COLABORADOR


def _subtrair_anos(base, anos):
    try:
        return base.replace(year=base.year - anos)
    except ValueError:
        return base.replace(year=base.year - anos, day=28)


def validar_data_nascimento(value, idade_minima):
    if value is None:
        raise ValidationError("Informe a data de nascimento.")

    if value < DATA_NASCIMENTO_MINIMA:
        raise ValidationError("Informe uma data a partir de 01/01/1900.")

    if value == DATA_NASCIMENTO_MINIMA:
        raise ValidationError("Informe a data de nascimento real.")

    if value > _subtrair_anos(date.today(), idade_minima):
        raise ValidationError(
            _MENSAGEM_IDADE.get(
                idade_minima,
                f"A idade mínima é {idade_minima} anos.",
            )
        )

    return value


def validar_nome_pessoa(value):
    nome = " ".join(str(value or "").replace("’", "'").split())

    if not nome:
        raise ValidationError("O nome completo é obrigatório.")

    if len(nome) < 3 or len(nome) > 150:
        raise ValidationError("O nome deve ter de 3 a 150 caracteres.")

    if not re.fullmatch(rf"[{_LETRA}'\- ]+", nome):
        raise ValidationError(
            "O nome deve ter apenas letras, sem números ou símbolos. "
            "Apóstrofo e hífen são aceitos entre letras."
        )

    if not re.fullmatch(rf"{_PALAVRA_NOME}(?: {_PALAVRA_NOME})*", nome):
        raise ValidationError(
            "Use apóstrofo e hífen apenas entre letras, como em D'Ávila "
            "ou Ana-Maria."
        )

    palavras = [
        palavra for palavra in nome.split(" ")
        if len(re.sub(r"[^" + _LETRA + "]", "", palavra)) >= 2
    ]

    if len(palavras) < 2:
        raise ValidationError("Informe nome e sobrenome.")

    if re.search(r"(.)\1{3,}", nome, re.IGNORECASE):
        raise ValidationError(
            "O nome contém letras repetidas em excesso. Confira o que foi digitado."
        )

    return nome


def validar_texto_com_letras(value, rotulo, minimo, maximo):
    texto = " ".join(str(value or "").split())

    if not texto:
        raise ValidationError(f"{rotulo} é obrigatório.")

    if len(texto) < minimo or len(texto) > maximo:
        raise ValidationError(
            f"{rotulo} deve ter de {minimo} a {maximo} caracteres."
        )

    if re.search(r"[<>]", texto):
        raise ValidationError(f"{rotulo} contém caracteres não permitidos.")

    if not re.search(r"[^\W\d_]", texto):
        raise ValidationError(f"{rotulo} precisa conter letras.")

    if re.search(r"(.)\1{4,}", texto, re.IGNORECASE):
        raise ValidationError(
            f"{rotulo} contém caracteres repetidos em excesso."
        )

    return texto


def validar_senha_nova(value, user=None):
    senha = str(value or "")
    erros = []

    if len(senha) < 8:
        erros.append("A senha deve ter no mínimo 8 caracteres.")

    if len(senha) > 128:
        erros.append("A senha deve ter no máximo 128 caracteres.")

    if not re.search(r"[^\W\d_]", senha):
        erros.append("A senha precisa de pelo menos uma letra.")

    if not re.search(r"[0-9]", senha):
        erros.append("A senha precisa de pelo menos um número.")

    if not re.search(r"[^\w\s]|_", senha):
        erros.append(
            "A senha precisa de pelo menos um caractere especial "
            "(ex.: ! @ #)."
        )

    if not erros:
        try:
            validate_password(senha, user=user)
        except ValidationError as exc:
            erros.extend(exc.messages)

    if erros:
        raise ValidationError(erros)

    return senha


def senha_e_fraca(value):
    try:
        validar_senha_nova(value)
    except ValidationError:
        return True

    return False