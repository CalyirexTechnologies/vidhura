from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location, scope_to_locations
from audit.services import record
from core.idempotency import idempotent
from tenancy.models import Location

from . import reports, services
from .models import CashShift, Order, OrderLine, Payment, Refund, SalesSettings
from .receipts import build_receipt

# ---- serializers -----------------------------------------------------------------------------------------------------


class LineChoiceIn(serializers.Serializer):
    choice = serializers.UUIDField()
    options = serializers.ListField(child=serializers.UUIDField())


def _clean_gstin(value: str) -> str:
    """A B2B bill needs the buyer's real GSTIN: format, state code and check digit. Empty clears it."""
    from django.core.exceptions import ValidationError as DjangoValidationError

    from core.validators import validate_gstin

    if not (value or "").strip():
        return ""
    try:
        return validate_gstin(value)
    except DjangoValidationError as e:
        raise serializers.ValidationError(e.messages) from None


GST_HELP = ("add = GST on top of the amount; included = the amount already includes GST; none = no GST on it")


class LineIn(serializers.Serializer):
    item = serializers.UUIDField(required=False, allow_null=True,
                                 help_text="Leave out for a custom amount (then give unit_price_paise and a description)")
    modifiers = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    choices = LineChoiceIn(many=True, required=False, default=list)
    variant = serializers.UUIDField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=10, decimal_places=3, default=1)
    unit_price_paise = serializers.IntegerField(required=False, allow_null=True,
                                                help_text="Open-price items and custom amounts only")
    staff = serializers.UUIDField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")
    description = serializers.CharField(required=False, allow_blank=True, max_length=160,
                                        help_text="Custom amount or open-price line: what it is, printed on the bill")
    gst = serializers.ChoiceField(choices=services.GST_CHOICES, required=False,
                                  help_text=f"Custom amount or open-price line: {GST_HELP}")
    tax_bp = serializers.IntegerField(required=False, allow_null=True, min_value=0,
                                      help_text="Custom amount or open-price line: its GST rate in basis points "
                                                "(500 = 5%)")

    def validate(self, data):
        if not data.get("item") and not data.get("unit_price_paise"):
            raise serializers.ValidationError({"item": "Pick an item, or give the amount for a custom line."})
        return data


class DiscountIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["flat", "percent"])
    value = serializers.DecimalField(max_digits=12, decimal_places=2, help_text="Paise for flat, percent for percent")
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class ApprovalIn(serializers.Serializer):
    member_id = serializers.UUIDField()
    pin = serializers.CharField(max_length=6)


class PaymentIn(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    amount_paise = serializers.IntegerField(min_value=1)
    tendered_paise = serializers.IntegerField(required=False, allow_null=True)
    online_payment = serializers.UUIDField(required=False, allow_null=True,
                                           help_text="A paid UPI QR (Cashfree) this payment came through")
    reference = serializers.CharField(required=False, allow_blank=True, default="")


class QuoteIn(serializers.Serializer):
    location = serializers.UUIDField()
    lines = LineIn(many=True)
    discount = DiscountIn(required=False, allow_null=True)
    offer_code = serializers.CharField(required=False, allow_blank=True, default="")
    buyer_gstin = serializers.CharField(required=False, allow_blank=True, default="")
    approval = ApprovalIn(required=False, allow_null=True)
    redeem_points = serializers.IntegerField(min_value=0, default=0, help_text="Loyalty points to use")
    customer_phone = serializers.CharField(required=False, allow_blank=True, default="")
    order = serializers.UUIDField(required=False, allow_null=True,
                                  help_text="The held bill being changed, so its amount lines keep their price, "
                                            "description and GST")

    def validate_buyer_gstin(self, value):
        """A B2B bill needs the buyer's real GSTIN: format, state code and check digit."""
        return _clean_gstin(value)


class CancellationIn(serializers.Serializer):
    item = serializers.UUIDField()
    variant = serializers.UUIDField(required=False, allow_null=True)
    reason = serializers.ChoiceField(choices=services.CANCEL_REASON_CHOICES)


class CheckoutIn(QuoteIn):
    order = serializers.UUIDField(required=False, allow_null=True, help_text="A held bill to update or pay")
    hold = serializers.BooleanField(default=False)
    payments = PaymentIn(many=True, required=False, default=list)
    customer_phone = serializers.CharField(required=False, allow_blank=True, default="")
    customer_name = serializers.CharField(required=False, allow_blank=True, default="")
    opt_in = serializers.BooleanField(required=False, allow_null=True, default=None)
    resource = serializers.UUIDField(required=False, allow_null=True)
    customer_email = serializers.EmailField(required=False, allow_blank=True, default="",
                                            help_text="Optional: the bill goes here by email")
    covers = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=99,
                                      help_text="How many guests (dine-in)")
    mode = serializers.ChoiceField(choices=Order.Mode.choices, default=Order.Mode.COUNTER)
    channel = serializers.ChoiceField(choices=Order.Channel.choices, default=Order.Channel.COUNTER)
    cancellations = CancellationIn(many=True, required=False, default=list,
                                   help_text="Why things the kitchen already has are being taken off")
    note = serializers.CharField(required=False, allow_blank=True, default="")


class QuoteLineOut(serializers.Serializer):
    name = serializers.CharField()
    qty = serializers.DecimalField(max_digits=10, decimal_places=3)
    unit_price_paise = serializers.IntegerField()
    tax_pct = serializers.FloatField()
    discount_paise = serializers.IntegerField()
    total_paise = serializers.IntegerField()


class QuoteOut(serializers.Serializer):
    lines = QuoteLineOut(many=True)
    gross_paise = serializers.IntegerField()
    discount_paise = serializers.IntegerField()
    taxable_paise = serializers.IntegerField()
    cgst_paise = serializers.IntegerField()
    sgst_paise = serializers.IntegerField()
    igst_paise = serializers.IntegerField()
    round_off_paise = serializers.IntegerField()
    total_paise = serializers.IntegerField()
    offer = serializers.CharField(allow_blank=True)
    loyalty_points = serializers.IntegerField()
    loyalty_paise = serializers.IntegerField()
    needs_approval = serializers.BooleanField(required=False, help_text="The discount needs a manager's PIN")


class OrderLineOut(serializers.ModelSerializer):
    class Meta:
        model = OrderLine
        fields = ["id", "item", "variant", "name", "kind", "hsn_code", "qty", "unit_price_paise", "tax_bp",
                  "tax_inclusive", "gross_paise", "discount_paise", "taxable_paise", "tax_paise", "total_paise",
                  "staff", "note", "extras"]


