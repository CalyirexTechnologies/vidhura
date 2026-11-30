"""Settings → WhatsApp: link the business's own number by QR, see the status, send a test, unlink. And the message
templates and the log of messages sent to customers one at a time."""

from django.conf import settings
from django.db.models import ProtectedError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin
from audit.services import record
from core.idempotency import idempotent
from core.validators import mask_phone

from . import compose, outbox, wpp
from .models import CustomerMessage, MessageTemplate
from .serializers import (
    CustomerMessageSerializer,
    MessagePreviewSerializer,
    MessageTemplateSerializer,
    SendBillSerializer,
    SendResultSerializer,
)

MANAGE = "business.settings.manage"


class TestIn(serializers.Serializer):
    to = serializers.CharField(max_length=16)


class WhatsAppView(AppViewMixin, APIView):
    """{state: off|down|starting|qr|connected|disconnected|error, phone, qr (PNG data URL while waiting)}"""

    perms = {"read": MANAGE, "write": MANAGE}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({**wpp.status(), "provider": "wppconnect" if wpp.enabled() else "msg91",
                         "offer_cap": settings.WHATSAPP["OFFER_DAILY_CAP"]})

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        """Start linking (shows a QR to scan with the business's phone)."""
        try:
            wpp.start()
        except wpp.BridgeDown as exc:
            return Response({"state": "down", "error": str(exc)}, status=503)
        return Response(wpp.status())


class WhatsAppLogoutView(AppViewMixin, APIView):
    perms = {"write": MANAGE}

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        try:
            wpp.logout()
        except wpp.BridgeDown as exc:
            return Response({"state": "down", "error": str(exc)}, status=503)
        record("whatsapp.unlinked", summary="WhatsApp number unlinked")
        return Response(wpp.status())


