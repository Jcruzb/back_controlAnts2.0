"""Everyday Spanish for dates: "mañana a las 9", "el viernes por la tarde", "en 2 horas".

Pure functions without Django, shared by the web assistant and the Telegram bot.
All datetimes here are naive and local to the household time zone.
"""
import calendar
import re
from datetime import datetime, timedelta

WEEKDAYS = {"lunes": 0, "martes": 1, "miércoles": 2, "miercoles": 2, "jueves": 3,
            "viernes": 4, "sábado": 5, "sabado": 5, "domingo": 6}
MONTHS = {name: number for number, name in enumerate(
    ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
     "septiembre", "octubre", "noviembre", "diciembre"], 1)}
MONTHS["setiembre"] = 9
SMALL = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
         "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "media": 0.5}
PART_OF_DAY = {"mañana": 9, "manana": 9, "mediodía": 13, "mediodia": 13, "tarde": 17, "noche": 21}
DEFAULT_HOUR = 9

_NUM = r"(\d{1,3}|" + "|".join(SMALL) + r")"
RELATIVE = re.compile(r"\b(?:en|dentro de)\s+" + _NUM + r"\s+(minutos?|horas?|d[ií]as?|semanas?|mes(?:es)?)\b", re.I)
RELATIVE_HALF = re.compile(r"\b(?:en|dentro de)\s+(\d{1,2}|" + "|".join(SMALL) + r")\s+horas?\s+y\s+media\b", re.I)
DAY_AFTER = re.compile(r"\bpasado\s+ma[ñn]ana\b", re.I)
TODAY = re.compile(r"\bhoy\b", re.I)
TOMORROW = re.compile(r"\bma[ñn]ana\b", re.I)
WEEKDAY = re.compile(r"\b(?:(?:el|este|pr[oó]ximo)\s+){0,2}(" + "|".join(WEEKDAYS) + r")(?:\s+que\s+viene)?\b", re.I)
NUMERIC_DATE = re.compile(r"\b(?:el\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", re.I)
WORD_DATE = re.compile(r"\b(?:el\s+)?(?:d[ií]a\s+)?(\d{1,2})\s+de\s+(" + "|".join(MONTHS) + r")(?:\s+de\s+(\d{4}))?\b", re.I)
DAY_OF_MONTH = re.compile(r"\bel\s+(?:d[ií]a\s+)?(\d{1,2})\b(?!\s*[:.h/])", re.I)
CLOCK = re.compile(r"\ba\s+las?\s+(\d{1,2})(?:\s*[:.h]\s*(\d{2}))?(?:\s*(?:horas|h)\b)?"
                   r"(?:\s+(y\s+media|y\s+cuarto|menos\s+cuarto))?"
                   r"(?:\s+de\s+la\s+(ma[ñn]ana|tarde|noche))?", re.I)
BARE_CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\b")
PART = re.compile(r"\b(?:por\s+la|esta|de\s+la)\s+(ma[ñn]ana|tarde|noche)\b|\bal?\s+(mediod[ií]a)\b", re.I)
LEADING = re.compile(r"^(?:que|de|para|a)\s+", re.I)


def _number(word):
    word = word.casefold()
    return SMALL[word] if word in SMALL else int(word)


def add_months(moment, months):
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def next_occurrence(moment, repeat, after=None):
    """Next date of a repeating task, always later than `after` (default: `moment`)."""
    steps = {"daily": lambda m, n: m + timedelta(days=n), "weekly": lambda m, n: m + timedelta(weeks=n),
             "monthly": add_months, "yearly": lambda m, n: add_months(m, 12 * n)}
    step = steps.get(repeat)
    if not step:
        return None
    after = after or moment
    count = 1
    result = step(moment, count)
    while result <= after and count < 5000:
        count += 1
        result = step(moment, count)
    return result


