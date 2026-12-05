"""Leer un ticket de compra a partir de su texto, sin IA y sin Django.

`parse(text)` devuelve tienda, fecha, total y líneas. `ok` solo es cierto cuando
las líneas suman exactamente el total impreso: esa suma de control es lo que
permite fiarse de la lectura (PDF u OCR) sin gastar tokens.

Importes en céntimos (enteros) para que las sumas sean exactas.
"""
import re
import unicodedata
from datetime import date

MAX_LINES = 150
AMOUNT = r"-?\d{1,5}[.,]\d{2}"
STORES = ("Carrefour", "Lidl", "Mercadona", "Alcampo", "Aldi", "Ahorramas", "Eroski", "Hipercor",
          "Consum", "Supercor", "BM", "Dia", "Primaprix", "Costco", "Makro")
# «6 x ( 0,94 ) 5,64» (Carrefour): unidades, precio unitario e importe en la línea siguiente al nombre.
MULTI = re.compile(r"(\d{1,3})\s*[xX]\s*\(\s*(" + AMOUNT + r")\s*\)\s+(" + AMOUNT + r")")
# «NOMBRE [0,75x 2] 1,50 [A]» (Lidl y la mayoría): la letra final es el tipo de IVA.
ITEM = re.compile(r"(?P<name>.*?\S)\s+(?:(?P<unit>\d{1,4}[.,]\d{2})\s*[xX]\s*(?P<qty>\d{1,3})\s+)?"
                  r"(?P<amount>" + AMOUNT + r")\s*[A-Za-z€]?")
TOTAL = re.compile(r"TOTAL(?:\s+A\s+PAGAR)?\s*:?\s*(?:EUR|€)?\s*(" + AMOUNT + r")\s*(?:EUR|€)?", re.I)
NOT_TOTAL = re.compile(r"SUBTOTAL|IVA|BASE|VENTAJAS|AHORRO|DESC", re.I)
WEIGHT = re.compile(r"\bkg\b|EUR\s*/|€\s*/", re.I)
# «0,478 kg x 1,99 EUR/kg»: peso y precio por kilo del producto de la línea anterior.
KG = re.compile(r"(\d{1,3}[.,]\d{1,3})\s*kg\s*[xX]\s*(\d{1,4}[.,]\d{2})", re.I)
DISCOUNT = re.compile(r"(?:DESC|DTO|DESCUENTO|PROMO|\dx\d)", re.I)
# Códigos de promoción que Carrefour pega tras el nombre («2K43», «2381», «30%»).
PROMO_CODE = re.compile(r"\s{2,}(?:[A-Z0-9]{4}|\d{1,2}%)$")
DATE = re.compile(r"(?<!\d)(\d{2})[/.-](\d{2})[/.-](\d{4}|\d{2})(?!\d)")


def cents(text):
    sign = -1 if text.strip().startswith("-") else 1
    whole, fraction = re.sub(r"[^\d.,]", "", text).replace(",", ".").split(".")
    return sign * (int(whole) * 100 + int(fraction))


def euros(value):
    return f"{'-' if value < 0 else ''}{abs(value) // 100}.{abs(value) % 100:02d}"


