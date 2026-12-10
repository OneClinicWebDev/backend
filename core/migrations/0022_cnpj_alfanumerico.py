from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0021_cliente_cadastro_completo"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql='ALTER TABLE "clinicas" DROP CONSTRAINT IF EXISTS "chk_cnpj_format";',
                    reverse_sql=migrations.RunSQL.noop,
                ),
            ],
            state_operations=[
                migrations.RemoveConstraint(
                    model_name="clinica",
                    name="chk_cnpj_format",
                ),
            ],
        ),
    ]