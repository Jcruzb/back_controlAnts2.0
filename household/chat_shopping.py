from datetime import timedelta
from uuid import uuid4

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Product, ShoppingDraft
from .shopping import checkout


def propose_many(user, family, items):
    """items: [(quantity or None, name)]. Without a quantity, what the list asks for (or one)."""
    lines, unknown = [], []
    for quantity, name in items:
        products = list(Product.objects.filter(family=family, name__iexact=name)[:2])
        if len(products) != 1:
            unknown.append(name)
            continue
        product = products[0]
        if any(product.pk == row[0].pk for row in lines):
            raise ValidationError(f"{product.name} aparece dos veces.")
        lines.append((product, quantity or product.wanted or 1))
    if unknown:
        raise ValidationError("Selecciona o crea el producto y su ubicación en Hogar: " + ", ".join(unknown))
    ShoppingDraft.objects.filter(actor=user, expires__lte=timezone.now()).delete()
    (product, quantity), rest = lines[0], lines[1:]
    draft = ShoppingDraft.objects.create(
        actor=user, family=family, product=product, version=product.version, quantity=quantity, key=uuid4(),
        expires=timezone.now() + timedelta(minutes=15),
        extra=[{"product": p.pk, "quantity": q, "version": p.version} for p, q in rest])
    summary = ", ".join(f"{q} {p.unit} de {p.name}" for p, q in lines)
    return (f"Añadir {summary} al inventario. "
            f"Solo inventario, sin registrar gasto. Para aceptar: Confirmar compra {draft.pk}")


def propose(user, family, name, quantity):
    return propose_many(user, family, [(quantity, name)])


def confirm(user, family, draft_id):
    draft = get_object_or_404(ShoppingDraft, pk=draft_id, family=family, actor=user, expires__gt=timezone.now())
    receipt, _ = checkout(user, family, {"key": draft.key, "lines": [
        {"product": draft.product_id, "quantity": draft.quantity, "version": draft.version},
        *[{"product": row["product"], "quantity": row["quantity"], "version": row["version"]} for row in draft.extra]]})
    return f"Compra #{receipt.pk} confirmada. Inventario y lista actualizados."