def normalize(text):
    """Clave para comparar textos de ticket: sin tildes, sin signos, en minúsculas."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9%]+", plain.casefold()))[:120]


def find_store(text):
    plain = normalize(text[:2500])
    for store in STORES:
        if re.search(r"\b" + store.casefold() + r"\b", plain):
            return store
    for line in text.splitlines():
        words = re.sub(r"[^A-Za-zÁÉÍÓÚÑáéíóúñ ]", " ", line).split()
        if words and sum(len(word) for word in words) >= 4:
            return " ".join(words)[:40].title()
    return "Compra"


def find_date(text, today=None):
    today = today or date.today()
    for day, month, year in DATE.findall(text):
        year = int(year) + (2000 if len(year) == 2 else 0)
        try:
            found = date(year, int(month), int(day))
        except ValueError:
            continue
        # Un OCR puede leer «85/12/2826»: solo valen fechas recientes y no futuras.
        if 0 <= (today - found).days <= 400:
            return found.isoformat()
    return None


def clean_name(name):
    name = PROMO_CODE.sub("", name.rstrip())
    return " ".join(name.split()).strip(" .:-*")[:100]


def parse(text, today=None):
    rows = [row.rstrip() for row in text.replace("\t", "    ").splitlines()]
    lines, total, adjust, after_subtotal, pending = [], None, 0, False, None
    for row in rows:
        stripped = row.strip()
        if not stripped:
            continue
        weight = KG.search(stripped)
        if weight and lines:
            lines[-1]["kg"] = float(weight[1].replace(",", "."))
            lines[-1]["per_kg"] = cents(weight[2])
        match = TOTAL.search(stripped)
        if match and not NOT_TOTAL.search(stripped):
            if lines:
                total = cents(match[1])
                break
            continue
        if re.match(r"SUBTOTAL", stripped, re.I):
            after_subtotal = bool(lines)
            continue
        multi = MULTI.fullmatch(stripped)
        if multi and pending:
            lines.append({"text": pending, "quantity": int(multi[1]), "amount": cents(multi[3])})
            pending = None
            continue
        item = ITEM.fullmatch(stripped)
        if not item:
            # Nombre sin importe: puede ser un producto cuyas unidades van en la línea siguiente.
            pending = clean_name(row) if lines or re.search(r"[A-Za-zÁÉÍÓÚÑ]{3}", stripped) else None
            if pending and (WEIGHT.search(stripped) or not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3}", pending)):
                pending = None
            continue
        pending = None
        if WEIGHT.search(stripped):
            continue
        amount = cents(item["amount"])
        name = clean_name(row[:row.rindex(item["amount"])] if not item["unit"] else item["name"])
        if amount < 0 or DISCOUNT.match(name):
            amount = -abs(amount)
            if after_subtotal or not lines:
                adjust += amount  # cupón sobre el ticket entero
            else:
                lines[-1]["amount"] += amount  # descuento del producto anterior
            continue
        if after_subtotal or not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{2}", name):
            continue
        quantity = int(item["qty"]) if item["qty"] else 1
        lines.append({"text": name, "quantity": max(1, quantity), "amount": amount})
        if len(lines) > MAX_LINES:
            break
    return finish(find_store(text), find_date(text, today), total, lines, adjust)


def finish(store, day, total, lines, adjust=0):
    lines = [line for line in lines if line["text"]][:MAX_LINES]
    ok = bool(lines) and total is not None and total > 0 and sum(line["amount"] for line in lines) + adjust == total
    return {"store": store, "date": day, "total": total, "adjust": adjust, "lines": lines, "ok": ok}


def from_ai(payload, today=None):
    """Valida la respuesta compacta de la IA: {"s","d","t","a","l":[[nombre, unidades, importe]]}."""
    def money(value):
        return round(float(str(value).replace(",", ".")) * 100)
    try:
        lines = []
        for name, quantity, amount in payload.get("l", [])[:MAX_LINES]:
            name = clean_name(str(name))
            if name:
                lines.append({"text": name, "quantity": min(999, max(1, int(float(quantity)))), "amount": money(amount)})
        total = money(payload["t"]) if payload.get("t") not in (None, "") else None
        adjust = money(payload.get("a") or 0)
        adjust = -abs(adjust)
        day = find_date("{2}/{1}/{0}".format(*str(payload.get("d") or "").split("-")), today) \
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(payload.get("d") or "")) else None
        store = " ".join(str(payload.get("s") or "Compra").split())[:40] or "Compra"
    except (TypeError, ValueError, AttributeError, IndexError, OverflowError):
        return None
    return finish(store, day, total, lines, adjust)


def same_word(a, b):
    """«yogur» y «yogures», «semi» y «semidesnatada»: una es prefijo de la otra."""
    short, long = sorted((a, b), key=len)
    return short == long or (len(short) >= 4 and long.startswith(short))


def guess_product(text, products):
    """Producto del hogar que mejor encaja con una línea de ticket aún no aprendida.

    products: [(id, nombre, pendiente_en_lista)]. Exige que todas las palabras del
    producto estén en la línea y que empiecen igual, para que «Leche» no se
    confunda con «PAN DE LECHE». Es solo una propuesta: se revisa antes de guardar.
    """
    words = normalize(text).split()
    best, best_score = None, 0
    for pk, name, wanted in products:
        tokens = normalize(name).split()
        if not tokens or not words or not same_word(tokens[0], words[0]):
            continue
        if not all(any(same_word(token, word) for word in words) for token in tokens):
            continue
        score = len(tokens) * 10 + (5 if wanted else 0) - abs(len(words) - len(tokens))
        if score > best_score:
            best, best_score = pk, score
    return best


def close_alias(key, known):
    """Alias ya aprendido casi idéntico (una letra mal leída por el OCR)."""
    from difflib import SequenceMatcher
    for other in known:
        if abs(len(other) - len(key)) <= 1 and len(key) >= 6 and SequenceMatcher(None, key, other).ratio() >= 0.9:
            return other
    return None


def suggested_name(text):
    text = " ".join(text.split())
    return (text[:1].upper() + text[1:].lower())[:100]
