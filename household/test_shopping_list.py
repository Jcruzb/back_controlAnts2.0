import io
import json
from unittest.mock import MagicMock, Mock, patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from .models import Product, TelegramAccount
from .shopping_list import split_items
from .telegram import handle_update
from .telegram_menu import PROMPTS
from .voice import transcribe


class SplitItemsTests(SimpleTestCase):
    def test_lists_with_and_without_quantities(self):
        self.assertEqual(split_items("Leche, 2 pan y huevos."), [(None, "Leche"), (2, "pan"), (None, "huevos")])
        self.assertEqual(split_items("dos de leche y una barra de pan"), [(2, "leche"), (1, "barra de pan")])
        self.assertEqual(split_items("tomates\nqueso; 3 yogures"), [(None, "tomates"), (None, "queso"), (3, "yogures")])

    def test_known_name_with_conjunction_is_not_split(self):
        self.assertEqual(split_items("sal y pimienta, aceite", ["Sal y pimienta"]),
                         [(None, "sal y pimienta"), (None, "aceite")])


class AddToListTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("list-user")
        self.family = user.profile.family
        self.account = TelegramAccount.objects.create(user=user, family=self.family, chat_id=51)
        Product.objects.create(family=self.family, name="Leche", wanted=3)
        self.sequence = 0

    def send(self, text=None, parent=None, voice=None, bot=None):
        self.sequence += 1
        message = {"chat": {"type": "private", "id": 51}, "from": {"id": 51}}
        if text is not None:
            message["text"] = text
        if voice:
            message["voice"] = voice
        if parent:
            message["reply_to_message"] = {"text": parent, "from": {"is_bot": True}}
        return handle_update({"update_id": self.sequence, "message": message}, bot=bot)

    def wanted(self, name):
        return Product.objects.get(family=self.family, name__iexact=name).wanted

    def test_several_products_without_quantity(self):
        reply = self.send("Apunta leche, 2 pan y huevos")[1]
        self.assertIn("Pan · 2", reply)
        self.assertEqual((self.wanted("leche"), self.wanted("pan"), self.wanted("huevos")), (3, 2, 1))

    def test_bare_name_never_inflates_and_quantity_still_adds(self):
        self.send("Apunta leche")
        self.assertEqual(self.wanted("leche"), 3)
        self.send("Apunta 2 leche")
        self.assertEqual(self.wanted("leche"), 5)

    def test_guided_prompt_accepts_a_list(self):
        self.send("leche y pan", parent=PROMPTS["Añadir producto"][0])
        self.assertEqual(self.wanted("pan"), 1)

    @override_settings(OPENAI_API_KEY="test", TELEGRAM_VOICE_MODEL="test-model")
    def test_voice_note_is_handled_like_text(self):
        bot = Mock(base="https://api.telegram.org/botX/")
        bot.call.return_value = {"file_path": "voice/file_1.oga", "file_size": 100}
        bot.opener.open.return_value.__enter__.return_value.read.return_value = b"audio"
        answer = io.BytesIO(json.dumps({"text": "Apunta pan y huevos."}).encode())
        response = MagicMock()
        response.__enter__.return_value = answer
        with patch("household.voice.urlopen", return_value=response):
            reply = self.send(voice={"file_id": "abc", "duration": 3, "file_size": 100}, bot=bot)[1]
        self.assertIn("«Apunta pan y huevos»", reply)
        self.assertEqual((self.wanted("pan"), self.wanted("huevos")), (1, 1))

    @override_settings(OPENAI_API_KEY="")
    def test_voice_disabled_without_key(self):
        reply = self.send(voice={"file_id": "abc", "duration": 3}, bot=Mock())[1]
        self.assertIn("no están activadas", reply)

    @override_settings(OPENAI_API_KEY="test", TELEGRAM_VOICE_MODEL="test-model")
    def test_long_voice_note_is_rejected_before_download(self):
        bot = Mock()
        with self.assertRaises(Exception):
            transcribe(bot, {"file_id": "abc", "duration": 600})
        bot.call.assert_not_called()


class HouseholdExtrasTests(TestCase):
    """Borrado, stock mínimo, repetición, lenguaje natural y compra múltiple."""

    def setUp(self):
        self.user = User.objects.create_user("extras-user")
        self.family = self.user.profile.family
        self.client.force_login(self.user)

    def command(self, message):
        return self.client.post("/api/household/command/", {"message": message}, content_type="application/json")

    def patch(self, path, body):
        return self.client.patch("/api/household/" + path + "/", body, content_type="application/json")

    def test_delete_is_scoped_to_the_family(self):
        mine = Product.objects.create(family=self.family, name="Arroz")
        other = User.objects.create_user("extras-other")
        theirs = Product.objects.create(family=other.profile.family, name="Arroz")
        self.assertEqual(self.client.delete(f"/api/household/products/{theirs.pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/household/products/{mine.pk}/").status_code, 204)
        self.assertTrue(Product.objects.filter(pk=theirs.pk).exists())

    def test_min_stock_puts_the_product_back_on_the_list(self):
        product = Product.objects.create(family=self.family, name="Café", stock=3, min_stock=2)
        self.patch(f"products/{product.pk}", {"stock": 0, "version": 1})
        product.refresh_from_db()
        self.assertEqual(product.wanted, 2)

    def test_natural_reminder_and_repeat(self):
        reply = self.command("Recuérdame cada martes a las 20:00 sacar el vidrio").json()["reply"]
        from .models import Task
        task = Task.objects.get()
        self.assertEqual((task.title, task.repeat), ("Sacar el vidrio", "weekly"))
        self.assertIn("se repite cada semana", reply)
        self.assertEqual(self.patch(f"tasks/{task.pk}", {"state": "done"}).status_code, 200)
        following = Task.objects.exclude(pk=task.pk).get()
        self.assertEqual(following.state, "open")
        self.assertGreater(following.remind_at, task.remind_at)
        self.patch(f"tasks/{task.pk}", {"notes": "x"})
        self.assertEqual(Task.objects.count(), 2)

    def test_purchase_of_several_products_without_quantity(self):
        milk = Product.objects.create(family=self.family, name="Leche", wanted=3)
        bread = Product.objects.create(family=self.family, name="Pan", wanted=0)
        reply = self.command("Compré leche y 2 pan").json()["reply"]
        self.assertEqual(self.command(reply.split("Para aceptar: ")[1]).status_code, 200)
        milk.refresh_from_db(), bread.refresh_from_db()
        self.assertEqual((milk.stock, milk.wanted, bread.stock), (3, 0, 2))

    def test_remove_from_list(self):
        Product.objects.create(family=self.family, name="Leche", wanted=3)
        self.assertIn("Quitado", self.command("Quita leche de la lista").json()["reply"])
        self.assertEqual(Product.objects.get().wanted, 0)
