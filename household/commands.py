"""Small, deterministic household vocabulary shared by the web and the bot."""
import re
from datetime import timedelta, timezone as utc_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import chat_shopping
from .assignments import queue_assignment
from .models import Product, Task, WatchItem
from .serializers import TaskSerializer, WatchSerializer
from .shopping import lock_family
from .natural import WEEKDAYS, parse_when
from .shopping_list import MAX_ITEMS, list_command, split_items
from .tasks import schedule_next, transfer_if_completed


HELP = ("Lista · Inventario · Mis tareas · Ocio\n"
        "Apunta leche, 2 pan y huevos · Añade a la lista papel de cocina · Falta leche\n"
        "Quita leche · Compré leche y pan\n"
        "Recuérdame mañana a las 9 sacar la basura · Recuérdame cada martes tirar el vidrio\n"
        "Tarea montar la cama · Ver serie Severance\n"
        "Asignar 12 a usuario · Hecha 12 · Posponer 12 (una hora) · Posponer 12 mañana\n"
        "Envía la foto o el PDF de un ticket para pasarlo al inventario y a gastos")

REPEAT_WORDS = (
    (re.compile(r"\b(?:cada\s+d[ií]a|todos\s+los\s+d[ií]as|a\s+diario)\b", re.I), "daily"),
    (re.compile(r"\b(?:cada\s+semana|todas\s+las\s+semanas)\b", re.I), "weekly"),
    (re.compile(r"\b(?:cada\s+mes|todos\s+los\s+meses)\b", re.I), "monthly"),
    (re.compile(r"\b(?:cada\s+a[ñn]o|todos\s+los\s+a[ñn]os)\b", re.I), "yearly"),
)
EVERY_WEEKDAY = re.compile(r"\b(?:cada|todos\s+los)\s+(" + "|".join(WEEKDAYS) + r")\b", re.I)
REPEAT_LABELS = {"daily": "cada día", "weekly": "cada semana", "monthly": "cada mes", "yearly": "cada año"}


def to_aware(local):
    """Local wall-clock time of the household -> aware datetime, refusing DST gaps."""
    zone = ZoneInfo(settings.HOUSEHOLD_TIME_ZONE)
    when = local.replace(tzinfo=zone)
    if (when.utcoffset() != when.replace(fold=1).utcoffset() or
            when.astimezone(utc_timezone.utc).astimezone(zone).replace(tzinfo=None) != local):
        raise ValidationError("Elige otra hora fuera del cambio de horario.")
    return when


def local_now():
    return timezone.now().astimezone(ZoneInfo(settings.HOUSEHOLD_TIME_ZONE)).replace(tzinfo=None)


def spoken(when):
    local = when.astimezone(ZoneInfo(settings.HOUSEHOLD_TIME_ZONE))
    days = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    return f"{days[local.weekday()]} {local:%d/%m/%Y %H:%M}"


def create_task(user, family, text, reminder):
    """Create a task from everyday text.

    "mañana a las 9 sacar la basura", "cada martes tirar el vidrio", "montar la cama".
    With `reminder` a date is required ("Recuérdame…"); "Tarea…" also accepts none.
    """
    repeat = ""
    weekday = EVERY_WEEKDAY.search(text)
    if weekday:
        repeat, text = "weekly", text[:weekday.start()] + "el " + weekday[1] + text[weekday.end():]
    else:
        for pattern, value in REPEAT_WORDS:
            if pattern.search(text):
                repeat, text = value, pattern.sub(" ", text, count=1)
                break
    try:
        local, title = parse_when(text, local_now())
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    if not title:
        raise ValidationError("Dime qué hay que hacer. Ejemplo: mañana a las 9 sacar la basura.")
    if local is None and repeat:
        local = local_now().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if local is None and reminder:
        raise ValidationError("No he entendido cuándo. Ejemplo: Recuérdame mañana a las 9 sacar la basura.")
    when = to_aware(local) if local else None
    if when and when <= timezone.now():
        if reminder:
            raise ValidationError("Esa hora ya ha pasado. Elige una fecha futura.")
        when, repeat = None, ""  # "Tarea revisar la factura de hoy" es una tarea sin aviso.
    if when is None:
        title = " ".join(text.split())
    serializer = TaskSerializer(data={"title": title[:1].upper() + title[1:200], "assignee": user.pk,
                                      "remind_at": when, "repeat": repeat}, context={"family": family})
    serializer.is_valid(raise_exception=True)
    task = serializer.save(family=family)
    if when is None:
        return f"Tarea #{task.pk} asignada a ti: {task.title}"
    again = f" · se repite {REPEAT_LABELS[repeat]}" if repeat else ""
    return f"Aviso #{task.pk}: {task.title} · {spoken(when)}{again}"


