import os
import time
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from household.assignments import deliver_assignments
from household.digests import deliver_digests
from household.models import BotCursor
from household.telegram import Bot, TelegramUnavailable, deliver_reminders, handle_update, next_offset


class Command(BaseCommand):
    help = "Recibe órdenes privadas y envía recordatorios del hogar por Telegram."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        if not token:
            raise CommandError("Configura TELEGRAM_BOT_TOKEN en el entorno del backend.")
        bot = Bot(token)
        while True:
            close_old_connections()
            try:
                deliver_assignments(bot)
                deliver_reminders(bot)
                deliver_digests(bot)
                cursor, _ = BotCursor.objects.get_or_create(pk=1)
                updates = bot.call("getUpdates", offset=next_offset(cursor), timeout=0 if options["once"] else 10,
                                   allowed_updates=["message", "callback_query"])
                batch_received = time.time()
                batch_started = time.monotonic()
                for update in updates:
                    self.process_update(bot, update, batch_received, batch_started)
            except TelegramUnavailable as exc:
                self.stderr.write(f"Telegram no disponible ({exc}).")
                if options["once"]:
                    raise CommandError("Ciclo incompleto.")
                time.sleep(5)
            if options["once"]:
                return


    def process_update(self, bot, update, batch_received, batch_started):
        started = time.monotonic()
        result = handle_update(update, bot=bot)
        pressed = update.get("callback_query")
        if pressed:
            try:
                # Quita el reloj de espera del botón; si falla, la respuesta llega igual.
                bot.call("answerCallbackQuery", callback_query_id=pressed["id"])
            except TelegramUnavailable:
                pass
        if not result:
            return
        chat, reply, markup = result
        sending = time.monotonic()
        outcome = "error"
        try:
            for start in range(0, len(reply), 4000):
                options = {"reply_markup": markup} if markup and start + 4000 >= len(reply) else {}
                bot.send_reply(chat_id=chat, text=reply[start:start + 4000], **options)
            outcome = "accepted"
        finally:
            # Telegram timestamps have one-second resolution. Never log text or chat IDs.
            sent_at = update.get("message", {}).get("date")
            age_seconds = int(batch_received) - sent_at if isinstance(sent_at, int) else "unknown"
            self.stderr.write(f"Nilo reply={outcome} inbound_age_s={age_seconds} "
                              f"batch_queue_ms={(started - batch_started) * 1000:.0f} "
                              f"work_ms={(sending - started) * 1000:.0f} "
                              f"send_ms={(time.monotonic() - sending) * 1000:.0f}")
