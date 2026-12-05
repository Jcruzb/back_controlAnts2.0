"""Reviewed purchases and expenses, scoped to a linked chat and a versioned draft."""
import re
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.models import Category, Expense
from .models import Product, TelegramBasket
from .receipt_ocr import read_photo
from .shopping import checkout, record_expense

PAGE = 8
LABEL = re.compile(r"(.+) · B(\d{1,18})\.(\d{1,12})$")
COST = re.compile(r"(.{1,150}?)\s+(\d{1,8}(?:[.,]\d{1,2})?)\s*€?", re.S)


def today():
    return timezone.now().astimezone(ZoneInfo(settings.HOUSEHOLD_TIME_ZONE)).date()


def tag(draft):
    return f" · B{draft.pk}.{draft.revision}"


def panel(draft, text, rows):
    suffix = tag(draft)
    buttons = [[label + suffix for label in row] for row in rows]
    buttons.append(["Menú"])
    return text, {"keyboard": buttons, "resize_keyboard": True}


def prompt(draft, text):
    return text + tag(draft), {"force_reply": True}


def save(draft, stage):
    draft.contents["stage"] = stage
    draft.revision += 1
    draft.save(update_fields=["contents", "revision"])


def new_draft(account, kind):
    TelegramBasket.objects.filter(account=account).delete()
    return TelegramBasket.objects.create(account=account, contents={"kind": kind, "stage": "cart" if kind == "cart" else "cost",
        "lines": {}, "key": str(uuid4()), "payer": account.user_id, "date": today().isoformat(), "page": 0})


def cart_view(draft):
    family = draft.account.family
    data = draft.contents
    page = data["page"]
    items = list(Product.objects.filter(family=family, wanted__gt=0).order_by("name", "pk")[page:page + PAGE + 1])
    rows = []
    for item in items[:PAGE]:
        line = data["lines"].get(str(item.pk))
        verb = "Quitar" if line else "Recoger"
        qty = line["quantity"] if line else item.wanted
        rows.append([f"{verb} #{item.pk} {item.name[:40]} × {qty}"])
    nav = []
    if page:
        nav.append("Anterior")
    if len(items) > PAGE:
        nav.append("Siguiente")
    if nav:
        rows.append(nav)
    if data["lines"]:
        rows += [["Ajustar cantidad", "Finalizar compra"]]
    rows.append(["Cancelar borrador"])
    text = ("Marca lo que llevas. " if items else "No hay más productos pendientes. ") + f"Productos seleccionados: {len(data['lines'])}."
    return panel(draft, text, rows)


def options_view(draft):
    return panel(draft, "¿Cómo quieres cerrar la compra?", [
        ["Crear gasto", "Vincular gasto existente"], ["Solo inventario"], ["Volver al carrito"]])


def cost_view(draft):
    return prompt(draft, "Escribe comercio e importe, por ejemplo Mercadona 38,50. También puedes enviar la foto del ticket o escribir Cancelar borrador.")


def choose_view(draft):
    from .commands import family_members
    data = draft.contents
    stage = data["stage"]
    page = data.get("page", 0)
    family = draft.account.family
    if stage == "category":
        choices = Category.objects.filter(family=family).order_by("name", "pk")
        title, label = "Elige la categoría del gasto.", "Categoría"
    elif stage == "payer":
        choices = family_members(family)
        title, label = "¿Quién pagó?", "Pagó"
    else:
        choices = Expense.objects.filter(month__family=family, month__is_closed=False).order_by("-date", "-pk")
        title, label = "Elige el gasto ya registrado.", "Gasto"
    items = list(choices[page:page+PAGE+1])
    rows = []
    for obj in items[:PAGE]:
        if stage == "payer":
            name = obj.get_full_name() or obj.username
        elif stage == "category":
            name = obj.name
        else:
            name = f"{obj.date} · {obj.amount} € {obj.description or ''}"
        rows.append([f"{label} #{obj.pk} {name[:52]}"])
    nav = (["Anterior"] if page else []) + (["Siguiente"] if len(items) > PAGE else [])
    if nav:
        rows.append(nav)
    if not items:
        title += " No hay opciones disponibles."
    rows.append(["Cancelar borrador"])
    return panel(draft, title, rows)


