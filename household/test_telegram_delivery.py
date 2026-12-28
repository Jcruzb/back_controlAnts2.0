import io
from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase as DatabaseTestCase

from core.models import (
    Category, Debt, DebtBudgetLink, Expense, FinancedPurchase, FinancingInstallment, FinancingPayment, Month, PlannedExpense,
    PlannedExpensePlan, RecurringPayment,
)
from . import digests
from .models import Notice, TelegramAccount
from .telegram import Bot, TelegramUnavailable


class TelegramReplyDeliveryTests(TestCase):
    def setUp(self):
        self.bot = Bot("fixture")
        self.reply = {"text": "¿Qué quieres hacer?", "chat_id": 42, "reply_markup": {"keyboard": [["Menú"]]}}

    @patch("household.telegram.time.sleep")
    def test_api_retry_preserves_keyboard_and_respects_rate_limit(self, sleep):
        limited = HTTPError("https://example.invalid", 429, "", {}, io.BytesIO(b'{"parameters":{"retry_after":3}}'))
        with patch.object(self.bot.opener, "open", side_effect=[limited, io.BytesIO(b'{"ok":true,"result":123}')]) as send:
            self.assertEqual(self.bot.send_reply(**self.reply), 123)
        self.assertEqual(send.call_args_list[0].args[0].data, send.call_args_list[1].args[0].data)
        sleep.assert_called_once_with(3)

    @patch("household.telegram.time.sleep")
    def test_transport_failure_is_bounded_and_sanitized(self, sleep):
        with patch.object(self.bot.opener, "open", side_effect=URLError("secret-url")) as send:
            with self.assertRaisesRegex(TelegramUnavailable, "^sendMessage: URLError$"):
                self.bot.send_reply(**self.reply)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("household.telegram.time.sleep")
    def test_permanent_rejection_is_not_replayed(self, sleep):
        denied = HTTPError("https://example.invalid", 403, "", {}, io.BytesIO(b'{}'))
        with patch.object(self.bot.opener, "open", side_effect=denied) as send:
            with self.assertRaisesRegex(TelegramUnavailable, "^sendMessage: HTTP 403$"):
                self.bot.send_reply(**self.reply)
        send.assert_called_once()
        sleep.assert_not_called()


