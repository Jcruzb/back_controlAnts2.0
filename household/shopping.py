import json
from types import SimpleNamespace

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, ValidationError

from core.models import Expense, Family
from core.serializers.expense_serializer import ExpenseSerializer
from core.services.expense_creation import create_expense
from .models import Product, Purchase


class Conflict(APIException):
    status_code = 409
    default_detail = "Otro miembro ha actualizado estos datos. Revisa las cantidades."


def lock_family(family):
    Family.objects.select_for_update().get(pk=family.pk)


def record_expense(user, family, data):
    if "existing_expense" in data:
        expense = get_object_or_404(Expense.objects.select_for_update(),
                                    pk=data["existing_expense"], month__family=family)
        if expense.month.is_closed:
            raise ValidationError("El mes del gasto está cerrado.")
        if Purchase.objects.filter(expense=expense).exists():
            raise Conflict("Este gasto ya está vinculado a otra compra.")
        return expense
    if "new_expense" in data:
        serializer = ExpenseSerializer(data=data["new_expense"], context={"request": SimpleNamespace(user=user)})
        serializer.is_valid(raise_exception=True)
        return create_expense(user, serializer)
    return None


@transaction.atomic
def checkout(user, family, data):
    lock_family(family)
    payload = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    receipt = Purchase.objects.filter(family=family, key=data["key"]).first()
    if receipt:
        if receipt.actor_id != user.pk or receipt.request_data != payload:
            raise Conflict("La confirmación ya se utilizó para otra compra.")
        return receipt, False
    for line in data["lines"]:
        product = get_object_or_404(Product.objects.select_for_update(), family=family, pk=line["product"])
        if product.version != line["version"]:
            raise Conflict()
        product.stock += line["quantity"]
        if product.stock > 1000000:
            raise ValidationError("Cantidad de inventario fuera de rango.")
        product.wanted = max(0, product.wanted - line["quantity"])
        product.version += 1
        product.save(update_fields=["stock", "wanted", "version"])
    expense = record_expense(user, family, data)
    return Purchase.objects.create(family=family, actor=user, key=data["key"],
                                   request_data=payload, expense=expense), True
