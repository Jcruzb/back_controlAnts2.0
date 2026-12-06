"""Nombres limpios para tiendas y productos leídos de un ticket. Sin Django y sin IA.

- `store_name`: «LIDL SUPERMERCADOS S.A.U» → «Lidl».
- `product_name`: «SIN LACTOSA SEMIDESN» → «Leche semidesnatada sin lactosa».
- `similar_products`: productos del hogar que podrían ser el mismo que uno nuevo.

Pruebas: python3 -m unittest household.test_naming_rules
"""
import re
import unicodedata

STORES = ("Carrefour", "Lidl", "Mercadona", "Alcampo", "Aldi", "Ahorramas", "Eroski", "Hipercor",
          "Consum", "Supercor", "BM", "Dia", "Primaprix", "Costco", "Makro")


def as_text(value):
    """Cualquier entrada como texto: estas reglas leen datos guardados y nunca deben lanzar."""
    return value if isinstance(value, str) else "" if value is None else str(value)


def plain_words(text):
    """Palabras sin tildes y en minúsculas."""
    text = as_text(text)
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", plain.casefold())


def stem(word):
    """Raíz para comparar singular y plural: «yogures»/«yogur», «tomates»/«tomate»."""
    if len(word) > 3 and word.endswith("s"):
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


# --- Tiendas -------------------------------------------------------------------

# Con puntos se reconoce en cualquier sitio («S.A.», «S.L.U.»); sin puntos, solo al final («SAU», «s a u»).
LEGAL_DOTTED = re.compile(r"(?<![A-Za-z])S\s?\.\s?(?:A|L|C)\s?\.?\s?(?:U|L)?\s?\.?(?![A-Za-z])", re.I)
LEGAL_END = re.compile(r"[\s,]+(?:s\s?a\s?u?|s\s?l\s?[ul]?|s\s?coop)$", re.I)
GENERIC = {"supermercado", "supermercados", "hipermercado", "hipermercados", "centro", "centros", "comercial",
           "comerciales", "distribucion", "distribuciones", "distribuidora", "alimentacion", "sociedad", "anonima",
           "limitada", "cooperativa", "retail", "grupo", "compania", "cia", "establecimientos", "tiendas", "espana",
           "congelada", "congelado", "congelados", "internacional", "iberica", "market", "express", "maxi", "city"}
SMALL = {"de", "del", "la", "las", "el", "los", "y", "e", "en"}
LEGAL_TOKENS = {"s", "a", "u", "l", "c", "sa", "sau", "sl", "slu", "sll"}
# Razones sociales que no contienen el nombre comercial.
COMPANIES = {"distribuidora internacional de alimentacion": "Dia", "dia retail espana": "Dia",
             "centros comerciales carrefour": "Carrefour", "el corte ingles": "El Corte Inglés"}


def store_name(text):
    """Nombre comercial corto de una tienda: sin forma societaria ni palabras genéricas.

    Una tienda desconocida sin forma societaria se deja como está (solo espacios y mayúsculas).
    Vale también para claves ya normalizadas («lidl supermercados s a u» → «Lidl»).
    """
    text = " ".join(as_text(text).split())
    tokens = plain_words(text)
    if not tokens:  # vacío o solo símbolos («-», «***»): no hay nada que limpiar
        return text
    spoken = " ".join(tokens)
    for company, brand in COMPANIES.items():
        if spoken.startswith(company):
            return brand
    for brand in STORES:
        key = brand.casefold()
        # Las marcas muy cortas («Dia», «BM») solo cuentan si abren el nombre y no hay nada más
        # que palabras genéricas: «Día de la Madre Floristería» no es Dia.
        alone = tokens[0] == key and not set(tokens[1:]) - GENERIC - SMALL - LEGAL_TOKENS
        if key in tokens and (len(key) > 3 or alone):
            return brand
    name = LEGAL_DOTTED.sub(" ", text)
    name = LEGAL_END.sub("", " ".join(name.split()).strip(" .,-"))
    words = name.split()
    if name != text:
        kept = [word for word in words if "".join(plain_words(word)) not in GENERIC]
        if len(kept) < len(words):  # «Distribuidora de Alimentación X»: no dejar el «de» colgando
            while kept and kept[0].casefold() in SMALL and kept[0] != words[0]:
                kept.pop(0)
            while kept and kept[-1].casefold() in SMALL:
                kept.pop()
        words = [word.strip(".,-") for word in kept or words]
    if not words:
        return text
    if all(word == word.upper() for word in words) or all(word == word.lower() for word in words):
        words = [word.lower() if index and word.casefold() in SMALL else word.capitalize()
                 for index, word in enumerate(words)]
    return " ".join(words)


def same_store(a, b):
    return plain_words(store_name(a)) == plain_words(store_name(b))


# --- Productos -----------------------------------------------------------------