class PaceNoticeTests(DatabaseTestCase):
    """Aviso de ritmo de gasto. Necesita base de datos: python manage.py test household.test_telegram_delivery"""
    now = datetime(2026, 12, 12, 12, 0, tzinfo=ZoneInfo("Europe/Madrid"))  # sábado: sin resumen semanal

    def setUp(self):
        self.user = User.objects.create_user("pace-one")
        self.family = self.user.profile.family
        self.account = TelegramAccount.objects.create(user=self.user, family=self.family, chat_id=71)
        self.category = Category.objects.create(family=self.family, name="Compra")
        label = patch("household.digests.current_label", return_value=(2026, 12))
        label.start()
        self.addCleanup(label.stop)
        # Lo habitual a día 12: 500 € en octubre y 520 € en noviembre (media 510 €).
        self.spend(date(2026, 10, 10), "500")
        self.spend(date(2026, 10, 20), "900")  # después del día 12: no cuenta
        self.spend(date(2026, 11, 12), "520")

    def spend(self, day, amount, family=None, user=None, category=None, **links):
        family = family or self.family
        month = Month.objects.get_or_create(family=family, year=day.year, month=day.month)[0]
        if category is None:
            category = self.category if family == self.family else Category.objects.create(family=family, name="Compra")
        return Expense.objects.create(month=month, user=user or self.user, amount=Decimal(amount),
                                      category=category, date=day, **links)

    def texts(self, now=None):
        return [text for text, _ in digests.messages(self.account, now or self.now)]

    def test_sent_once_per_period_with_the_figures(self):
        self.spend(date(2026, 12, 11), "640")
        self.assertEqual(self.texts(), [
            "Vais un 25 % más rápido de lo habitual: 640 € en gastos del día a día en los primeros 12 días "
            "del periodo; lo normal a estas alturas son unos 510 €."])
        self.assertEqual(self.texts(), [])
        self.assertEqual(Notice.objects.filter(account=self.account, kind="pace", key="2026-12").count(), 1)

    def test_each_linked_account_gets_it_once(self):
        other = User.objects.create_user("pace-two")
        other.profile.family = self.family
        other.profile.save(update_fields=["family"])
        second = TelegramAccount.objects.create(user=other, family=self.family, chat_id=72)
        self.spend(date(2026, 12, 11), "640")
        self.assertEqual(len(self.texts()), 1)
        self.assertEqual(len(digests.messages(second, self.now)), 1)
        self.assertEqual(digests.messages(second, self.now), [])

    def test_usual_pace_or_too_early_sends_nothing(self):
        self.spend(date(2026, 12, 3), "560")  # +50 €, pero menos de un 20 %
        self.assertEqual(self.texts(), [])
        self.spend(date(2026, 12, 4), "80")
        self.assertEqual(self.texts(self.now.replace(day=4)), [])  # día 4: aún no
        self.assertFalse(Notice.objects.exists())

    def test_needs_two_previous_periods_with_data(self):
        Expense.objects.filter(date__month=10).delete()
        self.spend(date(2026, 12, 11), "640")
        self.assertEqual(self.texts(), [])

    def test_fixed_payments_do_not_count(self):
        rent = RecurringPayment.objects.create(family=self.family, category=self.category, name="Alquiler",
                                               amount=Decimal("5000"), due_day=5, start_date=date(2026, 1, 1))
        self.spend(date(2026, 12, 5), "300", recurring_payment=rent, is_recurring=True)
        self.spend(date(2026, 12, 11), "400")
        self.assertEqual(self.texts(), [])

    def test_other_families_do_not_count(self):
        stranger = User.objects.create_user("pace-other")
        self.spend(date(2026, 12, 11), "640", family=stranger.profile.family, user=stranger)
        self.assertEqual(self.texts(), [])

    def test_not_sent_after_a_budget_notice(self):
        self.spend(date(2026, 12, 11), "640")
        Notice.objects.create(family=self.family, account=self.account, kind="budget", key="2026-12:80")
        self.assertEqual(self.texts(), [])
        self.assertFalse(Notice.objects.filter(kind="pace").exists())

    def test_budget_notice_wins_when_both_apply(self):
        self.spend(date(2026, 12, 11), "640")
        line = ((2026, 12), 85, "Lleváis gastado 640,00 € de 750,00 € en diciembre (85 %).")
        with patch("household.digests.budget_line", return_value=line):
            self.assertEqual(self.texts(), ["Vais por el 80 % del presupuesto. " + line[2]])
        self.assertFalse(Notice.objects.filter(kind="pace").exists())

    def test_failure_is_swallowed_and_keeps_the_other_notices(self):
        self.spend(date(2026, 12, 11), "640")
        sunday = self.now.replace(day=13)
        with patch("household.digests.pace_line", side_effect=RuntimeError("boom")):
            found = self.texts(sunday)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("Resumen de la semana."))
        self.assertFalse(Notice.objects.filter(kind="pace").exists())

    def test_day_is_counted_inside_a_payday_period(self):
        # Enero lo abre la nómina del 24 de diciembre: el 4 de enero es su día 12.
        self.family.period_mode, self.family.payday_since_year, self.family.payday_since_month = "payday", 2027, 1
        self.family.save()
        january = Month.objects.create(family=self.family, year=2027, month=1, starts_on=date(2026, 12, 24))
        self.spend(date(2026, 12, 12), "500")  # diciembre a su día 12
        Expense.objects.create(month=january, user=self.user, amount=Decimal("640"),
                               category=self.category, date=date(2026, 12, 30))
        digests.current_label.return_value = (2027, 1)
        now = datetime(2027, 1, 4, 12, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        # Anteriores a día 12: diciembre 500, noviembre 520, octubre 500 (media 506,67).
        self.assertEqual(self.texts(now), [
            "Vais un 26 % más rápido de lo habitual: 640 € en gastos del día a día en los primeros 12 días "
            "del periodo; lo normal a estas alturas son unos 507 €."])

    def test_delivery_sends_the_notice_to_the_chat(self):
        self.spend(date(2026, 12, 11), "640")
        bot = Mock()
        with patch("household.digests.timezone.now", return_value=self.now):
            self.assertEqual(digests.deliver_digests(bot, force=True), 1)
            self.assertEqual(digests.deliver_digests(bot, force=True), 0)
        self.assertEqual(bot.call.call_args.kwargs["chat_id"], 71)
        self.assertIn("más rápido de lo habitual", bot.call.call_args.kwargs["text"])

    def test_delivery_works_the_pace_out_once_per_family(self):
        other = User.objects.create_user("pace-two")
        other.profile.family = self.family
        other.profile.save(update_fields=["family"])
        TelegramAccount.objects.create(user=other, family=self.family, chat_id=72)
        self.spend(date(2026, 12, 11), "640")
        bot = Mock()
        with patch("household.digests.timezone.now", return_value=self.now), \
                patch("household.digests.pace_line", wraps=digests.pace_line) as line:
            self.assertEqual(digests.deliver_digests(bot, force=True), 2)
        line.assert_called_once()
        self.assertEqual({call.kwargs["chat_id"] for call in bot.call.call_args_list}, {71, 72})
        self.assertEqual(Notice.objects.filter(kind="pace", key="2026-12").count(), 2)

    def test_planned_and_financing_payments_do_not_count(self):
        december = Month.objects.get_or_create(family=self.family, year=2026, month=12)[0]
        legacy = PlannedExpense.objects.create(month=december, family=self.family, category=self.category,
                                               planned_amount=Decimal("300"))
        plan = PlannedExpensePlan.objects.create(family=self.family, category=self.category,
                                                 plan_type="ONGOING", start_month=december)
        self.spend(date(2026, 12, 5), "300", planned_expense=legacy)
        self.spend(date(2026, 12, 6), "300", planned_expense_plan=plan)
        paid = self.spend(date(2026, 12, 7), "300")
        purchase = FinancedPurchase.objects.create(
            family=self.family, name="Sofá", category=self.category, purchase_date=date(2026, 12, 7),
            total_amount=Decimal("900"), installment_count=3)
        installment = FinancingInstallment.objects.create(purchase=purchase, number=1, due_date=date(2026, 12, 7),
                                                          amount=Decimal("300"))
        FinancingPayment.objects.create(installment=installment, expense=paid, idempotency_key=uuid4())
        self.spend(date(2026, 12, 11), "400")
        # Sin los 900 € ligados quedan 400 € frente a 510 €; contando cualquiera de ellos saltaría.
        with patch("household.digests.budget_line", return_value=((2026, 12), 0, "")):
            self.assertEqual(self.texts(), [])
            self.assertEqual(digests.free_spent(self.family, (2026, 12), date(2026, 12, 12)), Decimal("400"))
            self.spend(date(2026, 12, 12), "240")
            self.assertEqual(len(self.texts()), 1)

    def test_budget_notice_still_goes_out_after_the_pace_notice(self):
        self.spend(date(2026, 12, 11), "640")
        self.assertEqual(len(self.texts()), 1)
        line = ((2026, 12), 85, "Lleváis gastado 640,00 € de 750,00 € en diciembre (85 %).")
        with patch("household.digests.budget_line", return_value=line):
            self.assertEqual(self.texts(), ["Vais por el 80 % del presupuesto. " + line[2]])
            self.assertEqual(self.texts(), [])
        self.assertEqual(set(Notice.objects.values_list("kind", "key")), {("pace", "2026-12"), ("budget", "2026-12:80")})

    def test_day_outside_the_period_sends_nothing(self):
        self.spend(date(2026, 12, 11), "640")
        for day in (date(2026, 11, 30), date(2027, 1, 1)):  # la etiqueta sigue siendo diciembre
            self.assertIsNone(digests.pace_line(self.family, (2026, 12), day))
        after = datetime(2027, 1, 1, 12, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        self.assertEqual(self.texts(after), [])
        self.assertFalse(Notice.objects.exists())

    def test_no_usual_spending_by_that_day_sends_nothing(self):
        # A día 5, octubre y noviembre aún no llevaban nada apuntado: no hay «lo habitual».
        self.spend(date(2026, 12, 3), "640")
        self.assertEqual(self.texts(self.now.replace(day=5)), [])
        self.assertFalse(Notice.objects.exists())

    def linked_debt(self, family, category, name="Crédito Demo", lender="Banco Demo"):
        debt = Debt.objects.create(family=family, name=name, lender=lender, kind=Debt.Kind.REVOLVING,
                                   monthly_payment=Decimal("100"), due_day=1,
                                   idempotency_key=uuid4(), creation_request={})
        recurring = RecurringPayment.objects.create(family=family, category=category, name=name,
                                                    amount=Decimal("5000"), due_day=1,
                                                    start_date=date(2026, 1, 1))
        DebtBudgetLink.objects.create(debt=debt, recurring=recurring)
        return debt

    def test_explicit_amortizations_do_not_distort_current_or_historical_pace(self):
        category = Category.objects.create(family=self.family, name="Tarjeta de crédito")
        self.linked_debt(self.family, category)
        self.spend(date(2026, 10, 4), "900", category=category,
                   description="Amortización anticipada de Banco Demo")
        self.spend(date(2026, 11, 5), "1000", category=category,
                   description="Pago de la deuda de Crédito Demo")
        repayment = self.spend(date(2026, 12, 5), "1200.42", category=category,
                               description="CRÉDITO DEMO · Amortizacion extraordinaria (recibo pendiente)")
        # La compra en la misma categoría sí cuenta aunque mencione tarjeta y entidad.
        self.spend(date(2026, 12, 11), "640", category=category,
                   description="Compra de supermercado con tarjeta Banco Demo")
        self.assertEqual(self.texts(), [
            "Vais un 25 % más rápido de lo habitual: 640 € en gastos del día a día en los primeros 12 días "
            "del periodo; lo normal a estas alturas son unos 510 €."])
        self.assertEqual(digests.free_spent(self.family, (2026, 12), self.now.date()), Decimal("640"))
        self.assertIn("1840,42 €", digests.budget_line(self.family)[2])
        repayment.refresh_from_db()
        self.assertEqual(repayment.amount, Decimal("1200.42"))
        self.assertEqual(repayment.category, category)
        self.assertEqual(self.texts(), [])  # se conserva el límite de un aviso

    def test_payoff_alone_does_not_trigger_a_pace_notice(self):
        category = Category.objects.create(family=self.family, name="Mis finanzas")
        self.linked_debt(self.family, category)
        self.spend(date(2026, 12, 5), "1200", category=category,
                   description="Crédito Demo - Amortización extraordinaria")
        self.spend(date(2026, 12, 6), "500")
        self.assertEqual(self.texts(), [])
        self.assertEqual(digests.free_spent(self.family, (2026, 12), self.now.date()), Decimal("500"))

    def test_category_and_family_links_are_required_for_exclusion(self):
        category = Category.objects.create(family=self.family, name="Tarjeta de crédito")
        stranger = User.objects.create_user("other-debt")
        other_family = stranger.profile.family
        other_category = Category.objects.create(family=other_family, name=category.name)
        self.linked_debt(other_family, other_category)
        self.spend(date(2026, 12, 5), "200", category=category,
                   description="Amortización extraordinaria de Banco Demo")
        self.linked_debt(self.family, self.category, name="Otra deuda", lender="Otra entidad")
        self.spend(date(2026, 12, 6), "300", category=self.category,
                   description="Amortización extraordinaria de Banco Demo")
        # Ni una deuda de otra familia ni una categoría sin vínculo justifican excluir un gasto.
        self.assertEqual(digests.free_spent(self.family, (2026, 12), self.now.date()), Decimal("500"))

    def test_amortization_in_payday_period_opened_in_previous_calendar_month(self):
        category = Category.objects.create(family=self.family, name="Tarjeta de crédito")
        self.linked_debt(self.family, category)
        self.family.period_mode, self.family.payday_since_year, self.family.payday_since_month = "payday", 2027, 1
        self.family.save()
        january = Month.objects.create(family=self.family, year=2027, month=1, starts_on=date(2026, 12, 24))
        self.spend(date(2026, 10, 4), "100")
        self.spend(date(2026, 11, 5), "100")
        Expense.objects.create(month=january, user=self.user, amount=Decimal("1200.42"), category=category,
                               date=date(2026, 12, 28), description="Crédito Demo · Amortización extraordinaria")
        Expense.objects.create(month=january, user=self.user, amount=Decimal("150"), category=category,
                               date=date(2026, 12, 27), description="Compra corriente")
        digests.current_label.return_value = (2027, 1)
        now = datetime(2026, 12, 28, 12, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        self.assertEqual(self.texts(now), [
            "Vais un 50 % más rápido de lo habitual: 150 € en gastos del día a día en los primeros 5 días "
            "del periodo; lo normal a estas alturas son unos 100 €."])
        self.assertIn("1350,42 €", digests.budget_line(self.family)[2])
