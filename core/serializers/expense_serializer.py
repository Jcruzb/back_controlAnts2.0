from rest_framework import serializers
from django.shortcuts import get_object_or_404
from django.contrib.auth.models import User

from core.models import (
    Category,
    Expense,
    PlannedExpense,
    PlannedExpensePlan,
    Profile,
    RecurringPayment,
)
from core.serializers.family_member_serializer import FamilyMemberSerializer
from core.services.recurring_payment_service import get_recurring_payment_month_state
from core.services.planned_payment_service import get_planned_payment_month_state


class ExpenseSerializer(serializers.ModelSerializer):
    financing = serializers.SerializerMethodField()
    # Etiqueta AAAA-MM del periodo al que cuenta: puede no coincidir con el mes de la fecha.
    period = serializers.SerializerMethodField()
    recurring_payment_month = serializers.SerializerMethodField()
    planned_payment_month = serializers.SerializerMethodField()
    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.none())
    payer = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.none(),
        required=False,
        allow_null=True,
    )
    payer_detail = FamilyMemberSerializer(source="payer", read_only=True)
    planned_expense = serializers.PrimaryKeyRelatedField(
        queryset=PlannedExpense.objects.none(),
        required=False,
        allow_null=True,
    )
    planned_expense_plan = serializers.PrimaryKeyRelatedField(
        queryset=PlannedExpensePlan.objects.none(),
        required=False,
        allow_null=True,
    )
    recurring_payment = serializers.PrimaryKeyRelatedField(
        queryset=RecurringPayment.objects.none(),
        required=False,
        allow_null=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and request.user and request.user.is_authenticated:
            profile = get_object_or_404(Profile, user=request.user)
            self.fields["category"].queryset = Category.objects.filter(family=profile.family)
            self.fields["payer"].queryset = User.objects.filter(
                profile__family=profile.family,
                is_active=True,
            )
            self.fields["planned_expense"].queryset = PlannedExpense.objects.filter(family=profile.family)
            self.fields["planned_expense_plan"].queryset = PlannedExpensePlan.objects.filter(family=profile.family)
            self.fields["recurring_payment"].queryset = RecurringPayment.objects.filter(family=profile.family)

    class Meta:
        model = Expense
        fields = [
            "id",
            "financing",
            "description",
            "amount",
            "category",
            "payer",
            "payer_detail",
            "date",
            "month",
            "period",
            "planned_expense",
            "planned_expense_plan",
            "recurring_payment",
            "recurring_payment_month",
            "planned_payment_month",
            "is_recurring",
        ]
        read_only_fields = ("month",)

    def validate(self, attrs):
        category = attrs.get("category") or getattr(self.instance, "category", None)
        planned_expense = attrs.get("planned_expense", getattr(self.instance, "planned_expense", None))
        planned_expense_plan = attrs.get(
            "planned_expense_plan", getattr(self.instance, "planned_expense_plan", None)
        )
        recurring_payment = attrs.get("recurring_payment", getattr(self.instance, "recurring_payment", None))

        if category is None:
            raise serializers.ValidationError({"category": "Category is required"})

        if planned_expense is not None and planned_expense.category_id != category.id:
            raise serializers.ValidationError(
                {"planned_expense": "Planned expense category must match the expense category"}
            )

        if planned_expense_plan is not None and planned_expense_plan.category_id != category.id:
            raise serializers.ValidationError(
                {"planned_expense_plan": "Planned expense plan category must match the expense category"}
            )

        links = [planned_expense, planned_expense_plan, recurring_payment]
        if sum(link is not None for link in links) > 1:
            raise serializers.ValidationError(
                {"detail": "An expense can belong to only one planned or recurring item"}
            )

        if recurring_payment is not None and recurring_payment.category_id != category.id:
            raise serializers.ValidationError(
                {"recurring_payment": "Recurring payment category must match the expense category"}
            )

        attrs["is_recurring"] = recurring_payment is not None
        return attrs

    def get_financing(self, obj):
        payment = getattr(obj, "financing_payment", None)
        if payment is None:
            return None
        purchase = payment.installment.purchase
        return {"purchase_id": purchase.pk, "credit_account": purchase.credit_account_id,
                "is_initial_payment": payment.installment.number == 0}

    def get_period(self, obj):
        return f"{obj.month.year}-{obj.month.month:02d}"

    def get_recurring_payment_month(self, obj):
        if obj.recurring_payment_id is None:
            return None

        cache = getattr(self, "_recurring_payment_month_cache", None)
        if cache is None:
            cache = {}
            self._recurring_payment_month_cache = cache

        key = (obj.recurring_payment_id, obj.month_id)
        if key not in cache:
            occurrence, amounts = get_recurring_payment_month_state(
                recurring_payment=obj.recurring_payment,
                month=obj.month,
            )
            cache[key] = {
                "id": occurrence.id,
                "recurring_payment": obj.recurring_payment_id,
                "month": obj.month_id,
                "year": obj.month.year,
                "month_number": obj.month.month,
                "planned_amount": amounts.planned_amount,
                "paid_amount": amounts.paid_amount,
                "pending_amount": amounts.pending_amount,
                "difference_amount": amounts.difference_amount,
                "is_completed": amounts.is_completed,
                "status": amounts.payment_status,
                "payment_status": amounts.payment_status,
            }

        return cache[key]

    def get_planned_payment_month(self, obj):
        if obj.planned_expense_id is None and obj.planned_expense_plan_id is None:
            return None

        cache = getattr(self, "_planned_payment_month_cache", None)
        if cache is None:
            cache = {}
            self._planned_payment_month_cache = cache

        source_type = "legacy" if obj.planned_expense_id is not None else "plan"
        source_id = obj.planned_expense_id or obj.planned_expense_plan_id
        key = (source_type, source_id, obj.month_id)
        if key not in cache:
            occurrence, amounts = get_planned_payment_month_state(
                planned_expense=obj.planned_expense,
                planned_expense_plan=obj.planned_expense_plan,
                month=obj.month,
            )
            cache[key] = {
                "id": occurrence.id,
                "planned_expense": obj.planned_expense_id,
                "planned_expense_plan": obj.planned_expense_plan_id,
                "month": obj.month_id,
                "year": obj.month.year,
                "month_number": obj.month.month,
                "planned_amount": amounts.planned_amount,
                "paid_amount": amounts.paid_amount,
                "pending_amount": amounts.pending_amount,
                "difference_amount": amounts.difference_amount,
                "is_completed": amounts.is_completed,
                "status": amounts.payment_status,
                "payment_status": amounts.payment_status,
            }

        return cache[key]
