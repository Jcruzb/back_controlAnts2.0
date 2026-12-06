from django.db import migrations

from household.section_rules import section_for


def fill(apps, schema_editor):
    """Sección del súper solo donde `aisle` está vacío. Lo puesto a mano no se toca.

    Lo que la regla no reconoce («Otros») se deja vacío, para poder clasificarlo más adelante.
    """
    Product = apps.get_model("household", "Product")
    sections = {}
    for pk, name in Product.objects.filter(aisle="").values_list("pk", "name").iterator():
        section = section_for(name)
        if section != "Otros":
            sections.setdefault(section, []).append(pk)
    for section, ids in sections.items():
        for start in range(0, len(ids), 500):
            Product.objects.filter(pk__in=ids[start:start + 500], aisle="").update(aisle=section)


class Migration(migrations.Migration):
    dependencies = [("household", "0008_rhythm_notices")]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
