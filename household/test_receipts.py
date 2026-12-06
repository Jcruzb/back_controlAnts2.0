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
        bread = Product.objects.get(family=self.family, name="Pan de molde")
        self.assertEqual((bread.stock, bread.aisle), (1, "Panadería"))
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

    def scan_with(self, content, **changes):
        with patch("household.receipts.read", return_value=({**PARSED, **changes}, "ai")):
            return self.client.post("/api/household/receipts/",
                                    {"file": SimpleUploadedFile("t.pdf", content, "application/pdf")},
                                    format="multipart").data

    def test_clean_store_and_names_keep_what_was_learned_with_the_old_name(self):
        raw = "LIDL SUPERMERCADOS S.A.U"
        # Lo que dejó un ticket anterior a los nombres limpios: alias, huella y gasto con la tienda cruda.
        from core.periods import month_for
        from .receipts import fingerprint
        old_key = "lidl supermercados s a u"
        ReceiptAlias.objects.create(family=self.family, store=old_key, text="pan de molde 820g", product=self.milk)
        ReceiptAlias.objects.create(family=self.family, store=old_key, text="mug stoneware 390ml", product=None)
        Purchase.objects.create(family=self.family, actor=self.user, key="7f1f0e0e-0000-4000-8000-000000000001",
                                request_data={}, fingerprint=fingerprint(raw, TODAY, 1039))
        Expense.objects.create(month=month_for(self.family, date.today()), user=self.user, payer=self.user,
                               category=self.category, amount=Decimal("5"), date=date.today(), description=raw)
        plan = self.scan_with(b"%PDF-lidl", store=raw)
        self.assertEqual(plan["store"], "Lidl")
        self.assertEqual([(row["match"], row["keep"]) for row in plan["lines"]],
                         [("guess", True), ("learned", True), ("learned", False)])
        self.assertEqual(plan["category"], self.category.pk)
        self.assertIsNotNone(plan["duplicate"])
        # El mismo ticket leído por reglas llega como «Lidl»: encuentra lo mismo.
        again = self.scan_with(b"%PDF-lidl-2", store="Lidl")
        self.assertEqual([row["match"] for row in again["lines"]], ["guess", "learned", "learned"])
        self.assertEqual((again["category"], again["duplicate"]), (plan["category"], plan["duplicate"]))
        done = self.client.post(f"/api/household/receipts/{plan['id']}/confirm/", self.choices(plan), format="json")
        self.assertEqual(done.status_code, 201, done.data)
        self.assertIn("en Lidl", done.data["message"])
        self.milk.refresh_from_db()
        self.assertEqual(self.milk.last_store, "Lidl")
        self.assertEqual(Expense.objects.order_by("-pk").first().description, "Lidl")
        self.assertEqual(set(self.milk.prices.values_list("store", flat=True)), {"Lidl"})
        # Un precio antiguo con la tienda cruda cuenta como la misma tienda al comparar.
        from datetime import timedelta
        from .models import PriceRecord
        from .prices import summary as price_summary
        PriceRecord.objects.create(family=self.family, product=self.milk, store=raw, price=Decimal("0.80"),
                                   day=date.today() - timedelta(days=30))
        prices = price_summary(self.family)[self.milk.pk]
        self.assertEqual([row["store"] for row in prices["stores"]], ["Lidl"])
        self.assertEqual(prices["change"], 18)
        self.assertEqual(PriceRecord.objects.filter(store=raw).count(), 1)
        # Lo nuevo se aprende con la clave limpia; las filas antiguas siguen intactas.
        self.assertTrue(ReceiptAlias.objects.filter(family=self.family, store="lidl", text="leche semi sin 1l").exists())
        self.assertEqual(ReceiptAlias.objects.filter(family=self.family, store=old_key).count(), 2)
        self.assertTrue(Purchase.objects.filter(fingerprint=fingerprint("Lidl", TODAY, 1039)).exists())

    def test_new_lines_come_with_clean_names_and_possible_duplicates(self):
        oat = Product.objects.create(family=self.family, name="leche de avena")
        Product.objects.create(family=self.family, name="Papel higiénico")
        lines = [{"text": "BEBIDA AVENA BARISTA", "quantity": 2, "amount": 230},
                 {"text": "SIN LACTOSA SEMIDESN", "quantity": 1, "amount": 564},
                 {"text": "PAPEL COCINA 3U", "quantity": 1, "amount": 245}]
        plan = self.scan_with(b"%PDF-nuevo", lines=lines)
        rows = plan["lines"]
        self.assertEqual([row["match"] for row in rows], ["new", "new", "new"])
        self.assertEqual([row["product"] for row in rows], [None, None, None])  # solo informa, no preselecciona
        self.assertEqual([row["name"] for row in rows],
                         ["Bebida avena barista", "Leche semidesnatada sin lactosa", "Papel cocina"])
        self.assertEqual(rows[0]["candidates"], [{"id": oat.pk, "name": "leche de avena"}])
        self.assertEqual(rows[1]["candidates"], [{"id": self.milk.pk, "name": "Leche"}])
        self.assertEqual(rows[2]["candidates"], [])
        # Si el nombre limpio ya existe tal cual, se fundiría al confirmar: se enseña como «creo que es».
        existing = Product.objects.create(family=self.family, name="Papel cocina")
        row = self.client.get(f"/api/household/receipts/{plan['id']}/").data["lines"][2]
        self.assertEqual((row["match"], row["product"], row["name"], row["candidates"]),
                         ("guess", existing.pk, "Papel cocina", []))
        guessed = self.upload(b"%PDF-conocido")[0].data["lines"][0]
        self.assertEqual((guessed["match"], guessed["candidates"]), ("guess", []))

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
        self.assertIn("🧾 Carrefour ·", reply)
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

    def test_telegram_summary_shows_the_clean_store(self):
        TelegramAccount.objects.create(user=self.user, family=self.family, chat_id=77)
        raw = {**PARSED, "store": "LIDL SUPERMERCADOS S.A.U"}
        with patch("household.receipts.download", return_value=b"img"), \
                patch("household.receipts.read", return_value=(raw, "ai")):
            reply = self.send(photo=[{"file_id": "f"}])
        self.assertIn("🧾 Lidl ·", reply)
        self.assertNotIn("S.A.U", reply)
        record = ReceiptScan.objects.get()
        self.assertIn("en Lidl", self.press(f"Guardar ticket {record.pk} cat {self.category.pk}"))
        self.assertEqual(Expense.objects.get().description, "Lidl")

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
