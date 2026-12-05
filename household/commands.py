"""Small, deterministic household vocabulary shared by the web and the bot."""
import re
from datetime import datetime, timedelta, timezone as utc_timezone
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
from .shopping_list import MAX_ITEMS, split_items
from .tasks import transfer_if_completed


HELP = ("Lista · Inventario · Mis tareas · Ocio\n"
        "Apunta leche, 2 pan y huevos · Tarea montar la cama · Ver serie Severance\n"
        "Aviso DD/MM/AAAA HH:MM Descongelar la cena\n"
        "Compré 4 leche · Asignar 12 a usuario · Hecha 12 · Posponer 12 (una hora)")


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
    match = re.fullmatch(r"aviso (\d{2}/\d{2}/\d{4} \d{2}:\d{2}) (.+)", text, re.I)
    if match:
        zone = ZoneInfo(settings.HOUSEHOLD_TIME_ZONE)
        try:
            local = datetime.strptime(match[1], "%d/%m/%Y %H:%M")
        except ValueError:
            raise ValidationError("Fecha u hora no válida.")
        when = local.replace(tzinfo=zone)
        if (when.utcoffset() != when.replace(fold=1).utcoffset() or
                when.astimezone(utc_timezone.utc).astimezone(zone).replace(tzinfo=None) != local):
            raise ValidationError("Elige otra hora fuera del cambio de horario.")
        if when <= timezone.now():
            raise ValidationError("Elige una fecha futura.")
        serializer = TaskSerializer(data={"title": match[2], "assignee": user.pk, "remind_at": when},
                                    context={"family": family})
        serializer.is_valid(raise_exception=True)
        task = serializer.save(family=family)
        return f"Aviso #{task.pk}: {task.title} · {match[1]} ({zone.key})"
    if command.startswith("tarea "):
        serializer = TaskSerializer(data={"title": text[6:], "assignee": user.pk}, context={"family": family})
        serializer.is_valid(raise_exception=True)
        task = serializer.save(family=family)
        return f"Tarea #{task.pk} asignada a ti: {task.title}"
    match = re.fullmatch(r"compr[eé] ([1-9]\d{0,5}) (.{1,100})", text, re.I)
    if match:
        return chat_shopping.propose(user, family, match[2], int(match[1]))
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
    match = re.fullmatch(r"apunta[:,]?\s+(.{1,500})", text, re.I | re.S)
    if match:
        return add_to_list(family, products, match[1])
    match = re.fullmatch(r"(hecha|posponer) #?(\d{1,18})", command)
    if match:
        lock_family(family)
        task = get_object_or_404(Task.objects.select_for_update(), family=family, pk=match[2])
        if match[1] == "hecha":
            task.state = Task.State.DONE
            task.save(update_fields=["state"])
            transfer_if_completed(task)
            return f"Hecha: {task.title}"
        if task.state == Task.State.DONE:
            return f"Ya está hecha: {task.title}"
        task.remind_at = timezone.now() + timedelta(hours=1)
        task.save(update_fields=["remind_at"])
        return f"Recordatorio pospuesto una hora: {task.title}"
    return HELP