# Abreviaturas frecuentes de ticket (clave sin tildes). Añade aquí las que vayan apareciendo.
ABBREVIATIONS = {
    "lact": "lactosa", "nat": "natural", "int": "integral", "integ": "integral", "choc": "chocolate",
    "yog": "yogur", "ques": "queso", "que": "queso", "unt": "untar", "past": "pasta", "tom": "tomate",
    "zanah": "zanahoria", "ceb": "cebolla", "pim": "pimiento", "lim": "limón", "nar": "naranja",
    "mand": "mandarina", "manz": "manzana", "plat": "plátano", "confere": "conferencia", "conf": "conferencia",
    "pech": "pechuga", "fil": "filetes", "hamb": "hamburguesa", "salch": "salchichas", "chor": "chorizo",
    "lonch": "lonchas", "mant": "mantequilla", "mantequ": "mantequilla", "marg": "margarina",
    "mermel": "mermelada", "gall": "galletas", "cru": "crujiente", "cruj": "crujiente", "glut": "gluten",
    "az": "azúcar", "azuc": "azúcar", "oliv": "oliva", "virg": "virgen", "ext": "extra", "veg": "vegetal",
    "refr": "refresco", "cerv": "cerveza", "min": "mineral", "bco": "blanco", "tto": "tinto",
    "det": "detergente", "deterg": "detergente", "suav": "suavizante", "lavav": "lavavajillas",
    "ambient": "ambientador", "microf": "microfibra", "serv": "servilletas", "hig": "higiénico",
    "champ": "champú", "desod": "desodorante", "dent": "dental", "toall": "toallitas",
    "silve": "silvestres", "silv": "silvestres", "silvest": "silvestres", "navi": "navideño",
    "trad": "tradicional", "clas": "clásico", "orig": "original", "fam": "familiar", "gde": "grande",
    "grd": "grande", "bot": "botella",
}
# Adjetivos que concuerdan con la palabra anterior: «pimienta negra mol» → molida, «tomate tritur» → triturado.
# El segundo valor es la terminación cuando no hay palabra anterior.
GENDERED = {
    "semidesn": ("semidesnatad", "a"), "semid": ("semidesnatad", "a"), "semides": ("semidesnatad", "a"),
    "semidesnat": ("semidesnatad", "a"), "desnat": ("desnatad", "a"), "desn": ("desnatad", "a"),
    "ent": ("enter", "a"), "mol": ("molid", "o"), "cong": ("congelad", "o"), "congel": ("congelad", "o"),
    "rall": ("rallad", "o"), "troc": ("trocead", "o"), "trit": ("triturad", "o"), "tritur": ("triturad", "o"),
    "ahum": ("ahumad", "o"), "pel": ("pelad", "o"), "sec": ("sec", "o"), "fresc": ("fresc", "o"),
    "ecol": ("ecológic", "o"), "garrapinad": ("garrapiñad", "o"), "peq": ("pequeñ", "o"),
}
# Restos de marca blanca y relleno que no dicen qué producto es.
NOISE = {"crf", "cdc", "hacdo", "hacendado", "carrefour", "carrefou", "lidl", "alcampo", "auchan", "eroski", "aldi",
         "mercadona", "granel", "ud", "uds", "unid", "und"}
# Formato que distingue un producto de otro: litros, centilitros, mililitros y kilos («2 L», «33 cl»,
# «6x1 L», «1 kg»). Se conserva, normalizado y al final del nombre, para no fundir tamaños distintos.
SIZE = re.compile(r"(?<![\w.,])(?:(?P<pack>\d+)\s?x\s?)?(?P<amount>\d+(?:[.,]\d+)?)\s?"
                  r"(?P<unit>kgs?|ml|cl|lts?|l|litros?)\b\.?", re.I)
UNITS = {"kgs": "kg", "lt": "L", "lts": "L", "l": "L", "litro": "L", "litros": "L"}
# Ruido que sí se quita: gramos y recuentos sueltos («820G», «12H» de huevos, «200UDS», «4X125G»).
GRAMMAGE = re.compile(r"(?<![\w.,])(?:\d+\s?x\s?)?\d+(?:[.,]\d+)?\s?(?:grs?|g|uds?|unid|und|u|h)\b\.?", re.I)
PACK = re.compile(r"(?<!\w)(?:x\s?\d+|\d+\s?x)(?!\w)", re.I)
MILK = ("semidesnatada", "desnatada", "entera")


FEMININE = {"leche", "carne", "sal", "miel", "col", "nuez", "coliflor"}


def ending(previous, default):
    word = "".join(plain_words(previous or ""))
    for tail in ("as", "os", "a", "o"):
        if word.endswith(tail):
            return tail
    if word in FEMININE:
        return "a"
    return "o" if word else default


def expand(token, previous, context):
    key = "".join(plain_words(token))
    if key == "semi":
        if context & {"queso", "cuna", "ques", "curado"}:
            return "semicurado"
        return "semidesnatada" if context & {"leche", "lactosa", "lact", "sin"} else token
    if key in GENDERED:
        root, default = GENDERED[key]
        return root + ending(previous, default)
    return ABBREVIATIONS.get(key, token)


