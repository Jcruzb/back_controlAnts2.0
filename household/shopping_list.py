"""Turn free text such as "leche, 2 pan y huevos" into shopping-list items.

Pure functions: no database access, so the parser is easy to test and reuse
from typed chat, Telegram replies and transcribed voice notes.
"""
import re

MAX_ITEMS = 20
MAX_QUANTITY = 999999

NUMBER_WORDS = {
    "un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
}
QUANTITY = re.compile(r"(?P<n>[1-9]\d{0,5}|" + "|".join(NUMBER_WORDS) + r")\s+(?:de\s+)?(?P<name>.+)", re.I)
SEPARATORS = re.compile(r"\s*(?:[,;\n]|\s-\s)\s*")
CONJUNCTION = re.compile(r"\s+(?:y|e)\s+", re.I)


def clean(text):
    return " ".join(text.strip(" \t.!?¡¿:\"'«»").split())


def parse_item(chunk):
    """Return (quantity or None, name). A bare name means "I need it", no amount."""
    chunk = clean(chunk)
    match = QUANTITY.fullmatch(chunk)
    if match:
        word = match["n"].casefold()
        quantity = NUMBER_WORDS.get(word) or int(word)
        return quantity, clean(match["name"])[:100]
    return None, chunk[:100]


def split_items(text, known_names=()):
    """Split a list on commas, semicolons, new lines and "y".

    A chunk that is exactly an existing product name ("sal y pimienta") is not
    split on "y", so names that contain the conjunction keep working.
    """
    known = {name.casefold() for name in known_names}
    items = []
    for chunk in SEPARATORS.split(text.strip()):
        chunk = clean(chunk)
        if not chunk:
            continue
        _, whole = parse_item(chunk)
        parts = [chunk] if whole.casefold() in known else CONJUNCTION.split(chunk)
        for part in parts:
            quantity, name = parse_item(part)
            if name:
                items.append((quantity, name))
    return items[:MAX_ITEMS + 1]


# --- Órdenes de lista -----------------------------------------------------------
# «Agrega a la lista de compra Papel cocina» apunta «Papel cocina», nunca la frase.
# Ante la duda no se apunta: es preferible la ayuda a un producto basura.

LIST = r"(?:la|mi|nuestra)\s+lista(?:\s+de(?:l|\s+la)?\s+(?:compras?|s[uú]per(?:mercado)?))?"
TO_LIST = r"(?:a|en|para)\s+" + LIST
# Verbos que por sí solos piden apuntar, y verbos que solo valen si nombran la lista («pon en la lista…»).
ADD = r"(?:ap[uú]nta(?:r|me|nos)?|a[ñn][aá]d(?:e|ir|eme)|agr[eé]ga(?:r|me)?|an[oó]ta(?:r|me)?)"
PUT = r"(?:" + ADD + r"|pon(?:er|me|nos)?|mete(?:r|me)?|incluye|incluir|suma(?:r)?|echa(?:r)?)"
NEED = (r"(?:(?:(?:nos|me)\s+)?hacen?\s+falta|(?:(?:nos|me)\s+)?faltan?|necesit(?:o|amos)|"
        r"(?:hay|tenemos|tengo)\s+que\s+comprar|compra(?:r|me)?)")