def review(draft):
    data = draft.contents
    lines = ["Revisa antes de guardar:"]
    for item in data["lines"].values():
        lines.append(f"• {item['name']} × {item['quantity']}")
    rows = []
    if data.get("existing"):
        expense = get_object_or_404(Expense, pk=data["existing"], month__family=draft.account.family)
        lines.append(f"Vincular gasto #{expense.pk}: {expense.description} · {expense.amount} € ({expense.date})")
    elif data.get("amount"):
        category = get_object_or_404(Category, pk=data["category"], family=draft.account.family)
        from .commands import family_members
        payer = get_object_or_404(family_members(draft.account.family), pk=data["payer"])
        lines += [f"{data['description']} · {data['amount']} € · {data['date']}",
                  f"Categoría: {category.name} · Pagó: {payer.get_full_name() or payer.username}"]
        rows += [["Editar importe", "Cambiar categoría"], ["Cambiar pagador", "Vincular gasto existente"]]
    else:
        lines.append("Solo se actualizarán el inventario y la lista.")
    rows.insert(0, ["Confirmar y guardar"])
    rows.append(["Cancelar borrador"])
    return panel(draft, "\n".join(lines), rows)


def display(draft):
    stage = draft.contents["stage"]
    if stage == "cart":
        return cart_view(draft)
    if stage == "options":
        return options_view(draft)
    if stage == "cost":
        return cost_view(draft)
    if stage == "review":
        return review(draft)
    return choose_view(draft)


def enter_cost(draft, text):
    match = COST.fullmatch(text.strip())
    if not match or Decimal(match[2].replace(",", ".")) <= 0:
        return cost_view(draft)
    data = draft.contents
    description = match[1].strip()
    data.update(description=description, amount=format(Decimal(match[2].replace(",", ".")), ".2f"), page=0)
    data.pop("existing", None)
    if not data.get("category"):
        prior = Expense.objects.filter(month__family=draft.account.family, description__iexact=description).order_by("-date", "-pk").first()
        if prior:
            data["category"] = prior.category_id
    save(draft, "review" if data.get("category") else "category")
    return display(draft)


def confirm(draft):
    data = draft.contents
    actor, family = draft.account.user, draft.account.family
    params = {}
    if data.get("existing"):
        params["existing_expense"] = data["existing"]
    elif data.get("amount"):
        params["new_expense"] = {k: data[k] for k in ("category", "payer", "amount", "description", "date")}
    if data["kind"] == "cart":
        lines = [{k: row[k] for k in ("product", "quantity", "version")} for row in data["lines"].values()]
        if not lines:
            raise ValidationError("El carrito está vacío.")
        receipt, _ = checkout(actor, family, {"key": data["key"], "lines": lines, **params})
        result = f"Compra #{receipt.pk} confirmada. Inventario y lista actualizados."
        if receipt.expense_id:
            result += f" Gasto #{receipt.expense_id}."
    elif data.get("existing"):
        expense = get_object_or_404(Expense, pk=data["existing"], month__family=family)
        result = f"El gasto #{expense.pk} ya estaba registrado."
    else:
        expense = record_expense(actor, family, params)
        result = f"Gasto #{expense.pk} registrado: {expense.amount} €."
    data["result"] = result
    save(draft, "done")
    return result, {"keyboard": [["Menú"]], "resize_keyboard": True}


