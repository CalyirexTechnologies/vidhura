import csv

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin

from . import platform, purchases, usage
from .models import CreditPurchase

BUY = "business.subscription.manage"


class PackOut(serializers.Serializer):
    key = serializers.CharField()
    credits = serializers.IntegerField()
    label = serializers.CharField()
    price_paise = serializers.IntegerField()
    gst_paise = serializers.IntegerField()
    total_paise = serializers.IntegerField()
    paise_per_credit = serializers.IntegerField()


class PacksOut(serializers.Serializer):
    packs = PackOut(many=True)
    can_pay = serializers.BooleanField(help_text="UPI payments are set up")
    sandbox = serializers.BooleanField(help_text="Test payments: a 'Pay (test)' button pays the QR")


class CreditPurchaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditPurchase
        fields = ["id", "pack", "credits", "price_paise", "gst_paise", "amount_paise", "status", "qr", "expires_at",
                  "paid_at", "credited_at", "invoice_number", "bank_reference", "created_at"]


class BuyIn(serializers.Serializer):
    pack = serializers.ChoiceField(choices=list(purchases.PACKS))


class PacksView(AppViewMixin, APIView):
    """Credit packs on sale, and whether paying by UPI works here."""

    perms = {"read": "business.credits.view"}

    @extend_schema(responses=PacksOut)
    def get(self, request):
        from sales import upi

        return Response({"packs": purchases.packs(), "can_pay": upi.available(), "sandbox": upi.sandbox()})


class BuyView(AppViewMixin, APIView):
    """Buy a pack: returns a UPI QR to scan. Poll the purchase until it is paid; the credits then land."""

    perms = {"write": BUY}

    @extend_schema(request=BuyIn, responses={201: CreditPurchaseSerializer})
    def post(self, request):
        from sales.upi import UpiUnavailable

        ser = BuyIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            p = purchases.buy(ser.validated_data["pack"], request.membership)
        except UpiUnavailable:
            return Response({"detail": "UPI payments aren't available right now. Try again in a minute.",
                             "code": "payments_unavailable"}, status=503)
        return Response(CreditPurchaseSerializer(p).data, status=201)


class PurchaseListView(AppViewMixin, APIView):
    """Vidhura credit packs bought: when, how many credits, the amount and whether the UPI payment came through."""

    perms = {"read": "business.credits.view"}

    @extend_schema(responses=CreditPurchaseSerializer(many=True))
    def get(self, request):
        qs = CreditPurchase.objects.exclude(status="pending", qr="")[:30]
        rows = CreditPurchaseSerializer(qs, many=True).data
        for r in rows:
            if r["status"] != "pending":
                r["qr"] = ""
        return Response(rows)


class PurchaseView(AppViewMixin, APIView):
    """One purchase. Reading it asks the gateway whether it was paid (poll every few seconds while it shows)."""

    perms = {"read": "business.credits.view", "write": BUY}

    def _get(self, pk):
        p = CreditPurchase.objects.filter(id=pk).first()
        if p is None:
            raise NotFound("Purchase not found.")
        return p

    @extend_schema(responses=CreditPurchaseSerializer)
    def get(self, request, pk):
        from sales.upi import UpiUnavailable

        p = self._get(pk)
        try:
            purchases.refresh(p)
        except UpiUnavailable:
            pass  # show what we know; the next poll asks again
        return Response(CreditPurchaseSerializer(p).data)

    @extend_schema(request=None, responses=CreditPurchaseSerializer, parameters=[
        OpenApiParameter("action", str, OpenApiParameter.QUERY, enum=["cancel", "simulate"])])
    def post(self, request, pk):
        from sales import upi

        p = self._get(pk)
        what = request.query_params.get("action")
        if what == "cancel":
            if p.status == "pending":
                p.status = "cancelled"
                p.save(update_fields=["status", "updated_at"])
        elif what == "simulate":
            upi.simulate(p)
            purchases.refresh(p)
        else:
            raise ValidationError({"action": "cancel or simulate"})
        return Response(CreditPurchaseSerializer(p).data)


