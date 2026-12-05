"""Outbound-only adapter. Run one polling worker per bot token."""
import hashlib
import json
import time
from datetime import timedelta
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import APIException

from .commands import HELP
from .telegram_menu import HOME, menu_reply
from .models import BotCursor, PreviousTelegramLink, ReminderDelivery, Task, TelegramAccount
from .telegram_transport import TelegramHTTPSHandler


class TelegramUnavailable(Exception):
    def __init__(self, method, reason="transport", retryable=True, retry_after=0):
        super().__init__(f"{method}: {reason}")
        self.retryable = retryable
        self.retry_after = retry_after


class Bot:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.opener = build_opener(TelegramHTTPSHandler())

    def call(self, method, **params):
        request = Request(self.base + method, data=json.dumps(params).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=30) as response:
                payload = json.load(response)
            if payload.get("ok"):
                return payload["result"]
        except HTTPError as exc:
            with exc:
                try:
                    details = json.load(exc)
                except (ValueError, OSError, HTTPException):
                    details = {}
            retry_after = details.get("parameters", {}).get("retry_after", 0) if isinstance(details, dict) else 0
            error = TelegramUnavailable(method, f"HTTP {exc.code}", exc.code == 429 or exc.code >= 500,
                                        retry_after if isinstance(retry_after, int) else 0)
        except (URLError, OSError, ValueError, HTTPException) as exc:
            # Only log the class: exception messages may contain the bot token.
            error = TelegramUnavailable(method, type(exc).__name__)
        else:
            error = TelegramUnavailable(method, "invalid response", retryable=False)
        raise error

    def send_reply(self, **params):
        # Retry only this outgoing message; never run the household command twice.
        for attempt in range(3):
            try:
                return self.call("sendMessage", **params)
            except TelegramUnavailable as exc:
                if not exc.retryable or attempt == 2 or exc.retry_after > 60:
                    raise
                time.sleep(max(2 ** attempt, exc.retry_after))


def link(chat, code):
    digest = hashlib.sha256(code.encode()).hexdigest()
    now = timezone.now()
    previous = PreviousTelegramLink.objects.filter(code_hash=digest, expires__gt=now)
    candidates = active_accounts().filter(Q(code_hash=digest, expires__gt=now) |
                                          Q(pk__in=previous.values("account_id")))
    account_id = candidates.values_list("pk", flat=True).first()
    account = active_accounts().select_for_update(of=("self",)).filter(pk=account_id).first()
    if active_accounts().filter(chat_id=chat).exists():
        return "Este chat ya está vinculado.\n" + HELP
    if not account or account.chat_id is not None:
        return "Enlace caducado o utilizado. Abre un enlace personal desde Hogar en ControlAnts."
    now = timezone.now()
    if not ((account.code_hash == digest and account.expires and account.expires > now)
            or previous.filter(account=account, expires__gt=now).exists()):
        return "Enlace caducado o utilizado. Abre un enlace personal desde Hogar en ControlAnts."
    PreviousTelegramLink.objects.filter(account=account).delete()
    account.chat_id = chat
    account.code_hash = ""
    account.expires = None
    account.save(update_fields=["chat_id", "code_hash", "expires"])
    return "Cuenta vinculada.\n" + HELP


def active_accounts():
    return TelegramAccount.objects.filter(user__is_active=True, user__profile__family_id=F("family_id"))


def next_offset(cursor):
    # Telegram may restart update numbering after a week without new updates.
    if cursor.last_update_at and timezone.now() - cursor.last_update_at > timedelta(days=6):
        return 0
    return cursor.next_update


@transaction.atomic
def handle_update(update, bot=None):
    cursor, _ = BotCursor.objects.select_for_update().get_or_create(pk=1)
    if update["update_id"] < next_offset(cursor):
        return None
    cursor.next_update = update["update_id"] + 1
    cursor.last_update_at = timezone.now()
    cursor.save(update_fields=["next_update", "last_update_at"])
    message = update.get("message", {})
    pressed = update.get("callback_query")
    if pressed:
        # Un botón pegado a un mensaje vale como si la persona hubiera escrito su orden.
        message = {"chat": pressed.get("message", {}).get("chat", {}), "from": pressed.get("from", {}),
                   "text": pressed.get("data", "")}
    chat = message.get("chat", {})
    if chat.get("type") != "private" or chat.get("id") != message.get("from", {}).get("id"):
        return None
    chat_id = chat["id"]
    text = message.get("text", "").strip()
    if text.startswith("/start "):
        reply = link(chat_id, text[7:].strip())
        return chat_id, reply, HOME if active_accounts().filter(chat_id=chat_id).exists() else None
    account = active_accounts().filter(chat_id=chat_id).select_related("user", "family").first()
    if not account:
        return chat_id, "Vincula tu cuenta desde Hogar en ControlAnts.", None
    markup = HOME
    try:
        reply, markup = menu_reply(account, message, bot=bot)
    except Http404:
        reply = "Ese elemento no está disponible en tu hogar."
    except APIException as exc:
        detail = exc.detail
        if isinstance(detail, list):
            detail = detail[0]
        reply = str(detail) if isinstance(detail, str) else "Revisa los datos de la orden en Hogar."
    return chat_id, reply, markup


def deliver_reminders(bot):
    due = Task.objects.filter(remind_at__lte=timezone.now()).exclude(state=Task.State.DONE)
    for task in due.iterator():
        accounts = active_accounts().filter(family=task.family_id, chat_id__isnull=False)
        if task.assignee_id:
            accounts = accounts.filter(user_id=task.assignee_id)
        handled = ReminderDelivery.objects.filter(
            task=task, account_id=OuterRef("pk"), scheduled=task.remind_at
        ).filter(Q(sent=True) | Q(retry_at__gt=timezone.now()))
        for account in accounts.filter(~Exists(handled)):
            with transaction.atomic():
                # Recheck after a concurrent completion, reassignment or postponement.
                current = Task.objects.select_for_update().filter(
                    Q(assignee__isnull=True) | Q(assignee_id=account.user_id),
                    pk=task.pk, remind_at=task.remind_at).exclude(state=Task.State.DONE).first()
                if not current:
                    continue
                target = active_accounts().select_for_update(of=("self",)).filter(
                    pk=account.pk, family_id=current.family_id, chat_id__isnull=False).first()
                if not target:
                    continue
                receipt, _ = ReminderDelivery.objects.get_or_create(
                    account=target, task=current, scheduled=current.remind_at)
                if receipt.sent or receipt.retry_at and receipt.retry_at > timezone.now():
                    continue
                try:
                    bot.call("sendMessage", chat_id=target.chat_id, text=current.title,
                             reply_markup={"keyboard": [[f"Hecha {current.pk}", f"Posponer {current.pk}"],
                                                        [f"Posponer {current.pk} mañana"]],
                                           "resize_keyboard": True, "one_time_keyboard": True})
                except TelegramUnavailable:
                    receipt.failures += 1
                    delay = min(3600, 30 * 2 ** min(receipt.failures - 1, 7))
                    receipt.retry_at = timezone.now() + timedelta(seconds=delay)
                    receipt.save(update_fields=["failures", "retry_at"])
                else:
                    receipt.sent = True
                    receipt.save(update_fields=["sent"])
