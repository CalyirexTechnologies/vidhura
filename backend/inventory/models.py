"""Stock (spec M15): stock items, recipes, suppliers and their ledger, purchases, purchase orders, counts, wastage.

Quantities are Decimal in the stock item's own unit (kg, g, L, ml or pieces). Money is integer paise; a unit cost
can be a fraction of a paisa (₹0.35 a gram), so it is stored as a Decimal of paise.

On-hand stock is never stored: it is the sum of the movements ledger, which is insert-only.
"""

from django.db import models
from django.db.models import Q

from core.models import TenantModel

QTY = {"max_digits": 14, "decimal_places": 4}


class Supplier(TenantModel):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15, blank=True, help_text="WhatsApp number for purchase orders")
    gstin = models.CharField(max_length=15, blank=True)
    credit_days = models.PositiveSmallIntegerField(default=0, help_text="Days to pay after an invoice")
    lead_days = models.PositiveSmallIntegerField(default=1, help_text="Days from order to delivery")
    min_order_paise = models.PositiveBigIntegerField(default=0)
    upi_id = models.CharField(max_length=60, blank=True)
    delivery_days = models.JSONField(default=list, blank=True, help_text="Weekdays they deliver, 0 = Monday")
    order_cutoff = models.TimeField(null=True, blank=True, help_text="Order before this time for the next delivery")
    note = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="uniq_supplier_name")]

    def __str__(self) -> str:
        return self.name


class StockItem(TenantModel):
    class Unit(models.TextChoices):
        KG = "kg"
        G = "g"
        L = "l", "L"
        ML = "ml"
        PC = "pc", "pieces"

    class Kind(models.TextChoices):
        INGREDIENT = "ingredient"  # goes into what is sold (milk, rice)
        CONSUMABLE = "consumable"  # used up while serving (cups, gloves, shampoo at the wash basin)
        READY = "ready"  # sold as it is (a soap, a bottle of water)

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.INGREDIENT)
    unit = models.CharField(max_length=2, choices=Unit.choices, default=Unit.KG)
    group = models.CharField(max_length=40, blank=True, help_text="e.g. Dairy, Vegetables, Hair care")
    cost_per_unit_paise = models.DecimalField(**QTY, null=True, blank=True,
                                              help_text="The latest purchase cost of one unit")
    par_level = models.DecimalField(**QTY, null=True, blank=True, help_text="Keep at least this much")
    warn_level = models.DecimalField(**QTY, null=True, blank=True, help_text="Warn below this; default 40% of par")
    pack_size = models.DecimalField(**QTY, default=1, help_text="Units in one pack the supplier sells")
    pack_name = models.CharField(max_length=40, blank=True, help_text="e.g. '1 L packet', '25 kg bag'")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL, related_name="items")
    shelf_life_days = models.PositiveSmallIntegerField(null=True, blank=True)
    sold_item = models.OneToOneField("catalog.Item", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="stock_item", help_text="For ready-to-sell stock")
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["group", "name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="uniq_stock_item_name")]

    def __str__(self) -> str:
        return self.name


class RecipeLine(TenantModel):
    """How much of a stock item one unit of a menu item (or one size of it) uses."""

    item = models.ForeignKey("catalog.Item", on_delete=models.CASCADE, related_name="recipe_lines")
    variant = models.ForeignKey("catalog.ItemVariant", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="recipe_lines", help_text="Empty: every size")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="recipe_lines")
    qty = models.DecimalField(**QTY)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["item", "variant", "stock_item"], name="uniq_recipe_line",
                                               nulls_distinct=False)]


