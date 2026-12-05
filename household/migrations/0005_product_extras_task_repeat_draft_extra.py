from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("household", "0004_saveprompt_saveditem_readerdevice_and_more"),
    ]

    operations = [
        migrations.AddField(model_name="product", name="min_stock",
                            field=models.PositiveIntegerField(default=0)),
        migrations.AddField(model_name="product", name="expires_on",
                            field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="product", name="aisle",
                            field=models.CharField(blank=True, max_length=40)),
        migrations.AddField(model_name="task", name="notes",
                            field=models.TextField(blank=True, max_length=1000)),
        migrations.AddField(model_name="task", name="repeat",
                            field=models.CharField(blank=True, choices=[
                                ("", "No se repite"), ("daily", "Cada día"), ("weekly", "Cada semana"),
                                ("monthly", "Cada mes"), ("yearly", "Cada año")], default="", max_length=8)),
        migrations.AddField(model_name="shoppingdraft", name="extra",
                            field=models.JSONField(blank=True, default=list)),
    ]