# ---- usage log: every credit in and out ------------------------------------------------------------------------------

class UsageRowOut(serializers.Serializer):
    id = serializers.UUIDField()
    at = serializers.DateTimeField()
    kind = serializers.CharField(help_text="consume, purchase, grant, refund, adjust or expire")
    feature = serializers.CharField(allow_blank=True, help_text="What used them, e.g. ai.chat ('' for credits added)")
    what = serializers.CharField(help_text="In words: AI answer, WhatsApp offer, Credits bought...")
    note = serializers.CharField(allow_blank=True)
    membership_id = serializers.CharField(allow_blank=True, help_text="Who it was for ('' when nobody: automatic)")
    who = serializers.CharField(allow_blank=True)
    automatic = serializers.BooleanField(help_text="Vidhura did it by itself (offer drip, morning brief, welcome credits)")
    credits = serializers.DecimalField(max_digits=14, decimal_places=3, help_text="Negative uses, positive adds")
    value_paise = serializers.IntegerField(help_text="What those credits are worth at the pack price")
    balance_after = serializers.DecimalField(max_digits=14, decimal_places=3)
    simulated = serializers.BooleanField(help_text="A test run: nothing was paid to the provider")


class UsageTotalsOut(serializers.Serializer):
    used = serializers.DecimalField(max_digits=14, decimal_places=3)
    used_value_paise = serializers.IntegerField()
    added = serializers.DecimalField(max_digits=14, decimal_places=3)


class UsageOptionOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()


class UsagePageOut(serializers.Serializer):
    since = serializers.DateField()
    until = serializers.DateField()
    count = serializers.IntegerField()
    page = serializers.IntegerField()
    pages = serializers.IntegerField()
    results = UsageRowOut(many=True)
    totals = UsageTotalsOut(help_text="For everything matching the filters, not just this page")
    people = UsageOptionOut(many=True, help_text="Everyone who has used credits (person filter)")
    features = UsageOptionOut(many=True, help_text="What can use credits, and 'added' (feature filter)")
    paise_per_credit = serializers.DecimalField(max_digits=10, decimal_places=2)


USAGE_FILTERS = [
    OpenApiParameter("since", OpenApiTypes.DATE, description="From this day (default: the 1st of this month)"),
    OpenApiParameter("until", OpenApiTypes.DATE, description="To this day (default: today)"),
    OpenApiParameter("person", str, description=f"A membership id, or '{usage.AUTO}' for automatic use"),
    OpenApiParameter("feature", str, description=f"e.g. ai.chat, or '{usage.ADDED}' for credits that came in"),
]


class UsageView(AppViewMixin, APIView):
    """Every credit used or added, newest first: when, who, what, credits and what they are worth."""

    perms = {"read": "business.credits.view"}

    @extend_schema(parameters=[*USAGE_FILTERS, OpenApiParameter("page", int)], responses=UsagePageOut)
    def get(self, request):
        return Response(UsagePageOut(usage.page(request.query_params)).data)


class UsageExportView(AppViewMixin, APIView):
    perms = {"read": "business.credits.view"}

    @extend_schema(parameters=USAGE_FILTERS, responses={(200, "text/csv"): OpenApiTypes.BINARY})
    def get(self, request):
        p = request.query_params
        start, end = usage.period(p.get("since"), p.get("until"))
        qs = usage.entries(start, end, p.get("person") or "", p.get("feature") or "")
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="credits-{start}-to-{end}.csv"'
        resp.write("\ufeff")  # a byte-order mark, so Excel reads Indian scripts in names correctly
        w = csv.writer(resp)
        w.writerow(["Date", "Time", "Who", "What", "Credits", "Value (Rs)", "Balance after", "Note"])
        for r in usage.rows(list(qs[:10000])):
            at = timezone.localtime(r["at"])
            who = r["who"] or ("Vidhura (automatic)" if r["automatic"] else "")
            note = r["note"] or ("Test run" if r["simulated"] else "")
            w.writerow([at.strftime("%Y-%m-%d"), at.strftime("%H:%M"), who, r["what"], r["credits"],
                        f"{r['value_paise'] / 100:.2f}", r["balance_after"], note])
        return resp


