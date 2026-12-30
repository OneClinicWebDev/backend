from django.db.models import Exists, OuterRef

from core.models import Cliente, Colaborador

MOTIVO_COM_SENHA = (
    "Nome, CPF e data de nascimento desta pessoa só podem ser alterados "
    "por ela mesma, no próprio perfil."
)
MOTIVO_OUTRA_CLINICA = (
    "Esta pessoa também está vinculada a outra clínica. Os dados de "
    "identidade são compartilhados e não podem ser alterados por esta clínica."
)


def anotar_identidade(queryset):
    return queryset.annotate(
        _outro_cliente=Exists(
            Cliente.objects.filter(usuario_id=OuterRef("usuario_id")).exclude(
                clinica_id=OuterRef("clinica_id")
            )
        ),
        _outro_colaborador=Exists(
            Colaborador.objects.filter(usuario_id=OuterRef("usuario_id")).exclude(
                clinica_id=OuterRef("clinica_id")
            )
        ),
    )


def possui_vinculo_em_outra_clinica(cliente):
    if hasattr(cliente, "_outro_cliente"):
        return bool(cliente._outro_cliente or cliente._outro_colaborador)

    return (
        Cliente.objects.filter(usuario_id=cliente.usuario_id)
        .exclude(clinica_id=cliente.clinica_id)
        .exists()
        or Colaborador.objects.filter(usuario_id=cliente.usuario_id)
        .exclude(clinica_id=cliente.clinica_id)
        .exists()
    )


def motivo_identidade_bloqueada(cliente):
    if cliente.usuario.has_usable_password():
        return MOTIVO_COM_SENHA

    if possui_vinculo_em_outra_clinica(cliente):
        return MOTIVO_OUTRA_CLINICA

    return ""
