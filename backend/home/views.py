from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location
from audit.services import record
from tenancy.models import Location

from . import services
from .models import EOD_METRICS, Target


def _location_ids(request):
    allowed = getattr(request, "allowed_location_ids", None)
    if loc := query_location(request):
        if allowed is not None and loc not in {str(x) for x in allowed}:
            raise PermissionDenied("That location is not yours.")
        return [loc]
    return list(allowed) if allowed is not None else None


class FeedItem(serializers.Serializer):
    kind = serializers.CharField()
    severity = serializers.ChoiceField(choices=["high", "medium", "low"])
    title = serializers.CharField()
    detail = serializers.CharField(allow_blank=True)
    href = serializers.CharField(allow_null=True)
    action = serializers.DictField(allow_null=True)


class FeedView(AppViewMixin, APIView):
    """What needs you now. Everyone gets the items their role can act on."""

    perms = None
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=FeedItem(many=True))
    def get(self, request):
        return Response(services.feed(request.perms, _location_ids(request)))


class DashboardView(AppViewMixin, APIView):
    """The home dashboard's numbers: today's sales against a normal day and the target, the expected total by closing, and top categories."""

    perms = {"read": "reports.sales.view"}

    @extend_schema(parameters=[OpenApiParameter("location", str)],
                   responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(services.dashboard(_location_ids(request)))


class TargetIn(serializers.Serializer):
    location = serializers.UUIDField(required=False, allow_null=True)
    amount_paise = serializers.IntegerField(min_value=0)


class TargetOut(serializers.Serializer):
    location = serializers.UUIDField(allow_null=True)
    location_name = serializers.CharField(allow_blank=True)
    amount_paise = serializers.IntegerField()


class TargetsView(AppViewMixin, APIView):
    """Daily sales targets: one per location, or one for the whole business."""

    perms = {"read": "reports.sales.view", "write": "business.settings.manage"}

    def _list(self):
        return [{"location": t.location_id, "location_name": t.location.name if t.location_id else "",
                 "amount_paise": t.amount_paise}
                for t in Target.objects.filter(kind="daily_sales").select_related("location")]

    @extend_schema(responses=TargetOut(many=True))
    def get(self, request):
        return Response(self._list())

    @extend_schema(request=TargetIn, responses=TargetOut(many=True))
    def put(self, request):
        ser = TargetIn(data=request.data)
        ser.is_valid(raise_exception=True)
        loc_id, amount = ser.validated_data.get("location"), ser.validated_data["amount_paise"]
        if loc_id and (not Location.objects.filter(id=loc_id).exists() or not location_in_scope(request, loc_id)):
            raise PermissionDenied("That location is not yours.")
        if amount == 0:
            Target.objects.filter(kind="daily_sales", location_id=loc_id).delete()
        else:
            Target.objects.update_or_create(kind="daily_sales", location_id=loc_id, defaults={"amount_paise": amount})
        record("home.target_set", summary=f"Daily sales target set to ₹{amount / 100:,.0f}",
               after={"location": str(loc_id) if loc_id else None, "amount_paise": amount})
        return Response(self._list())


# ---- the end-of-day report -------------------------------------------------------------------------------------------

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class DigestSettingsIO(serializers.Serializer):
    is_active = serializers.BooleanField()
    times = serializers.ListField(child=serializers.RegexField(HHMM), max_length=6)
    email = serializers.EmailField(required=False, allow_blank=True,
                                   help_text="Email the end-of-day sales report to this address (the owner's)")
    email_active = serializers.BooleanField(required=False, help_text="Send the end-of-day report by email every day")
    email_time = serializers.RegexField(HHMM, required=False, help_text="HH:MM when the email goes out")
    timezone = serializers.CharField(required=False, allow_blank=True, max_length=40,
                                     help_text="IANA time zone, e.g. Asia/Kolkata. Empty: the business's own")
    email_metrics = serializers.ListField(child=serializers.ChoiceField(choices=list(EOD_METRICS)), required=False,
                                          help_text="Sections the email includes")
    pulse_active = serializers.BooleanField(required=False,
                                            help_text="Email the hourly store pulse on the hour during business hours")
    pulse_start = serializers.IntegerField(required=False, min_value=0, max_value=23,
                                           help_text="Hour of the first pulse, 0-23, local time")
    pulse_end = serializers.IntegerField(required=False, min_value=0, max_value=23,
                                         help_text="Hour of the last pulse, 0-23, local time (included)")
    last_sent_at = serializers.DateTimeField(read_only=True, allow_null=True)
    checked_at = serializers.DateTimeField(read_only=True, allow_null=True,
                                           help_text="When the scheduler last looked at this business")
    email_ready = serializers.BooleanField(read_only=True, help_text="Email (SMTP) is set up on the server")
    metric_choices = serializers.DictField(child=serializers.CharField(), read_only=True)

    def validate_timezone(self, v):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        if v:
            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise serializers.ValidationError("Pick a time zone from the list.") from None
        return v


class DigestView(AppViewMixin, APIView):
    """The day's report as it would be sent; and sending it to me now."""

    perms = {"read": "reports.sales.view", "write": "reports.sales.view"}

    @extend_schema(parameters=[OpenApiParameter("date", str)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from datetime import date as date_cls

        from .digest import build

        raw = request.query_params.get("date")
        day = date_cls.fromisoformat(raw) if raw else None
        return Response(build(day, _location_ids(request)))

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from messaging.service import DeliveryError

        from .digest import build, send

        report = build(None, _location_ids(request))
        phone = request.user.phone or ""
        if not phone:
            raise ValidationError({"detail": "Add a phone number to your profile first."})
        try:
            channel = send(phone, report["text"])
        except DeliveryError:
            return Response({"detail": "WhatsApp isn't set up yet, so the report can't be sent. It shows here instead.",
                             "code": "not_configured", **report}, status=503)
        return Response({"sent": True, "channel": channel, **report})


class DigestSettingsView(AppViewMixin, APIView):
    """When the daily report goes out on WhatsApp, and the end-of-day sales report by email: the address, the time,
    the time zone and what it includes."""

    perms = {"read": "reports.sales.view", "write": "business.settings.manage"}

    def _settings(self):
        from .eod import settings_row

        return settings_row()

    @extend_schema(responses=DigestSettingsIO)
    def get(self, request):
        from messaging.email import ready

        s = self._settings()
        return Response({"is_active": s.is_active, "times": s.times, "last_sent_at": s.last_sent_at, "email": s.email,
                         "email_active": s.email_active, "email_time": s.email_time, "timezone": s.timezone,
                         "email_metrics": s.email_metrics, "checked_at": s.checked_at, "email_ready": ready(),
                         "metric_choices": EOD_METRICS, "pulse_active": s.pulse_active, "pulse_start": s.pulse_start,
                         "pulse_end": s.pulse_end})

    @extend_schema(request=DigestSettingsIO, responses=DigestSettingsIO)
    def put(self, request):
        ser = DigestSettingsIO(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        s = self._settings()
        s.is_active, s.times = d["is_active"], sorted(set(d["times"]))
        for field in ("email", "email_active", "email_time", "timezone"):
            if field in d:
                setattr(s, field, d[field].strip().lower() if field == "email" else d[field])
        if "email_metrics" in d:
            s.email_metrics = [m for m in EOD_METRICS if m in d["email_metrics"]]
        for field in ("pulse_active", "pulse_start", "pulse_end"):
            if field in d:
                setattr(s, field, d[field])
        if s.pulse_start > s.pulse_end:
            raise ValidationError({"pulse_end": "The last pulse can't be before the first one."})
        s.save()
        record("home.report_settings", summary=f"Daily report email: {s.email or 'none'} at {s.email_time}",
               after={"email_active": s.email_active, "email_time": s.email_time, "timezone": s.timezone,
                      "pulse_active": s.pulse_active, "pulse_start": s.pulse_start, "pulse_end": s.pulse_end})
        return self.get(request)


# ---- the end-of-day sales report by email ----------------------------------------------------------------------------

class EodSendIn(serializers.Serializer):
    to = serializers.EmailField(required=False,
                                help_text="Leave empty for the owner's report address (Settings → Daily report)")
    date = serializers.DateField(required=False, help_text="Which day; empty for today")


class ReportDeliveryOut(serializers.Serializer):
    id = serializers.UUIDField()
    channel = serializers.CharField()
    trigger = serializers.CharField()
    report_date = serializers.DateField()
    slot = serializers.CharField(allow_blank=True)
    to = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(choices=["sending", "sent", "held", "retry", "failed"])
    status_note = serializers.CharField(allow_blank=True, help_text="What the status really means, in plain words")
    attempts = serializers.IntegerField()
    next_attempt_at = serializers.DateTimeField(allow_null=True)
    sent_at = serializers.DateTimeField(allow_null=True)
    error = serializers.CharField(allow_blank=True)
    summary = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()


def _note(d) -> str:
    if d.status == "sent":
        return ("Accepted by the mail server. Delivery isn't reported back over SMTP." if d.channel in ("email", "pulse")
                else "Handed to WhatsApp.")
    if d.status == "retry" and d.next_attempt_at:
        return f"Failed ({d.error}); trying again at {timezone.localtime(d.next_attempt_at):%H:%M}."
    return d.error


def _delivery(d) -> dict:
    return {"id": d.id, "channel": d.channel, "trigger": d.trigger, "report_date": d.report_date, "slot": d.slot,
            "to": d.to, "status": d.status, "status_note": _note(d), "attempts": d.attempts,
            "next_attempt_at": d.next_attempt_at, "sent_at": d.sent_at, "error": d.error, "summary": d.summary,
            "created_at": d.created_at}


class EodReportView(AppViewMixin, APIView):
    """The end-of-day sales report's figures for a day, from the records: total sales, bills, payments received by
    method, pending and overdue payments, sales by service or product, new customers, refunds, discounts, taxes, the
    day before, and observations. The same figures the report email carries."""

    perms = {"read": "reports.sales.view"}

    @extend_schema(parameters=[OpenApiParameter("date", str, description="YYYY-MM-DD; empty for today"),
                               OpenApiParameter("html", bool, description="Also return the email as HTML")],
                   responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from datetime import date as date_cls

        from . import eod

        raw = request.query_params.get("date")
        try:
            day = date_cls.fromisoformat(raw) if raw else None
        except ValueError:
            raise ValidationError({"date": "Use YYYY-MM-DD."}) from None
        s = eod.settings_row()
        with timezone.override(eod.zone(s)):
            report = eod.build(day)
        if request.query_params.get("html") in ("1", "true"):
            subject, _, html, _ = eod.render(report, request.tenant.name, s.email_metrics)
            report = {**report, "subject": subject, "html": html}
        return Response(report)


class EodEmailView(AppViewMixin, APIView):
    """Email the end-of-day sales report now, to the owner's report address (or an owner's or manager's email).
    Answers with what really happened: sent (accepted by the mail server), held (email isn't set up, kept as a
    preview), or failed (and why)."""

    perms = {"write": "reports.sales.view"}

    @extend_schema(request=EodSendIn, responses=ReportDeliveryOut)
    def post(self, request):
        from . import eod

        ser = EodSendIn(data=request.data)
        ser.is_valid(raise_exception=True)
        s = eod.settings_row()
        to = (ser.validated_data.get("to") or s.email or "").strip().lower()
        if not to:
            raise ValidationError({"to": "Set the owner's report email first (Settings → Daily report)."})
        if to not in eod.allowed_recipients():
            raise ValidationError({"to": "The report goes only to the report address in Settings → Daily report, or "
                                         "to an owner's or manager's email."})
        d = eod.send_now(to, ser.validated_data.get("date"), membership=request.membership)
        return Response(_delivery(d), status=200 if d.status in ("sent", "held") else 502)


class EodDeliveriesView(AppViewMixin, APIView):
    """The daily report's delivery log: every scheduled and manual send, email, WhatsApp and the hourly pulse email
    (channel "pulse"), with its status, tries and error."""

    perms = {"read": "reports.sales.view"}

    @extend_schema(responses=ReportDeliveryOut(many=True))
    def get(self, request):
        from .models import ReportDelivery

        return Response([_delivery(d) for d in ReportDelivery.objects.all()[:30]])
