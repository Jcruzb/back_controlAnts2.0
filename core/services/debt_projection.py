from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def simulate_balance(balance, tin, payment):
    """Monthly fixed-payment illustration; never writes debt or budget."""
    if balance == 0:
        return {"status": "paid", "months": 0, "total_interest": "0.00", "total_paid": "0.00", "first_principal": "0.00"}
    if balance is None or tin is None:
        return {"status": "missing_data"}
    remaining = balance
    total_interest = Decimal(0)
    total_paid = Decimal(0)
    first_principal = Decimal(0)
    for month in range(1, 601):
        if remaining == 0:
            return {"status": "paid", "months": month - 1,
                    "total_interest": str(total_interest.quantize(CENT)),
                    "total_paid": str(total_paid.quantize(CENT)),
                    "first_principal": str(first_principal.quantize(CENT))}
        interest = (remaining * tin / Decimal(1200)).quantize(CENT, rounding=ROUND_HALF_UP)
        actual = min(payment, remaining + interest)
        principal = actual - interest
        if principal <= 0:
            return {"status": "non_amortizing"}
        if month == 1:
            first_principal = principal
        remaining -= principal
        total_interest += interest
        total_paid += actual
    if remaining == 0:
        return {"status": "paid", "months": 600, "total_interest": str(total_interest.quantize(CENT)),
                "total_paid": str(total_paid.quantize(CENT)), "first_principal": str(first_principal.quantize(CENT))}
    return {"status": "beyond_limit"}
