from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    ApproversView,
    DrawerViewSet,
    KitchenViewSet,
    OrderViewSet,
    PublicBillView,
    QuoteView,
    RefundViewSet,
    ReportView,
    SalesSettingsView,
    StaffPickerView,
    TransactionsView,
    UpiConfigView,
    UpiViewSet,
)

router = SimpleRouter()
router.register("orders", OrderViewSet, basename="order")
router.register("refunds", RefundViewSet, basename="refund")
router.register("drawer", DrawerViewSet, basename="drawer")
router.register("kitchen/tickets", KitchenViewSet, basename="kitchen-ticket")
router.register("payments/upi", UpiViewSet, basename="upi")

urlpatterns = [
    path("public/bills/<str:token>/", PublicBillView.as_view()),
    path("sales/quote/", QuoteView.as_view()),
    path("sales/settings/", SalesSettingsView.as_view()),
    path("sales/approvers/", ApproversView.as_view()),
    path("sales/staff/", StaffPickerView.as_view()),
    path("sales/transactions/", TransactionsView.as_view()),
    path("payments/upi/config/", UpiConfigView.as_view()),
    path("reports/<str:kind>/", ReportView.as_view()),
    *router.urls,
]
