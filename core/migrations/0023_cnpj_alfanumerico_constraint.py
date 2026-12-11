from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0022_cnpj_alfanumerico"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="clinica",
            constraint=models.CheckConstraint(
                condition=models.Q(("cnpj__regex", "^[0-9A-Z]{12}[0-9]{2}$")),
                name="chk_cnpj_format",
            ),
        ),
    ]