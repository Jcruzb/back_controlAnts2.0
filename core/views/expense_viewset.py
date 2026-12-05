from django.db import transaction
from rest_framework.response import Response
from rest_framework.decorators import action
from core.permissions import IsFamilyAdminOrReadOnly
from rest_framework.viewsets import ModelViewSet
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from django.shortcuts import get_object_or_404

from core.models import Expense, Profile, Month, FinancingPayment
from core.periods import month_for
from core.serializers.expense_serializer import ExpenseSerializer
from core.services.expense_creation import (
    create_expense, ensure_recurring_occurrence_is_open, ensure_planned_occurrence_is_open,
)


class ExpenseViewSet(ModelViewSet):
    serializer_class = ExpenseSerializer
    permission_classes = [IsAuthenticated]

    def paginate_queryset(self, queryset):
        if self.request.query_params.get('year') and self.request.query_params.get('month'):
            return None
        return super().paginate_queryset(queryset)

    def get_queryset(self):
        profile = get_object_or_404(Profile, user=self.request.user)

        queryset = Expense.objects.filter(
            month__family=profile.family
        ).select_related(
            'financing_payment__installment__purchase',
            'month',
            'user',
            'payer',
            'payer__profile',
            'planned_expense',
            'planned_expense_plan',
            'recurring_payment',
        ).order_by('-date', '-created_at', '-id')

        year = self.request.query_params.get('year')
        month = self.request.query_params.get('month')
        payer = self.request.query_params.get('payer')

        if year and month:
            try:
                year_int = int(year)
                month_int = int(month)
            except (TypeError, ValueError):
                raise ValidationError({'detail': 'Query params year and month must be integers'})

            queryset = queryset.filter(
                month__year=year_int,
                month__month=month_int
            )

        if payer:
            try:
                payer_int = int(payer)
            except (TypeError, ValueError):
                raise ValidationError({'detail': 'Query param payer must be an integer'})

            queryset = queryset.filter(payer_id=payer_int)

        if getattr(self, "_lock_expense", False):
            queryset = queryset.select_for_update(of=("self",))
        return queryset

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        # Serialize edits with conversion before the serializer reads its instance.
        self._lock_expense = True
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        self._lock_expense = True
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=['post'], url_path='convert-to-financing',
            permission_classes=[IsAuthenticated, IsFamilyAdminOrReadOnly])
    def convert_to_financing(self, request, pk=None):
        from core.services.expense_financing_conversion import convert_expense
        return convert_expense(self, request, pk)

    @action(detail=False, methods=['get'], url_path='suggest-category')
    def suggest_category(self, request):
        """Categoría del último gasto con esa misma descripción, para no elegirla cada vez."""
        profile = get_object_or_404(Profile, user=request.user)
        description = ' '.join(request.query_params.get('description', '').split())
        prior = None
        if len(description) >= 2:
            prior = (Expense.objects.filter(month__family=profile.family, description__iexact=description)
                     .order_by('-date', '-pk').values_list('category_id', flat=True).first())
        return Response({'category': prior})

    def perform_create(self, serializer):
        create_expense(self.request.user, serializer)

    def perform_update(self, serializer):
        instance = self.get_object()
        if FinancingPayment.objects.filter(expense_id=instance.pk).exists():
            raise ValidationError("Financing payments cannot be edited through expenses")

        # If the existing month is closed, do not allow any modification
        if instance.month.is_closed:
            raise ValidationError('This month is closed and cannot be modified')

        ensure_recurring_occurrence_is_open(
            recurring_payment=instance.recurring_payment,
            month=instance.month,
        )
        ensure_planned_occurrence_is_open(
            planned_expense=instance.planned_expense,
            planned_expense_plan=instance.planned_expense_plan,
            month=instance.month,
        )

        # Validate amount if provided
        amount = serializer.validated_data.get('amount')
        if amount is not None and amount <= 0:
            raise ValidationError({'amount': 'Amount must be greater than 0'})

        # If date is being changed, ensure month is aligned with the new date
        new_date = serializer.validated_data.get('date')
        if new_date is not None:
            profile = get_object_or_404(Profile, user=self.request.user)

            month_obj = month_for(profile.family, new_date)

            if month_obj.is_closed:
                raise ValidationError('This month is closed and cannot be modified')

            ensure_recurring_occurrence_is_open(
                recurring_payment=serializer.validated_data.get(
                    'recurring_payment', instance.recurring_payment
                ),
                month=month_obj,
            )
            ensure_planned_occurrence_is_open(
                planned_expense=serializer.validated_data.get(
                    "planned_expense", instance.planned_expense
                ),
                planned_expense_plan=serializer.validated_data.get(
                    "planned_expense_plan", instance.planned_expense_plan
                ),
                month=month_obj,
            )

            serializer.save(month=month_obj)
            return

        ensure_recurring_occurrence_is_open(
            recurring_payment=serializer.validated_data.get(
                'recurring_payment', instance.recurring_payment
            ),
            month=instance.month,
        )
        ensure_planned_occurrence_is_open(
            planned_expense=serializer.validated_data.get(
                "planned_expense", instance.planned_expense
            ),
            planned_expense_plan=serializer.validated_data.get(
                "planned_expense_plan", instance.planned_expense_plan
            ),
            month=instance.month,
        )

        serializer.save()

    def perform_destroy(self, instance):
        if FinancingPayment.objects.filter(expense_id=instance.pk).exists():
            raise ValidationError("Financing payments cannot be deleted through expenses")
        # Block deletes for closed months
        if instance.month.is_closed:
            raise ValidationError('This month is closed and cannot be modified')

        ensure_recurring_occurrence_is_open(
            recurring_payment=instance.recurring_payment,
            month=instance.month,
        )
        ensure_planned_occurrence_is_open(
            planned_expense=instance.planned_expense,
            planned_expense_plan=instance.planned_expense_plan,
            month=instance.month,
        )

        instance.delete()
        
