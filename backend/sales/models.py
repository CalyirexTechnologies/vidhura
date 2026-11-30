"""Billing (spec M5, M6): orders with GST, payments, refunds and credit notes, cash drawer shifts.

Money is integer paise. A bill copies everything it needs (name, price, GST rate, HSN, cost) onto its lines,
so editing the catalogue later never changes an old bill.
"""

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q

from core.models import TenantModel


def default_payment_methods() -> list[str]:
    return ["cash", "upi", "card", "udhaar"]


class SalesSettings(TenantModel):
    """One row per business."""

    round_to_rupee = models.BooleanField(default=True, help_text="Round the bill total to the nearest rupee")
    cashier_discount_cap_pct = models.DecimalField(max_digits=5, decimal_places=2, default=10,
                                                   help_text="Above this, a manager approves with their PIN")
    payment_methods = ArrayField(models.CharField(max_length=10), default=default_payment_methods)
    upi_vpa = models.CharField(max_length=80, blank=True, help_text="UPI ID shown as a QR code on the bill")
    upi_name = models.CharField(max_length=80, blank=True)
    receipt_footer = models.CharField(max_length=200, default="Thank you! Visit again.")
    token_numbers = models.BooleanField(default=False, help_text="Give counter and takeaway orders a token")
    self_void_minutes = models.PositiveSmallIntegerField(
        default=5, help_text="A cashier may cancel their own paid bill within this many minutes (0 = never)")
    receipt_art = models.CharField(max_length=10, default="rotate", help_text="rotate | fixed | none")
    email_bills = models.BooleanField(default=True, help_text="Email the bill when the customer gives an email")
    whatsapp_bills = models.BooleanField(default=True, help_text="Send the bill on WhatsApp when the customer "
                                                                 "gives a number (once WhatsApp is set up)")
    receipt_art_fixed = models.CharField(max_length=30, blank=True)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_sales_settings_per_tenant")]


class BillSequence(TenantModel):
    """Gap-free numbering per location, document kind and financial year (April–March)."""

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=4, default="bill", help_text="bill | cn (credit note)")
    fy_year = models.PositiveSmallIntegerField(help_text="Year the financial year starts, e.g. 2026 for 2026-27")
    last_number = models.PositiveIntegerField(default=0)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "location", "kind", "fy_year"],
                                               name="uniq_bill_sequence")]


class CashShift(TenantModel):
    class Status(models.TextChoices):
        OPEN = "open"
        CLOSED = "closed"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    opened_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    opening_float_paise = models.PositiveIntegerField(default=0)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    expected_paise = models.BigIntegerField(null=True, blank=True)
    counted_paise = models.BigIntegerField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "location"], condition=Q(status="open"),
                                               name="one_open_shift_per_location")]


