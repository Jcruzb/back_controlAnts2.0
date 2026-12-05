from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0022_expense_financing_conversion")]

    operations = [
        migrations.AddField("family", "period_mode", models.CharField(
            choices=[("calendar", "Día 1"), ("payday", "Primera nómina")], default="calendar", max_length=10)),
        migrations.AddField("family", "payday_hint", models.PositiveSmallIntegerField(default=25)),
        migrations.AddField("family", "payday_since_year", models.IntegerField(blank=True, null=True)),
        migrations.AddField("family", "payday_since_month", models.IntegerField(blank=True, null=True)),
        migrations.AddField("month", "starts_on", models.DateField(blank=True, null=True)),
        migrations.AddField("incomeplan", "opens_period", models.BooleanField(default=False)),
    ]
