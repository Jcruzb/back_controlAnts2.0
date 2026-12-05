import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0022_expense_financing_conversion"),
        ("household", "0005_product_extras_task_repeat_draft_extra"),
    ]

    operations = [
        migrations.AddField(model_name="product", name="last_price",
                            field=models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True)),
        migrations.AddField(model_name="product", name="last_store",
                            field=models.CharField(blank=True, max_length=40)),
        migrations.AddField(model_name="product", name="last_bought",
                            field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="purchase", name="fingerprint",
                            field=models.CharField(blank=True, db_index=True, max_length=80)),
        migrations.CreateModel(
            name="ReceiptAlias",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("store", models.CharField(max_length=40)),
                ("text", models.CharField(max_length=120)),
                ("family", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="core.family")),
                ("product", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                              to="household.product")),
            ],
        ),
        migrations.AddConstraint(
            model_name="receiptalias",
            constraint=models.UniqueConstraint(fields=("family", "store", "text"), name="household_receipt_alias"),
        ),
        migrations.CreateModel(
            name="ReceiptScan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("digest", models.CharField(db_index=True, max_length=64)),
                ("source", models.CharField(max_length=8)),
                ("data", models.JSONField()),
                ("key", models.UUIDField()),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            to=settings.AUTH_USER_MODEL)),
                ("family", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="core.family")),
                ("purchase", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                               to="household.purchase")),
            ],
        ),
    ]
