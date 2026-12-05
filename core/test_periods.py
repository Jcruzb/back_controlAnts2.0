"""Periodo que abre la nómina. Necesita base de datos: python manage.py test core.test_periods"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Category, Expense, Family, Income, IncomePlan, IncomePlanVersion, Month
from core.periods import describe, label_for, month_for, period_range, sync_start


class PaydayPeriodTest(TestCase):
    def setUp(self):
        self.family = Family.objects.create(
            name="Casa", period_mode="payday", payday_hint=25, payday_since_year=2027, payday_since_month=1)
        self.user = User.objects.create_user("ana", password="x")
        self.user.profile.family = self.family
        self.user.profile.role = "admin"
        self.user.profile.save()
        self.category = Category.objects.create(family=self.family, name="Nómina")
        self.december = Month.objects.create(family=self.family, year=2026, month=12)
        self.january = Month.objects.create(family=self.family, year=2027, month=1)
        self.plan = IncomePlan.objects.create(
            family=self.family, category=self.category, plan_type="ONGOING",
            start_month=self.december, opens_period=True)
        IncomePlanVersion.objects.create(plan=self.plan, planned_amount=Decimal("2000"), valid_from=self.december)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def expense(self, day, month=None):
        return Expense.objects.create(
            month=month or month_for(self.family, day), user=self.user, amount=Decimal("10"),
            category=self.category, date=day)

    def test_history_is_untouched_and_future_is_estimated(self):
        self.assertEqual(label_for(self.family, date(2026, 12, 24)), (2026, 12))
        self.assertEqual(label_for(self.family, date(2026, 12, 25)), (2027, 1))
        self.assertTrue(describe(self.family, 2027, 1)["estimated"])
        self.assertEqual(period_range(self.family, 2026, 12), (date(2026, 12, 1), date(2026, 12, 24)))

    def test_first_payroll_opens_the_period_and_moves_free_expenses(self):
        before = self.expense(date(2026, 12, 23))
        inside = self.expense(date(2026, 12, 24))
        self.assertEqual(inside.month, self.december)
        response = self.client.post(
            f"/api/income-plans/{self.plan.pk}/confirm/?year=2027&month=1", {"date": "2026-12-24"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.january.refresh_from_db()
        self.assertEqual(self.january.starts_on, date(2026, 12, 24))
        inside.refresh_from_db()
        before.refresh_from_db()
        self.assertEqual((inside.month, before.month), (self.january, self.december))
        self.assertFalse(describe(self.family, 2027, 1)["estimated"])

    def test_payroll_date_outside_its_period_is_rejected(self):
        response = self.client.post(
            f"/api/income-plans/{self.plan.pk}/confirm/?year=2027&month=1", {"date": "2027-01-28"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_deleting_the_payroll_returns_to_the_estimate(self):
        income = Income.objects.create(
            month=self.january, user=self.user, amount=Decimal("2000"), category=self.category,
            income_plan=self.plan, date=date(2026, 12, 22))
        sync_start(self.january)
        moved = self.expense(date(2026, 12, 23))
        self.assertEqual(moved.month, self.january)
        self.assertEqual(self.client.delete(f"/api/incomes/{income.pk}/").status_code, 204)
        self.january.refresh_from_db()
        moved.refresh_from_db()
        self.assertIsNone(self.january.starts_on)
        self.assertEqual(moved.month, self.december)

    def test_linked_and_closed_movements_stay(self):
        closed = Month.objects.create(family=self.family, year=2027, month=2, is_closed=True)
        kept = self.expense(date(2027, 1, 24), month=closed)
        Income.objects.create(month=self.january, user=self.user, amount=Decimal("1"), category=self.category,
                              income_plan=self.plan, date=date(2026, 12, 24))
        sync_start(self.january)
        kept.refresh_from_db()
        self.assertEqual(kept.month, closed)

    def test_settings_endpoint_switches_from_the_next_period(self):
        other = Family.objects.create(name="Otra")
        self.user.profile.family = other
        self.user.profile.save()
        response = self.client.patch("/api/period/", {"mode": "payday", "payday_hint": 24}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["mode"], "payday")
        self.assertIsNotNone(response.data["since"])
