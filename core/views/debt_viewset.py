from decimal import Decimal
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.models import Debt, DebtBudgetLink, DebtMovement, Family, RecurringPayment
from core.permissions import IsFamilyAdminOrReadOnly
from core.services.debt_projection import simulate_balance

ZERO = Decimal("0")
MAX_BALANCE = Decimal("9999999999.99")


class DebtSerializer(serializers.ModelSerializer):
    idempotency_key = serializers.UUIDField(write_only=True, required=True)
    recurring_ids = serializers.ListField(child=serializers.IntegerField(min_value=1),
                                          write_only=True, required=False, default=list)
    budget_links = serializers.SerializerMethodField()
    projection = serializers.SerializerMethodField()

    class Meta:
        model = Debt
        fields = ["id", "name", "kind", "lender", "original_principal", "balance",
                  "balance_as_of", "balance_estimated", "monthly_payment", "due_day",
                  "opened_on", "maturity_on", "tin", "tae", "note", "idempotency_key",
                  "recurring_ids", "budget_links", "projection"]
        extra_kwargs = {
            "balance": {"min_value": ZERO},
            "original_principal": {"min_value": ZERO},
            "monthly_payment": {"min_value": Decimal("0.01")},
            "due_day": {"min_value": 1, "max_value": 31},
            "tin": {"min_value": ZERO}, "tae": {"min_value": ZERO},
        }

    def get_budget_links(self, obj):
        return [{"id": link.recurring_id, "name": link.recurring.name,
                 "amount": str(link.recurring.amount), "due_day": link.recurring.due_day,
                 "active": link.recurring.active, "start_date": link.recurring.start_date,
                 "end_date": link.recurring.end_date} for link in obj.budget_links.all()]

    def get_projection(self, obj):
        return simulate_balance(obj.balance, obj.tin, obj.monthly_payment)

    def validate(self, attrs):
        if self.instance:
            forbidden = {"balance", "balance_as_of", "balance_estimated", "idempotency_key"}
            if forbidden.intersection(self.initial_data):
                raise ValidationError("Conciliad el saldo mediante un movimiento.")
        def value(key):
            return attrs.get(key, getattr(self.instance, key, None))
        if (value("balance") is None) != (value("balance_as_of") is None):
            raise ValidationError("Indicad saldo y fecha de referencia juntos.")
        if value("balance_as_of") and value("balance_as_of") > timezone.localdate():
            raise ValidationError("La fecha de saldo no puede ser futura.")
        if value("opened_on") and value("maturity_on") and value("opened_on") > value("maturity_on"):
            raise ValidationError("El vencimiento no puede preceder a la apertura.")
        return attrs


class MovementInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=DebtMovement.Kind.choices)
    date = serializers.DateField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=ZERO)
    principal = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=ZERO, default=ZERO)
    interest = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=ZERO, default=ZERO)
    fees = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=ZERO, default=ZERO)
    note = serializers.CharField(max_length=255, allow_blank=True, default="")
    idempotency_key = serializers.UUIDField()

    def validate(self, attrs):
        if attrs["date"] > timezone.localdate():
            raise ValidationError("La fecha no puede ser futura.")
        if attrs["kind"] == "payment":
            if attrs["amount"] <= 0 or attrs["amount"] != sum(attrs[k] for k in ("principal", "interest", "fees")):
                raise ValidationError("El pago debe coincidir con capital + intereses + comisiones.")
        elif any(attrs[k] for k in ("principal", "interest", "fees")):
            raise ValidationError("El desglose solo se utiliza en pagos.")
        elif attrs["kind"] != "reconcile" and attrs["amount"] <= 0:
            raise ValidationError("El importe debe ser positivo.")
        return attrs


class MovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = DebtMovement
        fields = ["id", "kind", "date", "amount", "principal", "interest", "fees",
                  "balance_before", "balance_after", "note"]
        read_only_fields = fields


def canonical(values):
    return {key: (sorted(value) if isinstance(value, list) else str(value) if value is not None else None)
            for key, value in values.items()}


class DebtViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = DebtSerializer
    permission_classes = [IsAuthenticated, IsFamilyAdminOrReadOnly]
    pagination_class = None
    family_member_actions = ("movements",)
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return Debt.objects.filter(family=self.request.user.profile.family).prefetch_related("budget_links__recurring")

    def set_links(self, debt, ids):
        ids = set(ids)
        rows = list(RecurringPayment.objects.select_for_update().filter(family=debt.family, pk__in=ids))
        if len(rows) != len(ids):
            raise ValidationError({"recurring_ids": "Hay cuotas que no pertenecen a la familia."})
        if DebtBudgetLink.objects.filter(recurring_id__in=ids).exclude(debt=debt).exists():
            raise ValidationError({"recurring_ids": "Una cuota ya está vinculada a otra deuda."})
        debt.budget_links.exclude(recurring_id__in=ids).delete()
        existing = set(debt.budget_links.values_list("recurring_id", flat=True))
        DebtBudgetLink.objects.bulk_create([DebtBudgetLink(debt=debt, recurring=r) for r in rows if r.pk not in existing])

    @transaction.atomic
    def create(self, request):
        family = request.user.profile.family
        Family.objects.select_for_update().get(pk=family.pk)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        payload = canonical(values)
        previous = self.get_queryset().filter(idempotency_key=values["idempotency_key"]).first()
        if previous:
            if previous.creation_request != payload:
                return Response({"detail": "La clave ya se utilizó con otros datos."}, status=409)
            return Response(self.get_serializer(previous).data)
        ids = values.pop("recurring_ids", [])
        debt = Debt.objects.create(family=family, creation_request=payload, **values)
        self.set_links(debt, ids)
        return Response(self.get_serializer(debt).data, status=201)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        family = request.user.profile.family
        Family.objects.select_for_update().get(pk=family.pk)
        debt = get_object_or_404(Debt.objects.select_for_update(), family=family, pk=pk)
        serializer = self.get_serializer(debt, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        ids = values.pop("recurring_ids", None)
        for key, value in values.items():
            setattr(debt, key, value)
        debt.save()
        if ids is not None:
            self.set_links(debt, ids)
        return Response(self.get_serializer(debt).data)

    @action(detail=True, methods=["get", "post"])
    @transaction.atomic
    def movements(self, request, pk=None):
        debt = get_object_or_404(Debt.objects.select_for_update(),
                                 family=request.user.profile.family, pk=pk)
        if request.method == "GET":
            return Response(MovementSerializer(debt.movements.all(), many=True).data)
        serializer = MovementInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        payload = canonical(values)
        previous = debt.movements.filter(idempotency_key=values["idempotency_key"]).first()
        if previous:
            if previous.request_payload != payload:
                return Response({"detail": "La clave ya se utilizó con otros datos."}, status=409)
            return Response(MovementSerializer(previous).data)
        if debt.balance_as_of and values["date"] < debt.balance_as_of:
            raise ValidationError("El movimiento no puede preceder al saldo de referencia.")
        kind = values["kind"]
        before = debt.balance
        if kind == "reconcile":
            after = values["amount"]
        elif before is None:
            raise ValidationError("Conciliad primero el saldo pendiente.")
        elif kind == "payment":
            after = before - values["principal"]
        else:
            after = before + values["amount"]
        if not ZERO <= after <= MAX_BALANCE:
            raise ValidationError("El saldo resultante está fuera de rango.")
        movement = DebtMovement.objects.create(debt=debt, balance_before=before, balance_after=after,
                                                request_payload=payload, **values)
        debt.balance = after
        debt.balance_as_of = values["date"]
        if kind == "reconcile":
            debt.balance_estimated = False
        debt.save(update_fields=["balance", "balance_as_of", "balance_estimated"])
        return Response(MovementSerializer(movement).data, status=201)

    @action(detail=True, methods=["get"])
    def projection(self, request, pk=None):
        debt = self.get_object()
        field = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
        amount = field.run_validation(request.query_params.get("monthly_payment", str(debt.monthly_payment)))
        return Response(simulate_balance(debt.balance, debt.tin, amount))