REMOVE = r"(?:quita(?:r|me)?|borra(?:r)?|elimina(?:r)?|tacha(?:r)?)"
FLAGS = re.I | re.S
# (tipo, forma). «list» nombra la lista, «verb» es un verbo de apuntar a secas y «need» una necesidad.
ADD_FORMS = [(kind, re.compile(pattern, FLAGS)) for kind, pattern in (
    ("list", PUT + r"\s+" + TO_LIST + r"[:,]?\s+(?P<items>.+)"),             # añade a la lista leche
    ("list", r"(?:(?:a|en|para)\s+)?" + LIST + r"\s*[:,]\s*(?P<items>.+)"),  # a la lista: leche
    ("list", PUT + r"[:,]?\s+(?P<items>.+?)\s+" + TO_LIST),                  # pon leche en la lista
    ("verb", ADD + r"[:,]?\s+(?P<items>.+)"),                                # apunta leche
    ("need", NEED + r"[:,]?\s+(?:(?:el|la|los|las)\s+)?(?P<items>.+?)(?:\s+" + TO_LIST + r")?"),  # falta la leche
)]
REMOVE_FORMS = [re.compile(pattern, FLAGS) for pattern in (
    REMOVE + r"\s+de\s+" + LIST + r"[:,]?\s+(?P<items>.+)",           # quita de la lista leche
    REMOVE + r"[:,]?\s+(?P<items>.+?)(?:\s+de\s+" + LIST + r")?",      # quita leche [de la lista]
)]
POLITE = re.compile(r"^(?:por\s+favor|porfa)[,:]?\s+|[,\s]+(?:por\s+favor|porfa|gracias)$", re.I)
# Un texto que acaba en importe («Anota taxi 12,30», «Compra leche 2,50 €») es un gasto, nunca una lista.
ENDS_IN_AMOUNT = re.compile(r"(?:\d[.,]\d{1,2}\s*(?:€|euros?|eur)?|€|\d\s*euros?)$", re.I)
# «Anota que mañana viene el fontanero», «Añade (una) tarea…», «Añadir gasto»: no son productos.
NOT_LIST = re.compile(r"que\s|(?:un[ao]?\s+)?(?:tarea|aviso|gasto|recordatorio|producto|pel[ií]cula|serie|nota)\b", re.I)
# Restos de la propia orden cuando no se dijo ningún producto: «de compra», «a la lista», «agrega».
LEFTOVER = re.compile(r"(?:y|e|de|del)\s|(?:(?:a|en|para)\s+)?(?:la|mi|nuestra)\s+lista\b", re.I)
EMPTY_WORDS = {"de", "del", "la", "el", "los", "las", "a", "en", "para", "por", "y", "e", "un", "una", "mi",
               "nuestra", "lista", "compra", "compras", "súper", "super", "supermercado", "favor", "que"}
ORDER_WORD = re.compile(PUT + "|" + REMOVE + "|faltan?|necesit(?:o|amos)|comprar?", re.I)
# Con «necesito / falta / compra…» solo se apunta si lo que sigue parece de verdad un producto.
NEED_NOT = re.compile(r"(?:que|pagar|tarea|una\s+tarea|mucho|mucha|poco|poca|ayuda|hablar|hecha|hecho|algo|nada|"
                      r"tiempo|m[aá]s|menos|por|para|de|del|a|en|y|e|ma[ñn]ana|hoy|luego|ahora|ya)\b", re.I)
DAYS = r"lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo"
# «Hay que comprar pan mañana»: el cuándo no es parte del nombre.
TIME_END = re.compile(r"\s+(?:para\s+)?(?:(?:pasado\s+)?ma[ñn]ana|hoy|luego|ahora|ya|urgente|"
                      r"est[ae]\s+(?:tarde|noche|semana|ma[ñn]ana|finde|fin\s+de\s+semana)|"
                      r"(?:(?:el|este)\s+)?(?:" + DAYS + r"))$", re.I)
TIME_WORD = re.compile(r"\b(?:ma[ñn]ana|hoy|luego|esta\s+(?:tarde|noche|semana)|" + DAYS + r")\b", re.I)
MAX_NEED_WORDS = 4
# Productos que acaban como un infinitivo y se suelen escribir sin tilde.
NOT_INFINITIVE = {"azucar", "calamar", "caviar", "kefir", "cheddar", "nectar", "almibar", "vater", "taper", "tupper",
                  "toner", "ginger", "eyeliner", "collar", "alfiler", "hogar", "cracker", "burger", "lager", "super"}


