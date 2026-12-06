"""Ticket de compra → inventario, lista de la compra y gasto, con revisión previa.

Flujo: `scan` lee el archivo y guarda solo sus datos; `proposal` los cruza con
lo aprendido (alias por tienda) y con los productos del hogar; `confirm` lo
aplica todo de una vez y aprende los emparejamientos para el siguiente ticket.
"""
import hashlib
import re
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from core.models import Category, Expense
from .models import PriceRecord, Product, Purchase, ReceiptAlias, ReceiptScan
from .naming_rules import similar_products, store_name
from .prices import line_price
from .receipt_parse import close_alias, euros, guess_product, normalize, suggested_name
from .receipt_read import LIMIT, read
from .shopping import checkout, lock_family

PENDING_DAYS = 3


def ai_budget_left(family):
    start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = ReceiptScan.objects.filter(family=family, source="ai", created__gte=start).count()
    return used < settings.RECEIPT_AI_MONTHLY_LIMIT


def scan(user, family, data, opener=None):
    """Lee el archivo una sola vez: el mismo archivo reutiliza la lectura anterior."""
    digest = hashlib.sha256(data).hexdigest()
    previous = ReceiptScan.objects.filter(family=family, digest=digest).order_by("-pk").first()
    if previous:
        return previous
    parsed, source = read(data, allow_ai=ai_budget_left(family), opener=opener)
    # Los leídos con IA se conservan hasta fin de mes: cuentan para el tope mensual.
    ReceiptScan.objects.filter(family=family, purchase=None).exclude(source="ai").filter(
                               created__lt=timezone.now() - timedelta(days=PENDING_DAYS)).delete()
    return ReceiptScan.objects.create(family=family, actor=user, digest=digest, source=source,
                                      data=parsed, key=uuid4())


def fingerprint(store, day, total):
    return f"{normalize(store)[:40]}|{day}|{total}"


def store_keys(family, raw):
    """Claves de tienda con las que buscar lo ya aprendido, por orden de preferencia.

    La nueva es la del nombre limpio («lidl»). Lo aprendido antes de limpiar nombres
    sigue guardado con la clave antigua («lidl supermercados s a u») y no se
    reescribe: se busca también por ella y por cualquier otra forma ya vista del
    mismo nombre.
    """
    def clean_key(text):
        try:
            return normalize(store_name(text)[:40])[:40]
        except Exception:  # un nombre imposible de limpiar se usa tal cual: nunca tumba la propuesta
            return normalize(str(text or ""))[:40]

    new, old = clean_key(raw), normalize(raw)[:40]
    keys = list(dict.fromkeys((new, old)))
    seen = set(ReceiptAlias.objects.filter(family=family).order_by().values_list("store", flat=True).distinct())
    return keys + sorted(key for key in seen - set(keys) if clean_key(key) == new)


def guess_category(family, store, raw=""):
    """Solo por historial: la categoría del último gasto con esa misma descripción.

    El más reciente entre el nombre limpio y el nombre tal cual venía en el ticket; si no hay
    ninguno, otra forma del mismo nombre («LIDL SUPERMERCADOS S.A.U» para «Lidl»).
    """
    expenses = Expense.objects.filter(month__family=family).order_by("-date", "-pk")
    prior = expenses.filter(Q(description__iexact=store) | Q(description__iexact=raw or store)).first()
    if prior:
        return prior.category_id
    for prior in expenses.filter(description__icontains=store)[:20] if store else []:
        if store_name(prior.description) == store:
            return prior.category_id
    return None


