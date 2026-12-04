from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta
from unittest.mock import Mock, patch as mock_patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APITestCase

from core.models import Category, Expense, Month
from .models import Product, Purchase, ReminderDelivery, Task, TelegramAccount
from .shopping import checkout
from .telegram import deliver_reminders, handle_update, TelegramUnavailable


class HouseholdFlowTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user("house-one")
        self.other = User.objects.create_user("house-two")
        self.family = self.user.profile.family
        self.client.force_authenticate(self.user)
        self.milk = Product.objects.create(family=self.family, name="Leche", stock=1, wanted=6)
        self.category = Category.objects.create(family=self.family, name="Compra")

    def post(self, path, body):
        return self.client.post("/api/household/" + path + "/", body, format="json")

    def patch(self, path, body):
        return self.client.patch("/api/household/" + path + "/", body, format="json")

    def purchase(self, **fields):
        return {"key": str(uuid4()), "lines": [{"product": self.milk.id, "quantity": 4, "version": 1}], **fields}

    def cost(self):
        return {"amount": "38.50", "date": "2026-12-01", "category": self.category.id}

    def assert_stock(self, on_hand, wanted):
        self.milk.refresh_from_db()
        self.assertEqual((self.milk.stock, self.milk.wanted), (on_hand, wanted))

    def test_partial_purchase_existing_expense_and_replay(self):
        expense = self.client.post("/api/expenses/", self.cost(), format="json")
        self.assertEqual(expense.status_code, 201)
        payload = self.purchase(existing_expense=expense.data["id"])
        first = self.post("checkout", payload)
        replay = self.post("checkout", payload)
        self.assertEqual((first.status_code, replay.status_code), (201, 200))
        self.assertEqual(first.data, replay.data)
        self.assert_stock(5, 2)
        self.assertEqual(Expense.objects.count(), 1)
        payload["lines"][0]["quantity"] = 5
        self.assertEqual(self.post("checkout", payload).status_code, 409)

    def test_new_expense_same_transaction(self):
        payload = self.purchase(new_expense=self.cost())
        self.assertEqual(self.post("checkout", payload).status_code, 201)
        self.assertEqual(self.post("checkout", payload).status_code, 200)
        self.assertEqual(str(Expense.objects.get(payer=self.user).amount), "38.50")
        self.assert_stock(5, 2)

    def test_reviewed_payer_must_belong_to_family(self):
        body = self.purchase(new_expense={**self.cost(), "payer": self.other.pk})
        self.assertEqual(self.post("checkout", body).status_code, 400)
        self.assert_stock(1, 6)
        profile = self.other.profile
        profile.family = self.family
        profile.save(update_fields=["family"])
        self.assertEqual(self.post("checkout", body).status_code, 201)
        self.assertEqual(Expense.objects.get().payer_id, self.other.pk)

    def test_closed_month_rolls_back_cart(self):
        Month.objects.create(family=self.family, month=12, year=2026, is_closed=True)
        self.assertEqual(self.post("checkout", self.purchase(new_expense=self.cost())).status_code, 400)
        self.assert_stock(1, 6)
        self.assertFalse(Purchase.objects.exists())
        self.assertFalse(Expense.objects.exists())

    def test_cannot_link_cross_family_or_reuse_expense(self):
        self.client.force_authenticate(self.other)
        foreign = self.client.post("/api/expenses/", {**self.cost(), "category": Category.objects.create(
            family=self.other.profile.family, name="Otra").id}, format="json").data["id"]
        self.client.force_authenticate(self.user)
        self.assertEqual(self.post("checkout", self.purchase(existing_expense=foreign)).status_code, 404)
        self.assert_stock(1, 6)
        first = self.post("checkout", self.purchase(new_expense=self.cost()))
        second = self.purchase(existing_expense=first.data["expense"])
        second["lines"][0]["version"] = 2
        self.assertEqual(self.post("checkout", second).status_code, 409)
        self.assert_stock(5, 2)

    def test_stale_product_and_multiline_rollback(self):
        p = self.post("products", {"name": "Pan"}).data
        self.patch(f"products/{p['id']}", {"stock": 2, "version": p["version"]})
        payload = self.purchase()
        payload["lines"].append({"product": p["id"], "version": p["version"], "quantity": 1})
        self.assertEqual(self.post("checkout", payload).status_code, 409)
        self.assert_stock(1, 6)

    def test_list_change_does_not_consume_stock(self):
        self.post("command", {"message": "Apunta 2 leche"})
        self.assert_stock(1, 8)
        self.assertEqual(self.post("products", {"name": "LECHE"}).status_code, 409)
        self.assertEqual(self.patch(f"products/{self.milk.pk}", {"wanted": 0, "version": 1}).status_code, 409)

    def test_family_scope_on_tasks_products_watchlist(self):
        self.assertEqual(self.post("tasks", {"title": "Cama", "assignee": self.other.pk}).status_code, 400)
        task = self.post("tasks", {"title": "Ascensor", "assignee": self.user.pk}).data
        self.assertEqual(self.patch(f"tasks/{task['id']}", {"state": "waiting"}).data["state"], "waiting")
        self.post("watchlist", {"title": "Serie", "kind": "series"})
        self.client.force_authenticate(self.other)
        for collection in ("tasks", "products", "watchlist"):
            self.assertEqual(self.client.get("/api/household/" + collection + "/").data, [])
        self.assertEqual(self.patch(f"tasks/{task['id']}", {"state": "done"}).status_code, 404)
        self.assertEqual(self.post("checkout", self.purchase()).status_code, 404)

    def test_thaw_only_once_across_clients(self):
        food = Product.objects.create(family=self.family, name="Lentejas", stock=3, location="freezer", unit="raciones")
        task = self.post("tasks", {"title": "Descongelar", "frozen_product": food.pk, "portions": 2}).data
        self.assertEqual(self.patch(f"tasks/{task['id']}", {"state": "done"}).status_code, 200)
        self.post("command", {"message": f"Hecha {task['id']}"})
        food.refresh_from_db()
        self.assertEqual(food.stock, 1)
        self.assertEqual(Product.objects.get(location="fridge").stock, 2)

    def test_transfer_failure_keeps_task_pending(self):
        food = Product.objects.create(family=self.family, name="Sopa", stock=2, location="freezer")
        task = self.post("tasks", {"title": "Descongelar", "frozen_product": food.pk, "portions": 2}).data
        Product.objects.filter(pk=food.pk).update(stock=1)
        self.assertEqual(self.patch(f"tasks/{task['id']}", {"state": "done"}).status_code, 400)
        self.assertEqual(Task.objects.get().state, "open")

    def update(self, n, message, chat=42, kind="private"):
        return handle_update({"update_id": n, "message": {"chat": {"type": kind, "id": chat},
                             "from": {"id": chat}, "text": message}})

    @mock_patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_BOT_USERNAME": "test_bot"})
    def test_one_time_private_link_and_duplicate_updates(self):
        result = self.post("telegram", {})
        code = result.data["url"].split("start=")[1]
        self.assertIsNone(self.update(1, "/start " + code, kind="group"))
        self.assertIn("vinculada", self.update(2, "/start " + code)[1])
        self.assertIn("caducado", self.update(3, "/start " + code, chat=43)[1])
        self.update(4, "apunta 2 leche")
        self.assertIsNone(self.update(4, "apunta 2 leche"))
        self.assert_stock(1, 8)
        self.client.delete("/api/household/telegram/")
        self.assertIn("Vincula", self.update(5, "inventario")[1])

    @mock_patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_BOT_USERNAME": "test_bot"})
    def test_opening_first_of_several_links_consumes_them_all(self):
        codes = [self.post("telegram", {}).data["url"].split("start=")[1] for _ in range(3)]
        self.assertIn("Cuenta vinculada.", self.update(1, "/start " + codes[0])[1])
        self.assertTrue(self.client.get("/api/household/telegram/").data["linked"])
        self.assertIn("ya está vinculado", self.update(2, "/start " + codes[0])[1])
        for number, code in enumerate(codes, 3):
            self.assertIn("caducado", self.update(number, "/start " + code, chat=43)[1])

    @mock_patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_BOT_USERNAME": "test_bot"})
    def test_new_link_does_not_extend_original_deadline(self):
        now = timezone.now()
        with mock_patch("django.utils.timezone.now", return_value=now):
            old = self.post("telegram", {}).data["url"].split("start=")[1]
        with mock_patch("django.utils.timezone.now", return_value=now + timedelta(minutes=9)):
            new = self.post("telegram", {}).data["url"].split("start=")[1]
        with mock_patch("django.utils.timezone.now", return_value=now + timedelta(minutes=11)):
            self.assertIn("caducado", self.update(1, "/start " + old)[1])
            self.assertIn("Cuenta vinculada.", self.update(2, "/start " + new)[1])

    def test_reminder_retry_snooze_complete_and_recipient(self):
        bot = Mock()
        TelegramAccount.objects.create(user=self.user, family=self.family, chat_id=42)
        TelegramAccount.objects.create(user=self.other, family=self.other.profile.family, chat_id=43)
        task = Task.objects.create(family=self.family, title="Puerta", remind_at=timezone.now(), assignee=self.user)
        bot.call.side_effect = [TelegramUnavailable("sendMessage"), True]
        deliver_reminders(bot)
        deliver_reminders(bot)
        self.assertEqual(bot.call.call_count, 1)
        ReminderDelivery.objects.update(retry_at=timezone.now())
        deliver_reminders(bot)
        deliver_reminders(bot)
        self.assertEqual(bot.call.call_count, 2)
        self.assertEqual(bot.call.call_args.kwargs["chat_id"], 42)
        self.update(1, f"Posponer {task.pk}")
        task.refresh_from_db()
        self.assertGreater(task.remind_at, timezone.now() + timedelta(minutes=59))
        self.update(2, f"Hecha {task.pk}")
        deliver_reminders(bot)
        self.assertEqual(bot.call.call_count, 2)

    def test_anonymous_access_rejected(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/household/tasks/").status_code, 403)

    def test_chat_purchase_requires_confirmation_and_preserves_retry(self):
        proposal = self.post("command", {"message": "Compré 4 leche"})
        confirmation = proposal.data["reply"].split("Para aceptar: ")[1]
        self.assert_stock(1, 6)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.post("command", {"message": confirmation}).status_code, 404)
        self.client.force_authenticate(self.user)
        for _ in range(2):
            self.assertEqual(self.post("command", {"message": confirmation}).status_code, 200)
        self.assert_stock(5, 2)
        self.assertEqual(Purchase.objects.count(), 1)
        self.assertFalse(Expense.objects.exists())

    def test_chat_reminder_uses_home_timezone_and_assigns_sender(self):
        message = "Aviso 10/01/2099 21:00 Descongelar las lentejas"
        self.assertEqual(self.post("command", {"message": message}).status_code, 200)
        task = Task.objects.get()
        self.assertEqual(task.remind_at.hour, 20)
        self.assertEqual(task.assignee, self.user)
        self.assertEqual(task.title, "Descongelar las lentejas")
        self.assertEqual(self.post("command", {"message": "Aviso 31/02/2099 21:00 Cena"}).status_code, 400)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrentPurchaseTests(TransactionTestCase):
    def test_two_confirmations_apply_one_purchase(self):
        user = User.objects.create_user("concurrent-shopper")
        family = user.profile.family
        product = Product.objects.create(family=family, name="Leche", stock=1, wanted=6)
        payload = {"key": uuid4(), "lines": [{"product": product.pk, "version": 1, "quantity": 4}]}
        barrier = Barrier(2)

        def confirm():
            try:
                barrier.wait(timeout=5)
                receipt, created = checkout(user, family, payload)
                return receipt.pk, created
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: confirm(), range(2)))
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(sum(made for _, made in results), 1)
        product.refresh_from_db()
        self.assertEqual((product.stock, product.wanted), (5, 2))
