from decimal import Decimal

from django.contrib.auth.models import User
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Expense, Income, MoneyAccount, Profile
from core.serializers.family_member_serializer import display_name


class AccountInput(serializers.Serializer):
    name = serializers.CharField(max_length=60, required=False)
    owner = serializers.IntegerField(required=False, allow_null=True)
    balance = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)
    active = serializers.BooleanField(required=False)


def balance(account):
    """Saldo actual: el de partida más lo apuntado desde entonces."""
    earned = Income.objects.filter(account=account, created_at__gte=account.start_at).aggregate(v=Sum("amount"))["v"]
    spent = Expense.objects.filter(account=account, created_at__gte=account.start_at).aggregate(v=Sum("amount"))["v"]
    return account.balance_start + (earned or Decimal("0")) - (spent or Decimal("0"))


def payload(family):
    accounts = MoneyAccount.objects.filter(family=family, active=True).select_related("owner")
    return {
        "enabled": family.accounts_enabled,
        "accounts": [{
            "id": account.pk, "name": account.name, "owner": account.owner_id,
            "owner_name": display_name(account.owner) if account.owner else None,
            "balance": str(balance(account)), "checked_at": account.start_at.isoformat(),
        } for account in accounts] if family.accounts_enabled else [],
    }


def admin_family(request):
    profile = get_object_or_404(Profile, user=request.user)
    if profile.role != "admin":
        raise PermissionDenied("Solo un administrador puede cambiar las cuentas.")
    return profile.family


def owner_for(family, owner_id):
    if owner_id is None:
        return None
    return get_object_or_404(User, pk=owner_id, profile__family=family, is_active=True)


class AccountsView(APIView):
    """Módulo opcional de cuentas: saldos llevados a mano, sin conexión bancaria."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(payload(get_object_or_404(Profile, user=request.user).family))

    def patch(self, request):
        family = admin_family(request)
        family.accounts_enabled = bool(request.data.get("enabled"))
        family.save(update_fields=["accounts_enabled"])
        return Response(payload(family))

    def post(self, request):
        family = admin_family(request)
        data = AccountInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        if not values.get("name", "").strip():
            raise serializers.ValidationError({"name": "Pon un nombre a la cuenta."})
        MoneyAccount.objects.create(
            family=family, name=values["name"].strip(), owner=owner_for(family, values.get("owner")),
            balance_start=values.get("balance", Decimal("0")))
        return Response(payload(family), status=201)


class AccountView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        family = admin_family(request)
        account = get_object_or_404(MoneyAccount, pk=pk, family=family)
        data = AccountInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        if "name" in values and values["name"].strip():
            account.name = values["name"].strip()
        if "owner" in values:
            account.owner = owner_for(family, values["owner"])
        if "active" in values:
            account.active = values["active"]
        if "balance" in values:
            # Cuadrar: el saldo real del banco pasa a ser el punto de partida.
            account.balance_start = values["balance"]
            account.start_at = timezone.now()
        account.save()
        return Response(payload(family))