def proposal(record):
    """Lo que se propone hacer con el ticket, calculado con lo que se sabe ahora."""
    data, family = record.data, record.family
    store = store_name(data["store"])[:40]
    keys = store_keys(family, data["store"])
    # De la clave menos preferida a la más: si un texto está en varias, gana la nueva.
    learned = sorted(ReceiptAlias.objects.filter(family=family, store__in=keys),
                     key=lambda alias: -keys.index(alias.store))
    aliases = {alias.text: alias.product_id for alias in learned}
    products = list(Product.objects.filter(family=family).values_list("pk", "name", "wanted"))
    names = {pk: name for pk, name, _ in products}
    lines = []
    for index, line in enumerate(data["lines"]):
        key = normalize(line["text"])
        known = key if key in aliases else close_alias(key, aliases)
        row = {"index": index, "text": line["text"], "quantity": line["quantity"],
               "amount": euros(line["amount"]), "product": None, "keep": True, "match": "new",
               "name": suggested_name(line["text"]), "candidates": []}
        if known is not None:
            row.update(product=aliases[known], keep=aliases[known] is not None, match="learned")
        else:
            guess = guess_product(line["text"], products)
            # Un nombre limpio idéntico al de un producto que ya existe se fundiría al confirmar:
            # se propone a la vista, como «creo que es», en vez de pasar por nuevo.
            guess = guess or next((pk for pk, name, _ in products if name.casefold() == row["name"].casefold()), None)
            if guess:
                row.update(product=guess, match="guess")
        if row["product"]:
            row["name"] = names.get(row["product"], row["name"])
        elif row["match"] == "new":
            # Solo informa de posibles duplicados; no preselecciona nada.
            row["candidates"] = similar_products(row["name"], products)
        lines.append(row)
    total = data["total"] if data["total"] is not None else sum(line["amount"] for line in data["lines"]) + data["adjust"]
    day = data["date"] or timezone.localdate().isoformat()
    repeated = Purchase.objects.filter(
        family=family, fingerprint__in=[fingerprint(key, day, total) for key in keys]).order_by("pk").first()
    return {"id": record.pk, "key": str(record.key), "store": store, "date": day,
            "total": euros(total), "ok": data["ok"], "source": record.source, "lines": lines,
            "category": guess_category(family, store, data["store"]),
            "duplicate": repeated.pk if repeated else None, "done": record.purchase_id is not None}


class LineChoice(serializers.Serializer):
    index = serializers.IntegerField(min_value=0, max_value=500)
    keep = serializers.BooleanField(default=True)
    product = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    location = serializers.ChoiceField(choices=Product.Location.choices, default=Product.Location.PANTRY)
    quantity = serializers.IntegerField(min_value=1, max_value=999, required=False)


class ConfirmSerializer(serializers.Serializer):
    lines = LineChoice(many=True, max_length=200)
    store = serializers.CharField(max_length=40)
    date = serializers.DateField()
    total = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    category = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    payer = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    inventory = serializers.BooleanField(default=True)


@transaction.atomic
def confirm(user, family, record_id, choices):
    """Inventario, lista y gasto en una sola operación. Repetirla no duplica nada."""
    lock_family(family)
    record = get_object_or_404(ReceiptScan.objects.select_for_update(), pk=record_id, family=family)
    if record.purchase_id:
        return record.purchase, False
    source = record.data["lines"]
    # Tienda limpia en gasto, último precio e historial. Lo aprendido con el nombre antiguo
    # no se toca: `proposal` lo sigue encontrando con `store_keys`.
    store, day = store_name(choices["store"])[:40], choices["date"]
    store_key = normalize(store)[:40]
    quantities, prices = {}, {}
    for choice in choices["lines"] if choices["inventory"] else []:
        if choice["index"] >= len(source):
            raise ValidationError("El ticket ha cambiado. Vuelve a abrirlo.")
        line = source[choice["index"]]
        key = normalize(line["text"])
        if not key:
            continue
        product = None
        if choice["keep"]:
            if choice.get("product"):
                product = get_object_or_404(Product, pk=choice["product"], family=family)
            else:
                name = " ".join((choice.get("name") or suggested_name(line["text"])).split())[:100]
                if not name:
                    raise ValidationError("Falta el nombre de un producto nuevo.")
                product = (Product.objects.filter(family=family, name__iexact=name).first()
                           or Product.objects.create(family=family, name=name, location=choice["location"]))
            quantity = choice.get("quantity") or line["quantity"]
            quantities[product.pk] = quantities.get(product.pk, 0) + quantity
            seen = line_price(line, quantity)
            if seen:
                prices[product.pk] = seen
        ReceiptAlias.objects.update_or_create(family=family, store=store_key, text=key,
                                              defaults={"product": product})
    versions = dict(Product.objects.filter(family=family, pk__in=quantities).values_list("pk", "version"))
    payload = {"key": record.key, "lines": [
        {"product": pk, "quantity": quantity, "version": versions[pk]} for pk, quantity in quantities.items()]}
    if choices.get("category"):
        payload["new_expense"] = {"category": choices["category"], "payer": choices.get("payer") or user.pk,
                                  "amount": choices["total"], "description": store, "date": day}
    if not payload["lines"] and "new_expense" not in payload:
        raise ValidationError("No hay nada que guardar: elige una categoría para el gasto o algún producto.")
    purchase, _ = checkout(user, family, payload)
    purchase.fingerprint = fingerprint(store, day.isoformat(), round(choices["total"] * 100))
    purchase.save(update_fields=["fingerprint"])
    for pk, (price, per_kilo, kilos) in prices.items():
        Product.objects.filter(pk=pk, family=family).update(last_price=price, last_store=store, last_bought=day)
        PriceRecord.objects.create(family=family, product_id=pk, store=store[:40], day=day, price=price,
                                   per_kilo=per_kilo, kilos=kilos, purchase=purchase)
    record.purchase = purchase
    record.save(update_fields=["purchase"])
    return purchase, True


