from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Product, Task
from .natural import next_occurrence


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


def schedule_next(task):
    """After completing a repeating task, create its next occurrence. Call once per completion."""
    if task.state != Task.State.DONE or not task.repeat or task.frozen_product_id:
        return None
    zone = ZoneInfo(settings.HOUSEHOLD_TIME_ZONE)
    now = timezone.now().astimezone(zone).replace(tzinfo=None)
    # Repeat on local wall-clock time so a 9:00 reminder stays at 9:00 across DST changes.
    base = (task.remind_at.astimezone(zone).replace(tzinfo=None) if task.remind_at
            else now.replace(hour=9, minute=0, second=0, microsecond=0))
    following = next_occurrence(base, task.repeat, after=now)
    if following is None:
        return None
    return Task.objects.create(family=task.family, title=task.title, notes=task.notes, repeat=task.repeat,
                               assignee=task.assignee, remind_at=following.replace(tzinfo=zone))