class Order(TenantModel):
    class Status(models.TextChoices):
        OPEN = "open"  # held / parked, not billed yet
        PAID = "paid"
        VOID = "void"

    class Channel(models.TextChoices):
        COUNTER = "counter"
        BOOKING = "booking"
        ONLINE = "online"
        WHATSAPP = "whatsapp"
        PHONE = "phone"
        MARKETPLACE = "marketplace"

    class Mode(models.TextChoices):
        COUNTER = "counter"
        DINE_IN = "dine_in"
        TAKEAWAY = "takeaway"
        DELIVERY = "delivery"
        APPOINTMENT = "appointment"
        ON_SITE = "on_site"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=5, choices=Status.choices, default=Status.OPEN)
    channel = models.CharField(max_length=12, choices=Channel.choices, default=Channel.COUNTER)
    mode = models.CharField(max_length=12, choices=Mode.choices, default=Mode.COUNTER)
    bill_number = models.CharField(max_length=16, blank=True)
    bill_seq = models.PositiveIntegerField(null=True, blank=True)
    fy_year = models.PositiveSmallIntegerField(null=True, blank=True)
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="orders")
    customer_name = models.CharField(max_length=120, blank=True)
    customer_phone = models.CharField(max_length=16, blank=True)
    buyer_gstin = models.CharField(max_length=15, blank=True)
    cancellations = models.JSONField(default=list, blank=True,
                                     help_text="Lines cancelled after going to the kitchen, with the reason")
    token = models.PositiveSmallIntegerField(null=True, blank=True,
                                             help_text="Counter token called out when the order is ready")
    resource = models.ForeignKey("resources.Resource", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", help_text="Table, chair or room this bill is for")
    covers = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Guests on this bill")
    offer = models.ForeignKey("marketing.Offer", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    shift = models.ForeignKey(CashShift, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    # GST context frozen at billing time.
    gst_scheme = models.CharField(max_length=14, default="regular")
    seller_gstin = models.CharField(max_length=15, blank=True)
    place_of_supply = models.CharField(max_length=2, blank=True)
    is_interstate = models.BooleanField(default=False)
    # Totals in paise.
    gross_paise = models.BigIntegerField(default=0, help_text="Lines before discount")
    discount_paise = models.BigIntegerField(default=0)
    discount_reason = models.CharField(max_length=120, blank=True)
    discount_approved_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                             related_name="+")
    taxable_paise = models.BigIntegerField(default=0)
    cgst_paise = models.BigIntegerField(default=0)
    sgst_paise = models.BigIntegerField(default=0)
    igst_paise = models.BigIntegerField(default=0)
    round_off_paise = models.IntegerField(default=0)
    total_paise = models.BigIntegerField(default=0)
    paid_paise = models.BigIntegerField(default=0)
    refunded_paise = models.BigIntegerField(default=0)
    paid_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    void_reason = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "location", "fy_year", "bill_seq"],
                                               condition=Q(bill_seq__isnull=False), name="uniq_bill_number")]
        indexes = [models.Index(fields=["tenant", "location", "paid_at"]), models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return self.bill_number or f"Open order {str(self.id)[:8]}"

    @property
    def tax_paise(self) -> int:
        return self.cgst_paise + self.sgst_paise + self.igst_paise


class OrderLine(TenantModel):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField(default=0)
    item = models.ForeignKey("catalog.Item", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    variant = models.ForeignKey("catalog.ItemVariant", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=8, default="product")
    hsn_code = models.CharField(max_length=8, blank=True)
    qty = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    unit_price_paise = models.PositiveIntegerField()
    unit_cost_paise = models.PositiveIntegerField(null=True, blank=True)
    tax_bp = models.PositiveSmallIntegerField(default=0)
    tax_inclusive = models.BooleanField(default=True)
    gross_paise = models.BigIntegerField(default=0)
    discount_paise = models.BigIntegerField(default=0)
    taxable_paise = models.BigIntegerField(default=0)
    tax_paise = models.BigIntegerField(default=0)
    total_paise = models.BigIntegerField(default=0)
    staff = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                              help_text="Who did the service, for commission")
    note = models.CharField(max_length=200, blank=True)
    extras = models.JSONField(default=dict, blank=True, help_text="Add-ons and combo choices, as sold")

    class Meta(TenantModel.Meta):
        ordering = ["position"]


class KitchenTicket(TenantModel):
    """A round sent to the kitchen (KOT). Lines are a snapshot; a cancelled line arrives as a negative quantity."""

    class Status(models.TextChoices):
        NEW = "new"
        PREPARING = "preparing"
        READY = "ready"
        SERVED = "served"
        CANCELLED = "cancelled"  # the bill was cancelled

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="tickets")
    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    number = models.PositiveIntegerField(help_text="Per location, per day")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
    lines = models.JSONField(default=list, help_text="[{key, name, qty, note, extras}]")
    sent_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    ready_at = models.DateTimeField(null=True, blank=True)
    served_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["created_at"]


class Payment(TenantModel):
    class Method(models.TextChoices):
        CASH = "cash"
        UPI = "upi"
        CARD = "card"
        UDHAAR = "udhaar"
        OTHER = "other"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=8, choices=Method.choices)
    amount_paise = models.BigIntegerField()
    tendered_paise = models.BigIntegerField(null=True, blank=True, help_text="Cash handed over (change = tendered − amount)")
    reference = models.CharField(max_length=80, blank=True)
    received_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    shift = models.ForeignKey(CashShift, null=True, blank=True, on_delete=models.SET_NULL, related_name="payments")

    class Meta(TenantModel.Meta):
        ordering = ["created_at"]


class Refund(TenantModel):
    class Status(models.TextChoices):
        REQUESTED = "requested"
        APPROVED = "approved"
        REJECTED = "rejected"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="refunds")
    amount_paise = models.BigIntegerField()
    method = models.CharField(max_length=8, choices=Payment.Method.choices)
    reason = models.CharField(max_length=200)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.REQUESTED)
    requested_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    credit_note_number = models.CharField(max_length=16, blank=True)
    lines = models.JSONField(default=list, blank=True, help_text="Refund by line: [{line_id, name, qty, amount_paise}]")
    restock = models.BooleanField(default=False, help_text="Put the refunded items back in stock")
    shift = models.ForeignKey(CashShift, null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class OnlinePayment(TenantModel):
    """A UPI QR for one bill's amount (Cashfree). Paid ones are attached to the bill at checkout, once."""

    class Status(models.TextChoices):
        PENDING = "pending"
        PAID = "paid"
        FAILED = "failed"
        EXPIRED = "expired"
        CANCELLED = "cancelled"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="online_payments")
    amount_paise = models.PositiveBigIntegerField()
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.PENDING)
    gateway_order_id = models.CharField(max_length=45, unique=True)
    gateway_payment_id = models.CharField(max_length=40, blank=True)
    bank_reference = models.CharField(max_length=60, blank=True)
    qr = models.TextField(blank=True, help_text="PNG data URL shown at the counter")
    note = models.CharField(max_length=200, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    used = models.BooleanField(default=False, help_text="Already attached to a bill")
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"UPI {self.amount_paise} {self.status}"
