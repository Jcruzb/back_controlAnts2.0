import io
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError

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