def product_name(text):
    """Nombre legible de una línea de ticket. Nunca vacío: si no sabe, el texto con mayúscula inicial."""
    original = " ".join(as_text(text).split())
    fallback = (original[:1].upper() + original[1:].lower())[:100]
    work = original.lower()
    work = re.sub(r"(?<!\w)s/g(?!\w)", "sin gluten", work)
    work = re.sub(r"(?<!\w)([cs])/\s*", lambda found: "con " if found[1] == "c" else "sin ", work)
    size = SIZE.search(work)
    work = PACK.sub(" ", GRAMMAGE.sub(" ", SIZE.sub(" ", work)))
    raw = [token.strip(".,;:*-") for token in work.split()]
    raw = [token for token in raw if token]
    context = {"".join(plain_words(token)) for token in raw}
    words = []
    for token in raw:
        key = "".join(plain_words(token))
        digits = sum(char.isdigit() for char in token)
        # Códigos de promoción o de artículo: «2K43», «BP37», «4763».
        if (digits >= 2 and len(token) >= 4 and (token.isdigit() or any(char.isalpha() for char in token))
                and "%" not in token):
            continue
        if key in NOISE:
            continue
        word = expand(token, words[-1] if words else "", context)
        if not words or words[-1] != word:
            words.append(word)
    if not any(any(char.isalpha() for char in word) for word in words):
        return fallback
    if words[-1] == "sin" and "leche" in words:
        words.append("lactosa")  # «LECHE SEMI SIN»: el ticket corta «sin lactosa»
    # Solo calificativos de leche («SIN LACTOSA SEMIDESN»): falta decir que es leche.
    if set(words) <= {"sin", "lactosa", *MILK} and ("lactosa" in words or set(words) & set(MILK)):
        kind = [word for word in words if word in MILK][:1]
        words = ["leche", *kind] + (["sin", "lactosa"] if "lactosa" in words else [])
    name = " ".join(words)
    name = name[:1].upper() + name[1:]
    if size:
        unit = size["unit"].lower()
        tail = (size["pack"] + "x" if size["pack"] else "") + size["amount"] + " " + UNITS.get(unit, unit)
        name = name[:99 - len(tail)] + " " + tail
    return name[:100] or fallback


# --- Posibles duplicados -------------------------------------------------------

STOP = {"de", "del", "la", "las", "el", "los", "con", "sin", "y", "e", "en", "al", "a", "para", "por", "un", "una",
        "kg", "cl", "ml"}
# Palabras que nombran lo mismo. Solo cuentan si además coincide otra palabra clave:
# «Bebida avena» ≈ «Leche de avena», pero «Bebida de soja» no es «Leche».
SYNONYMS = [{"bebida", "leche"}, {"zumo", "jugo"}, {"patata", "papa"}, {"platano", "banana"},
            {"judia", "alubia", "habichuela"}, {"refresco", "gaseosa"}, {"yogur", "yogurt", "yoghourt"},
            {"champu", "shampoo"}, {"cacahuete", "mani"}, {"gamba", "langostino"}, {"boniato", "batata"}]
SYNONYM_OF = {stem(word): index for index, group in enumerate(SYNONYMS) for word in group}


def key_words(name):
    """Palabras significativas, en orden y sin repetir: sin artículos, cifras ni letras sueltas."""
    words = [stem(word) for word in plain_words(name)
             if word not in STOP and len(word) > 1 and not any(char.isdigit() for char in word)]
    return list(dict.fromkeys(words))


def similarity(a, b):
    """Puntuación (>0) si dos nombres pueden ser el mismo producto; 0 si no.

    Son candidatos si comparten dos palabras clave (una puede ser un sinónimo), o si
    todas las palabras del nombre más corto están en el otro y empiezan por la misma
    («Leche» y «Leche semidesnatada sin lactosa»). Una sola palabra común con
    apellidos distintos no basta: «Papel cocina» y «Papel higiénico» son productos
    distintos, igual que «Pan de leche» y «Leche».
    """
    first, second = key_words(a), key_words(b)
    exact = set(first) & set(second)
    if not exact:
        return 0
    left = {SYNONYM_OF[word] for word in set(first) - exact if word in SYNONYM_OF}
    right = {SYNONYM_OF[word] for word in set(second) - exact if word in SYNONYM_OF}
    shared = len(exact) + len(left & right)
    same_head = first[0] == second[0] or SYNONYM_OF.get(first[0], -1) == SYNONYM_OF.get(second[0], -2)
    if shared >= 2 or (shared == min(len(first), len(second)) and same_head):
        return shared * 10 - abs(len(first) - len(second)) + (5 if first == second else 0)
    return 0


def similar_products(name, products, limit=3):
    """products: [(id, nombre, …)]. Devuelve hasta `limit` [{"id", "name"}], del más parecido al menos."""
    scored = []
    for pk, other, *_ in products or ():
        other = as_text(other)
        score = similarity(name, other)
        if score:
            scored.append((-score, other.casefold(), pk, other))
    return [{"id": pk, "name": other} for _, _, pk, other in sorted(scored)[:limit]]
