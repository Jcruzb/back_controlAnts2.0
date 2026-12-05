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
