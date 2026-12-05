"""Periodo de presupuesto de una familia: a qué mes pertenece cada fecha.

Único sitio que traduce fecha -> Month. Nadie más debe usar date.year/date.month
para elegir el mes de un movimiento. Reglas puras en core/period_rules.py.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core import period_rules as rules_module
from core.models import Expense, Income, Month


def rules_for(family):
    if family.period_mode != "payday" or not family.payday_since_year:
        return rules_module.CALENDAR
    return rules_module.Rules(True, family.payday_hint, (family.payday_since_year, family.payday_since_month))


def known_starts(family, labels):
    years = {year for year, _ in labels}
    rows = Month.objects.filter(family=family, year__in=years, starts_on__isnull=False)
    return {(row.year, row.month): row.starts_on for row in rows}


def around(day):
    return [rules_module.shift(day.year, day.month, count) for count in (-2, -1, 0, 1, 2)]


def label_for(family, day):
    rules = rules_for(family)
    if not rules.payday:
        return day.year, day.month
    return rules_module.label_for(rules, known_starts(family, around(day)), day)


def current_label(family):
    return label_for(family, timezone.localdate())


def month_for(family, day, lock=False):
    """Month al que pertenece la fecha; lo crea si falta."""
    year, month = label_for(family, day)
    manager = Month.objects.select_for_update() if lock else Month.objects
    return manager.get_or_create(family=family, year=year, month=month, defaults={"is_closed": False})[0]


def month_for_income(family, day, plan=None):
    """Como month_for, pero una nómina cuenta para el periodo que abre."""
    rules = rules_for(family)
    label = rules_module.opening_label(rules, day) if plan is not None and plan.opens_period else None
    if label is None:
        return month_for(family, day)
    return Month.objects.get_or_create(family=family, year=label[0], month=label[1], defaults={"is_closed": False})[0]


def period_range(family, year, month):
    """(primer día, último día) del periodo."""
    rules = rules_for(family)
    following = rules_module.shift(year, month, 1)
    known = known_starts(family, [(year, month), following])
    first = rules_module.start(rules, known, year, month)
    last = rules_module.start(rules, known, *following) - timedelta(days=1)
    return first, max(first, last)


def describe(family, year, month):
    first, last = period_range(family, year, month)
    opened = Month.objects.filter(family=family, year=year, month=month, starts_on__isnull=False).exists()
    governed = rules_module.applies(rules_for(family), year, month)
    return {"year": year, "month": month, "starts_on": first.isoformat(), "ends_on": last.isoformat(),
            "by_payday": governed, "estimated": governed and not opened}


def fits(family, year, month, day, plan=None):
    """¿Puede un cobro o pago con esa fecha apuntarse en ese periodo?"""
    rules = rules_for(family)
    if plan is not None and plan.opens_period and rules_module.applies(rules, year, month):
        return rules_module.opening_label(rules, day) == (year, month)
    return label_for(family, day) == (year, month)


def default_date(family, year, month, due_day=None, plan=None):
    """Fecha propuesta para un cobro de ese periodo."""
    first, last = period_range(family, year, month)
    today = timezone.localdate()
    if plan is not None and plan.opens_period and rules_module.applies(rules_for(family), year, month):
        return today if fits(family, year, month, today, plan) else first
    if due_day:
        day = first
        while day <= last:
            if day.day == int(due_day):
                return day
            day += timedelta(days=1)
    return last if not rules_module.applies(rules_for(family), year, month) else min(max(today, first), last)


@transaction.atomic
def sync_start(month):
    """Recalcula el inicio real del periodo con sus nóminas y recoloca movimientos.

    Se llama tras crear, cambiar o borrar un cobro de un plan que abre periodo.
    Devuelve cuántos movimientos han cambiado de periodo.
    """
    family = month.family
    if not rules_module.applies(rules_for(family), month.year, month.month):
        return 0
    month = Month.objects.select_for_update().get(pk=month.pk)
    first_payroll = (Income.objects.filter(month=month, income_plan__opens_period=True)
                     .order_by("date").values_list("date", flat=True).first())
    if first_payroll == month.starts_on:
        return 0
    if first_payroll:
        previous = rules_module.shift(month.year, month.month, -1)
        following = rules_module.shift(month.year, month.month, 1)
        known = known_starts(family, [previous, following])
        rules = rules_for(family)
        if not rules_module.start(rules, known, *previous) < first_payroll < rules_module.start(rules, known, *following):
            raise ValidationError({"date": "Esa fecha queda fuera del periodo que abre esta nómina."})
    month.starts_on = first_payroll
    month.save(update_fields=["starts_on"])
    return realign(family, month)


def realign(family, month):
    """Mueve por fecha los movimientos libres de los periodos vecinos.

    Los pagos ligados a un pago fijo o planificado y los cobros de un plan cuentan
    para el periodo en el que se apuntaron y no se mueven. Los meses cerrados tampoco.
    """
    labels = [rules_module.shift(month.year, month.month, count) for count in (-1, 0, 1)]
    months = {(row.year, row.month): row for row in Month.objects.filter(
        family=family, year__in={year for year, _ in labels}) if (row.year, row.month) in labels}
    ids = [row.pk for row in months.values() if not row.is_closed]
    moved = 0
    free_expenses = Expense.objects.filter(month_id__in=ids, recurring_payment__isnull=True,
                                           planned_expense__isnull=True, planned_expense_plan__isnull=True)
    free_incomes = Income.objects.filter(month_id__in=ids, income_plan__isnull=True)
    for queryset in (free_expenses, free_incomes):
        for row in queryset.select_related("month"):
            if label_for(family, row.date) == (row.month.year, row.month.month):
                continue
            target = month_for(family, row.date)
            if target.is_closed:
                continue
            row.month = target
            row.save(update_fields=["month"])
            moved += 1
    return moved