def infinitive(word):
    """«pagar», «hablar», «freír». Una palabra con tilde nunca lo es (azúcar, kéfir), salvo las en «-ír»."""
    word = word.casefold()
    if any(char in word for char in "áéíóú"):
        return word.endswith("ír")
    if word in {"ir", "ver", "dar", "ser"}:
        return True
    return len(word) >= 4 and word.endswith(("ar", "er", "ir")) and word not in NOT_INFINITIVE


def need_items(rest):
    """Lo que sigue a «necesitamos / falta / compra…», o None si no parece una lista de productos."""
    previous = None
    while previous != rest:
        previous, rest = rest, clean(TIME_END.sub("", rest))
    if not rest or NEED_NOT.match(rest):
        return None
    for _, name in split_items(rest):
        words = name.split()
        if len(words) > MAX_NEED_WORDS or any(char.isdigit() for char in name) or infinitive(words[0]):
            return None
    return rest


def real(items):
    """Hay un producto de verdad: con letras y que no sea un resto de la orden («de compra», «agrega»)."""
    if not re.search(r"[^\W\d_]", items) or LEFTOVER.match(items):
        return False
    return not all(word.casefold() in EMPTY_WORDS or ORDER_WORD.fullmatch(word) for word in items.split())


def peel(text):
    """(tipo, resto) si el texto es una orden de apuntar; None si no."""
    for kind, form in ADD_FORMS:
        match = form.fullmatch(text)
        if match:
            items = clean(match["items"])
            if kind == "need":
                items = need_items(items)
                if items is None:
                    return None
            return kind, items
    return None


def list_command(text, known_names=()):
    """("add" | "remove", productos) si la frase es una orden de lista; None si no lo es.

    «Añade a la lista de la compra leche y 2 pan» → ("add", "leche y 2 pan").
    «Necesitamos pan», «Falta leche», «Compra leche» → ("add", …).
    «Quita leche de la lista de la compra» → ("remove", "leche").
    «Agrega a la lista de compra» (sin producto) → ("add", ""): se pregunta qué apuntar.
    Si la orden viene repetida («Apunta agrega a la lista papel cocina», que es lo
    que llega cuando alguien escribe la frase entera en un campo que ya antepone
    «Apunta»), se quitan todas las capas salvo que lo que queda sea ya el nombre
    exacto de un producto conocido (`known_names`).
    """
    if not isinstance(text, str):
        return None
    question = "?" in text or "¿" in text
    text = POLITE.sub("", clean(text))
    if question or ENDS_IN_AMOUNT.search(text):
        return None
    # «Anota: cita médico el lunes» es una nota con fecha, no un producto.
    if re.match(ADD + r"\s*:", text, re.I) and TIME_WORD.search(text):
        return None
    for form in REMOVE_FORMS:
        match = form.fullmatch(text)
        if match:
            items = clean(match["items"])
            return ("remove", items) if real(items) else None
    found = peel(text)
    if not found:
        return None
    kind, items = found
    if kind != "need" and NOT_LIST.match(items):
        return None
    items = only_items(items, known_names)
    if real(items):
        return "add", items
    return None if kind == "need" else ("add", "")


def only_items(text, known_names=()):
    """Texto que ya se sabe que va a la lista: quita la orden si la persona la repitió."""
    text = POLITE.sub("", clean(text))
    known = None
    for _ in range(3):
        found = peel(text)
        if found:
            inner = found[1]
        else:
            # «leche a la lista» o «en la lista de la compra leche», ya sin verbo.
            inner = clean(re.sub(r"^" + TO_LIST + r"[:,]?\s+|\s+" + TO_LIST + r"$", "", text, flags=FLAGS))
            if inner == text:
                break
        if known is None:
            known = {name.casefold() for name in known_names}
        if text.casefold() in known:
            break
        text = inner if real(inner) else ""
    return text
