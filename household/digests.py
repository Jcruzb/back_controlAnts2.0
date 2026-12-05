"""Avisos por Telegram que salen solos: umbral de presupuesto y resumen semanal.

Pocos y con tope: cada aviso se envía una vez por cuenta (modelo Notice).
"""
import time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.periods import current_label
from core.services.budget_service import BudgetService
from .models import Notice, Product, TelegramAccount
from .rhythm import due_products

MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
EVERY_SECONDS = 15 * 60
_last_run = 0.0


def euros(value):
    return f"{float(value):.2f}".replace(".", ",") + " €"


def once(account, kind, key):
    """True la primera vez que se pide ese aviso para esa cuenta."""
    try:
        with transaction.atomic():
            Notice.objects.create(family=account.family, account=account, kind=kind, key=key)
        return True
    except IntegrityError:
        return False


def budget_line(family):
    year, month = current_label(family)
    data = BudgetService(family=family, year=year, month=month).build_budget()
    planned, spent = float(data.get("total_planned") or 0), float(data.get("actual_spent") or 0)
    percent = round(spent / planned * 100) if planned > 0 else 0
    return (year, month), percent, f"Lleváis gastado {euros(spent)} de {euros(planned)} en {MONTHS[month - 1]} ({percent} %)."


def due_names(family, limit=6):
    """Productos que toca reponer y no están ya en la lista."""
    due = due_products(family)
    return list(Product.objects.filter(family=family, pk__in=due, wanted=0)
                .order_by("name").values_list("name", flat=True)[:limit])


def messages(account, now):
    """Avisos pendientes para una cuenta: [(texto, reply_markup o None)]."""
    family = account.family
    label, percent, line = budget_line(family)
    period = f"{label[0]}-{label[1]:02d}"
    found = []
    for threshold, lead in ((100, "Habéis superado el presupuesto."), (80, "Vais por el 80 % del presupuesto.")):
        if percent >= threshold:
            if once(account, "budget", f"{period}:{threshold}"):
                found.append((f"{lead} {line}", None))
            break
    if now.weekday() == 6 and now.hour >= 10:
        week = now.strftime("%G-W%V")
        if once(account, "weekly", week):
            text, markup = f"Resumen de la semana. {line}", None
            names = due_names(family)
            if names:
                text += "\nPor vuestro ritmo de compra, toca reponer: " + ", ".join(names) + "."
                markup = {"inline_keyboard": [[{"text": "Apuntar " + name, "callback_data": ("Apunta " + name)[:64]}]
                                              for name in names if len(("Apunta " + name).encode()) <= 64]}
            found.append((text, markup))
    return found


def deliver_digests(bot, force=False):
    """Se llama en cada vuelta del trabajador; solo trabaja cada 15 minutos."""
    global _last_run
    if not force and time.monotonic() - _last_run < EVERY_SECONDS:
        return 0
    _last_run = time.monotonic()
    now = timezone.now().astimezone(ZoneInfo(settings.HOUSEHOLD_TIME_ZONE))
    sent = 0
    accounts = TelegramAccount.objects.filter(
        user__is_active=True, chat_id__isnull=False).select_related("family", "user")
    for account in accounts:
        try:
            for text, markup in messages(account, now):
                bot.call("sendMessage", chat_id=account.chat_id, text=text,
                         **({"reply_markup": markup} if markup else {}))
                sent += 1
        except Exception as exc:  # un aviso que falla nunca debe parar el bot
            print(f"digest skipped: {type(exc).__name__}", flush=True)
    return sent