@transaction.atomic
def dispatch(account, message, bot=None):
    text = message.get("text", "").strip()
    parent = message.get("reply_to_message") or {}
    parent_text = parent.get("text", "") if parent.get("from", {}).get("is_bot") else ""
    reply_tag = LABEL.fullmatch(parent_text)
    button = LABEL.fullmatch(text)
    direct = COST.fullmatch(text)
    direct = direct and ("," in direct[2] or "." in direct[2] or text.endswith("€")) and not text.startswith("/")
    if text.split(" ", 1)[0].casefold() in {
            "aviso", "tarea", "ver", "apunta", "compré", "compre", "asignar", "recuérdame", "recuerdame",
            "avísame", "avisame", "recordatorio", "recordar", "quita", "borra", "elimina", "tacha", "posponer", "he"}:
        direct = False
    start = text in {"Empezar compra", "Añadir gasto", "Retomar borrador", "Cancelar borrador"}
    if not (start or button or reply_tag or message.get("photo") or direct):
        return None
    draft = TelegramBasket.objects.select_for_update().filter(account=account).first()
    active = draft and draft.contents["stage"] not in {"done", "cancelled"}
    if start:
        if text == "Cancelar borrador" and active:
            save(draft, "cancelled")
            return "Borrador cancelado.", {"keyboard": [["Menú"]], "resize_keyboard": True}
        if text == "Cancelar borrador":
            return "No hay borrador que cancelar.", {"keyboard": [["Menú"]], "resize_keyboard": True}
        if active:
            return display(draft)
        if text == "Retomar borrador":
            return "No tienes ningún borrador abierto.", {"keyboard": [["Menú"]], "resize_keyboard": True}
        return display(new_draft(account, "cart" if text == "Empezar compra" else "expense"))
    ref = button or reply_tag
    if ref and (not draft or int(ref[2]) != draft.pk):
        raise ValidationError("Ese borrador ya no está disponible.")
    if draft and draft.contents["stage"] == "done" and button and button[1] == "Confirmar y guardar":
        return draft.contents["result"], {"keyboard": [["Menú"]], "resize_keyboard": True}
    if ref and (not active or int(ref[3]) != draft.revision):
        raise ValidationError("Ese botón es de un paso anterior. Pulsa Retomar borrador.")
    if not active:
        draft = new_draft(account, "expense")
    data = draft.contents
    stage = data["stage"]
    if (message.get("photo") or direct) and stage != "cost" and not ref:
        return display(draft)
    if message.get("photo") and stage == "cost":
        merchant, amount = read_photo(bot, message["photo"])
        if not amount:
            return prompt(draft, "No he distinguido el total. Escribe el comercio y el importe del ticket.")
        return enter_cost(draft, f"{merchant} {amount}")
    if stage == "cost" and (reply_tag or direct):
        return enter_cost(draft, text)
    if stage == "cart" and reply_tag:
        match = re.fullmatch(r"#?(\d{1,18})\s+([1-9]\d{0,5})", text)
        if not match or match[1] not in data["lines"]:
            return prompt(draft, "Escribe el número de un producto marcado y la cantidad, por ejemplo 12 2.")
        data["lines"][match[1]]["quantity"] = int(match[2])
    elif not button:
        return display(draft)
    else:
        action = button[1]
        if action == "Cancelar borrador":
            save(draft, "cancelled")
            return "Borrador cancelado.", {"keyboard": [["Menú"]], "resize_keyboard": True}
        if action in {"Anterior", "Siguiente"} and stage in {"category","payer","existing","cart"}:
            data["page"] = max(0, data.get("page", 0) + (PAGE if action == "Siguiente" else -PAGE))
        elif action == "Finalizar compra" and stage == "cart" and data["lines"]:
            stage = "options"
        elif action == "Volver al carrito" and stage == "options":
            stage = "cart"
        elif action == "Ajustar cantidad" and stage == "cart":
            return prompt(draft, "Escribe el número de un producto marcado y la cantidad, por ejemplo 12 2.")
        elif action == "Solo inventario" and stage == "options":
            stage = "review"
        elif (action == "Crear gasto" and stage == "options") or (action == "Editar importe" and stage == "review"):
            stage = "cost"
        elif action == "Vincular gasto existente" and stage in {"review", "options"}:
            stage, data["page"] = "existing", 0
        elif stage == "review" and action in {"Cambiar categoría", "Cambiar pagador"}:
            stage, data["page"] = ("category" if action == "Cambiar categoría" else "payer"), 0
        elif action == "Confirmar y guardar" and stage == "review":
            return confirm(draft)
        else:
            stage = select_item(draft, action, stage)
    save(draft, stage)
    return display(draft)


def select_item(draft, action, stage):
    from .commands import family_members
    match = re.fullmatch(r"(Recoger|Quitar|Categoría|Pagó|Gasto) #(\d{1,18}) [\s\S]+", action)
    if not match:
        raise ValidationError("Opción desconocida.")
    kind, pk = match.groups()
    data, family = draft.contents, draft.account.family
    if stage == "cart" and kind in {"Recoger", "Quitar"}:
        if kind == "Quitar":
            data["lines"].pop(pk, None)
        else:
            item = Product.objects.filter(family=family, wanted__gt=0, pk=pk).first()
            if not item:
                raise ValidationError("Ese producto ya no está pendiente. Vuelve a abrir la lista.")
            data["lines"][pk] = dict(product=item.pk, quantity=item.wanted, version=item.version, name=item.name)
        return "cart"
    if stage == "category" and kind == "Categoría" and Category.objects.filter(family=family, pk=pk).exists():
        data["category"] = int(pk)
    elif stage == "payer" and kind == "Pagó" and family_members(family).filter(pk=pk).exists():
        data["payer"] = int(pk)
    elif stage == "existing" and kind == "Gasto" and Expense.objects.filter(month__family=family, pk=pk, month__is_closed=False).exists():
        data["existing"] = int(pk)
    else:
        raise ValidationError("Esa opción ya no está disponible.")
    return "review"
