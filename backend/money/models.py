"""Expenses and profit (spec M7): expenses with approvals, staff claims, petty cash, recurring bills and budgets.

Money is integer paise. Expenses are never deleted: they are voided with a reason.
"""

from django.db import models
from django.db.models import Q

from core.models import TenantModel

# The main expense groups every business shares; owners add their own sub-categories under them.
MAIN_CATEGORIES = [
    ("rent", "Rent"),
    ("salaries", "Salaries and wages"),
    ("utilities", "Electricity, water, gas, internet"),
    ("supplies", "Ingredients and supplies"),
    ("packaging", "Packaging"),
    ("repairs", "Repairs and maintenance"),
    ("marketing", "Marketing"),
    ("admin", "Admin, fees and other"),
]


class ExpenseCategory(TenantModel):
    main = models.CharField(max_length=12, choices=MAIN_CATEGORIES)
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["main", "name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "main", "name"], name="uniq_expense_category")]

    def __str__(self) -> str:
        return self.name


class Expense(TenantModel):
    class Kind(models.TextChoices):
        BILL = "bill"  # the shop paid a bill
        CLAIM = "claim"  # someone paid from their own pocket; paid back after approval
        PETTY = "petty"  # cash taken from the drawer

    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"
        VOID = "void"

    class Source(models.TextChoices):
        MANUAL = "manual"
        PURCHASE = "purchase", "Stock purchase"
        PAYROLL = "payroll", "Salaries"
        CAMPAIGN = "campaign", "Marketing campaign"
        INFLUENCER = "influencer", "Influencer collaboration"
        CREDITS = "credits", "Vidhura credits"

    class PaidBy(models.TextChoices):
        CASH = "cash"
        UPI = "upi"
        CARD = "card"
        BANK = "bank"
        OWNER = "owner"
        STAFF = "staff"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name="expenses")
    kind = models.CharField(max_length=6, choices=Kind.choices, default=Kind.BILL)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.APPROVED)
    spent_on = models.DateField()
    amount_paise = models.PositiveBigIntegerField(help_text="Total paid, including GST")
    gst_paise = models.PositiveBigIntegerField(default=0, help_text="GST on the bill (input credit)")
    vendor = models.CharField(max_length=120, blank=True)
    vendor_gstin = models.CharField(max_length=15, blank=True)
    bill_number = models.CharField(max_length=40, blank=True)
    paid_by = models.CharField(max_length=6, choices=PaidBy.choices, default=PaidBy.UPI)
    note = models.CharField(max_length=300, blank=True)
    receipt = models.FileField(upload_to="receipts/", blank=True)
    shift = models.ForeignKey("sales.CashShift", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="expenses", help_text="Petty cash taken from this drawer")
    recurring = models.ForeignKey("money.RecurringExpense", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="payments")
    due_on = models.DateField(null=True, blank=True, help_text="For a recurring bill: which due date this pays")
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    paid_back_at = models.DateTimeField(null=True, blank=True, help_text="Claims: when the person was paid back")
    void_reason = models.CharField(max_length=200, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL,
                              help_text="Where this came from: typed in, or another module")
    source_ref = models.CharField(max_length=80, blank=True, help_text="The purchase, person-month or campaign")

    class Meta(TenantModel.Meta):
        ordering = ["-spent_on", "-created_at"]
        indexes = [models.Index(fields=["tenant", "spent_on"])]
        constraints = [models.UniqueConstraint(fields=["recurring", "due_on"], condition=Q(status="approved"),
                                               name="one_payment_per_due_date"),
                       models.UniqueConstraint(fields=["tenant", "source", "source_ref"],
                                               condition=~Q(source="manual") & ~Q(status="void"),
                                               name="one_expense_per_source")]


class RecurringExpense(TenantModel):
    class Frequency(models.TextChoices):
        WEEKLY = "weekly"
        MONTHLY = "monthly"
        QUARTERLY = "quarterly"
        YEARLY = "yearly"

    name = models.CharField(max_length=80)
    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name="+")
    amount_paise = models.PositiveBigIntegerField()
    frequency = models.CharField(max_length=9, choices=Frequency.choices, default=Frequency.MONTHLY)
    starts_on = models.DateField(help_text="The first due date; later ones follow the frequency")
    vendor = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["name"]


class Budget(TenantModel):
    """A monthly spending limit for one main category, for one location or the whole business."""

    main = models.CharField(max_length=12, choices=MAIN_CATEGORIES)
    location = models.ForeignKey("tenancy.Location", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    amount_paise = models.PositiveBigIntegerField()

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "main", "location"], name="uniq_budget")]
