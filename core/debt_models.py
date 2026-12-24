"""Debt balances are a separate ledger, never a second budget expense."""
from django.db import models
from django.db.models import Q


class Debt(models.Model):
    class Kind(models.TextChoices):
        LOAN = "loan", "Préstamo"
        CARD = "card", "Tarjeta de crédito"
        REVOLVING = "revolving", "Tarjeta revolving"
        INSTALLMENTS = "installments", "Compra a plazos"

    family = models.ForeignKey("core.Family", on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    lender = models.CharField(max_length=100, blank=True)
    original_principal = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    balance = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    balance_as_of = models.DateField(null=True, blank=True)
    balance_estimated = models.BooleanField(default=False)
    monthly_payment = models.DecimalField(max_digits=10, decimal_places=2)
    due_day = models.PositiveSmallIntegerField()
    opened_on = models.DateField(null=True, blank=True)
    maturity_on = models.DateField(null=True, blank=True)
    tin = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    tae = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    note = models.TextField(blank=True, max_length=1000)
    idempotency_key = models.UUIDField(editable=False)
    creation_request = models.JSONField(editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["family", "idempotency_key"], name="debt_unique_create_key"),
            models.CheckConstraint(check=Q(balance__gte=0) | Q(balance__isnull=True), name="debt_balance_nonnegative"),
            models.CheckConstraint(check=Q(monthly_payment__gt=0), name="debt_payment_positive"),
            models.CheckConstraint(check=Q(due_day__gte=1, due_day__lte=31), name="debt_due_day_valid"),
        ]


class DebtBudgetLink(models.Model):
    debt = models.ForeignKey(Debt, related_name="budget_links", on_delete=models.CASCADE)
    recurring = models.OneToOneField("core.RecurringPayment", related_name="debt_link", on_delete=models.CASCADE)


class DebtMovement(models.Model):
    class Kind(models.TextChoices):
        PAYMENT = "payment", "Pago"
        DRAW = "draw", "Nueva disposición"
        CHARGE = "charge", "Cargo capitalizado"
        RECONCILE = "reconcile", "Conciliar saldo"

    debt = models.ForeignKey(Debt, related_name="movements", on_delete=models.CASCADE)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    date = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    principal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    interest = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    fees = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    balance_before = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    idempotency_key = models.UUIDField(editable=False)
    request_payload = models.JSONField(editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["debt", "idempotency_key"], name="debt_unique_movement_key"),
            models.CheckConstraint(check=Q(balance_after__gte=0), name="debt_movement_balance_nonnegative"),
        ]
