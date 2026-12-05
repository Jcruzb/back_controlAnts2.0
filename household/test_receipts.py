from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APITestCase

from core.models import Category, Expense
from .models import Product, Purchase, ReceiptAlias, ReceiptScan, TelegramAccount
from .telegram import handle_update

TODAY = date.today().isoformat()
PARSED = {"store": "Carrefour", "date": TODAY, "total": 1039, "adjust": 0, "ok": True, "lines": [
    {"text": "LECHE SEMI SIN 1L", "quantity": 6, "amount": 564},
    {"text": "PAN DE MOLDE 820G", "quantity": 1, "amount": 115},
    {"text": "MUG STONEWARE 390ML", "quantity": 1, "amount": 360},
]}


class ReceiptTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user("ticket-user")
        self.family = self.user.profile.family
        self.category = Category.objects.create(family=self.family, name="Supermercado")
        self.milk = Product.objects.create(family=self.family, name="Leche", wanted=4, stock=1)
        self.client.force_authenticate(self.user)
        self.seq = 0

    def upload(self, content=b"%PDF-ticket"):
        with patch("household.receipts.read", return_value=(PARSED, "rules")) as reader:
            response = self.client.post("/api/household/receipts/",
                                        {"file": SimpleUploadedFile("t.pdf", content, "application/pdf")},
                                        format="multipart")
        return response, reader

    def choices(self, plan, **changes):
        return {"store": plan["store"], "date": plan["date"], "total": plan["total"], "category": self.category.pk,
                "lines": [{"index": row["index"], "keep": row["keep"], "product": row["product"], "name": row["name"]}
                          for row in plan["lines"]], **changes}

    def test_scan_review_confirm_and_learning(self):
        response, _ = self.upload()
        self.assertEqual(response.status_code, 201, response.data)
        plan = response.data
        self.assertEqual([row["match"] for row in plan["lines"]], ["guess", "new", "new"])
        self.assertEqual((plan["lines"][0]["product"], plan["total"], plan["category"]), (self.milk.pk, "10.39", None))
        body = self.choices(plan)
        body["lines"][2]["keep"] = False  # la taza no va al inventario
        url = f"/api/household/receipts/{plan['id']}/confirm/"
        first = self.client.post(url, body, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(self.client.post(url, body, format="json").status_code, 200)
        self.milk.refresh_from_db()
        self.assertEqual((self.milk.stock, self.milk.wanted, self.milk.last_price, self.milk.last_store),
                         (7, 0, Decimal("0.94"), "Carrefour"))
        bread = Product.objects.get(family=self.family, name="Pan de molde 820g")
        self.assertEqual(bread.stock, 1)
        self.assertFalse(Product.objects.filter(name__istartswith="Mug").exists())
        expense = Expense.objects.get()
        self.assertEqual((expense.amount, expense.description, expense.category_id),
                         (Decimal("10.39"), "Carrefour", self.category.pk))
        self.assertEqual(Purchase.objects.count(), 1)
        self.assertEqual(ReceiptAlias.objects.filter(family=self.family, product=None).count(), 1)

        # El siguiente ticket de la misma tienda ya llega emparejado, con categoría y aviso de repetido.
        again, reader = self.upload(b"%PDF-otro")
        self.assertEqual([(row["match"], row["keep"]) for row in again.data["lines"]],
                         [("learned", True), ("learned", True), ("learned", False)])
        self.assertEqual((again.data["category"], again.data["duplicate"]), (self.category.pk, first.data["id"]))
        # El mismo archivo no se vuelve a leer.
        same, reader = self.upload(b"%PDF-otro")
        reader.assert_not_called()
        self.assertEqual(same.data["id"], again.data["id"])

    def test_expense_only_and_nothing_to_save(self):
        plan = self.upload()[0].data
        url = f"/api/household/receipts/{plan['id']}/confirm/"
        empty = self.client.post(url, self.choices(plan, category=None, inventory=False), format="json")
        self.assertEqual(empty.status_code, 400)
        done = self.client.post(url, self.choices(plan, inventory=False), format="json")
        self.assertEqual(done.status_code, 201, done.data)
        self.milk.refresh_from_db()
        self.assertEqual((self.milk.stock, Expense.objects.count(), ReceiptAlias.objects.count()), (1, 1, 0))

    def test_other_family_cannot_see_or_confirm(self):
        plan = self.upload()[0].data
        self.client.force_authenticate(User.objects.create_user("vecino"))
        self.assertEqual(self.client.get(f"/api/household/receipts/{plan['id']}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/household/receipts/{plan['id']}/confirm/",
                                          self.choices(plan), format="json").status_code, 404)
        self.assertEqual(self.client.get("/api/household/receipts/").data, [])

    def send(self, text="", **extra):
        self.seq += 1
        self.last = handle_update({"update_id": self.seq, "message": {
            "chat": {"id": 77, "type": "private"}, "from": {"id": 77}, "text": text, **extra}})
        return self.last[1]

    def press(self, data):
        self.seq += 1
        self.last = handle_update({"update_id": self.seq, "callback_query": {
            "id": "q", "from": {"id": 77}, "data": data,
            "message": {"chat": {"id": 77, "type": "private"}}}})
        return self.last[1]

    def test_telegram_pdf_asks_category_then_saves(self):
        TelegramAccount.objects.create(user=self.user, family=self.family, chat_id=77)
        with patch("household.receipts.download", return_value=b"%PDF-x"), \
                patch("household.receipts.read", return_value=(PARSED, "rules")):
            reply = self.send(document={"file_id": "f", "mime_type": "application/pdf"})
        self.assertIn("Carrefour", reply)
        self.assertIn("cuadran", reply)
        record = ReceiptScan.objects.get()
        buttons = [button for row in self.last[2]["inline_keyboard"] for button in row]
        data = f"Guardar ticket {record.pk} cat {self.category.pk}"
        self.assertIn({"text": "Supermercado", "callback_data": data}, buttons)
        self.assertTrue(all(len(button["callback_data"].encode()) <= 64 for button in buttons))
        self.assertIn("Ticket guardado", self.press(data))
        self.assertIn("ya estaba guardado", self.send(f"Guardar ticket {record.pk} en Supermercado"))
        self.milk.refresh_from_db()
        self.assertEqual((self.milk.stock, self.milk.wanted, Expense.objects.count()), (7, 0, 1))

    def test_telegram_discard(self):
        TelegramAccount.objects.create(user=self.user, family=self.family, chat_id=77)
        with patch("household.receipts.download", return_value=b"img"), \
                patch("household.receipts.read", return_value=(PARSED, "ocr")):
            self.send(photo=[{"file_id": "f"}])
        record = ReceiptScan.objects.get()
        self.assertIn({"text": "🗑 Descartar ticket", "callback_data": f"Descartar ticket {record.pk}"},
                      self.last[2]["inline_keyboard"][-1])
        self.assertIn("descartado", self.press(f"Descartar ticket {record.pk}"))
        self.assertEqual((ReceiptScan.objects.count(), Expense.objects.count()), (0, 0))
