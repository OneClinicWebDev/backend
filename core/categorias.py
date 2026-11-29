from django.db import IntegrityError, transaction

from core.models import Categoria


def normalizar_nome_categoria(nome):
    return " ".join(str(nome or "").split())


def obter_ou_criar_categoria(clinica, nome):
    nome = normalizar_nome_categoria(nome)

    if not nome:
        return ""

    existentes = Categoria.objects.filter(clinica=clinica, nome__iexact=nome)
    categoria = existentes.first()

    if categoria is None:
        try:
            with transaction.atomic():
                categoria = Categoria.objects.create(
                    clinica=clinica,
                    nome=nome,
                )
        except IntegrityError:
            categoria = existentes.get()

    return categoria.nome