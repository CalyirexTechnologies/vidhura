from django.urls import path

from .views import (
    DashboardView,
    DigestSettingsView,
    DigestView,
    EodDeliveriesView,
    EodEmailView,
    EodReportView,
    FeedView,
    TargetsView,
)

urlpatterns = [
    path("home/feed/", FeedView.as_view()),
    path("home/dashboard/", DashboardView.as_view()),
    path("home/targets/", TargetsView.as_view()),
    path("home/digest/", DigestView.as_view()),
    path("home/digest/settings/", DigestSettingsView.as_view()),
    path("home/eod-report/", EodReportView.as_view()),
    path("home/eod-report/email/", EodEmailView.as_view()),
    path("home/eod-report/deliveries/", EodDeliveriesView.as_view()),
]
