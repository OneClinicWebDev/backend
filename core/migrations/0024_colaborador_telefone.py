from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0023_cnpj_alfanumerico_constraint"),
    ]

    operations = [
        migrations.AddField(
            model_name="colaborador",
            name="telefone",
            field=models.CharField(blank=True, default="", max_length=20),
        ),
    ]