def remove_from_list(family, products, text):
    lock_family(family)
    removed, missing = [], []
    for _, name in split_items(text, products.values_list("name", flat=True)):
        rows = list(products.filter(name__iexact=name, wanted__gt=0))
        if not rows:
            missing.append(name)
        for product in rows:
            product.wanted = 0
            product.version += 1
            product.save(update_fields=["wanted", "version"])
            removed.append(product.name)
    if not removed:
        raise ValidationError("No está en la lista: " + ", ".join(missing))
    reply = "Quitado de la lista: " + ", ".join(removed)
    return reply + ("\nNo estaba: " + ", ".join(missing) if missing else "")


def add_to_list(family, products, text):
    """Add one or several products to the shopping list.

    "Apunta leche" puts it on the list without asking for an amount: it ensures
    at least one is wanted and never inflates an item already on the list.
    "Apunta 2 leche" keeps the previous behaviour and adds two.
    """
    lock_family(family)
    items = split_items(text, products.values_list("name", flat=True))
    if not items:
        raise ValidationError("Dime qué quieres apuntar. Ejemplo: leche, 2 pan y huevos.")
    if len(items) > MAX_ITEMS:
        raise ValidationError(f"Apunta como máximo {MAX_ITEMS} productos a la vez.")
    added, skipped = [], []
    for quantity, name in items:
        matches = list(products.filter(name__iexact=name)[:2])
        if len(matches) > 1:
            skipped.append(f"{name} (está en varias ubicaciones; elígelo en Hogar)")
            continue
        product = matches[0] if matches else Product(family=family, name=name[:1].upper() + name[1:])
        wanted = product.wanted + quantity if quantity else max(product.wanted, 1)
        if wanted > 1000000:
            skipped.append(f"{name} (cantidad fuera de rango)")
            continue
        if wanted != product.wanted or not product.pk:
            product.wanted = wanted
            product.version += 1
            product.save()
        added.append(f"{product.name} · {product.wanted} {product.unit}")
    if not added:
        raise ValidationError("No he apuntado nada: " + "; ".join(skipped))
    if len(added) == 1 and not skipped:
        return f"En la lista: {added[0]}"
    reply = "En la lista:\n" + "\n".join("· " + line for line in added)
    if skipped:
        reply += "\nSin apuntar: " + "; ".join(skipped)
    return reply


def lines_or_empty(rows, empty):
    return "\n".join(rows) or empty


def family_members(family):
    return get_user_model().objects.filter(profile__family=family, is_active=True).order_by("first_name", "username")


def resolve_assignee(user, family, name):
    members = family_members(family)
    key = " ".join(name.casefold().split())
    if key in {"mí", "mi", "yo"}:
        return members.get(pk=user.pk)
    if re.fullmatch(r"id:\d{1,18}", key):
        matches = list(members.filter(pk=key[3:]))
    elif key.startswith("@"):
        matches = list(members.filter(username__iexact=name.strip()[1:]))
    else:
        matches = []
        for member in members:
            full = " ".join(member.get_full_name().casefold().split())
            if member.username.casefold() == key or full == key or full.startswith(key + " "):
                matches.append(member)
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValidationError("Hay varias personas con ese nombre. Elige el responsable en Asignar tarea o usa @usuario.")
    raise ValidationError("No encuentro ese responsable en tu hogar. Usa Asignar tarea para elegirlo de la lista.")


