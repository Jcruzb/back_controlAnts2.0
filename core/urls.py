from django.urls import path
from rest_framework.routers import DefaultRouter

from core.views.expense_viewset import ExpenseViewSet
from core.views.income_viewset import IncomeViewSet
from core.views.recurring_generation_api import GenerateRecurringExpensesAPIView
from core.views.category_viewset import CategoryViewSet
from core.views.RecurringPayment_viewset import RecurringPaymentViewSet
from core.views.plannedExpense_viewset import PlannedExpenseViewSet
from core.views.planned_expense_plan_viewset import PlannedExpensePlanViewSet
from core.views.csrf_view import csrf
from core.views.budget_view import BudgetView
from core.views.auth_view import (
    ChangePasswordView,
    LoginView,
    LogoutView,
    MeView,
    RegisterView,
)
from core.views.family_member_view import FamilyMemberListView
from core.views.period_view import PeriodView
from core.views.accounts_view import AccountsView, AccountView
from core.views.assistant_view import AssistantMessageView
from core.views.assistant_movement_view import (AssistantMovementDraftView, AssistantMovementProposalView, AssistantMovementConfirmView)

from core.views.planned_income_plan_viewset import IncomePlanViewSet
from core.views.plannedIncome_viewset import IncomePlanVersionViewSet

from core.views.financing_viewset import CreditAccountViewSet, FinancedPurchaseViewSet, FinancingInstallmentViewSet

from core.views.debt_viewset import DebtViewSet

router = DefaultRouter()
router.register(r"debts", DebtViewSet, basename="debt")
router.register(r"credit-accounts", CreditAccountViewSet, basename="credit-account")
router.register(r"financed-purchases", FinancedPurchaseViewSet, basename="financed-purchase")
router.register(r"financing-installments", FinancingInstallmentViewSet, basename="financing-installment")
router.register(r'expenses', ExpenseViewSet, basename='expense')
router.register(r'categories', CategoryViewSet, basename='category')
router.register(r'recurring-payments', RecurringPaymentViewSet, basename='recurringpayment')
router.register(r'planned-expenses', PlannedExpenseViewSet, basename='plannedexpense')

router.register(
    r'planned-expense-plans',
    PlannedExpensePlanViewSet,
    basename='plannedexpenseplan'
)

router.register(
    r'income-plans',
    IncomePlanViewSet,
    basename='incomeplan'
)

router.register(
    r'income-plan-versions',
    IncomePlanVersionViewSet,
    basename='incomeplanversion'
)

urlpatterns = [
    path("assistant/movement-drafts/", AssistantMovementDraftView.as_view(), name="assistant-movement-drafts"),
    path("assistant/movement-proposals/", AssistantMovementProposalView.as_view(), name="assistant-movement-proposals"),
    path("assistant/movement-proposals/<uuid:proposal_id>/confirm/", AssistantMovementConfirmView.as_view(), name="assistant-movement-confirm"),
    path(
        'recurring/generate/',
        GenerateRecurringExpensesAPIView.as_view(),
        name='generate-recurring-expenses',
    ),
    path(
        'incomes/',
        IncomeViewSet.as_view({'get': 'list', 'post': 'create'}),
        name='income-list-create',
    ),
    path(
        'incomes/<int:pk>/',
        IncomeViewSet.as_view(
            {
                'get': 'retrieve',
                'put': 'update',
                'patch': 'partial_update',
                'delete': 'destroy',
            }
        ),
        name='income-detail',
    ),
    
    path('csrf/', csrf, name='csrf'),
    path('auth/register/', RegisterView.as_view(), name='auth-register'),
    path('auth/login/', LoginView.as_view(), name='auth-login'),
    path('auth/logout/', LogoutView.as_view(), name='auth-logout'),
    path('auth/me/', MeView.as_view(), name='auth-me'),
    path('auth/change-password/', ChangePasswordView.as_view(), name='auth-change-password'),
    path("budget/", BudgetView.as_view(), name="budget"),
    path("family/members/", FamilyMemberListView.as_view(), name="family-members"),
    path("period/", PeriodView.as_view(), name="period"),
    path("accounts/", AccountsView.as_view(), name="accounts"),
    path("accounts/<int:pk>/", AccountView.as_view(), name="account"),
    path("assistant/messages/", AssistantMessageView.as_view(), name="assistant-messages"),
]

urlpatterns += router.urls
