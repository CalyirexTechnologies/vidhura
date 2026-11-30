from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    BudgetsView,
    CaPackView,
    CategoryViewSet,
    ExpenseViewSet,
    ProfitView,
    ReadBillView,
    RecurringViewSet,
)

router = SimpleRouter()
router.register("money/expenses", ExpenseViewSet, basename="expense")
router.register("money/categories", CategoryViewSet, basename="expense-category")
router.register("money/recurring", RecurringViewSet, basename="recurring")

urlpatterns = [
    path("money/budgets/", BudgetsView.as_view()),
    path("money/profit/", ProfitView.as_view()),
    path("money/bills/read/", ReadBillView.as_view()),
    path("money/ca-pack/", CaPackView.as_view()),
    *router.urls,
]
