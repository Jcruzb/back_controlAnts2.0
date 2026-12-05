import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("household", "0007_price_records")]

    operations = [
        migrations.AddField("product", "checked_on", models.DateField(blank=True, null=True)),
        migrations.CreateModel(
            name="Notice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=20)),
                ("key", models.CharField(max_length=40)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              to="household.telegramaccount")),
                ("family", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="core.family")),
            ],
        ),
        migrations.AddConstraint(
            model_name="notice",
            constraint=models.UniqueConstraint(fields=("account", "kind", "key"), name="household_notice_once"),
        ),
    ]
