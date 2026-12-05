import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0023_payday_periods"), ("household", "0006_receipts")]

    operations = [
        migrations.CreateModel(
            name="PriceRecord",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("store", models.CharField(max_length=40)),
                ("day", models.DateField()),
                ("price", models.DecimalField(decimal_places=2, max_digits=8)),
                ("per_kilo", models.BooleanField(default=False)),
                ("kilos", models.DecimalField(blank=True, decimal_places=3, max_digits=7, null=True)),
                ("family", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="core.family")),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="prices",
                                              to="household.product")),
                ("purchase", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                               to="household.purchase")),
            ],
            options={"ordering": ["-day", "-pk"]},
        ),
        migrations.AddIndex(
            model_name="pricerecord",
            index=models.Index(fields=["family", "product", "-day"], name="household_price_recent"),
        ),
    ]