class PaymentOut(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ["id", "method", "amount_paise", "tendered_paise", "reference", "created_at"]


class RefundOut(serializers.ModelSerializer):
    bill_number = serializers.CharField(source="order.bill_number", read_only=True)

    class Meta:
        model = Refund
        fields = ["id", "order", "bill_number", "amount_paise", "method", "reason", "status", "credit_note_number",
                  "lines", "restock", "created_at", "approved_at"]


class OrderOut(serializers.ModelSerializer):
    lines = OrderLineOut(many=True, read_only=True)
    payments = PaymentOut(many=True, read_only=True)
    refunds = RefundOut(many=True, read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    resource_name = serializers.CharField(source="resource.name", read_only=True, default="")
    cashier = serializers.SerializerMethodField()

    has_phone = serializers.SerializerMethodField(help_text="A phone number is on the bill (for WhatsApp)")

    class Meta:
        model = Order
        fields = ["id", "location", "location_name", "status", "channel", "mode", "bill_number", "token", "customer",
                  "customer_name", "has_phone", "buyer_gstin", "resource", "resource_name", "covers", "note", "gross_paise", "discount_paise",
                  "discount_reason", "taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "round_off_paise",
                  "total_paise", "refunded_paise", "paid_at", "void_reason", "created_at", "cashier", "lines",
                  "payments", "refunds", "cancellations"]

    def get_cashier(self, o) -> str:
        return o.created_by.user.name if o.created_by_id and o.created_by.user else ""

    def get_has_phone(self, o) -> bool:
        return bool(o.customer_phone)


class TicketOut(serializers.ModelSerializer):
    bill = serializers.SerializerMethodField()
    resource_name = serializers.CharField(source="order.resource.name", read_only=True, default="")
    customer_name = serializers.CharField(source="order.customer_name", read_only=True)
    token = serializers.IntegerField(source="order.token", read_only=True, allow_null=True)
    mode = serializers.CharField(source="order.mode", read_only=True)

    class Meta:
        from .models import KitchenTicket

        model = KitchenTicket
        fields = ["id", "order", "bill", "number", "status", "lines", "resource_name", "customer_name", "token",
                  "mode", "created_at", "ready_at", "served_at"]

    def get_bill(self, t) -> str:
        return t.order.bill_number or ""


class ReceiptOut(serializers.Serializer):
    receipt = serializers.DictField()


class CheckoutOut(serializers.Serializer):
    order = OrderOut()
    receipt = serializers.DictField()
    emailed = serializers.CharField(allow_null=True, required=False,
                                    help_text="email | preview | failed, or null when the bill wasn't emailed")


class VoidIn(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class RefundLineIn(serializers.Serializer):
    line = serializers.UUIDField()
    qty = serializers.DecimalField(max_digits=10, decimal_places=3, min_value=Decimal("0.001"))


class RefundIn(serializers.Serializer):
    full = serializers.BooleanField(required=False, help_text="True: refund everything still refundable on the bill")
    amount_paise = serializers.IntegerField(min_value=1, required=False,
                                            help_text="Part refund. Leave out for full=true or when refunding by line")
    lines = RefundLineIn(many=True, required=False, default=list)
    restock = serializers.BooleanField(default=False, help_text="Put the refunded items back in stock")
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    reason = serializers.CharField(max_length=200)


class EmailBillIn(serializers.Serializer):
    email = serializers.EmailField()


class EmailBillOut(serializers.Serializer):
    sent = serializers.BooleanField(help_text="False while email isn't set up (kept as a preview)")
    channel = serializers.ChoiceField(choices=["email", "preview"])
    email = serializers.EmailField()


class SendBillIn(serializers.Serializer):
    phone = serializers.CharField(required=False, allow_blank=True, default="",
                                  help_text="Leave empty to use the number on the bill")
    allow_unlisted = serializers.BooleanField(required=False, help_text="Send even though the number isn't on the test "
                                                                        "allow-list; only the owner, after confirming")


class SendBillOut(serializers.Serializer):
    sent = serializers.BooleanField(help_text="True when it went from the business's WhatsApp number")
    channel = serializers.ChoiceField(choices=["whatsapp", "link"])
    phone = serializers.CharField()
    bill_url = serializers.CharField()
    message = serializers.CharField()
    wa_url = serializers.CharField(help_text="Open this to send it from this device's WhatsApp")
    status = serializers.CharField(required=False, help_text="queued, sent, delivered, read, held or failed (WhatsApp's own word)")
    status_note = serializers.CharField(required=False, help_text="Why it wasn't sent, in plain words, e.g. held back by the allow-list")
    can_override = serializers.BooleanField(required=False, help_text="Held back only by the WhatsApp allow-list and "
                                                                      "you are the owner: you may send it anyway "
                                                                      "(allow_unlisted)")


class AmountBillIn(serializers.Serializer):
    location = serializers.UUIDField()
    amount_paise = serializers.IntegerField(min_value=1, max_value=2_000_000_000,
                                            help_text="The amount (per unit when qty is more than 1)")
    description = serializers.CharField(required=False, allow_blank=True, max_length=160,
                                        help_text="What it is for, printed on the bill line, e.g. 'Website design'")
    qty = serializers.DecimalField(max_digits=10, decimal_places=3, required=False, min_value=Decimal("0.001"),
                                   help_text="How many (1 when left out)")
    gst = serializers.ChoiceField(choices=services.GST_CHOICES, required=False,
                                  help_text=f"{GST_HELP}. Left out: as the business usually bills")
    tax_bp = serializers.IntegerField(required=False, allow_null=True, min_value=0,
                                      help_text="GST rate in basis points (500 = 5%, 1800 = 18%). A shop's goods need "
                                                "it; restaurants, salons, gyms and services have a default")
    buyer_name = serializers.CharField(required=False, allow_blank=True, max_length=120,
                                       help_text="The customer or company the bill is for")
    buyer_gstin = serializers.CharField(required=False, allow_blank=True,
                                        help_text="The buyer's GSTIN, for a B2B tax invoice")
    customer_phone = serializers.CharField(required=False, allow_blank=True,
                                           help_text="The customer's mobile (for udhaar and the bill on WhatsApp)")
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)
    resource = serializers.UUIDField(required=False, allow_null=True, help_text="The table, chair or room, if any")

    def validate_buyer_gstin(self, value):
        return _clean_gstin(value)


class EditLineIn(serializers.Serializer):
    line = serializers.UUIDField(help_text="A line on this bill (its id from the bill's details)")
    qty = serializers.DecimalField(max_digits=10, decimal_places=3, required=False, min_value=Decimal("0.001"))
    unit_price_paise = serializers.IntegerField(required=False, min_value=1,
                                                help_text="Custom amount or open-price lines only")
    description = serializers.CharField(required=False, allow_blank=True, max_length=160)
    remove = serializers.BooleanField(required=False, help_text="Take this line off the bill")


class HeldBillEditIn(serializers.Serializer):
    amount_paise = serializers.IntegerField(required=False, min_value=1, max_value=2_000_000_000,
                                            help_text="The new amount, for a bill with one custom amount line")
    description = serializers.CharField(required=False, allow_blank=True, max_length=160,
                                        help_text="A new description for that amount line")
    gst = serializers.ChoiceField(choices=services.GST_CHOICES, required=False,
                                  help_text=f"For every custom amount line: {GST_HELP}")
    tax_bp = serializers.IntegerField(required=False, min_value=0,
                                      help_text="A new GST rate (basis points) for every custom amount line")
    change = EditLineIn(many=True, required=False, help_text="Change or remove lines by their id")
    add = LineIn(many=True, required=False, help_text="Lines to add (leave out item for a custom amount)")
    lines = LineIn(many=True, required=False, help_text="Replace every line, as the Sell screen sends them")
    buyer_name = serializers.CharField(required=False, allow_blank=True, max_length=120,
                                       help_text="The customer or company on the bill")
    buyer_gstin = serializers.CharField(required=False, allow_blank=True,
                                        help_text="The buyer's GSTIN (empty takes it off)")
    customer_phone = serializers.CharField(required=False, allow_blank=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)
    cancellations = CancellationIn(many=True, required=False,
                                   help_text="Why things the kitchen already has are being taken off")

    def validate_buyer_gstin(self, value):
        return _clean_gstin(value)

    def validate(self, data):
        if not data:
            raise serializers.ValidationError({"detail": "Say what to change on the bill."})
        if data.get("lines") and (data.get("change") or data.get("add")):
            raise serializers.ValidationError({"lines": "Replace every line, or change some: not both."})
        return data


class HeldBillOut(CheckoutOut):
    upi_cancelled = serializers.IntegerField(help_text="Waiting UPI QRs withdrawn because the total changed")


class PayHeldIn(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices, required=False,
                                     help_text="One payment for the whole bill: cash, upi, card or udhaar")
    online_payment = serializers.UUIDField(required=False, allow_null=True,
                                           help_text="The paid UPI QR it came through")
    tendered_paise = serializers.IntegerField(required=False, allow_null=True, min_value=0,
                                              help_text="Cash handed over, for the change")
    reference = serializers.CharField(required=False, allow_blank=True, max_length=60,
                                      help_text="Card slip or UPI reference")
    payments = PaymentIn(many=True, required=False, help_text="A split payment instead: each method and amount")
    customer_phone = serializers.CharField(required=False, allow_blank=True,
                                           help_text="Needed for udhaar when the bill has no customer yet")
    customer_email = serializers.EmailField(required=False, allow_blank=True, help_text="The bill goes here by email")

    def validate(self, data):
        if data.get("online_payment") and not data.get("method") and not data.get("payments"):
            data["method"] = Payment.Method.UPI
        if bool(data.get("method")) == bool(data.get("payments")):
            raise serializers.ValidationError({"method": "Say how it was paid (method), or give split payments: "
                                                         "one of the two."})
        return data


class OpenBillOut(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(help_text="How to say which bill: its table, token or customer")
    customer_name = serializers.CharField()
    resource_name = serializers.CharField(help_text="Table, chair or room")
    location_name = serializers.CharField()
    total_paise = serializers.IntegerField()
    token = serializers.IntegerField(allow_null=True)
    items = serializers.CharField(help_text="What is on it, in short")
    age_minutes = serializers.IntegerField(help_text="How long it has been open")
    opened = serializers.CharField(help_text="When it was opened (HH:MM, local)")
    buyer_gstin = serializers.CharField()
    upi = serializers.CharField(help_text="Its UPI QR: waiting, paid, or empty when there is none")
    mode = serializers.CharField()
    cashier = serializers.CharField()


class BillLineOut(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    qty = serializers.FloatField()
    gst = serializers.CharField(help_text="e.g. '18% added', '5% included' or 'no GST'")
    unit_price_paise = serializers.IntegerField()
    total_paise = serializers.IntegerField()
    tax_paise = serializers.IntegerField()
    amount_line = serializers.BooleanField(help_text="A custom amount line: its amount, description and GST can change")


class BillPaymentOut(serializers.Serializer):
    method = serializers.CharField()
    amount_paise = serializers.IntegerField()
    reference = serializers.CharField()
    at = serializers.DateTimeField()


class BillUpiOut(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.CharField(help_text="pending (waiting to be scanned), paid, failed, expired or cancelled")
    amount_paise = serializers.IntegerField()
    bank_reference = serializers.CharField()
    expires_at = serializers.DateTimeField(allow_null=True)
    paid_at = serializers.DateTimeField(allow_null=True)


class BillDetailsOut(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField(help_text="Tax Invoice, Bill of Supply or Bill")
    bill_number = serializers.CharField(help_text="Empty until it is paid")
    status = serializers.CharField(help_text="open (held, not paid), paid or void")
    customer_name = serializers.CharField(help_text="The customer or company")
    resource_name = serializers.CharField()
    total_paise = serializers.IntegerField()
    lines = BillLineOut(many=True)
    gst_paise = serializers.IntegerField(help_text="All GST on the bill")
    upi = BillUpiOut(many=True, help_text="UPI QRs for this bill")
    payments = BillPaymentOut(many=True)
    buyer_gstin = serializers.CharField()
    taxable_paise = serializers.IntegerField()
    gst_split = serializers.CharField(help_text="CGST + SGST (same state) or IGST (another state)")
    discount_paise = serializers.IntegerField(allow_null=True)
    age_minutes = serializers.IntegerField()
    token = serializers.IntegerField(allow_null=True)
    paid_at = serializers.DateTimeField(allow_null=True)
    refunded_paise = serializers.IntegerField()


class TransactionOut(serializers.Serializer):
    id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["payment", "upi_qr"],
                                   help_text="payment = money taken on a bill; upi_qr = a UPI QR not on a bill (yet)")
    status = serializers.CharField(help_text="payment: paid, refunded, part_refunded or cancelled; upi_qr: pending, "
                                             "paid, failed, expired or cancelled")
    bill_number = serializers.CharField()
    customer_name = serializers.CharField()
    resource_name = serializers.CharField()
    amount_paise = serializers.IntegerField()
    method = serializers.CharField()
    at = serializers.DateTimeField()
    time = serializers.CharField(help_text="HH:MM, local")
    upi = serializers.CharField(help_text="The UPI gateway's word on it: paid (with the bank reference), or empty")
    reference = serializers.CharField()
    order = serializers.UUIDField(allow_null=True)


class PublicBillThrottle(AnonRateThrottle):
    rate = "60/min"


class PublicBillView(APIView):
    """The digital bill a customer opens from WhatsApp: no login, the signed link is the permission."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [PublicBillThrottle]

    @extend_schema(responses=OpenApiTypes.OBJECT, auth=[])
    def get(self, request, token: str):
        from core.context import tenant_context
        from feedback.services import read_token
        from tenancy.models import Tenant

        data = read_token(token)
        with tenant_context(data["t"]):
            order = Order.objects.select_related("location", "customer").filter(id=data["o"]).first()
            if order is None or order.status != Order.Status.PAID:
                raise NotFound("Bill not found.")
            points = None
            if order.customer_id:
                from loyalty.services import balance, program

                if program().is_active:
                    points = balance(order.customer)
            tenant = Tenant.objects.get(id=order.tenant_id)
            receipt = build_receipt(order, show_phone=False)
            from ads.services import brief, count_view, pick
            from messaging.billcard import public_base

            # ?card=1: the picture of this page sent on WhatsApp. It shows the same ad; making the picture isn't
            # someone looking at it, so it isn't counted as a view.
            card = request.query_params.get("card") == "1"
            ad = pick("ebill", order.bill_seq or 0)
            if ad is not None and not card:
                count_view(ad, "ebill")
            receipt["ad"] = brief(ad) if ad is not None else None
            return Response({"business": tenant.name, "location": order.location.name,
                             "receipt": receipt, "points": points,
                             "rate_path": f"/r/{token}",
                             # Where a printed "scan to rate" code may point: empty while the app isn't public.
                             "public_base": public_base(), "template": tenant.template})


class SettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalesSettings
        fields = ["round_to_rupee", "cashier_discount_cap_pct", "payment_methods", "upi_vpa", "upi_name",
                  "receipt_footer", "receipt_art", "receipt_art_fixed", "token_numbers", "self_void_minutes",
                  "whatsapp_bills", "whatsapp_ready", "email_bills", "email_ready"]

    email_ready = serializers.SerializerMethodField()

    def get_email_ready(self, _) -> bool:
        from messaging.email import ready

        return ready()

    whatsapp_ready = serializers.SerializerMethodField()

    def get_whatsapp_ready(self, _) -> bool:
        from messaging.service import whatsapp_bills_ready

        return whatsapp_bills_ready()


class ShiftOut(serializers.ModelSerializer):
    figures = serializers.SerializerMethodField()

    class Meta:
        model = CashShift
        fields = ["id", "location", "status", "opening_float_paise", "created_at", "closed_at", "expected_paise",
                  "counted_paise", "note", "figures"]

    def get_figures(self, s) -> dict:
        return services.shift_figures(s)


class OpenDrawerIn(serializers.Serializer):
    location = serializers.UUIDField()
    opening_float_paise = serializers.IntegerField(min_value=0, default=0)


class CloseDrawerIn(serializers.Serializer):
    counted_paise = serializers.IntegerField(min_value=0)
    note = serializers.CharField(required=False, allow_blank=True, default="")


# ---- helpers ---------------------------------------------------------------------------------------------------------

def _location(request, location_id) -> Location:
    try:
        location = Location.objects.filter(id=location_id, is_active=True).first() if location_id else None
    except (ValueError, DjangoValidationError):
        raise ValidationError({"location": "That isn't an outlet. Give the outlet's id."}) from None
    if location is None or not location_in_scope(request, location.id):
        raise PermissionDenied("That location is not yours.")
    return location


def _day(request) -> date:
    raw = request.query_params.get("date")
    try:
        return date.fromisoformat(raw) if raw else timezone.localdate()
    except ValueError:
        raise ValidationError({"date": "Use YYYY-MM-DD."}) from None


def _location_ids(request):
    """The locations this person may report on, narrowed by ?location= if given."""
    allowed = getattr(request, "allowed_location_ids", None)
    if loc := query_location(request):
        if allowed is not None and loc not in {str(x) for x in allowed}:
            raise PermissionDenied("That location is not yours.")
        return [loc]
    return list(allowed) if allowed is not None else None


def _held_orders(request):
    """Held (open) bills this person may work on: their outlets, and only their own if they see only their own."""
    qs = scope_to_locations(request, Order.objects.filter(status=Order.Status.OPEN))
    if "sales.orders.view" not in request.perms:
        qs = qs.filter(created_by=request.membership)
    return qs


def _minutes_since(when) -> int:
    return max(0, int((timezone.now() - when).total_seconds() // 60)) if when else 0


def _gst_words(line) -> str:
    if not line.tax_bp:
        return "no GST"
    return f"{line.tax_bp / 100:g}% {'included' if line.tax_inclusive else 'added'}"


def _bill_name(order) -> str:
    """How to say which bill: 'Table 4 · ABC Company', 'Token 12', or its number."""
    bits = [order.resource.name if order.resource_id else "", f"Token {order.token}" if order.token else "",
            order.customer_name]
    return " · ".join(b for b in bits if b) or order.bill_number or f"Bill {str(order.id)[:8]}"


def _bill_details(order) -> dict:
    from .receipts import _title

    lines = list(order.lines.all())
    qrs = list(order.online_payments.all().order_by("-created_at")[:5])
    pending = next((q for q in qrs if q.status == "pending"), None)
    if pending is not None:
        from . import upi

        try:
            upi.refresh(pending)  # the gateway's latest word on the QR waiting for this bill
        except upi.UpiUnavailable:
            pass
    return {
        "id": order.id, "title": _title(order), "bill_number": order.bill_number, "status": order.status,
        "customer_name": order.customer_name, "resource_name": order.resource.name if order.resource_id else "",
        "total_paise": order.total_paise,
        "lines": [{"id": li.id, "name": li.name, "qty": float(li.qty), "gst": _gst_words(li),
                   "unit_price_paise": li.unit_price_paise, "total_paise": li.total_paise, "tax_paise": li.tax_paise,
                   "amount_line": bool(li.item_id and li.item and li.item.is_open_price)} for li in lines],
        "gst_paise": order.tax_paise,
        "upi": [{"id": q.id, "status": q.status, "amount_paise": q.amount_paise, "bank_reference": q.bank_reference,
                 "expires_at": q.expires_at, "paid_at": q.paid_at} for q in qrs],
        "payments": [{"method": p.method, "amount_paise": p.amount_paise, "reference": p.reference,
                      "at": p.created_at} for p in order.payments.all()],
        "buyer_gstin": order.buyer_gstin, "taxable_paise": order.taxable_paise,
        "gst_split": "" if not order.tax_paise else ("IGST" if order.is_interstate else "CGST + SGST"),
        "discount_paise": order.discount_paise or None, "age_minutes": _minutes_since(order.created_at),
        "token": order.token, "paid_at": order.paid_at, "refunded_paise": order.refunded_paise,
    }


def _quote_payload(cart) -> dict:
    t = cart.totals
    return {
        "lines": [{"name": c.name, "qty": c.qty, "unit_price_paise": c.unit_price_paise,
                   "tax_pct": (c.tax.tax_bp if cart.charges_gst else 0) / 100, "discount_paise": c.tax.discount_paise,
                   "total_paise": c.tax.total_paise} for c in cart.lines],
        "gross_paise": t.gross_paise, "discount_paise": t.discount_paise, "taxable_paise": t.taxable_paise,
        "cgst_paise": t.cgst_paise, "sgst_paise": t.sgst_paise, "igst_paise": t.igst_paise,
        "round_off_paise": t.round_off_paise, "total_paise": t.total_paise,
        "offer": cart.offer.code if cart.offer else "",
        "loyalty_points": cart.loyalty_points, "loyalty_paise": cart.loyalty_paise,
    }


# ---- views -----------------------------------------------------------------------------------------------------------

class QuoteView(AppViewMixin, APIView):
    """Price a cart without saving it: the billing screen calls this as the cart changes."""

    perms = {"write": "sales.checkout.use"}
    pin_allowed = True

    @extend_schema(request=QuoteIn, responses=QuoteOut)
    def post(self, request):
        ser = QuoteIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = _location(request, d["location"])
        customer = None
        if d["customer_phone"]:
            from customers.services import by_phone

            customer = by_phone(d["customer_phone"])  # any of their numbers; None while it is still being typed
        # A held bill being changed: priced as checkout will price it (its amount lines keep their own price,
        # description and GST; what is already on it stays sellable).
        held = _held_orders(request).filter(id=d["order"]).first() if d.get("order") else None
        kept = {"already_on_bill": frozenset(str(li.item_id) for li in held.lines.all()) if held else frozenset(),
                "held_lines": list(held.lines.all()) if held else None}
        try:
            cart = services.price_cart(location, d["lines"], perms=request.perms, discount=d.get("discount"),
                                       offer_code=d["offer_code"], buyer_gstin=d["buyer_gstin"],
                                       approval=d.get("approval"), redeem_points=d["redeem_points"],
                                       customer=customer, **kept)
        except ValidationError as exc:
            # A quote may show a big discount before the manager's PIN is typed in.
            if isinstance(exc.detail, dict) and exc.detail.get("code") == "discount_needs_approval":
                d2 = {**d, "discount": None}
                cart = services.price_cart(location, d2["lines"], perms=request.perms, discount=None,
                                           offer_code=d["offer_code"], buyer_gstin=d["buyer_gstin"],
                                           redeem_points=d["redeem_points"], customer=customer, **kept)
                payload = _quote_payload(cart)
                payload["needs_approval"] = True
                return Response(payload)
            raise
        return Response(_quote_payload(cart))


class OrderViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    perms = {"list": ("sales.orders.view", "sales.orders.view_own"),
             "retrieve": ("sales.orders.view", "sales.orders.view_own"),
             "receipt": ("sales.orders.view", "sales.orders.view_own", "sales.checkout.use"),
             "create": "sales.checkout.use", "void": ("sales.checkout.use", "sales.refund.approve"),
             "refund": ("sales.refund.request", "sales.refund.approve"),
             "send_to_kitchen": ("sales.checkout.use", "tables.floor.use"),
             "send_bill": ("sales.checkout.use", "sales.orders.view"),
             "email_bill": ("sales.checkout.use", "sales.orders.view"),
             "amount": "sales.checkout.use", "partial_update": "sales.checkout.use", "pay": "sales.checkout.use",
             "open_bills": ("sales.orders.view", "sales.orders.view_own"),
             "details": ("sales.orders.view", "sales.orders.view_own")}
    pin_allowed = True
    serializer_class = OrderOut

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Order.all_objects.none()
        qs = scope_to_locations(self.request, Order.objects.select_related("location", "resource", "created_by__user")
                                .prefetch_related("lines", "payments", "refunds__order"))
        if "sales.orders.view" not in self.request.perms:
            qs = qs.filter(created_by=self.request.membership)
        params = self.request.query_params
        if status := params.get("status"):
            qs = qs.filter(status=status)
        if loc := query_location(self.request):
            qs = qs.filter(location_id=loc)
        if mode := params.get("mode"):
            qs = qs.filter(mode=mode)
        if params.get("date"):
            start, end = reports._day_range(_day(self.request))
            qs = qs.filter(created_at__gte=start, created_at__lt=end)
        return qs.order_by("-created_at")

    @extend_schema(parameters=[
        OpenApiParameter("status", str, description="open (held, not paid yet) | paid | void"),
        OpenApiParameter("location", str, description="Outlet id (or 'this' when the person works at one outlet)"),
        OpenApiParameter("date", str, description="Bills made on this day, YYYY-MM-DD"),
        OpenApiParameter("mode", str, description="counter | dine_in | takeaway | delivery | appointment | on_site")])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=CheckoutIn, responses=CheckoutOut)
    @idempotent
    def create(self, request):
        ser = CheckoutIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = _location(request, d["location"])
        order = None
        if d.get("order"):
            order = self.get_queryset().filter(id=d["order"]).first()
            if order is None:
                raise NotFound("Held bill not found.")
        resource = None
        if d.get("resource"):
            from resources.models import Resource

            resource = Resource.objects.filter(id=d["resource"], location=location).first()
        order = services.checkout(
            location=location, raw_lines=d["lines"], membership=request.membership, perms=request.perms,
            payments=d["payments"], hold=d["hold"], order=order, customer_phone=d["customer_phone"],
            customer_name=d["customer_name"], opt_in=d["opt_in"], buyer_gstin=d["buyer_gstin"],
            discount=d.get("discount"), offer_code=d["offer_code"], approval=d.get("approval"), resource=resource,
            mode=d["mode"], channel=d["channel"], note=d["note"], cancellations=d["cancellations"],
            redeem_points=d["redeem_points"], covers=d.get("covers"), customer_email=d.get("customer_email", ""),
        )
        emailed = getattr(order, "emailed", None)
        order = self.get_queryset().get(id=order.id)
        return Response({"order": OrderOut(order).data, "receipt": build_receipt(order), "emailed": emailed},
                        status=201)

    def _bill_out(self, order, status=200, **extra) -> Response:
        emailed = getattr(order, "emailed", None)
        order = Order.objects.select_related("location", "resource", "created_by__user").prefetch_related(
            "lines", "payments", "refunds__order").get(id=order.id)
        return Response({"order": OrderOut(order).data, "receipt": build_receipt(order), "emailed": emailed, **extra},
                        status=status)

    @extend_schema(request=AmountBillIn, responses={201: CheckoutOut}, operation_id="orders_amount_create")
    @action(detail=False, methods=["post"])
    @idempotent
    def amount(self, request):
        """Make a bill for an amount, e.g. "a bill for ABC Company for ₹5,000": one custom amount line with its
        description and GST, for a customer or a company (with their GSTIN it prints as a Tax Invoice). It is kept open
        (held) until paid, so it can still be changed; nothing is charged."""
        ser = AmountBillIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = _location(request, d["location"])
        resource = None
        if d.get("resource"):
            from resources.models import Resource

            resource = Resource.objects.filter(id=d["resource"], location=location).first()
            if resource is None:
                raise ValidationError({"resource": "That table isn't at this outlet."})
        line = {"unit_price_paise": d["amount_paise"], "qty": d.get("qty") or 1,
                **{k: d[k] for k in ("description", "gst", "tax_bp") if d.get(k) not in (None, "")}}
        order = services.checkout(
            location=location, raw_lines=[line], membership=request.membership, perms=request.perms, hold=True,
            customer_phone=d.get("customer_phone", ""), customer_name=d.get("buyer_name", ""),
            buyer_gstin=d.get("buyer_gstin", ""), resource=resource,
            mode=Order.Mode.DINE_IN if resource else Order.Mode.COUNTER, note=d.get("note", ""))
        return self._bill_out(order, status=201)

    @extend_schema(request=HeldBillEditIn, responses=HeldBillOut, operation_id="orders_partial_update")
    @idempotent
    def partial_update(self, request, pk=None):
        """Change a held (open) bill before it is paid: its amount ("make it ₹12,000"), GST on its amount lines ("add
        GST" or "without GST"), a line's quantity or price, a line off or a new one on, or the buyer and their GSTIN.
        The same re-hold the Sell screen does; a waiting UPI QR for the old total is withdrawn."""
        order = self.get_object()
        ser = HeldBillEditIn(data=request.data)
        ser.is_valid(raise_exception=True)
        order, cancelled = services.edit_held(order, request.membership, request.perms, ser.validated_data)
        return self._bill_out(order, upi_cancelled=cancelled)

    @extend_schema(request=PayHeldIn, responses=CheckoutOut, operation_id="orders_pay_create")
    @action(detail=True, methods=["post"])
    @idempotent
    def pay(self, request, pk=None):
        """Take payment for a held (open) bill as it stands: cash, UPI (a paid UPI QR), card or udhaar, or split.
        It gets its bill number and the receipt; paying twice is refused."""
        order = self.get_object()
        ser = PayHeldIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        payments = d.get("payments") or [{
            "method": d["method"], "tendered_paise": d.get("tendered_paise"), "reference": d.get("reference", ""),
            **({"online_payment": d["online_payment"]} if d.get("online_payment") else {})}]
        order = services.pay_held(order, request.membership, request.perms, payments,
                                  customer_phone=d.get("customer_phone", ""),
                                  customer_email=d.get("customer_email", ""))
        return self._bill_out(order)

    @extend_schema(parameters=[OpenApiParameter("location", str, description="Outlet id (or 'this' when the person "
                                                                         "works at one outlet); every outlet if left out")],
                   responses=OpenBillOut(many=True), operation_id="orders_open_list")
    @action(detail=False, methods=["get"], url_path="open", pagination_class=None)
    def open_bills(self, request):
        """Pending bills: held (open) bills not paid yet, oldest first, with their table or token, the customer or
        company, the amount, what is on them and how long they have been open."""
        qs = _held_orders(request).select_related("location", "resource", "created_by__user").prefetch_related(
            "lines", "online_payments")
        if loc := query_location(request):
            qs = qs.filter(location_id=loc)
        out = []
        for o in qs.order_by("created_at")[:50]:
            lines = list(o.lines.all())
            qr = sorted((q for q in o.online_payments.all() if q.status in ("pending", "paid") and not q.used),
                        key=lambda q: q.created_at)
            items = ", ".join(f"{li.qty.normalize():f} × {li.name}" for li in lines[:4])
            out.append({"id": o.id, "name": _bill_name(o), "customer_name": o.customer_name,
                        "resource_name": o.resource.name if o.resource_id else "", "location_name": o.location.name,
                        "total_paise": o.total_paise, "token": o.token,
                        "items": items + (f" and {len(lines) - 4} more" if len(lines) > 4 else ""),
                        "age_minutes": _minutes_since(o.created_at),
                        "opened": timezone.localtime(o.created_at).strftime("%H:%M"), "buyer_gstin": o.buyer_gstin,
                        "upi": {"pending": "waiting", "paid": "paid"}[qr[-1].status] if qr else "", "mode": o.mode,
                        "cashier": o.created_by.user.name if o.created_by_id and o.created_by.user else ""})
        return Response(OpenBillOut(out, many=True).data)

    @extend_schema(responses=BillDetailsOut, operation_id="orders_details_retrieve")
    @action(detail=True, methods=["get"])
    def details(self, request, pk=None):
        """A bill's details in short: what is on it, the total and GST, the customer or company and GSTIN, payments
        taken, and its UPI QR status (waiting, paid, expired)."""
        return Response(BillDetailsOut(_bill_details(self.get_object())).data)

    @extend_schema(responses=ReceiptOut)
    @action(detail=True, methods=["get"])
    def receipt(self, request, pk=None):
        """A bill's printable receipt: the business, lines with HSN and GST, the tax break-up, payments and the UPI
        code to pay."""
        order = self.get_object()
        return Response({"receipt": build_receipt(order, show_phone="customers.contact.view" in request.perms)})

    @extend_schema(request=EmailBillIn, responses=EmailBillOut)
    @action(detail=True, methods=["post"], url_path="email-bill")
    def email_bill(self, request, pk=None):
        """The bill by email (a preview is kept while email isn't set up)."""
        ser = EmailBillIn(data=request.data)
        ser.is_valid(raise_exception=True)
        return Response(services.send_bill_email(self.get_object(), ser.validated_data["email"], request.membership))

    @extend_schema(request=SendBillIn, responses=SendBillOut)
    @action(detail=True, methods=["post"], url_path="send-bill")
    def send_bill(self, request, pk=None):
        """The bill on the customer's WhatsApp: sent from the business's number when WhatsApp is set up, otherwise
        a WhatsApp link with the message ready (the till opens it)."""
        ser = SendBillIn(data=request.data)
        ser.is_valid(raise_exception=True)
        out = services.send_bill(self.get_object(), ser.validated_data["phone"], request.membership,
                                 allow_unlisted=ser.validated_data.get("allow_unlisted", False))
        return Response(out)

    @extend_schema(request=None, responses=TicketOut)
    @action(detail=True, methods=["post"], url_path="send-to-kitchen")
    def send_to_kitchen(self, request, pk=None):
        ticket = services.send_to_kitchen(self.get_object(), request.membership)
        return Response(TicketOut(ticket).data, status=201)

    @extend_schema(request=VoidIn, responses=OrderOut)
    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        """Void (cancel) a bill with a reason: a held draft is dropped (its waiting UPI QR withdrawn); a paid bill is
        cancelled by a manager, or by its cashier within a few minutes."""
        order = self.get_object()
        ser = VoidIn(data=request.data)
        ser.is_valid(raise_exception=True)
        services.void_order(order, ser.validated_data["reason"], request.membership, request.perms)
        return Response(OrderOut(self.get_queryset().get(id=order.id)).data)

    @extend_schema(request=RefundIn, responses=RefundOut)
    @action(detail=True, methods=["post"])
    @idempotent
    def refund(self, request, pk=None):
        order = self.get_object()
        ser = RefundIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        amount = d.get("amount_paise") or 0
        if d.get("full"):
            if d["lines"] or amount:
                raise ValidationError({"full": "Refund it all, or an amount, or some lines: pick one."})
            pending = sum(r.amount_paise for r in order.refunds.filter(status=Refund.Status.REQUESTED))
            amount = order.total_paise - order.refunded_paise - pending
            if amount <= 0:
                raise ValidationError({"detail": "Nothing is left to refund on this bill."})
        elif not d["lines"] and not amount:
            raise ValidationError({"amount_paise": "Enter an amount, pick the lines to refund, or refund it all."})
        refund = services.request_refund(order, amount, d["method"], d["reason"],
                                         request.membership, request.perms, lines=d["lines"], restock=d["restock"])
        return Response(RefundOut(refund).data, status=201)


def _gateway_word(qr) -> str:
    """'paid, bank ref 4112…' / 'pending' / '' (no gateway QR behind it)."""
    if qr is None:
        return ""
    return qr.status + (f", bank ref {qr.bank_reference}" if qr.bank_reference else "")


class TransactionsView(AppViewMixin, APIView):
    """Last transactions: the latest payments taken (cash, UPI, card, udhaar) with the amount, status, bill number and
    time, and UPI QRs not on a bill yet (waiting, paid, failed or expired) with the gateway's status."""

    perms = {"read": ("sales.orders.view", "sales.orders.view_own")}
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("location", str), OpenApiParameter("date", str, description="YYYY-MM-DD"),
                               OpenApiParameter("method", str, description="cash | upi | card | udhaar | other"),
                               OpenApiParameter("limit", int, description="How many, newest first (10 when left out)")],
                   responses=TransactionOut(many=True), operation_id="sales_transactions_list")
    def get(self, request):
        """Last transactions: the latest payments with method, amount, status, bill number and time, and UPI QRs
        waiting or failed."""
        from . import upi
        from .models import OnlinePayment

        try:
            limit = max(1, min(50, int(request.query_params.get("limit") or 10)))
        except ValueError:
            raise ValidationError({"limit": "A whole number."}) from None
        own = "sales.orders.view" not in request.perms
        pays = scope_to_locations(request, Payment.objects.select_related("order", "order__resource"),
                                  field="order__location_id")
        qrs = scope_to_locations(request, OnlinePayment.objects.select_related("order", "order__resource")
                                 .filter(used=False))
        if own:
            pays = pays.filter(received_by=request.membership)
            qrs = qrs.filter(created_by=request.membership)
        if loc := query_location(request):
            pays, qrs = pays.filter(order__location_id=loc), qrs.filter(location_id=loc)
        if request.query_params.get("date"):
            start, end = reports._day_range(_day(request))
            pays = pays.filter(created_at__gte=start, created_at__lt=end)
            qrs = qrs.filter(created_at__gte=start, created_at__lt=end)
        if method := request.query_params.get("method"):
            pays = pays.filter(method=method)
            if method != Payment.Method.UPI:
                qrs = qrs.none()
        pays, qrs = list(pays.order_by("-created_at")[:limit]), list(qrs.order_by("-created_at")[:limit])
        recent = timezone.now() - timedelta(minutes=30)
        for q in [q for q in qrs if q.status == "pending" and q.created_at >= recent][:3]:
            try:
                upi.refresh(q)  # the gateway's latest word on a QR still waiting
            except upi.UpiUnavailable:
                break
        linked: dict = {}
        for q in OnlinePayment.objects.filter(order_id__in=[p.order_id for p in pays], used=True):
            linked.setdefault((q.order_id, q.amount_paise), q)

        def status_of(o) -> str:
            if o.status == Order.Status.VOID:
                return "cancelled"
            if o.refunded_paise and o.refunded_paise >= o.total_paise:
                return "refunded"
            return "part_refunded" if o.refunded_paise else "paid"

        def where(o) -> str:
            return o.resource.name if o and o.resource_id else ""

        rows = [{"id": p.id, "kind": "payment", "status": status_of(p.order), "bill_number": p.order.bill_number,
                 "customer_name": p.order.customer_name, "resource_name": where(p.order),
                 "amount_paise": p.amount_paise, "method": p.method, "at": p.created_at,
                 "upi": _gateway_word(linked.get((p.order_id, p.amount_paise)) if p.method == "upi" else None),
                 "reference": p.reference, "order": p.order_id} for p in pays]
        rows += [{"id": q.id, "kind": "upi_qr", "status": q.status, "bill_number": q.order.bill_number if q.order else "",
                  "customer_name": q.order.customer_name if q.order else "", "resource_name": where(q.order),
                  "amount_paise": q.amount_paise, "method": "upi", "at": q.created_at, "upi": _gateway_word(q),
                  "reference": q.note, "order": q.order_id} for q in qrs]
        rows.sort(key=lambda r: r["at"], reverse=True)
        for r in rows:
            r["time"] = timezone.localtime(r["at"]).strftime("%H:%M")
        return Response(TransactionOut(rows[:limit], many=True).data)


class RefundViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    perms = {"list": "sales.refund.approve", "approve": "sales.refund.approve", "reject": "sales.refund.approve"}
    serializer_class = RefundOut
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Refund.all_objects.none()
        qs = scope_to_locations(self.request, Refund.objects.select_related("order"), field="order__location_id")
        if status := self.request.query_params.get("status"):
            qs = qs.filter(status=status)
        return qs

    @extend_schema(parameters=[OpenApiParameter("status", str, description="requested | approved | rejected")])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=None, responses=RefundOut)
    @action(detail=True, methods=["post"])
    @idempotent
    def approve(self, request, pk=None):
        refund = services.approve_refund(self.get_object(), request.membership, request.perms)
        return Response(RefundOut(refund).data)

    @extend_schema(request=None, responses=RefundOut)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        refund = services.reject_refund(self.get_object(), request.membership, request.perms)
        return Response(RefundOut(refund).data)


class DrawerViewSet(AppViewMixin, viewsets.GenericViewSet):
    """The cash drawer at a location: open with a float, see expected cash, close with the count."""

    perms = {"current": "sales.drawer.manage", "open": "sales.drawer.manage", "close": "sales.drawer.manage"}
    pin_allowed = True
    serializer_class = ShiftOut

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return CashShift.all_objects.none()
        return scope_to_locations(self.request, CashShift.objects.all())

    @extend_schema(parameters=[OpenApiParameter("location", str, required=True)], responses=ShiftOut)
    @action(detail=False, methods=["get"])
    def current(self, request):
        location = _location(request, query_location(request))
        shift = services.open_shift_for(location)
        if shift is None:
            raise NotFound("The drawer is closed.")
        return Response(ShiftOut(shift).data)

    @extend_schema(request=OpenDrawerIn, responses=ShiftOut)
    @action(detail=False, methods=["post"])
    def open(self, request):
        ser = OpenDrawerIn(data=request.data)
        ser.is_valid(raise_exception=True)
        location = _location(request, ser.validated_data["location"])
        shift = services.open_drawer(location, ser.validated_data["opening_float_paise"], request.membership)
        return Response(ShiftOut(shift).data, status=201)

    @extend_schema(request=CloseDrawerIn, responses=ShiftOut)
    @action(detail=True, methods=["post"])
    @idempotent
    def close(self, request, pk=None):
        shift = self.get_object()
        ser = CloseDrawerIn(data=request.data)
        ser.is_valid(raise_exception=True)
        shift = services.close_drawer(shift, ser.validated_data["counted_paise"], request.membership,
                                      ser.validated_data["note"])
        return Response(ShiftOut(shift).data)


class ApproverOut(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    role = serializers.CharField()


class ApproversView(AppViewMixin, APIView):
    """Who can approve a discount above the cashier's cap with their PIN, at this business."""

    perms = {"read": "sales.checkout.use"}
    pin_allowed = True

    @extend_schema(responses=ApproverOut(many=True))
    def get(self, request):
        from access.policy import effective_permissions
        from tenancy.models import Membership
        from tenancy.services import enabled_modules

        modules = enabled_modules()
        out = []
        for m in Membership.objects.select_related("role", "user").filter(status=Membership.Status.ACTIVE).exclude(pin_hash=""):
            if "sales.discount.above_cap" in effective_permissions(m.role.permissions, modules):
                out.append({"id": m.id, "name": (m.user.name if m.user else "") or m.title, "role": m.role.name})
        return Response(ApproverOut(out, many=True).data)


class StaffPickerView(AppViewMixin, APIView):
    """Who can be picked as having served a bill line (the stylist, the server), at a location."""

    perms = {"read": "sales.checkout.use"}
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=ApproverOut(many=True))
    def get(self, request):
        from tenancy.models import Membership

        people = Membership.objects.select_related("role", "user").filter(status=Membership.Status.ACTIVE)
        if loc := query_location(request):
            people = people.filter(Q(all_locations=True) | Q(location_links__location_id=loc)).distinct()
        out = [{"id": m.id, "name": (m.user.name if m.user else "") or m.title, "role": m.role.name}
               for m in people.exclude(role__key__in=["accountant", "viewer"])]
        return Response(ApproverOut(sorted(out, key=lambda x: x["name"]), many=True).data)


class SalesSettingsView(AppViewMixin, APIView):
    perms = {"read": ("sales.checkout.use", "business.settings.view"), "write": "business.settings.manage"}
    pin_allowed = True

    @extend_schema(responses=SettingsSerializer)
    def get(self, request):
        """Billing settings: payment methods taken, rounding, the cashier's discount cap, the shop's UPI ID, tokens,
        and bills on WhatsApp or email."""
        return Response(SettingsSerializer(services.sales_settings()).data)

    @extend_schema(request=SettingsSerializer, responses=SettingsSerializer)
    def patch(self, request):
        settings = services.sales_settings()
        ser = SettingsSerializer(settings, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        record("sales.settings_changed", entity=settings, summary="Billing settings changed", after=ser.data)
        return Response(ser.data)


class ReportView(AppViewMixin, APIView):
    """Business numbers: /api/reports/<kind>/ for day, items, gst, money, customers, floor."""

    perms = {"read": "reports.sales.view"}
    KINDS = {"day", "items", "gst", "money", "customers", "floor", "range", "hours", "unsold", "staff", "tables"}

    @extend_schema(parameters=[OpenApiParameter("date", str), OpenApiParameter("location", str),
                               OpenApiParameter("days", int), OpenApiParameter("start", str),
                               OpenApiParameter("end", str)],
                   description="day, items, gst, money, customers, floor; range (sales by day between start and "
                               "end), hours (busy hours by weekday over `days`), unsold (items that didn't sell in "
                               "`days`), staff (sales by team member between start and end), tables (each table's "
                               "turnover, guests and average bill between start and end).",
                   responses=inline_serializer("ReportOut", {"report": serializers.DictField()}))
    def get(self, request, kind: str):
        if kind not in self.KINDS:
            raise NotFound("Unknown report.")
        if kind == "items" and "money.profit.view" not in request.perms:
            raise PermissionDenied("Your role cannot see profit and margins.")
        locs = _location_ids(request)
        if kind == "day":
            data = reports.day_summary(_day(request), locs)
        elif kind == "items":
            data = reports.item_performance(int(request.query_params.get("days", 30)), locs)
        elif kind == "gst":
            end = date.fromisoformat(request.query_params["end"]) if request.query_params.get("end") else timezone.localdate()
            start = (date.fromisoformat(request.query_params["start"]) if request.query_params.get("start")
                     else end.replace(day=1))
            data = reports.gst_summary(start, end, locs)
        elif kind == "money":
            data = reports.money_check(_day(request), locs)
        elif kind in ("range", "staff", "tables"):
            end = date.fromisoformat(request.query_params["end"]) if request.query_params.get("end") else timezone.localdate()
            start = (date.fromisoformat(request.query_params["start"]) if request.query_params.get("start")
                     else end - timedelta(days=29))
            if start > end or (end - start).days > 366:
                raise ValidationError({"start": "Pick up to a year, with the start before the end."})
            data = {"range": reports.sales_by_day, "staff": reports.staff_performance,
                    "tables": reports.table_performance}[kind](start, end, locs)
        elif kind == "hours":
            data = reports.busy_hours(max(7, min(91, int(request.query_params.get("days", 28)))), locs)
        elif kind == "unsold":
            data = reports.unsold_items(max(1, min(90, int(request.query_params.get("days", 30)))), locs)
        elif kind == "customers":
            data = reports.customers_overview()
        else:
            data = reports.floor_and_checklists(_day(request), locs)
        return Response({"report": data})



class KitchenViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """The kitchen display: tickets (KOT) moving new -> preparing -> ready -> served."""

    perms = {"list": ("tables.kitchen.use", "sales.checkout.use"), "advance": ("tables.kitchen.use", "sales.checkout.use"),
             "back": ("tables.kitchen.use", "sales.checkout.use")}
    pin_allowed = True
    serializer_class = TicketOut
    pagination_class = None

    def get_queryset(self):
        from .models import KitchenTicket

        if getattr(self, "swagger_fake_view", False):
            return KitchenTicket.all_objects.none()
        qs = scope_to_locations(self.request, KitchenTicket.objects.select_related("order", "order__resource"))
        since = timezone.now() - timezone.timedelta(hours=12)
        qs = qs.filter(created_at__gte=since)
        if loc := query_location(self.request):
            qs = qs.filter(location_id=loc)
        if self.action == "list" and str(self.request.query_params.get("include_served")).lower() not in ("1", "true"):
            qs = qs.exclude(status__in=["served", "cancelled"])
        return qs.order_by("created_at")

    @extend_schema(parameters=[
        OpenApiParameter("location", str, description="Outlet id (or 'this' when the person works at one outlet)"),
        OpenApiParameter("include_served", bool, description="Also served and cancelled tickets (last 12 hours)")])
    def list(self, request, *args, **kwargs):
        """The kitchen queue now (KOT): tickets new, preparing or ready, oldest first, with their table and items."""
        return super().list(request, *args, **kwargs)

    @extend_schema(request=None, responses=TicketOut)
    @action(detail=True, methods=["post"])
    def advance(self, request, pk=None):
        return Response(TicketOut(services.advance_ticket(self.get_object())).data)

    @extend_schema(request=None, responses=TicketOut)
    @action(detail=True, methods=["post"])
    def back(self, request, pk=None):
        return Response(TicketOut(services.advance_ticket(self.get_object(), back=True)).data)


# ---- UPI that confirms itself (Cashfree) -----------------------------------------------------------------------------

class UpiIn(serializers.Serializer):
    location = serializers.UUIDField()
    amount_paise = serializers.IntegerField(min_value=100, max_value=100_000_000)
    customer_phone = serializers.CharField(required=False, allow_blank=True, default="")
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)


class UpiOut(serializers.Serializer):
    id = serializers.UUIDField()
    amount_paise = serializers.IntegerField()
    status = serializers.CharField()
    qr = serializers.CharField()
    expires_at = serializers.DateTimeField(allow_null=True)
    bank_reference = serializers.CharField(allow_blank=True)
    sandbox = serializers.BooleanField()


def _upi_out(op) -> dict:
    from . import upi

    return {"id": op.id, "amount_paise": op.amount_paise, "status": op.status, "qr": op.qr if op.status == "pending" else "",
            "expires_at": op.expires_at, "bank_reference": op.bank_reference, "sandbox": upi.sandbox()}


class UpiConfigView(AppViewMixin, APIView):
    perms = {"read": "sales.checkout.use"}
    pin_allowed = True

    @extend_schema(responses=inline_serializer("UpiConfig", {"available": serializers.BooleanField(),
                                                             "sandbox": serializers.BooleanField()}))
    def get(self, request):
        from . import upi

        return Response({"available": upi.available(), "sandbox": upi.sandbox()})


@extend_schema(parameters=[OpenApiParameter("id", OpenApiTypes.UUID, OpenApiParameter.PATH)])
class UpiViewSet(AppViewMixin, viewsets.ViewSet):
    """A QR for the exact amount; the counter polls until it's paid, then checks out with it."""

    perms = {"create": "sales.checkout.use", "retrieve": "sales.checkout.use", "cancel": "sales.checkout.use",
             "simulate": "sales.checkout.use"}
    pin_allowed = True

    def _get(self, pk):
        from .models import OnlinePayment

        op = OnlinePayment.objects.filter(id=pk).first()
        if op is None:
            raise NotFound("No such QR.")
        return op

    @extend_schema(request=UpiIn, responses=UpiOut)
    def create(self, request):
        from . import upi

        ser = UpiIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = _location(request, d["location"])
        try:
            op = upi.start_qr(location, d["amount_paise"], request.membership, d["customer_phone"], d["note"])
        except upi.UpiUnavailable:
            return Response({"detail": "The UPI QR can't be made right now. Use the shop's own UPI QR or cash.",
                             "code": "upi_unavailable"}, status=503)
        return Response(UpiOut(_upi_out(op)).data, status=201)

    @extend_schema(responses=UpiOut)
    def retrieve(self, request, pk=None):
        from . import upi

        op = self._get(pk)
        try:
            upi.refresh(op)
        except upi.UpiUnavailable:
            pass  # show what we know; the next check tries again
        return Response(UpiOut(_upi_out(op)).data)

    @extend_schema(request=None, responses=UpiOut)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        op = self._get(pk)
        if op.status == "pending":
            op.status = "cancelled"
            op.save(update_fields=["status", "updated_at"])
        return Response(UpiOut(_upi_out(op)).data)

    @extend_schema(request=None, responses=UpiOut)
    @action(detail=True, methods=["post"])
    def simulate(self, request, pk=None):
        """Sandbox only: the customer 'pays', so the counter can show the bill confirming itself."""
        from . import upi

        op = self._get(pk)
        try:
            upi.simulate(op, success=True)
            upi.refresh(op)
        except upi.UpiUnavailable:
            return Response({"detail": "The sandbox didn't answer. Try again.", "code": "upi_unavailable"}, status=503)
        return Response(UpiOut(_upi_out(op)).data)
