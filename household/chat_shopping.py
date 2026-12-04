from datetime import timedelta
from uuid import uuid4

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Product, ShoppingDraft
from .shopping import checkout


def propose(user, family, name, quantity):
    products = list(Product.objects.filter(family=family, name__iexact=name)[:2])
    if len(products) != 1:
        raise ValidationError("Selecciona o crea el producto y su ubicación en Hogar.")
    product = products[0]
    ShoppingDraft.objects.filter(actor=user, expires__lte=timezone.now()).delete()
    draft = ShoppingDraft.objects.create(actor=user, family=family, product=product,
                                         version=product.version, quantity=quantity, key=uuid4(),
                                         expires=timezone.now() + timedelta(minutes=15))
    return (f"Añadir {quantity} {product.unit} de {product.name} al inventario. "
            f"Solo inventario, sin registrar gasto. Para aceptar: Confirmar compra {draft.pk}")


def confirm(user, family, draft_id):
    draft = get_object_or_404(ShoppingDraft, pk=draft_id, family=family, actor=user, expires__gt=timezone.now())
    receipt, _ = checkout(user, family, {"key": draft.key, "lines": [
        {"product": draft.product_id, "quantity": draft.quantity, "version": draft.version}]})
    return f"Compra #{receipt.pk} confirmada. Inventario y lista actualizados."
