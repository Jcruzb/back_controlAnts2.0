"""Avisos por Telegram que salen solos: ritmo de gasto, umbral de presupuesto y resumen semanal.

Pocos y con tope: cada aviso se envía una vez por cuenta (modelo Notice).
"""
import time
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from core import period_rules
from core.models import DebtBudgetLink, Expense
from core.periods import current_label, period_range
from core.services.budget_service import BudgetService
from . import debt_repayment_rules, pace_rules
from .models import Notice, Product, TelegramAccount
from .rhythm import due_products

MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
EVERY_SECONDS = 15 * 60
PACE_PERIODS = 3  # periodos anteriores con los que se compara el ritmo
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


def repayment_names_by_category(family):
    """Solo las categorías de cuotas vinculadas a deudas de esta familia."""
    names = {}
    links = DebtBudgetLink.objects.filter(
        debt__family=family, recurring__family=family, recurring__category__family=family,
    ).values_list("recurring__category_id", "debt__name", "debt__lender")
    for category_id, debt_name, lender in links:
        names.setdefault(category_id, set()).update((debt_name, lender))
    return names


def free_spent(family, label, until, debt_names=None):
    """Gasto libre: sin pagos fijos, planificados, financiaciones ni amortizaciones claras."""
    free = Expense.objects.filter(
        month__family=family, month__year=label[0], month__month=label[1], date__lte=until,
        recurring_payment__isnull=True, planned_expense__isnull=True,
        planned_expense_plan__isnull=True, financing_payment__isnull=True,
    )
    if debt_names is None:
        debt_names = repayment_names_by_category(family)
    if not debt_names:
        return free.aggregate(total=Sum("amount"))["total"] or 0
    # Una sola lectura de gastos por periodo evita restar dos instantáneas
    # distintas si se registra un gasto al mismo tiempo que el aviso.
    rows = free.values_list("category_id", "description", "amount").iterator()
    return sum((amount for category, description, amount in rows
                if not debt_repayment_rules.is_debt_repayment(description, debt_names.get(category, ()))),
               Decimal(0))


def pace_line(family, label, today):
    """Texto del aviso de ritmo si el gasto libre va claramente por encima de lo habitual."""
    first, last = period_range(family, *label)
    day = (today - first).days + 1
    if not pace_rules.MIN_DAY <= day <= (last - first).days + 1:
        return None
    debt_names = repayment_names_by_category(family)
    previous = []
    for back in range(1, PACE_PERIODS + 1):
        earlier = period_rules.shift(*label, -back)
        start = period_range(family, *earlier)[0]
        previous.append(free_spent(family, earlier, start + timedelta(days=day - 1), debt_names))
    found = pace_rules.pace(day, free_spent(family, label, today, debt_names), previous)
    return pace_rules.text(day, found) if found else None


def pace_message(account, label, period, today, seen):
    """Aviso de ritmo: uno por periodo y cuenta, y nunca después del aviso del 80 % o el 100 %.

    seen guarda el cálculo de cada familia para no repetirlo con cada una de sus cuentas.
    """
    try:
        if Notice.objects.filter(account=account, kind__in=("budget", "pace"), key__startswith=period).exists():
            return None
        if account.family_id not in seen:
            seen[account.family_id] = pace_line(account.family, label, today)
        line = seen[account.family_id]
        return line if line and once(account, "pace", period) else None
    except Exception as exc:  # no puede llevarse por delante los demás avisos
        print(f"pace skipped: {type(exc).__name__}", flush=True)
        return None


def due_names(family, limit=6):
    """Productos que toca reponer y no están ya en la lista."""
    due = due_products(family)
    return list(Product.objects.filter(family=family, pk__in=due, wanted=0)
                .order_by("name").values_list("name", flat=True)[:limit])


def messages(account, now, seen=None):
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
    pace = pace_message(account, label, period, now.date(), {} if seen is None else seen)
    if pace:
        found.append((pace, None))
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
    sent, seen = 0, {}
    accounts = TelegramAccount.objects.filter(
        user__is_active=True, chat_id__isnull=False).select_related("family", "user")
    for account in accounts:
        try:
            for text, markup in messages(account, now, seen):
                bot.call("sendMessage", chat_id=account.chat_id, text=text,
                         **({"reply_markup": markup} if markup else {}))
                sent += 1
        except Exception as exc:  # un aviso que falla nunca debe parar el bot
            print(f"digest skipped: {type(exc).__name__}", flush=True)
    return sent
