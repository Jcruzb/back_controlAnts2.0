from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Product, Task


def transfer_if_completed(task):
    """Call inside the task transaction, with the family and task locked."""
    if task.state != Task.State.DONE or not task.frozen_product_id or task.transferred_at:
        return
    frozen = Product.objects.select_for_update().get(pk=task.frozen_product_id, family=task.family)
    if frozen.location != Product.Location.FREEZER or frozen.stock < task.portions:
        raise ValidationError("Ya no quedan esas unidades en el congelador.")
    fridge = Product.objects.select_for_update().filter(
        family=task.family, location=Product.Location.FRIDGE, name__iexact=frozen.name).first()
    if fridge is None:
        fridge = Product(family=task.family, location=Product.Location.FRIDGE, name=frozen.name, unit=frozen.unit)
    if fridge.unit != frozen.unit or fridge.stock + task.portions > 1000000:
        raise ValidationError("Comprueba la unidad y la cantidad del producto en la nevera.")
    fridge.stock += task.portions
    fridge.version += 1
    fridge.save()
    frozen.stock -= task.portions
    frozen.version += 1
    frozen.save(update_fields=["stock", "version"])
    task.transferred_at = timezone.now()
    task.save(update_fields=["transferred_at"])
