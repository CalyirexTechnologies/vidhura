"""Catalogue (spec M4): the products and services a business sells, with prices, costs and GST codes.

Money is integer paise everywhere. GST rates are basis points (500 = 5%) and are configuration, never
hard-coded per industry: the starter catalogues only suggest rates, to be confirmed with a CA.
"""

from django.db import models
from django.db.models import Q

from core.models import TenantModel

# GST rates in basis points that an item may carry (0, 0.25%, 3%, 5%, 12%, 18%, 28%, 40%).
GST_RATES_BP = (0, 25, 300, 500, 1200, 1800, 2800, 4000)


class Category(TenantModel):
    name = models.CharField(max_length=80)
    position = models.PositiveSmallIntegerField(default=0)
    color = models.CharField(max_length=7, blank=True, help_text="#RRGGBB for the billing screen")
    tax_inclusive = models.BooleanField(default=True, help_text="Prices in this category include GST")
    cost_target_pct = models.PositiveSmallIntegerField(null=True, blank=True,
                                                       help_text="Target cost as % of price, e.g. 30 for food")
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="uniq_category_name_per_tenant")]

    def __str__(self) -> str:
        return self.name


class Item(TenantModel):
    class Kind(models.TextChoices):
        PRODUCT = "product"
        SERVICE = "service"

    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="items")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.PRODUCT)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True)
    code = models.CharField(max_length=12, blank=True, help_text="Short code typed at the counter")
    barcode = models.CharField(max_length=32, blank=True)
    price_paise = models.PositiveIntegerField(help_text="Selling price per unit, in paise")
    cost_paise = models.PositiveIntegerField(null=True, blank=True,
                                             help_text="What one unit costs the business (ingredients, consumables)")
    tax_bp = models.PositiveSmallIntegerField(default=500, help_text="GST rate in basis points, e.g. 500 = 5%")
    tax_inclusive = models.BooleanField(null=True, blank=True, help_text="Empty: follow the category")
    hsn_code = models.CharField(max_length=8, blank=True, help_text="HSN for goods, SAC for services")
    duration_min = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Services: minutes it takes")
    is_open_price = models.BooleanField(default=False, help_text="Price typed at the counter")
    sold_out_on = models.DateField(null=True, blank=True, help_text="Sold out for this day only")
    is_combo = models.BooleanField(default=False, help_text="A combo or package made of other items")
    photo = models.FileField(upload_to="catalog/", blank=True)
    available_from = models.TimeField(null=True, blank=True, help_text="On sale from (e.g. breakfast items)")
    available_until = models.TimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "barcode"], condition=~Q(barcode=""),
                                    name="uniq_item_barcode_per_tenant"),
            models.CheckConstraint(condition=Q(tax_bp__in=GST_RATES_BP), name="item_tax_rate_allowed"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def inclusive(self) -> bool:
        if self.tax_inclusive is not None:
            return self.tax_inclusive
        return self.category.tax_inclusive if self.category_id else True


class ItemVariant(TenantModel):
    """A size or option with its own price, e.g. Regular / Large, or Short / Long hair."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="variants")
    name = models.CharField(max_length=60)
    price_paise = models.PositiveIntegerField()
    cost_paise = models.PositiveIntegerField(null=True, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]

    def __str__(self) -> str:
        return f"{self.item.name} ({self.name})"


class PriceChange(TenantModel):
    """Every price or cost change, so margins can be traced over time and AI changes can be undone."""

    class Field(models.TextChoices):
        PRICE = "price"
        COST = "cost"

    class Source(models.TextChoices):
        MANUAL = "manual"
        AI_PROPOSAL = "ai_proposal"
        UNDO = "undo"
        IMPORT = "import"
        RECIPE = "recipe"  # follows the recipe after a purchase

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="price_changes")
    variant = models.ForeignKey(ItemVariant, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    field = models.CharField(max_length=5, choices=Field.choices)
    old_paise = models.PositiveIntegerField(null=True, blank=True)
    new_paise = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.MANUAL)
    changed_by = models.ForeignKey("tenancy.Membership", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta(TenantModel.Meta):
        ordering = ["-created_at"]


class ModifierGroup(TenantModel):
    """Add-ons or options, e.g. "Milk" (choose 1) or "Extras" (choose any)."""

    name = models.CharField(max_length=60)
    min_select = models.PositiveSmallIntegerField(default=0)
    max_select = models.PositiveSmallIntegerField(default=1, help_text="0 means any number")
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]


class Modifier(TenantModel):
    group = models.ForeignKey(ModifierGroup, on_delete=models.CASCADE, related_name="modifiers")
    name = models.CharField(max_length=60)
    price_delta_paise = models.PositiveIntegerField(default=0)
    cost_paise = models.PositiveIntegerField(null=True, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        ordering = ["position", "name"]


class ItemModifierGroup(TenantModel):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="modifier_links")
    group = models.ForeignKey(ModifierGroup, on_delete=models.CASCADE, related_name="item_links")
    position = models.PositiveSmallIntegerField(default=0)

    class Meta(TenantModel.Meta):
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["item", "group"], name="uniq_item_modifier_group")]


class ComboPart(TenantModel):
    """A fixed part of a combo, e.g. 1 x Masala dosa in a breakfast combo."""

    combo = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="combo_parts")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    variant = models.ForeignKey(ItemVariant, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    qty = models.DecimalField(max_digits=8, decimal_places=3, default=1)


class ComboChoice(TenantModel):
    """Choose N of the options, e.g. "Pick a drink"."""

    combo = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="combo_choices")
    name = models.CharField(max_length=60)
    choose = models.PositiveSmallIntegerField(default=1)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta(TenantModel.Meta):
        ordering = ["position"]


class ComboOption(TenantModel):
    choice = models.ForeignKey(ComboChoice, on_delete=models.CASCADE, related_name="options")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    variant = models.ForeignKey(ItemVariant, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    surcharge_paise = models.PositiveIntegerField(default=0)


class LocationPrice(TenantModel):
    """A different price at one location (an airport outlet, a mall kiosk)."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="location_prices")
    variant = models.ForeignKey(ItemVariant, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    location = models.ForeignKey("tenancy.Location", on_delete=models.CASCADE, related_name="+")
    price_paise = models.PositiveIntegerField()

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["item", "variant", "location"], name="uniq_location_price")]
