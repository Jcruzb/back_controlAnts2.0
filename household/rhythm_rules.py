"""Ritmo de compra de un producto, a partir de las fechas de sus tickets. Sin Django."""
from statistics import median

MIN_PURCHASES = 3  # con menos compras no hay tendencia fiable


def every(days):
    """Cada cuántos días se compra, o None si aún no hay datos suficientes."""
    days = sorted(set(days))
    if len(days) < MIN_PURCHASES:
        return None
    gaps = [(later - earlier).days for earlier, later in zip(days, days[1:])]
    return max(3, min(120, round(median(gaps))))


def due(days, today, checked_on=None):
    """{"every", "since"} si ya toca reponerlo o preguntar por él; None si no."""
    interval = every(days)
    if interval is None:
        return None
    since = (today - max(days)).days
    if since < interval * 0.9:
        return None
    # Tras un «aún queda» no se vuelve a preguntar hasta pasado un tercio del ritmo.
    if checked_on and (today - checked_on).days < max(3, interval // 3):
        return None
    return {"every": interval, "since": since}