class Purchase(TenantModel):
    """Goods received with a supplier's invoice. Posting adds the stock, sets costs and records what is owed."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        POSTED = "posted"
        REVERSED = "reversed"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.PROTECT, related_name="purchases")
    order = models.ForeignKey("inventory.PurchaseOrder", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="purchases")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.DRAFT)
    invoice_number = models.CharField(max_length=40, blank=True)
    invoice_date = models.DateField()
    subtotal_paise = models.BigIntegerField(default=0)
    gst_paise = models.BigIntegerField(default=0)
    total_paise = models.BigIntegerField(default=0)
    note = models.CharField(max_length=300, blank=True)
    invoice_file = models.FileField(upload_to="invoices/", blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    reversed_at = models.DateTimeField(null=True, blank=True)
    reverse_reason = models.CharField(max_length=200, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-invoice_date", "-created_at"]
        constraints = [models.UniqueConstraint(
            fields=["tenant", "supplier", "invoice_number"], name="uniq_supplier_invoice",
            condition=~Q(invoice_number="") & ~Q(status="reversed"))]


class PurchaseLine(TenantModel):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="lines")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY)
    amount_paise = models.BigIntegerField(help_text="Line value before GST")
    gst_paise = models.BigIntegerField(default=0)
    expiry_on = models.DateField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["created_at"]


class PurchaseOrder(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft"
        SENT = "sent"
        PART = "part", "Partly received"
        RECEIVED = "received"
        CANCELLED = "cancelled"

    number = models.PositiveIntegerField()
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.DRAFT)
    expected_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["tenant", "number"], name="uniq_po_number")]


class PurchaseOrderLine(TenantModel):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY)
    expected_cost_paise = models.BigIntegerField(null=True, blank=True, help_text="Expected line value")

    class Meta(TenantModel.Meta):
        ordering = ["created_at"]


class StockCount(TenantModel):
    class Status(models.TextChoices):
        OPEN = "open"
        DONE = "done"
        CANCELLED = "cancelled"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.OPEN)
    full = models.BooleanField(default=True, help_text="Every item, or a spot check of a few")
    note = models.CharField(max_length=200, blank=True)
    started_by = models.ForeignKey("tenancy.Membership", null=True, on_delete=models.SET_NULL, related_name="+")
    finished_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class CountLine(TenantModel):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="+")
    counted = models.DecimalField(**QTY, null=True, blank=True)
    book = models.DecimalField(**QTY, null=True, blank=True, help_text="What the system expected, at finish")
    reason = models.CharField(max_length=120, blank=True)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["count", "stock_item"], name="uniq_count_line")]


class Movement(TenantModel):
    """The stock ledger. In is positive, out is negative; counts can be either."""

    class Kind(models.TextChoices):
        OPENING = "opening"
        PURCHASE = "purchase"
        PURCHASE_REVERSAL = "purchase_reversal"
        SALE = "sale"
        SALE_REVERSAL = "sale_reversal"
        WASTAGE = "wastage"
        COUNT = "count"

    class Reason(models.TextChoices):
        EXPIRED = "expired"
        SPOILED = "spoiled"
        SPILLED = "spilled"
        BURNT = "burnt", "Burnt or remade"
        SAMPLE = "sample", "Tasting or sample"
        STAFF = "staff", "Staff meal or use"
        OTHER = "other"

    location = models.ForeignKey("tenancy.Location", on_delete=models.PROTECT, related_name="+")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=17, choices=Kind.choices)
    qty = models.DecimalField(**QTY)
    unit_cost_paise = models.DecimalField(**QTY, null=True, blank=True)
    reason = models.CharField(max_length=8, choices=Reason.choices, blank=True)
    note = models.CharField(max_length=200, blank=True)
    order = models.ForeignKey("sales.Order", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    purchase = models.ForeignKey(Purchase, null=True, blank=True, on_delete=models.CASCADE, related_name="movements")
    count = models.ForeignKey(StockCount, null=True, blank=True, on_delete=models.CASCADE, related_name="movements")
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    at = models.DateTimeField()

    class Meta(TenantModel.Meta):
        ordering = ["-at"]
        indexes = [models.Index(fields=["tenant", "stock_item", "location"]),
                   models.Index(fields=["tenant", "kind", "at"])]
        constraints = [models.CheckConstraint(
            name="movement_sign",
            condition=(Q(kind__in=["opening", "purchase", "sale_reversal"], qty__gt=0)
                       | Q(kind__in=["purchase_reversal", "sale", "wastage"], qty__lt=0)
                       | Q(kind="count")))]


class SupplierEntry(TenantModel):
    """What the business owes each supplier. Positive adds to what is owed; payments are negative."""

    class Kind(models.TextChoices):
        OPENING = "opening"
        INVOICE = "invoice"
        PAYMENT = "payment"
        REVERSAL = "reversal"
        WRITE_OFF = "write_off"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=9, choices=Kind.choices)
    amount_paise = models.BigIntegerField()
    on = models.DateField()
    purchase = models.ForeignKey(Purchase, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    method = models.CharField(max_length=8, blank=True, help_text="Payments: cash, upi, bank, card")
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-on", "-created_at"]
        constraints = [models.CheckConstraint(
            name="supplier_entry_sign",
            condition=(Q(kind__in=["opening", "invoice"], amount_paise__gt=0)
                       | Q(kind__in=["payment", "reversal", "write_off"], amount_paise__lt=0)))]
