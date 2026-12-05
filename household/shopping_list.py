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