class WhatsAppTestView(AppViewMixin, APIView):
    perms = {"write": MANAGE}

    @extend_schema(request=TestIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        ser = TestIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            wpp.send_text(ser.validated_data["to"], "This is a test from Vidhura. WhatsApp is linked and working.",
                          feature="whatsapp.utility", module="business")
        except wpp.BridgeDown as exc:
            return Response({"sent": False, "error": str(exc)}, status=503)
        return Response({"sent": True})


# ---- message templates and the messages sent to customers ------------------------------------------------------------

class MessageTemplateViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                             mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """WhatsApp and email templates for messages to one customer, with {placeholders} filled from their record."""

    perms = {"read": "customers.records.view", "write": "customers.records.manage"}
    serializer_class = MessageTemplateSerializer
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return MessageTemplate.all_objects.none()
        return MessageTemplate.objects.filter(is_active=True)

    def list(self, request, *args, **kwargs):
        compose.ensure_defaults(request.membership)
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        t = serializer.save(created_by=self.request.membership)
        record("message_template.created", entity=t, summary=f"Message template added: {t.name}")

    def perform_update(self, serializer):
        t = serializer.save()
        record("message_template.changed", entity=t, summary=f"Message template changed: {t.name}")

    def perform_destroy(self, t):
        record("message_template.removed", entity=t, summary=f"Message template removed: {t.name}")
        if t.key:  # one Vidhura added: kept switched off, so it isn't added again
            t.is_active = False
            t.save(update_fields=["is_active", "updated_at"])
            return
        try:
            t.delete()
        except ProtectedError:
            t.is_active = False
            t.save(update_fields=["is_active", "updated_at"])

    @extend_schema(responses=inline_serializer("Placeholders", {"name": serializers.CharField(),
                                                                "about": serializers.CharField()}, many=True))
    @action(detail=False, methods=["get"])
    def placeholders(self, request):
        """What a template can fill in from the customer's record."""
        return Response([{"name": k, "about": v} for k, v in compose.PLACEHOLDERS.items()])


class CustomerMessageViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Messages sent to customers one at a time, and what really happened to each (WhatsApp ticks are checked again
    when you look; email only knows the mail server accepted it)."""

    # A paid bill can be sent by whoever may send bills at the counter (as before); numbers stay masked for those who
    # may not see them, and the message only ever goes to the bill's own customer.
    perms = {"read": "customers.contact.view",
             "bill_preview": ("customers.contact.view", "sales.checkout.use", "sales.orders.view"),
             "send_bill": ("customers.contact.view", "sales.checkout.use", "sales.orders.view")}
    pin_allowed = True  # the counter sends the bill it just took payment for
    serializer_class = CustomerMessageSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return CustomerMessage.all_objects.none()
        qs = CustomerMessage.objects.select_related("customer", "sent_by__user")
        p = self.request.query_params
        if p.get("customer"):
            qs = qs.filter(customer_id=p["customer"])
        if p.get("channel"):
            qs = qs.filter(channel=p["channel"])
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        return qs.order_by("-created_at")

    @extend_schema(parameters=[OpenApiParameter("customer", OpenApiTypes.UUID), OpenApiParameter("channel", str,
                                                                                                  enum=["whatsapp", "email"]),
                               OpenApiParameter("status", str)])
    def list(self, request, *args, **kwargs):
        rows = list(self.get_queryset()[:50])
        for m in rows[:5]:
            outbox.refresh(m)
        return Response(self.get_serializer(rows, many=True).data)

    def retrieve(self, request, *args, **kwargs):
        """One message and its delivery status, checked again with WhatsApp."""
        msg = outbox.refresh(self.get_object(), force=True)
        return Response(self.get_serializer(msg).data)

    def _order(self, order_id):
        from sales.models import Order

        order = Order.objects.select_related("customer").filter(id=order_id).first()
        membership = self.request.membership
        if order is None or (not membership.all_locations and order.location_id not in membership.location_ids()):
            raise NotFound("No such bill.")
        return order

    def _masked(self, preview: dict) -> dict:
        if "customers.contact.view" in getattr(self.request, "perms", ()):
            return preview
        hide = (lambda v: mask_phone(v)) if preview["channel"] == "whatsapp" else (lambda v: v)
        return {**preview, "to": hide(preview["to"]) if preview["to"] else "",
                "choices": [{**c, "to": hide(c["to"])} for c in preview["choices"]],
                "blocked": "" if not preview["blocked"] else preview["blocked"].split(":")[0]}

    @extend_schema(
        parameters=[
            OpenApiParameter("order", OpenApiTypes.UUID, required=True, description="The paid bill"),
            OpenApiParameter("channel", str, required=True, enum=["whatsapp", "email"]),
            OpenApiParameter("to", str, description="The number (1, 2, or its last digits such as 3210) or email; left "
                                                    "out with several numbers, the preview asks which"),
            OpenApiParameter("template", str, description="A template's id or name; Thank you and bill if left out"),
        ],
        responses=MessagePreviewSerializer)
    @action(detail=False, methods=["get"], url_path="bill-preview")
    def bill_preview(self, request):
        """See a paid bill's message to its customer exactly as it would go: the words with the bill link, the receipt
        as a PDF, which number or email (asks when there are several). Sends nothing."""
        q = request.query_params
        order = self._order(q.get("order"))
        preview = outbox.preview_bill(order, channel=q.get("channel", ""), to=q.get("to", ""),
                                      template=q.get("template") or None)
        return Response(self._masked(preview))

    @extend_schema(request=SendBillSerializer, responses=SendResultSerializer)
    @action(detail=False, methods=["post"], url_path="send-bill")
    @idempotent
    def send_bill(self, request):
        """Send a paid bill or receipt to its own customer on WhatsApp or by email, with the receipt as a PDF and the
        link to the digital bill. The status is WhatsApp's own (queued, sent, delivered, read) or the mail server's;
        `sent` is false when it was held back or failed, with the reason in `error`."""
        ser = SendBillSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        order = self._order(d["order"])
        if d.get("allow_unlisted"):
            outbox.check_override(request.membership)
        msg = outbox.send_bill(order, channel=d["channel"], to=d["to"], template=d.get("template") or None,
                               fingerprint=d.get("fingerprint", ""), membership=request.membership,
                               allow_unlisted=d.get("allow_unlisted", False))
        return Response(SendResultSerializer(msg, context={"request": request}).data)

