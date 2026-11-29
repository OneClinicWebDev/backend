from collections import Counter, defaultdict

from django.db import migrations


def normalizar(nome):
    return " ".join(str(nome or "").split())


def importar_categorias(apps, schema_editor):
    db = schema_editor.connection.alias
    Categoria = apps.get_model("core", "Categoria")
    modelos = [
        apps.get_model("core", "Servico"),
        apps.get_model("core", "ModeloPacote"),
    ]

    grupos = defaultdict(Counter)
    originais = defaultdict(set)

    for modelo in modelos:
        linhas = (
            modelo.objects.using(db)
            .order_by("pk")
            .values_list("clinica_id", "categoria")
        )

        for clinica_id, original in linhas.iterator():
            nome = normalizar(original)

            if not nome:
                continue

            chave = (clinica_id, nome.lower())
            grupos[chave][nome] += 1
            originais[chave].add(original)

    for chave, grafias in grupos.items():
        clinica_id = chave[0]
        oficial = min(grafias, key=lambda g: (-grafias[g], g))

        existente = (
            Categoria.objects.using(db)
            .filter(clinica_id=clinica_id, nome__iexact=oficial)
            .first()
        )

        if existente is None:
            Categoria.objects.using(db).create(
                clinica_id=clinica_id,
                nome=oficial,
            )
        else:
            oficial = existente.nome

        divergentes = [texto for texto in originais[chave] if texto != oficial]

        if divergentes:
            for modelo in modelos:
                modelo.objects.using(db).filter(
                    clinica_id=clinica_id,
                    categoria__in=divergentes,
                ).update(categoria=oficial)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0019_categoria"),
    ]

    operations = [
        migrations.RunPython(importar_categorias, migrations.RunPython.noop),
    ]