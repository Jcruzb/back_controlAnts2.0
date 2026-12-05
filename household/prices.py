"""Historial de precios de los tickets: dónde sale más barato cada producto y qué ha subido."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from .models import PriceRecord

NOTICEABLE = Decimal("5")  # % mínimo para avisar de un cambio de precio


def line_price(line, quantity):
    """(precio, por_kilo, kilos) de una línea de ticket, o None si no hay importe."""
    if line["amount"] <= 0:
        return None
    if line.get("per_kg"):
        return Decimal(line["per_kg"]) / 100, True, Decimal(str(line.get("kg") or 0)).quantize(Decimal("0.001"))
    return (Decimal(line["amount"]) / 100 / quantity).quantize(Decimal("0.01")), False, None


def summary(family, months=12):
    """{producto: {"stores": [{store, price, day, per_kilo}], "change": % o None}}.

    Por tienda, el último precio. "change" compara las dos últimas compras en la misma
    tienda del precio más reciente, y solo se informa si el cambio es apreciable.
    """
    since = timezone.localdate() - timedelta(days=31 * months)
    by_product = {}
    for row in PriceRecord.objects.filter(family=family, day__gte=since).order_by("-day", "-pk"):
        by_product.setdefault(row.product_id, []).append(row)
    result = {}
    for product, rows in by_product.items():
        latest, stores = rows[0], {}
        for row in rows:
            if row.per_kilo == latest.per_kilo:
                stores.setdefault(row.store, row)
        previous = next((row for row in rows[1:] if row.store == latest.store and row.per_kilo == latest.per_kilo
                         and row.day < latest.day), None)
        change = None
        if previous and previous.price > 0:
            percent = ((latest.price - previous.price) / previous.price * 100).quantize(Decimal("1"))
            change = int(percent) if abs(percent) >= NOTICEABLE else None
        result[product] = {
            "stores": [{"store": row.store, "price": str(row.price), "day": row.day.isoformat(),
                        "per_kilo": row.per_kilo}
                       for row in sorted(stores.values(), key=lambda row: row.price)][:4],
            "change": change,
        }
    return result