@transaction.atomic
def interpret(user, family, message):
    text = message.strip().lstrip("/")
    command = text.casefold()
    products = Product.objects.filter(family=family)
    tasks = Task.objects.filter(family=family).exclude(state=Task.State.DONE)
    if command in {"lista", "inventario"}:
        field = "wanted" if command == "lista" else "stock"
        rows = products.filter(**{field + "__gt": 0})
        return lines_or_empty((f"{p.name} · {getattr(p, field)} {p.unit} ({p.get_location_display()})"
                               for p in rows), "La lista está vacía.")
    if command in {"mis tareas", "tareas"}:
        if command == "mis tareas":
            tasks = tasks.filter(assignee=user)
        return lines_or_empty((f"#{t.pk} {t.title} · {t.get_state_display()}" + (" · Aceptada" if t.accepted_at else "") for t in tasks),
                              "No hay tareas pendientes.")
    if command == "ocio":
        return lines_or_empty(WatchItem.objects.filter(family=family, watched=False)
                              .values_list("title", flat=True), "No hay títulos pendientes.")
    match = re.fullmatch(r"(?:recu[eé]rdame|av[ií]same|aviso|recordatorio|recordar)[:,]?\s+(.{1,240})", text, re.I | re.S)
    if match:
        return create_task(user, family, match[1], reminder=True)
    if command.startswith("tarea "):
        return create_task(user, family, text[6:], reminder=False)
    match = re.fullmatch(r"(?:he comprado|compr[eé])[:,]?\s+(.{1,400})", text, re.I | re.S)
    if match:
        items = split_items(match[1], products.values_list("name", flat=True))
        if not items:
            raise ValidationError("Dime qué has comprado. Ejemplo: Compré leche y 2 pan.")
        if len(items) > MAX_ITEMS:
            raise ValidationError(f"Registra como máximo {MAX_ITEMS} productos a la vez.")
        return chat_shopping.propose_many(user, family, items)
    # Órdenes de lista en lenguaje corriente (regla pura en shopping_list.list_command): la frase
    # de la orden nunca es el producto. Los nombres solo se consultan si la orden viene repetida.
    order = list_command(text, products.values_list("name", flat=True))
    if order and order[0] == "remove":
        return remove_from_list(family, products, order[1][:300])
    match = re.fullmatch(r"confirmar compra (\d{1,18})", command)
    if match:
        return chat_shopping.confirm(user, family, match[1])
    accepted = re.fullmatch(r"me encargo #?(\d{1,18})", command)
    if accepted:
        task = get_object_or_404(tasks.select_for_update(), pk=accepted[1], assignee=user)
        if not task.accepted_at:
            task.accepted_at = timezone.now()
            task.save(update_fields=["accepted_at"])
        return f"Confirmado. Te encargas de #{task.pk}: {task.title}."
    match = re.fullmatch(r"asignar #?(\d{1,18}) a (.+)", text, re.I)
    if match:
        task = Task.objects.select_for_update().filter(family=family, pk=match[1]).first()
        if not task:
            raise ValidationError("Esa tarea no está en tu hogar. Consulta Tareas para ver los números disponibles.")
        if task.state == Task.State.DONE:
            raise ValidationError("Esa tarea ya está hecha.")
        assignee = resolve_assignee(user, family, match[2])
        if task.assignee_id == assignee.pk:
            who = "ti" if user.pk == assignee.pk else assignee.get_full_name() or assignee.username
            return f"#{task.pk} {task.title} ya está asignada a {who}."
        previous = task.assignee_id
        task.assignee = assignee
        task.save(update_fields=["assignee"])
        queue_assignment(task, user, previous)
        return f"#{task.pk} {task.title} · Responsable: {assignee.get_full_name() or assignee.username}"
    match = re.fullmatch(r"ver (serie|película|otro) (.+)", text, re.I)
    if match:
        kind = {"serie": "series", "película": "film", "otro": "other"}[match[1].casefold()]
        serializer = WatchSerializer(data={"kind": kind, "title": match[2]})
        serializer.is_valid(raise_exception=True)
        return f"Guardado: {serializer.save(family=family).title}"
    if order:
        return add_to_list(family, products, order[1])
    match = re.fullmatch(r"(hecha|posponer) #?(\d{1,18})(?:\s+(.{1,80}))?", command)
    if match and not (match[1] == "hecha" and match[3]):
        lock_family(family)
        task = get_object_or_404(Task.objects.select_for_update(), family=family, pk=match[2])
        if match[1] == "hecha":
            was_done = task.state == Task.State.DONE
            task.state = Task.State.DONE
            task.save(update_fields=["state"])
            transfer_if_completed(task)
            following = None if was_done else schedule_next(task)
            if following and following.remind_at:
                return f"Hecha: {task.title}\nSiguiente: {spoken(following.remind_at)}"
            return f"Hecha: {task.title}"
        if task.state == Task.State.DONE:
            return f"Ya está hecha: {task.title}"
        if match[3]:
            try:
                local, extra = parse_when(match[3], local_now())
            except ValueError as exc:
                raise ValidationError(str(exc)) from None
            if local is None or extra:
                raise ValidationError("No he entendido hasta cuándo. Ejemplo: Posponer 12 mañana a las 9.")
            task.remind_at = to_aware(local)
            if task.remind_at <= timezone.now():
                raise ValidationError("Esa hora ya ha pasado.")
            task.save(update_fields=["remind_at"])
            return f"Recordatorio pospuesto al {spoken(task.remind_at)}: {task.title}"
        task.remind_at = timezone.now() + timedelta(hours=1)
        task.save(update_fields=["remind_at"])
        return f"Recordatorio pospuesto una hora: {task.title}"
    return HELP
