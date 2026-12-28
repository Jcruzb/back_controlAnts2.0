"""Reconocimiento conservador de amortizaciones anotadas como gasto libre.

No es una conciliación ni cambia ningún movimiento. Sin una deuda vinculada a
la categoría, o ante una descripción ambigua, el gasto sigue siendo libre.
"""
import re
import unicodedata


def words(value):
    text = unicodedata.normalize("NFKD", value.casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", text))


# Un mero «pago» o el nombre de una tarjeta no distinguen una compra de una
# amortización. Exigimos un concepto de deuda explícito al principio.
_REPAYMENT = (
    r"(?:amortizacion"
    r"|(?:liquidacion|cancelacion)(?: total| parcial| anticipada)? (?:de (?:la )?)?(?:deuda|saldo|prestamo)"
    r"|pago(?: anticipado| extraordinario| total| parcial)? (?:de (?:la )?)?(?:cuota|recibo|deuda))"
)
_QUALIFIERS = r"(?: (?:total|parcial|anticipada|extraordinaria|mensual|final))*"
_REFERENCE = r"(?: (?:de|del|a)(?: la| el)?)?"


def is_debt_repayment(description, debt_names):
    """Nombre de deuda/entidad y concepto explícito juntos; no cualquier compra."""
    if not debt_names:
        return False
    description = words(description)
    for debt_name in debt_names:
        name = words(debt_name)
        if not name:
            continue
        name = re.escape(name)
        if (re.match(rf"^{name} {_REPAYMENT}(?: |$)", description)
                or re.match(rf"^{_REPAYMENT}{_QUALIFIERS}{_REFERENCE} {name}(?: |$)", description)):
            return True
    return False
