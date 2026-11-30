from django.urls import path

from .views import AuditCreditsView, AuditExportView, AuditFiltersView, AuditLogView, AuditSummaryView

urlpatterns = [
    path("audit/", AuditLogView.as_view(), name="audit-log"),
    path("audit/filters/", AuditFiltersView.as_view()),
    path("audit/summary/", AuditSummaryView.as_view()),
    path("audit/export/", AuditExportView.as_view()),
    path("audit/credits/", AuditCreditsView.as_view()),
]
