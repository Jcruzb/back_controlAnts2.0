from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from core.models import Category, Expense
from .assignments import deliver_assignments
from .models import AssignmentNotice, Product, Task, TelegramAccount
from .receipt_ocr import receipt_fields
from .telegram import handle_update, TelegramUnavailable


class CheckoutChatTests(APITestCase):
    def setUp(self):
        self.jc = User.objects.create_user("jc")
        self.family = self.jc.profile.family
        self.blanca = User.objects.create_user("blanca")
        self.blanca.profile.family = self.family
        self.blanca.profile.save()
        self.account = TelegramAccount.objects.create(user=self.jc, family=self.family, chat_id=21)
        TelegramAccount.objects.create(user=self.blanca, family=self.family, chat_id=22)
        Category.objects.create(family=self.family, name="Alimentación")
        self.milk = Product.objects.create(family=self.family, name="Leche", wanted=3)
        self.bread = Product.objects.create(family=self.family, name="Pan", wanted=2)
        self.seq = 0

    def send(self, text, chat=21, **extra):
        self.seq += 1
        self.last = handle_update({"update_id": self.seq, "message": {"chat": {"id": chat, "type": "private"},
            "from": {"id": chat}, "text": text, **extra}})
        return self.last[1]

    def button(self, prefix):
        return next(v for row in self.last[2]["keyboard"] for v in row if v.startswith(prefix))

    def tap(self, prefix):
        return self.send(self.button(prefix))

    def test_partial_cart_review_payer_and_double_confirmation(self):
        self.send("Empezar compra")
        self.tap(f"Recoger #{self.milk.pk}")
        self.tap("Ajustar cantidad")
        self.send(f"{self.milk.pk} 2", reply_to_message={"text": self.last[1], "from": {"is_bot": True}})
        self.tap("Finalizar compra")
        self.tap("Crear gasto")
        self.send("Tienda 38,50")
        self.tap("Categoría")
        self.tap("Cambiar pagador")
        self.tap(f"Pagó #{self.blanca.pk} ")
        confirmation = self.button("Confirmar y guardar")
        self.assertIn("borrador", self.send(confirmation, chat=22))
        self.assertEqual(Expense.objects.count(), 0)
        first = self.send(confirmation)
        self.assertEqual(self.send(confirmation), first)
        expense = Expense.objects.get()
        self.assertEqual((expense.payer, str(expense.amount)), (self.blanca, "38.50"))
        self.milk.refresh_from_db()
        self.bread.refresh_from_db()
        self.assertEqual((self.milk.stock, self.milk.wanted, self.bread.wanted), (2,1,2))

    def test_existing_ticket_and_changed_stock(self):
        self.send("Tienda 12,40")
        self.tap("Categoría")
        self.tap("Confirmar y guardar")
        self.send("Empezar compra")
        self.tap(f"Recoger #{self.bread.pk}")
        self.tap("Finalizar compra")
        self.tap("Vincular gasto existente")
        self.tap("Gasto #")
        confirm = self.button("Confirmar y guardar")
        self.bread.version += 1
        self.bread.save()
        self.assertIn("actualizado", self.send(confirm))
        self.assertEqual(Expense.objects.count(), 1)
        self.send("Cancelar borrador")
        self.send("Empezar compra")
        self.tap(f"Recoger #{self.bread.pk}")
        self.tap("Finalizar compra")
        self.tap("Vincular gasto existente")
        self.tap("Gasto #")
        self.assertIn("confirmada", self.tap("Confirmar y guardar"))
        self.assertEqual(Expense.objects.count(), 1)

    def test_ocr_and_photo_never_save_automatically(self):
        self.assertEqual(receipt_fields("Tienda\nSubtotal 1,20\nTotal 32,40 EUR\nTOTAL IVA 2,40"), ("Tienda","32,40"))
        # Con «Añadir gasto» abierto la foto solo aporta comercio e importe; sin él, se lee el ticket entero.
        self.send("Añadir gasto")
        with patch("household.telegram_checkout.read_photo",return_value=("Tienda","32,40")):
            self.send("",photo=[{"file_id":"fixture"}])
        self.tap("Categoría")
        self.assertIn("32.40", self.last[1])
        self.assertEqual(Expense.objects.count(), 0)

    def test_notice_from_web_and_chat_respects_latest_assignment(self):
        self.client.force_authenticate(self.jc)
        response = self.client.post("/api/household/tasks/", {"title":"Cama", "assignee":self.blanca.pk})
        self.assertEqual(response.status_code,201)
        task = Task.objects.get()
        self.assertEqual(AssignmentNotice.objects.count(),1)
        bot = Mock()
        bot.call.side_effect = TelegramUnavailable("sendMessage")
        deliver_assignments(bot)
        self.assertEqual(AssignmentNotice.objects.get().failures,1)
        AssignmentNotice.objects.update(retry_at=timezone.now())
        bot.call.side_effect = None
        deliver_assignments(bot)
        self.assertEqual(bot.call.call_args.kwargs["chat_id"],22)
        self.assertFalse(AssignmentNotice.objects.exists())
        self.send(f"Me encargo #{task.pk}",chat=22)
        task.refresh_from_db()
        self.assertTrue(task.accepted_at)
        self.send(f"Asignar {task.pk} a mí")
        task.refresh_from_db()
        self.assertIsNone(task.accepted_at)
        self.assertFalse(AssignmentNotice.objects.exists())
        self.send(f"Asignar {task.pk} a blanca")
        self.assertTrue(AssignmentNotice.objects.exists())
