from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from core.models import Month, Profile
from core.services.recurring_payment_service import (
    get_or_create_recurring_payment_occurrence,
)
from core.services.planned_payment_service import (
    get_or_create_planned_expense_occurrence,
)


def ensure_recurring_occurrence_is_open(*, recurring_payment, month):
    if recurring_payment is None:
        return

    occurrence = get_or_create_recurring_payment_occurrence(
        recurring_payment=recurring_payment,
        month=month,
    )
    if occurrence.is_completed:
        raise ValidationError(
            {
                'recurring_payment': (
                    'This recurring payment is completed for the selected month. '
                    'Reopen it before changing its movements.'
                )
            }
        )


def ensure_planned_occurrence_is_open(
    *, planned_expense, planned_expense_plan, month
):
    if planned_expense is None and planned_expense_plan is None:
        return

    occurrence = get_or_create_planned_expense_occurrence(
        planned_expense=planned_expense,
        planned_expense_plan=planned_expense_plan,
        month=month,
    )
    if occurrence.is_completed:
        raise ValidationError(
            {
                "planned_payment": (
                    "This planned payment is completed for the selected month. "
                    "Reopen it before changing its movements."
                )
            }
        )


@transaction.atomic
def create_expense(user, serializer):
    profile = get_object_or_404(Profile, user=user)

    expense_date = serializer.validated_data.get('date')
    if not expense_date:
        raise ValidationError({'date': 'Date is required'})

    month_obj, _ = Month.objects.select_for_update().get_or_create(
        family=profile.family,
        year=expense_date.year,
        month=expense_date.month,
        defaults={'is_closed': False},
    )

    if month_obj.is_closed:
        raise ValidationError('This month is closed and cannot be modified')

    amount = serializer.validated_data.get('amount')
    if amount is None or amount <= 0:
        raise ValidationError({'amount': 'Amount must be greater than 0'})

    ensure_recurring_occurrence_is_open(
        recurring_payment=serializer.validated_data.get('recurring_payment'),
        month=month_obj,
    )
    ensure_planned_occurrence_is_open(
        planned_expense=serializer.validated_data.get("planned_expense"),
        planned_expense_plan=serializer.validated_data.get("planned_expense_plan"),
        month=month_obj,
    )

    save_kwargs = {
        'user': user,
        'month': month_obj,
    }
    if 'payer' not in serializer.validated_data:
        save_kwargs['payer'] = user

    return serializer.save(**save_kwargs)
