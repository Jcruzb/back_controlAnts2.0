"""Reglas puras del periodo de presupuesto. Sin Django: se prueban solas.

Un periodo se nombra con (año, mes). En modo calendario empieza el día 1. En modo
nómina empieza el día en que entra la primera nómina; mientras no ha entrado, se
estima con el día habitual de cobro del mes natural anterior.
"""
from calendar import monthrange
from collections import namedtuple
from datetime import date

# since: primera etiqueta (año, mes) gobernada por la nómina; las anteriores siguen
# empezando el día 1 para no tocar el histórico.
Rules = namedtuple("Rules", "payday hint since")
CALENDAR = Rules(False, 25, None)


def shift(year, month, count):
    index = year * 12 + month - 1 + count
    return index // 12, index % 12 + 1


def applies(rules, year, month):
    return bool(rules.payday and rules.since and (year, month) >= tuple(rules.since))


def estimated_start(rules, year, month):
    if not applies(rules, year, month):
        return date(year, month, 1)
    prev_year, prev_month = shift(year, month, -1)
    return date(prev_year, prev_month, min(rules.hint, monthrange(prev_year, prev_month)[1]))


def start(rules, known, year, month):
    """known: {(año, mes): fecha real de inicio} de los periodos ya abiertos."""
    return known.get((year, month)) or estimated_start(rules, year, month)


def label_for(rules, known, day):
    """Periodo al que pertenece una fecha: el último que ya ha empezado ese día."""
    for count in (2, 1, 0, -1, -2):
        label = shift(day.year, day.month, count)
        if start(rules, known, *label) <= day:
            return label
    return shift(day.year, day.month, -2)


def opening_label(rules, day):
    """Periodo que abre una nómina cobrada ese día: el de inicio previsto más cercano."""
    options = [label for label in (shift(day.year, day.month, 0), shift(day.year, day.month, 1))
               if applies(rules, *label)]
    if not options:
        return None
    return min(options, key=lambda label: abs((estimated_start(rules, *label) - day).days))
