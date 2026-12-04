from django.contrib.auth.models import User
from django.test import TestCase

from .models import Task, TelegramAccount
from .telegram import handle_update
from .telegram_menu import HOME


class TelegramMenuTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("test-menu")
        self.account = TelegramAccount.objects.create(user=user, family=user.profile.family, chat_id=31)
        self.sequence = 0

    def send(self, text, parent=None, chat=31, kind="private"):
        self.sequence += 1
        message = {"chat": {"type": kind, "id": chat}, "from": {"id": chat}, "text": text}
        if parent:
            message["reply_to_message"] = {"text": parent, "from": {"is_bot": True}}
        return handle_update({"update_id": self.sequence, "message": message})

    def test_linked_menu_and_guided_task(self):
        self.assertEqual(self.send("/menu")[2], HOME)
        self.assertIn("Nueva tarea", self.send("Tareas y avisos")[2]["keyboard"][0])
        _, question, markup = self.send("Nueva tarea")
        self.assertTrue(markup["force_reply"])
        result = self.send("Montar la cama", parent=question)
        task = Task.objects.get(family=self.account.family)
        self.assertEqual(task.title, "Montar la cama")
        self.assertEqual(task.assignee, self.account.user)
        self.assertIn(str(task.pk), result[1])

    def test_purchase_confirmation_and_expense_links(self):
        prompt = self.send("Añadir producto")[1]
        self.send("2 leche", parent=prompt)
        prompt = self.send("Registrar compra")[1]
        confirmation = self.send("1 leche", parent=prompt)[2]["keyboard"][0][0]
        self.assertIn("confirmada", self.send(confirmation)[1])
        self.assertTrue(self.send("Gastos")[2]["inline_keyboard"][0][0]["url"].endswith("/expenses/new"))

    def test_menu_requires_link_and_private_chat(self):
        self.assertIsNone(self.send("/menu", kind="supergroup"))
        self.assertIsNone(self.send("/menu", chat=32)[2])
