"""Qué productos toca reponer según la tendencia de compras de la familia."""
from django.utils import timezone

from .models import PriceRecord, Product
from .rhythm_rules import due


def due_products(family, today=None):
    """{producto: {"every", "since"}} de los que ya toca comprar o comprobar."""
    today = today or timezone.localdate()
    days = {}
    for product, day in PriceRecord.objects.filter(family=family).values_list("product_id", "day"):
        days.setdefault(product, []).append(day)
    checked = dict(Product.objects.filter(family=family, pk__in=days).values_list("pk", "checked_on"))
    result = {}
    for product, seen in days.items():
        found = due(seen, today, checked.get(product))
        if found:
            result[product] = found
    return result
