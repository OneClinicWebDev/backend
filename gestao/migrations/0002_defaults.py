from django.db import migrations


def criar(apps, schema_editor):
    from gestao.padroes import FORMAS, CATEGORIAS

    Clinica = apps.get_model("core", "Clinica")
    Conta = apps.get_model("gestao", "ContaFinanceira")
    Forma = apps.get_model("gestao", "FormaPagamento")
    Categoria = apps.get_model("gestao", "CategoriaFinanceira")

    for clinica in Clinica.objects.all():
        Conta.objects.get_or_create(clinica=clinica, nome="Caixa", defaults={"tipo": "CAIXA"})

        for nome, tipo, taxa, prazo, parcelas in FORMAS:
            Forma.objects.get_or_create(
                clinica=clinica,
                nome=nome,
                defaults={
                    "tipo": tipo,
                    "taxa_percentual": taxa,
                    "prazo_recebimento_dias": prazo,
                    "max_parcelas": parcelas,
                },
            )

        for nome, tipo in CATEGORIAS:
            Categoria.objects.get_or_create(clinica=clinica, nome=nome, tipo=tipo)


class Migration(migrations.Migration):
    dependencies = [("gestao", "0001_estrutura_inicial")]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
