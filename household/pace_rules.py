"""Ritmo de gasto del periodo frente a lo habitual de la familia. Sin Django."""
from decimal import ROUND_HALF_UP, Decimal

MIN_PERIODS = 2          # periodos anteriores con gasto para hablar de «lo habitual»
MIN_DAY = 5              # antes, un solo gasto grande dispararía el aviso
MIN_RATIO = Decimal("1.20")
MIN_GAP = Decimal("50")  # euros


def pace(day, spent, previous):
    """{"spent", "usual", "gap", "percent"} si se va más rápido de lo habitual; None si no.

    day: día dentro del periodo (el primero es 1). spent: gasto libre acumulado hasta hoy.
    previous: el acumulado al mismo día de cada periodo anterior. Los que no llevaban nada
    apuntado (0 o None) no cuentan: bajarían la media sin ser «lo habitual».
    """
    known = [Decimal(value) for value in previous if value]
    if day < MIN_DAY or len(known) < MIN_PERIODS:
        return None
    spent = Decimal(spent)
    usual = sum(known, Decimal(0)) / len(known)
    gap = spent - usual
    if gap < MIN_GAP or spent < usual * MIN_RATIO:
        return None
    percent = int((gap / usual * 100).quantize(Decimal(1), ROUND_HALF_UP))
    return {"spent": spent, "usual": usual, "gap": gap, "percent": percent}


def whole_euros(value):
    return f"{Decimal(value).quantize(Decimal(1), ROUND_HALF_UP)} €"


def text(day, found):
    return (f"Vais un {found['percent']} % más rápido de lo habitual: {whole_euros(found['spent'])} en gastos del día a día "
            f"en los primeros {day} días del periodo; lo normal a estas alturas son unos {whole_euros(found['usual'])}.")