def default_choices(record, category=None, inventory=True):
    """Confirmación sin retoques (Telegram): se acepta la propuesta tal cual."""
    plan = proposal(record)
    return {"lines": [{"index": row["index"], "keep": row["keep"], "product": row["product"], "name": row["name"],
                       "location": Product.Location.PANTRY} for row in plan["lines"]],
            "store": plan["store"], "date": date.fromisoformat(plan["date"]), "total": Decimal(plan["total"]),
            "category": category or plan["category"], "payer": None, "inventory": inventory}


def summary(purchase, choices):
    parts = []
    count = len(purchase.request_data.get("lines", []))
    if count:
        parts.append(f"{count} {'producto' if count == 1 else 'productos'} al inventario y fuera de la lista")
    if purchase.expense_id:
        parts.append(f"gasto de {str(choices['total']).replace('.', ',')} € en {store_name(choices['store'])}")
    return "Ticket guardado: " + " y ".join(parts) + "."


# --- API web -----------------------------------------------------------------

def family_of(request):
    from .views import family_for
    return family_for(request.user)


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser])
def receipts(request):
    family = family_of(request)
    if request.method == "GET":
        pending = ReceiptScan.objects.filter(family=family, purchase=None,
                                             created__gte=timezone.now() - timedelta(days=PENDING_DAYS)).order_by("-pk")[:5]
        return Response([{"id": row.pk, "store": store_name(row.data["store"]), "date": row.data["date"],
                          "total": euros(row.data["total"]) if row.data["total"] is not None else None,
                          "lines": len(row.data["lines"])} for row in pending])
    upload = request.FILES.get("file")
    if not upload:
        raise ValidationError("Adjunta la foto o el PDF del ticket.")
    if upload.size > LIMIT:
        raise ValidationError("El archivo es demasiado grande (máximo 8 MB).")
    record = scan(request.user, family, upload.read())
    return Response(proposal(record), status=201)


@api_view(["GET", "DELETE"])
def receipt(request, pk):
    record = get_object_or_404(ReceiptScan, pk=pk, family=family_of(request))
    if request.method == "DELETE":
        if not record.purchase_id:
            record.delete()
        return Response(status=204)
    return Response(proposal(record))


@api_view(["POST"])
def confirm_receipt(request, pk):
    serializer = ConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    choices = serializer.validated_data
    purchase, created = confirm(request.user, family_of(request), pk, choices)
    return Response({"id": purchase.pk, "expense": purchase.expense_id, "message": summary(purchase, choices)},
                    status=201 if created else 200)


# --- Telegram ----------------------------------------------------------------

ORDER = re.compile(r"(Guardar|Solo gasto|Descartar) ticket (\d{1,12})(?: en (.{1,100})| cat (\d{1,12}))?", re.I)
FILE_PATH = re.compile(r"(?:photos|documents)/[A-Za-z0-9_.-]+")
HOME_ROW = ["Menú"]


def telegram_file(message):
    document = message.get("document") or {}
    if message.get("photo"):
        return message["photo"][-1]
    kind = document.get("mime_type", "")
    return document if kind == "application/pdf" or kind.startswith("image/") else None


def download(bot, item):
    from urllib.error import URLError
    from urllib.request import Request
    from http.client import HTTPException
    from .telegram import TelegramUnavailable
    if bot is None or item.get("file_size", 0) > LIMIT:
        raise ValidationError("El archivo es demasiado grande (máximo 8 MB).")
    try:
        meta = bot.call("getFile", file_id=item["file_id"])
    except TelegramUnavailable:
        raise ValidationError("Telegram no ha entregado el archivo. Vuelve a enviarlo.") from None
    path = meta.get("file_path", "")
    if not FILE_PATH.fullmatch(path) or meta.get("file_size", 0) > LIMIT:
        raise ValidationError("Envía el ticket como foto o como PDF.")
    try:
        # El token se queda en el proceso: nunca se pasa la URL a un comando externo.
        url = bot.base.replace("api.telegram.org/bot", "api.telegram.org/file/bot") + path
        with bot.opener.open(Request(url), timeout=20) as response:
            data = response.read(LIMIT + 1)
    except (OSError, URLError, HTTPException):
        raise ValidationError("No pude descargar el archivo. Vuelve a enviarlo.") from None
    if len(data) > LIMIT:
        raise ValidationError("El archivo es demasiado grande (máximo 8 MB).")
    return data


