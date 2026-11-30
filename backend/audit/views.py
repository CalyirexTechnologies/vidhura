import csv
from datetime import date, datetime, time, timedelta

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin

from . import insights
from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    module = serializers.SerializerMethodField()
    risk = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = ["id", "created_at", "actor_label", "membership_id", "action", "module", "risk", "entity_type",
                  "entity_id", "summary", "before", "after", "reason", "ip", "request_id", "device_id"]

    def get_module(self, e) -> str:
        return insights.module_of(e.action)

    def get_risk(self, e) -> str:
        """Why this entry is worth a look ('Bill cancelled', 'Discount ₹600'), or ''."""
        return insights.risk_of(e)


class AuditPagination(PageNumberPagination):
    page_size = 50


FILTERS = [OpenApiParameter("action", str), OpenApiParameter("module", str), OpenApiParameter("person", str),
           OpenApiParameter("risky", bool), OpenApiParameter("q", str), OpenApiParameter("since", OpenApiTypes.DATE),
           OpenApiParameter("until", OpenApiTypes.DATE)]


def _filtered(request):
    p = request.query_params
    qs = AuditLog.objects.all()
    if action := p.get("action"):
        qs = qs.filter(action__startswith=action)
    if module := p.get("module"):
        qs = qs.filter(insights.module_q(module))
    if person := p.get("person"):
        qs = qs.filter(membership_id=person)
    if p.get("risky") in ("1", "true", "True"):
        qs = qs.filter(insights.risky_q())
    if q := p.get("q"):
        qs = qs.filter(summary__icontains=q)
    tz = timezone.get_current_timezone()
    try:
        if since := p.get("since"):
            qs = qs.filter(created_at__gte=timezone.make_aware(datetime.combine(date.fromisoformat(since), time.min), tz))
        if until := p.get("until"):
            qs = qs.filter(created_at__lte=timezone.make_aware(datetime.combine(date.fromisoformat(until), time.max), tz))
    except ValueError:
        pass
    return qs


class AuditLogView(AppViewMixin, ListAPIView):
    """Every change: who, what, when, from where. Filter by module, person or risky only. Nothing here can be edited."""

    perms = {"read": "audit.log.view"}
    serializer_class = AuditLogSerializer
    pagination_class = AuditPagination

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AuditLog.all_objects.none()
        return _filtered(self.request)

    @extend_schema(parameters=FILTERS)
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class AuditPersonOut(serializers.Serializer):
    membership_id = serializers.CharField()
    name = serializers.CharField()


class AuditModuleOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()


class AuditFiltersOut(serializers.Serializer):
    people = AuditPersonOut(many=True)
    modules = AuditModuleOut(many=True)


class AuditFiltersView(AppViewMixin, APIView):
    """Who and what the activity log can be filtered by: the people in it and the modules."""

    perms = {"read": "audit.log.view"}

    @extend_schema(responses=AuditFiltersOut)
    def get(self, request):
        from tenancy.models import Membership

        ids = set(AuditLog.objects.exclude(membership_id=None).values_list("membership_id", flat=True).distinct())
        people = sorted(({"membership_id": str(m.id), "name": (m.user.name if m.user_id else "") or m.title or "Someone"}
                         for m in Membership.objects.filter(id__in=ids).select_related("user")),
                        key=lambda p: p["name"].lower())
        return Response({"people": people, "modules": [{"key": k, "label": label} for k, label, _ in insights.MODULES]})


class AuditSummaryView(AppViewMixin, APIView):
    """Risky actions in the last days by person and kind, and anything unusual today."""

    perms = {"read": "audit.log.view"}

    @extend_schema(parameters=[OpenApiParameter("days", int)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        days = max(1, min(int(request.query_params.get("days") or 7), 90))
        return Response(insights.summary(days))


class AuditCreditDayOut(serializers.Serializer):
    day = serializers.DateField()
    membership_id = serializers.CharField(allow_blank=True)
    person = serializers.CharField(allow_blank=True)
    automatic = serializers.BooleanField(help_text="Vidhura's own jobs, with nobody behind them")
    credits = serializers.DecimalField(max_digits=14, decimal_places=3)
    value_paise = serializers.IntegerField()


class AuditCreditsView(AppViewMixin, APIView):
    """Credits each person used each day (default: the last 7 days), for the Credits view of the audit log."""

    perms = {"read": "audit.log.view"}

    @extend_schema(parameters=[OpenApiParameter("since", OpenApiTypes.DATE), OpenApiParameter("until", OpenApiTypes.DATE),
                               OpenApiParameter("person", str)],
                   responses=AuditCreditDayOut(many=True))
    def get(self, request):
        import uuid

        from rest_framework.exceptions import ValidationError

        p = request.query_params
        today = timezone.localdate()
        try:
            until = date.fromisoformat(p["until"]) if p.get("until") else today
            since = date.fromisoformat(p["since"]) if p.get("since") else until - timedelta(days=6)
            person = str(uuid.UUID(p["person"])) if p.get("person") else ""
        except ValueError:
            raise ValidationError({"detail": "Use dates like 2026-11-01 and someone from the list."}) from None
        if since > until:
            since, until = until, since
        since = max(since, until - timedelta(days=366))
        return Response(AuditCreditDayOut(insights.credits_by_day(since, until, person), many=True).data)


class AuditExportView(AppViewMixin, APIView):
    perms = {"read": "audit.log.view"}

    @extend_schema(parameters=FILTERS, responses={(200, "text/csv"): OpenApiTypes.BINARY})
    def get(self, request):
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="audit-{timezone.localdate()}.csv"'
        w = csv.writer(resp)
        w.writerow(["When", "Who", "Module", "Action", "Worth a look", "What happened", "Reason", "IP"])
        for e in _filtered(request)[:5000]:
            w.writerow([timezone.localtime(e.created_at).strftime("%Y-%m-%d %H:%M"), e.actor_label,
                        insights.module_of(e.action), e.action, insights.risk_of(e), e.summary, e.reason, e.ip or ""])
        return resp
