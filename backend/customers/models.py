"""Customers (spec M3): built from every bill, with consent, segments and an udhaar (store credit) ledger."""

from django.db import models
from django.db.models import Sum

from core.models import TenantModel


class Customer(TenantModel):
    class ConsentSource(models.TextChoices):
        COUNTER = "counter"
        CUSTOMER = "customer"  # the customer said yes themselves (online page, receipt link)
        WHATSAPP_REPLY = "whatsapp_reply"
        IMPORT = "import"

    class Source(models.TextChoices):
        """Where the customer was first added (set once, when they are saved)."""

        MANUAL = "manual"  # the Customers screen
        BILLING = "billing"  # a number given at the counter or on a bill
        VIDHURA = "vidhura"  # by voice or chat with Vidhura
        LOYALTY = "loyalty"
        IMPORT = "import"

    phone = models.CharField(max_length=16, help_text="E.164, e.g. +919876543210")
    email = models.EmailField(blank=True, help_text="For bills and offers by email")
    name = models.CharField(max_length=120, blank=True)
    birthday_day = models.PositiveSmallIntegerField(null=True, blank=True)
    birthday_month = models.PositiveSmallIntegerField(null=True, blank=True)
    marketing_opt_in = models.BooleanField(null=True, blank=True, help_text="Empty: never asked")
    consent_source = models.CharField(max_length=16, choices=ConsentSource.choices, blank=True)
    consent_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    credit_limit_paise = models.PositiveIntegerField(null=True, blank=True)
    # Kept up to date from paid bills (customers.services.recalc), so lists and the AI read them cheaply.
    visits = models.PositiveIntegerField(default=0)
    spend_paise = models.BigIntegerField(default=0)
    first_visit_at = models.DateTimeField(null=True, blank=True)
    last_visit_at = models.DateTimeField(null=True, blank=True)
    # Linked automatically when the customer is first saved: where they came from, and the outlet they belong to
    # (the outlet they were added at, else the outlet of their first paid bill).
    source = models.CharField(max_length=10, choices=Source.choices, blank=True)
    home_location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-last_visit_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "phone"], name="uniq_customer_phone_per_tenant")]

    def __str__(self) -> str:
        return self.name or self.phone

    @property
    def khata_balance_paise(self) -> int:
        return self.khata_entries.aggregate(total=Sum("amount_paise"))["total"] or 0


class CustomerPhone(TenantModel):
    """A customer's other numbers. The main number stays on Customer.phone (bills, loyalty and lookups use it). In a
    business a number belongs to one customer only, whether it is someone's main number or another one."""

    class Label(models.TextChoices):
        MOBILE = "mobile"
        WHATSAPP = "whatsapp"
        HOME = "home"
        WORK = "work"
        OTHER = "other"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="other_phones")
    phone = models.CharField(max_length=16, help_text="E.164, e.g. +919123456780")
    label = models.CharField(max_length=10, choices=Label.choices, default=Label.MOBILE)
    position = models.PositiveSmallIntegerField(default=1, help_text="Order after the main number (1 = second)")

    class Meta(TenantModel.Meta):
        ordering = ["position", "created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "phone"], name="uniq_customer_other_phone_per_tenant")]

    def __str__(self) -> str:
        return self.phone


class CustomerService(TenantModel):
    """A customer linked to one of the business's own services or plans (a salon service, a gym membership, a
    package): by hand, by voice, or automatically when they pay a bill with that service on it."""

    class Source(models.TextChoices):
        MANUAL = "manual"
        BILLING = "billing"
        VIDHURA = "vidhura"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="service_links")
    item = models.ForeignKey("catalog.Item", on_delete=models.CASCADE, related_name="+")
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.MANUAL)
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    note = models.CharField(max_length=200, blank=True)
    times = models.PositiveIntegerField(default=0, help_text="Paid bills with this service on them")
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-last_used_at", "created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "customer", "item"], name="uniq_customer_service")]

    def __str__(self) -> str:
        return f"{self.customer} · {self.item}"


class KhataEntry(TenantModel):
    """Udhaar ledger. Positive amounts increase what the customer owes; payments and write-offs are negative."""

    class Kind(models.TextChoices):
        BILL = "bill"
        PAYMENT = "payment"
        WRITE_OFF = "write_off"
        REVERSAL = "reversal"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="khata_entries")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount_paise = models.BigIntegerField()
    order = models.ForeignKey("sales.Order", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    method = models.CharField(max_length=10, blank=True, help_text="For payments: cash, upi, card")
    note = models.CharField(max_length=200, blank=True)
    recorded_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["created_at"]