def shorten(names, limit=6):
    names = list(names)
    return ", ".join(names[:limit]) + (f" y {len(names) - limit} más" if len(names) > limit else "")


def telegram_view(record):
    plan = proposal(record)
    day = date.fromisoformat(plan["date"]).strftime("%d/%m/%Y")
    check = "las líneas cuadran con el total" if plan["ok"] else "⚠️ las líneas no cuadran con el total: revísalo"
    text = [f"🧾 {plan['store']} · {day} · {plan['total'].replace('.', ',')} €", f"{len(plan['lines'])} líneas, {check}."]
    if plan["duplicate"]:
        text.append(f"⚠️ Parece el mismo ticket de la compra #{plan['duplicate']}, que ya está guardada.")
    groups = {"learned": [], "guess": [], "new": [], "skip": []}
    for row in plan["lines"]:
        label = row["name"] + (f" ×{row['quantity']}" if row["quantity"] > 1 else "")
        groups["skip" if not row["keep"] else row["match"]].append(label)
    for title, key in (("Ya conocidos", "learned"), ("Creo que son", "guess"),
                       ("Nuevos en el inventario", "new"), ("No se inventarían", "skip")):
        if groups[key]:
            text.append(f"{title} ({len(groups[key])}): {shorten(groups[key])}.")
    family = record.family
    # Botones pegados al mensaje: se ven siempre y no hay que escribir nada.
    # callback_data admite 64 bytes, así que la categoría viaja por id.
    def button(label, order):
        return {"text": label, "callback_data": f"{order} ticket {record.pk}"}

    rows = []
    if plan["category"]:
        category = Category.objects.filter(family=family, pk=plan["category"]).first()
        text.append(f"Gasto: {plan['total'].replace('.', ',')} € en {category.name}.")
        rows += [[button("✅ Guardar", "Guardar")], [button("Solo el gasto", "Solo gasto")]]
    else:
        text.append("¿En qué categoría guardo el gasto? Toca una:")
        names = [{"text": category.name, "callback_data": f"Guardar ticket {record.pk} cat {category.pk}"}
                 for category in Category.objects.filter(family=family).order_by("name")[:40]]
        rows += [names[start:start + 2] for start in range(0, len(names), 2)]
    text.append("Para cambiar productos o cantidades, ábrelo en la app: Compra → Ticket.")
    rows.append([button("🗑 Descartar ticket", "Descartar")])
    return "\n".join(text), {"inline_keyboard": rows}


def telegram_reply(account, message, bot=None):
    """Foto o PDF de un ticket, o la orden que confirma uno ya leído. None si no es para aquí."""
    home = {"keyboard": [HOME_ROW], "resize_keyboard": True}
    item = telegram_file(message)
    if item:
        return telegram_view(scan(account.user, account.family, download(bot, item)))
    if message.get("document"):
        raise ValidationError("Solo puedo leer tickets en foto o en PDF.")
    order = ORDER.fullmatch(" ".join(message.get("text", "").split()))
    if not order:
        return None
    record = get_object_or_404(ReceiptScan, pk=order[2], family=account.family)
    action = order[1].casefold()
    if action == "descartar":
        if record.purchase_id:
            return "Ese ticket ya está guardado.", home
        record.delete()
        return "Ticket descartado. No se ha guardado nada.", home
    category = None
    if order[3]:
        category = Category.objects.filter(family=account.family, name__iexact=order[3].strip()).values_list("pk", flat=True).first()
        if not category:
            raise ValidationError("No encuentro esa categoría. Elige una de los botones.")
    elif order[4]:
        category = Category.objects.filter(family=account.family, pk=order[4]).values_list("pk", flat=True).first()
        if not category:
            raise ValidationError("Esa categoría ya no existe. Elige otra.")
    choices = default_choices(record, category, inventory=action == "guardar")
    if not choices["category"]:
        return telegram_view(record)
    purchase, created = confirm(account.user, account.family, record.pk, choices)
    return (summary(purchase, choices) if created else "Ese ticket ya estaba guardado."), home
