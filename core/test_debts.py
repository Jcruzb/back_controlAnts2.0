from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import Category, Debt, DebtMovement, Expense, RecurringPayment
from core.services.debt_projection import simulate_balance


@override_settings(SECURE_SSL_REDIRECT=False)
class DebtTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="debt-admin")
        self.user.profile.role = "admin"
        self.user.profile.save()
        self.family = self.user.profile.family
        self.category = Category.objects.create(family=self.family, name="Synthetic")
        self.recurring = RecurringPayment.objects.create(family=self.family, category=self.category,
                name="Example installment", amount=100, due_day=1, start_date=date(2025, 1, 1))
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.payload = {
            "idempotency_key": str(uuid4()), "name": "Example card", "kind": "revolving",
            "monthly_payment": "100.00", "due_day": 1, "balance": "800.00",
            "balance_as_of": "2025-01-01", "tin": "12.000", "tae": "12.683",
            "recurring_ids": [self.recurring.pk],
        }

    def create_debt(self):
        response = self.client.post("/api/debts/", self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def movement(self, pk, **kwargs):
        payload = {"idempotency_key": str(uuid4()), "kind": "payment", "date": "2025-02-01",
                   "amount": "100.00", "principal": "90.00", "interest": "8.00", "fees": "2.00", **kwargs}
        return self.client.post(f"/api/debts/{pk}/movements/", payload, format="json")

    def test_create_link_does_not_change_budget_or_cash(self):
        before = self.client.get("/api/budget/?year=2025&month=2").data
        pk = self.create_debt()
        after = self.client.get("/api/budget/?year=2025&month=2").data
        for key in ("total_planned", "actual_spent", "cash_balance"):
            self.assertEqual(before.get(key), after.get(key))
        row = next(r for r in after["recurring"] if r["id"] == self.recurring.pk)
        self.assertEqual(row["debt_id"], pk)
        self.assertEqual(self.client.post("/api/debts/", self.payload, format="json").status_code, 200)
        self.assertEqual(self.client.post("/api/debts/", {**self.payload, "name": "Changed"}, format="json").status_code, 409)
        self.assertEqual(Debt.objects.count(), 1)
        self.assertEqual(Expense.objects.count(), 0)
        self.assertEqual(RecurringPayment.objects.count(), 1)
        self.assertEqual(self.client.post("/api/debts/", {**self.payload, "idempotency_key": str(uuid4())}, format="json").status_code, 400)
        self.assertEqual(Debt.objects.count(), 1)

    def test_movement_principal_retry_and_reconcile(self):
        pk = self.create_debt()
        key = str(uuid4())
        self.assertEqual(self.movement(pk, idempotency_key=key).status_code, 201)
        self.assertEqual(self.movement(pk, idempotency_key=key).status_code, 200)
        self.assertEqual(self.movement(pk, idempotency_key=key, amount="101", principal="91").status_code, 409)
        self.assertEqual(Debt.objects.get(pk=pk).balance, Decimal("710.00"))
        self.assertEqual(self.movement(pk, amount="90").status_code, 400)
        self.assertEqual(self.movement(pk, date="2025-01-01").status_code, 400)
        self.assertEqual(self.movement(pk, kind="draw", amount="75", principal="0", interest="0", fees="0").status_code, 201)
        self.assertEqual(Debt.objects.get(pk=pk).balance, Decimal("785"))
        self.assertEqual(self.movement(pk, kind="reconcile", amount="600", principal="0", interest="0", fees="0").status_code, 201)
        self.assertEqual(Debt.objects.get(pk=pk).balance, Decimal("600"))
        self.assertEqual(DebtMovement.objects.count(), 3)
        self.assertFalse(Expense.objects.exists())
        self.assertEqual(self.client.patch(f"/api/debts/{pk}/", {"balance": "200"}, format="json").status_code, 400)

    def test_unknown_balance_role_and_family_isolation(self):
        self.payload.update(balance=None, balance_as_of=None)
        pk = self.create_debt()
        self.assertEqual(self.movement(pk).status_code, 400)
        outsider = User.objects.create_user(username="debt-outsider")
        self.client.force_authenticate(outsider)
        self.assertEqual(self.client.get("/api/debts/").data, [])
        self.assertEqual(self.client.get(f"/api/debts/{pk}/movements/").status_code, 404)
        self.assertEqual(self.movement(pk).status_code, 404)
        outsider.profile.role = "admin"
        outsider.profile.save()
        self.assertEqual(self.client.post("/api/debts/", self.payload, format="json").status_code, 400)
        outsider.profile.family = self.family
        outsider.profile.role = "member"
        outsider.profile.save()
        self.assertEqual(self.client.patch(f"/api/debts/{pk}/", {"tin": 1}, format="json").status_code, 403)
        self.assertEqual(self.movement(pk, kind="reconcile", amount="0", principal="0", interest="0", fees="0").status_code, 201)

    def test_projection_zero_unknown_and_non_amortizing(self):
        self.assertEqual(simulate_balance(Decimal("250"), Decimal("0"), Decimal("100"))["total_paid"], "250.00")
        self.assertEqual(simulate_balance(Decimal("250"), Decimal("0"), Decimal("100"))["months"], 3)
        self.assertEqual(simulate_balance(Decimal("1000"), Decimal("12"), Decimal("10"))["status"], "non_amortizing")
        self.assertEqual(simulate_balance(None, Decimal("0"), Decimal("100"))["status"], "missing_data")
        pk = self.create_debt()
        base = self.client.get(f"/api/debts/{pk}/projection/").data
        faster = self.client.get(f"/api/debts/{pk}/projection/?monthly_payment=200").data
        self.assertLess(faster["months"], base["months"])
        self.assertLess(Decimal(faster["total_interest"]), Decimal(base["total_interest"]))
        self.assertEqual(Debt.objects.get(pk=pk).monthly_payment, Decimal("100"))