def parse_when(text, now):
    """Return (naive local datetime or None, text without the date words).

    Raises ValueError with a message for the user when a date is impossible.
    """
    rest = " " + text + " "
    day = moment = None
    hour = minute = None

    def take(pattern):
        nonlocal rest
        match = pattern.search(rest)
        if match:
            rest = rest[:match.start()] + " " + rest[match.end():]
        return match

    match = take(RELATIVE_HALF)
    if match:
        moment = now + timedelta(hours=_number(match[1]) + 0.5)
    if not moment:
        match = take(RELATIVE)
        if match:
            amount, unit = _number(match[1]), match[2].casefold()
            if unit.startswith("min"):
                moment = now + timedelta(minutes=amount)
            elif unit.startswith("hora"):
                moment = now + timedelta(hours=amount)
            elif unit.startswith("semana"):
                day = (now + timedelta(weeks=amount)).date()
            elif unit.startswith("mes"):
                day = add_months(now, int(amount)).date()
            else:
                day = (now + timedelta(days=amount)).date()

    try:
        if not day and not moment:
            match = take(WORD_DATE) or None
            if match:
                year = int(match[3]) if match[3] else now.year
                day = datetime(year, MONTHS[match[2].casefold()], int(match[1])).date()
                if not match[3] and day < now.date():
                    day = day.replace(year=year + 1)
        if not day and not moment:
            match = take(NUMERIC_DATE)
            if match:
                year = int(match[3]) if match[3] else now.year
                day = datetime(year, int(match[2]), int(match[1])).date()
                if not match[3] and day < now.date():
                    day = day.replace(year=year + 1)
    except ValueError:
        raise ValueError("Esa fecha no existe.") from None

    qualified = False
    match = take(CLOCK)
    if match:
        hour, minute = int(match[1]), int(match[2] or 0)
        extra = (match[3] or "").casefold()
        if "media" in extra:
            minute = 30
        elif "y" in extra:
            minute = 15
        elif "menos" in extra:
            hour, minute = hour - 1, 45
        part = (match[4] or "").casefold()
        if part:
            qualified = True
            if part in {"tarde", "noche"} and hour < 12:
                hour += 12
    else:
        match = take(BARE_CLOCK)
        if match:
            hour, minute, qualified = int(match[1]), int(match[2]), True
    match = take(PART)
    if match:
        part = (match[1] or match[2]).casefold()
        if hour is None:
            hour, minute = PART_OF_DAY[part], 0
        elif part in {"tarde", "noche"} and hour < 12:
            hour += 12
        qualified = True

    if not day and not moment:
        if take(DAY_AFTER):
            day = (now + timedelta(days=2)).date()
        elif take(TODAY):
            day = now.date()
        elif take(TOMORROW):
            day = (now + timedelta(days=1)).date()
        elif (match := take(WEEKDAY)):
            ahead = (WEEKDAYS[match[1].casefold()] - now.weekday()) % 7 or 7
            day = (now + timedelta(days=ahead)).date()

    if not day and not moment:
        match = take(DAY_OF_MONTH)
        if match:
            try:
                day = now.date().replace(day=int(match[1]))
                if day < now.date():
                    day = add_months(datetime.combine(day.replace(day=1), datetime.min.time()), 1).date().replace(day=int(match[1]))
            except ValueError:
                raise ValueError("Ese día no existe en el mes.") from None

    if hour is not None and not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Esa hora no existe.")

    if moment and hour is None:
        result = moment.replace(second=0, microsecond=0)
    elif day or moment:
        base = day or moment.date()
        result = datetime.combine(base, datetime.min.time()).replace(
            hour=DEFAULT_HOUR if hour is None else hour, minute=minute or 0)
    elif hour is not None:
        result = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # "a las 6" said at 15:00 means 18:00; said at 20:00 means tomorrow morning.
        if result <= now and not qualified and hour < 12 and result + timedelta(hours=12) > now:
            result += timedelta(hours=12)
        elif result <= now:
            result += timedelta(days=1)
    else:
        return None, " ".join(text.split())

    rest = " ".join(rest.split()).strip(" ,.;:")
    previous = None
    while previous != rest:
        previous, rest = rest, LEADING.sub("", rest)
    return result, rest