# ---- platform staff: what businesses really cost us -----------------------------------------------------------------

class IsPlatformStaff(BasePermission):
    message = "Only Vidhura staff can see this."

    def has_permission(self, request, view) -> bool:
        return bool(getattr(request.user, "is_platform_staff", False))


class PlatformProviderOut(serializers.Serializer):
    provider = serializers.CharField()
    cost_paise = serializers.IntegerField()
    events = serializers.IntegerField()


class PlatformFeatureOut(serializers.Serializer):
    feature = serializers.CharField()
    label = serializers.CharField()
    billable = serializers.BooleanField(help_text="Charged in credits (otherwise included in the plan)")
    cost_paise = serializers.IntegerField()
    events = serializers.IntegerField()
    credits = serializers.DecimalField(max_digits=14, decimal_places=3)
    credits_value_paise = serializers.IntegerField()
    margin_paise = serializers.IntegerField()


class PlatformBusinessOut(serializers.Serializer):
    tenant_id = serializers.CharField(allow_blank=True)
    name = serializers.CharField()
    template = serializers.CharField(allow_blank=True)
    cost_paise = serializers.IntegerField(help_text="Real provider cost (dry runs left out)")
    events = serializers.IntegerField()
    credits = serializers.DecimalField(max_digits=14, decimal_places=3)
    credits_value_paise = serializers.IntegerField()
    margin_paise = serializers.IntegerField()
    margin_pct = serializers.FloatField(allow_null=True)
    by_provider = PlatformProviderOut(many=True)
    by_feature = PlatformFeatureOut(many=True)


class PlatformTotalsOut(serializers.Serializer):
    cost_paise = serializers.IntegerField()
    credits = serializers.DecimalField(max_digits=14, decimal_places=3)
    credits_value_paise = serializers.IntegerField()
    margin_paise = serializers.IntegerField()
    margin_pct = serializers.FloatField(allow_null=True)
    events = serializers.IntegerField()


class PlatformUnpricedOut(serializers.Serializer):
    provider = serializers.CharField()
    sku = serializers.CharField()
    events = serializers.IntegerField()


class PlatformCostsOut(serializers.Serializer):
    month = serializers.CharField()
    months = serializers.ListField(child=serializers.CharField())
    paise_per_credit = serializers.DecimalField(max_digits=10, decimal_places=2)
    totals = PlatformTotalsOut()
    by_provider = PlatformProviderOut(many=True)
    businesses = PlatformBusinessOut(many=True)
    platform = PlatformBusinessOut(help_text="Costs not tied to any business (sign-in codes and the like)")
    simulated_events = serializers.IntegerField()
    estimated_paise = serializers.IntegerField(help_text="Part of the cost priced from placeholder rates")
    unpriced = PlatformUnpricedOut(many=True, help_text="Calls with no price yet: recorded at Rs 0")


class PlatformCostsView(AppViewMixin, APIView):
    """Vidhura staff only: each business's real provider cost in a month against the credits charged, and the margin."""

    tenant_required = False
    permission_classes = [IsAuthenticated, IsPlatformStaff]

    @extend_schema(parameters=[OpenApiParameter("month", str, description="e.g. 2026-11 (default: this month)")],
                   responses=PlatformCostsOut)
    def get(self, request):
        return Response(PlatformCostsOut(platform.costs(request.query_params.get("month"))).data)


__all__ = ["OpenApiTypes"]
