import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0023_payday_periods"),
    ]

    operations = [
        migrations.AddField("family", "accounts_enabled", models.BooleanField(default=False)),
        migrations.CreateModel(
            name="MoneyAccount",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60)),
                ("balance_start", models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ("start_at", models.DateTimeField(auto_now_add=True)),
                ("active", models.BooleanField(default=True)),
                ("family", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="core.family")),
                ("owner", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                            to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["name", "pk"]},
        ),
        migrations.AddField("expense", "account", models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="expenses",
            to="core.moneyaccount")),
        migrations.AddField("income", "account", models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="incomes",
            to="core.moneyaccount")),
    ]
