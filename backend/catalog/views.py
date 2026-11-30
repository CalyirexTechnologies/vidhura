from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin
from audit.services import record

from .models import (
    GST_RATES_BP,
    Category,
    ComboChoice,
    ComboOption,
    ComboPart,
    Item,
    ItemModifierGroup,
    ItemVariant,
    LocationPrice,
    Modifier,
    ModifierGroup,
    PriceChange,
)
from .services import change_cost, change_price


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "position", "color", "tax_inclusive", "cost_target_pct", "is_active"]
        read_only_fields = ["id"]

    def validate_name(self, value):
        clash = Category.objects.filter(name__iexact=value.strip())
        if self.instance is not None:
            clash = clash.exclude(id=self.instance.id)
        if clash.exists():
            raise serializers.ValidationError("A category with this name already exists.")
        return value.strip()


class VariantSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(required=False)

    class Meta:
        model = ItemVariant
        fields = ["id", "name", "price_paise", "cost_paise", "position", "is_active"]


class ItemSerializer(serializers.ModelSerializer):
    variants = VariantSerializer(many=True, required=False)
    category_name = serializers.CharField(source="category.name", read_only=True, default="")
    inclusive = serializers.BooleanField(read_only=True)
    sold_out = serializers.SerializerMethodField()
    margin_pct = serializers.SerializerMethodField()
    modifier_groups = serializers.SerializerMethodField()
    combo = serializers.SerializerMethodField()
    location_prices = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()

    class Meta:
        model = Item
        fields = ["id", "category", "category_name", "kind", "name", "description", "code", "barcode", "price_paise",
                  "cost_paise", "tax_bp", "tax_inclusive", "inclusive", "hsn_code", "duration_min", "is_open_price",
                  "sold_out", "is_active", "position", "variants", "margin_pct", "is_combo", "available_from",
                  "available_until", "modifier_groups", "combo", "location_prices", "photo_url"]
        read_only_fields = ["id", "is_combo"]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_modifier_groups(self, item):
        out = []
        for link in item.modifier_links.all():
            g = link.group
            if not g.is_active:
                continue
            out.append({"id": str(g.id), "name": g.name, "min_select": g.min_select, "max_select": g.max_select,
                        "modifiers": [{"id": str(m.id), "name": m.name, "price_delta_paise": m.price_delta_paise}
                                      for m in g.modifiers.all() if m.is_active]})
        return out

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_combo(self, item):
        if not item.is_combo:
            return None
        return {
            "parts": [{"item": str(p.item_id), "item_name": p.item.name, "variant": str(p.variant_id) if p.variant_id else None,
                       "qty": str(p.qty)} for p in item.combo_parts.all()],
            "choices": [{"id": str(c.id), "name": c.name, "choose": c.choose,
                         "options": [{"id": str(o.id), "item": str(o.item_id), "item_name": o.item.name,
                                      "variant": str(o.variant_id) if o.variant_id else None,
                                      "surcharge_paise": o.surcharge_paise} for o in c.options.all()]}
                        for c in item.combo_choices.all()],
        }

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_location_prices(self, item):
        return [{"location": str(lp.location_id), "variant": str(lp.variant_id) if lp.variant_id else None,
                 "price_paise": lp.price_paise} for lp in item.location_prices.all()]

    def get_photo_url(self, item) -> str:
        return item.photo.url if item.photo else ""

    def _sees_cost(self) -> bool:
        request = self.context.get("request")
        return bool(request and "catalog.cost.view" in getattr(request, "perms", ()))

    def to_representation(self, item):
        data = super().to_representation(item)
        if not self._sees_cost():
            data["cost_paise"] = None
            data["margin_pct"] = None
            for v in data.get("variants", []):
                v["cost_paise"] = None
        return data

    def get_sold_out(self, item) -> bool:
        return item.sold_out_on == timezone.localdate()

    @extend_schema_field(serializers.FloatField(allow_null=True))
    def get_margin_pct(self, item):
        """Margin on the price before GST: (net price − cost) ÷ net price."""
        if item.cost_paise is None or not item.price_paise:
            return None
        net = item.price_paise * 10000 / (10000 + item.tax_bp) if item.inclusive else item.price_paise
        return round((net - item.cost_paise) * 100 / net, 1) if net else None

    def validate_tax_bp(self, value):
        if value not in GST_RATES_BP:
            raise serializers.ValidationError("Use a GST rate: 0, 0.25, 3, 5, 12, 18, 28 or 40%.")
        return value

    def validate_barcode(self, value):
        value = (value or "").strip()
        if value:
            clash = Item.objects.filter(barcode=value)
            if self.instance is not None:
                clash = clash.exclude(id=self.instance.id)
            if clash.exists():
                raise serializers.ValidationError(f"Another item already has this barcode: {clash.first().name}.")
        return value

    def validate_hsn_code(self, value):
        if value and (not value.isdigit() or len(value) not in (4, 6, 8)):
            raise serializers.ValidationError("HSN/SAC is 4, 6 or 8 digits.")
        return value


class SoldOutSerializer(serializers.Serializer):
    sold_out = serializers.BooleanField()


class CategoryViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                      viewsets.GenericViewSet):
    perms = {"read": "catalog.items.view", "write": "catalog.items.manage"}
    pin_allowed = True  # the billing screen reads the catalogue in a counter session
    serializer_class = CategorySerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Category.all_objects.none()
        return Category.objects.all()


class ItemViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                  mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Products and services. Prices and costs are changed through catalog.services, so every change is recorded."""

    perms = {"read": "catalog.items.view", "write": "catalog.items.manage",
             "sold_out": ("catalog.items.manage", "sales.checkout.use")}
    pin_allowed = True
    serializer_class = ItemSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Item.all_objects.none()
        qs = Item.objects.select_related("category").prefetch_related(
            "variants", "modifier_links__group__modifiers", "combo_parts__item", "combo_choices__options__item",
            "location_prices")
        params = self.request.query_params
        if params.get("active") != "all":
            qs = qs.filter(is_active=True)
        if category := params.get("category"):
            qs = qs.filter(category_id=category)
        if q := params.get("q"):
            qs = qs.filter(Q(name__icontains=q) | Q(code__iexact=q) | Q(barcode=q))
        return qs.order_by("category__position", "position", "name")

    @extend_schema(parameters=[OpenApiParameter("q", str), OpenApiParameter("category", str),
                               OpenApiParameter("active", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def _check_money_perms(self, data, item=None):
        changes_price = "price_paise" in data and (item is None or data["price_paise"] != item.price_paise)
        changes_cost = "cost_paise" in data and (item is None or data["cost_paise"] != item.cost_paise)
        if item is not None and changes_price and "catalog.prices.manage" not in self.request.perms:
            raise PermissionDenied("Your role cannot change prices.")
        if changes_cost and "catalog.cost.view" not in self.request.perms:
            raise PermissionDenied("Your role cannot see or change costs.")

    @transaction.atomic
    def perform_create(self, serializer):
        self._check_money_perms(serializer.validated_data)
        variants = serializer.validated_data.pop("variants", [])
        item = serializer.save()
        for i, v in enumerate(variants):
            v.pop("id", None)
            ItemVariant.objects.create(item=item, position=v.pop("position", i), **v)
        record("catalog.item_created", entity=item, summary=f"{item.name} added at ₹{item.price_paise / 100:,.2f}")

    @transaction.atomic
    def perform_update(self, serializer):
        item = serializer.instance
        data = serializer.validated_data
        self._check_money_perms(data, item)
        variants = data.pop("variants", None)
        new_price = data.pop("price_paise", item.price_paise)
        new_cost = data.pop("cost_paise", item.cost_paise)
        item = serializer.save()
        if new_price != item.price_paise:
            change_price(item, new_price, self.request.membership)
        if new_cost != item.cost_paise:
            change_cost(item, new_cost, self.request.membership)
        if variants is not None:
            self._sync_variants(item, variants)

    def _sync_variants(self, item, variants):
        keep = set()
        for i, v in enumerate(variants):
            vid = v.pop("id", None)
            existing = item.variants.filter(id=vid).first() if vid else None
            if existing:
                new_price, new_cost = v.pop("price_paise", existing.price_paise), v.pop("cost_paise", existing.cost_paise)
                for k, val in v.items():
                    setattr(existing, k, val)
                existing.save()
                if new_price != existing.price_paise:
                    change_price(item, new_price, self.request.membership, variant=existing)
                if new_cost != existing.cost_paise:
                    change_cost(item, new_cost, self.request.membership, variant=existing)
                keep.add(existing.id)
            else:
                created = ItemVariant.objects.create(item=item, position=v.pop("position", i), **v)
                keep.add(created.id)
        item.variants.exclude(id__in=keep).update(is_active=False)

    @extend_schema(request=SoldOutSerializer, responses=ItemSerializer)
    @action(detail=True, methods=["post"], url_path="sold-out")
    def sold_out(self, request, pk=None):
        item = self.get_object()
        ser = SoldOutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        item.sold_out_on = timezone.localdate() if ser.validated_data["sold_out"] else None
        item.save(update_fields=["sold_out_on", "updated_at"])
        record("catalog.sold_out" if item.sold_out_on else "catalog.back_in_stock", entity=item,
               summary=f"{item.name}: {'sold out today' if item.sold_out_on else 'back on sale'}")
        return Response(ItemSerializer(item, context={"request": request}).data)



# ---- add-ons ---------------------------------------------------------------------------------------------------------

class ModifierIn(serializers.ModelSerializer):
    id = serializers.UUIDField(required=False)

    class Meta:
        model = Modifier
        fields = ["id", "name", "price_delta_paise", "cost_paise", "position", "is_active"]


class ModifierGroupSerializer(serializers.ModelSerializer):
    modifiers = ModifierIn(many=True, required=False)
    item_ids = serializers.ListField(child=serializers.UUIDField(), required=False, write_only=True)
    items = serializers.SerializerMethodField()

    class Meta:
        model = ModifierGroup
        fields = ["id", "name", "min_select", "max_select", "position", "is_active", "modifiers", "item_ids", "items"]
        read_only_fields = ["id"]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_items(self, g):
        return [{"id": str(link.item_id), "name": link.item.name} for link in g.item_links.select_related("item")]

    def validate(self, attrs):
        lo, hi = attrs.get("min_select", 0), attrs.get("max_select", 1)
        if hi and lo > hi:
            raise serializers.ValidationError({"min_select": "Minimum can't be more than the maximum."})
        return attrs


class ModifierGroupViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                           viewsets.GenericViewSet):
    """Add-on groups ("Milk", "Extras") with their options, and the items they apply to."""

    perms = {"read": "catalog.items.view", "write": "catalog.items.manage"}
    pin_allowed = True
    serializer_class = ModifierGroupSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ModifierGroup.all_objects.none()
        return ModifierGroup.objects.prefetch_related("modifiers")

    def _save_children(self, group, modifiers, item_ids):
        if modifiers is not None:
            keep = set()
            for i, m in enumerate(modifiers):
                mid = m.pop("id", None)
                m.setdefault("position", i)
                obj = group.modifiers.filter(id=mid).first() if mid else None
                if obj:
                    for k, v in m.items():
                        setattr(obj, k, v)
                    obj.save()
                else:
                    obj = Modifier.objects.create(group=group, **m)
                keep.add(obj.id)
            group.modifiers.exclude(id__in=keep).update(is_active=False)
        if item_ids is not None:
            ItemModifierGroup.objects.filter(group=group).exclude(item_id__in=item_ids).delete()
            for pos, iid in enumerate(item_ids):
                ItemModifierGroup.objects.get_or_create(group=group, item_id=iid, defaults={"position": pos})

    @transaction.atomic
    def perform_create(self, serializer):
        mods, items = serializer.validated_data.pop("modifiers", []), serializer.validated_data.pop("item_ids", [])
        group = serializer.save()
        self._save_children(group, mods, items)
        record("catalog.addons_created", entity=group, summary=f"Add-on group {group.name} added")

    @transaction.atomic
    def perform_update(self, serializer):
        mods, items = serializer.validated_data.pop("modifiers", None), serializer.validated_data.pop("item_ids", None)
        group = serializer.save()
        self._save_children(group, mods, items)
        record("catalog.addons_changed", entity=group, summary=f"Add-on group {group.name} changed")


# ---- combos, location prices, photos, history, bulk ------------------------------------------------------------------

class ComboPartIn(serializers.Serializer):
    item = serializers.UUIDField()
    variant = serializers.UUIDField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=8, decimal_places=3, default=1)


class ComboOptionIn(serializers.Serializer):
    item = serializers.UUIDField()
    variant = serializers.UUIDField(required=False, allow_null=True)
    surcharge_paise = serializers.IntegerField(min_value=0, default=0)


class ComboChoiceIn(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    choose = serializers.IntegerField(min_value=1, default=1)
    options = ComboOptionIn(many=True)


class ComboIn(serializers.Serializer):
    is_combo = serializers.BooleanField(default=True)
    parts = ComboPartIn(many=True, required=False, default=list)
    choices = ComboChoiceIn(many=True, required=False, default=list)


class LocationPriceIn(serializers.Serializer):
    location = serializers.UUIDField()
    variant = serializers.UUIDField(required=False, allow_null=True)
    price_paise = serializers.IntegerField(min_value=1)


class PhotoIn(serializers.Serializer):
    photo = serializers.FileField()


class BulkIn(serializers.Serializer):
    item_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1)
    op = serializers.ChoiceField(choices=["price_pct", "set_category", "sold_out", "back_on_sale", "activate",
                                          "deactivate"])
    value = serializers.CharField(required=False, allow_blank=True, default="")


class PriceChangeOut(serializers.ModelSerializer):
    variant_name = serializers.CharField(source="variant.name", read_only=True, default="")

    class Meta:
        model = PriceChange
        fields = ["id", "field", "old_paise", "new_paise", "source", "variant_name", "created_at"]


class ItemExtrasViewSet(AppViewMixin, viewsets.GenericViewSet):
    """Combo set-up, location prices, photo, price history and bulk changes for items."""

    perms = {"combo": "catalog.items.manage", "location_prices": "catalog.prices.manage", "photo": "catalog.items.manage",
             "history": "catalog.items.view", "bulk": "catalog.items.manage"}
    serializer_class = ItemSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Item.all_objects.none()
        return Item.objects.all()

    def _item_out(self, item):
        return ItemSerializer(Item.objects.get(id=item.id), context={"request": self.request}).data

    @extend_schema(request=ComboIn, responses=ItemSerializer)
    @action(detail=True, methods=["put"])
    @transaction.atomic
    def combo(self, request, pk=None):
        item = self.get_object()
        ser = ComboIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        item.combo_parts.all().delete()
        item.combo_choices.all().delete()
        for p in d["parts"]:
            ComboPart.objects.create(combo=item, item_id=p["item"], variant_id=p.get("variant"), qty=p["qty"])
        for pos, c in enumerate(d["choices"]):
            if len(c["options"]) < c["choose"]:
                raise ValidationError({"choices": f"{c['name']} needs at least {c['choose']} options."})
            choice = ComboChoice.objects.create(combo=item, name=c["name"], choose=c["choose"], position=pos)
            for o in c["options"]:
                ComboOption.objects.create(choice=choice, item_id=o["item"], variant_id=o.get("variant"),
                                           surcharge_paise=o["surcharge_paise"])
        item.is_combo = d["is_combo"] and bool(d["parts"] or d["choices"])
        item.save(update_fields=["is_combo", "updated_at"])
        record("catalog.combo_set", entity=item, summary=f"{item.name}: combo parts updated")
        return Response(self._item_out(item))

    @extend_schema(request=LocationPriceIn(many=True), responses=ItemSerializer)
    @action(detail=True, methods=["put"], url_path="location-prices")
    @transaction.atomic
    def location_prices(self, request, pk=None):
        item = self.get_object()
        ser = LocationPriceIn(data=request.data, many=True)
        ser.is_valid(raise_exception=True)
        item.location_prices.all().delete()
        for row in ser.validated_data:
            LocationPrice.objects.create(item=item, location_id=row["location"], variant_id=row.get("variant"),
                                         price_paise=row["price_paise"])
        record("catalog.location_prices", entity=item, summary=f"{item.name}: prices per location set")
        return Response(self._item_out(item))

    @extend_schema(request={"multipart/form-data": PhotoIn}, responses=ItemSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def photo(self, request, pk=None):
        item = self.get_object()
        ser = PhotoIn(data=request.data)
        ser.is_valid(raise_exception=True)
        f = ser.validated_data["photo"]
        if f.size > 2_000_000 or not (f.content_type or "").startswith("image/"):
            raise ValidationError({"photo": "Use a JPEG or PNG under 2 MB."})
        item.photo.save(f"{item.id}{'.png' if f.content_type == 'image/png' else '.jpg'}", f, save=True)
        return Response(self._item_out(item))

    @extend_schema(responses=PriceChangeOut(many=True))
    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        item = self.get_object()
        if "catalog.cost.view" not in request.perms:
            changes = item.price_changes.filter(field="price")
        else:
            changes = item.price_changes.all()
        return Response(PriceChangeOut(changes.select_related("variant")[:100], many=True).data)

    @extend_schema(request=BulkIn, responses=ItemSerializer(many=True))
    @action(detail=False, methods=["post"])
    @transaction.atomic
    def bulk(self, request):
        ser = BulkIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        items = list(Item.objects.select_for_update().filter(id__in=d["item_ids"]).order_by("id"))
        op, value = d["op"], d["value"]
        if op == "price_pct":
            if "catalog.prices.manage" not in request.perms:
                raise PermissionDenied("Your role cannot change prices.")
            try:
                pct = Decimal(value)
            except Exception:  # noqa: BLE001
                raise ValidationError({"value": "Enter a percentage, e.g. 5 or -10."}) from None
            if not Decimal(-50) <= pct <= Decimal(100):
                raise ValidationError({"value": "Keep it between -50% and 100%."})
            for item in items:
                new = int((Decimal(item.price_paise) * (100 + pct) / 100 / 100).quantize(Decimal(1)) * 100)
                if new != item.price_paise and new > 0:
                    change_price(item, new, request.membership)
        elif op == "set_category":
            category = Category.objects.filter(id=value).first()
            if category is None:
                raise ValidationError({"value": "Choose a category."})
            Item.objects.filter(id__in=[i.id for i in items]).update(category=category)
        elif op in ("sold_out", "back_on_sale"):
            Item.objects.filter(id__in=[i.id for i in items]).update(
                sold_out_on=timezone.localdate() if op == "sold_out" else None)
        else:
            Item.objects.filter(id__in=[i.id for i in items]).update(is_active=op == "activate")
        record("catalog.bulk_change", summary=f"Bulk change ({op}) on {len(items)} items",
               after={"op": op, "value": value, "count": len(items)})
        out = Item.objects.filter(id__in=[i.id for i in items])
        return Response(ItemSerializer(out, many=True, context={"request": request}).data)


# ---- import a whole menu ------------------------------------------------------------------------------------------------

class ImportIn(serializers.Serializer):
    csv = serializers.CharField(required=False, allow_blank=True, default="",
                                help_text="CSV or tab-separated text with a header row")
    rows = serializers.ListField(child=serializers.DictField(), required=False, default=list,
                                 help_text="Rows already read (e.g. by the AI): name, category, price, size, ...")
    dry_run = serializers.BooleanField(default=True, help_text="Preview only; nothing is saved")


class ImportView(AppViewMixin, APIView):
    """Bring a menu or price list in at once. Preview first (dry_run), then save."""

    perms = {"write": "catalog.items.manage"}

    @extend_schema(request=ImportIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from tenancy.models import Tenant

        from . import importer

        ser = ImportIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        raw = importer.parse_csv(d["csv"]) if d["csv"].strip() else d["rows"]
        if not raw:
            raise ValidationError({"rows": "Nothing to import."})
        template = Tenant.objects.filter(id=request.tenant.id).values_list("template", flat=True).first() or ""
        rows = importer.normalise(raw, "service" if template in ("salon", "spa", "clinic", "services", "gym") else "product")
        summary = {"rows": rows, "ready": sum(1 for r in rows if not r["errors"]),
                   "with_errors": sum(1 for r in rows if r["errors"])}
        if d["dry_run"]:
            return Response(summary)
        return Response({**summary, **importer.import_rows(rows, request.membership)}, status=201)


class ReadMenuIn(serializers.Serializer):
    file = serializers.FileField(required=False)
    text = serializers.CharField(required=False, allow_blank=True, default="")


class ReadMenuView(AppViewMixin, APIView):
    """AI reads a menu photo or pasted text into rows to preview. Nothing is saved."""

    perms = {"write": "catalog.items.manage"}
    parser_classes = [MultiPartParser, JSONParser]

    @extend_schema(request={"multipart/form-data": ReadMenuIn}, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from ai.llm import AIUnavailable
        from metering.credits import InsufficientCredits

        from . import importer

        f = request.data.get("file")
        text = request.data.get("text") or ""
        if f is None and not str(text).strip():
            raise ValidationError({"file": "Add a photo of the menu, or paste its text."})
        if f is not None and (f.size > 8_000_000 or f.content_type not in ("image/jpeg", "image/png", "image/webp")):
            raise ValidationError({"file": "Use a JPEG, PNG or WEBP photo under 8 MB."})
        try:
            rows = importer.read_menu(text=str(text), image=f.read() if f else None,
                                      media_type=f.content_type if f else "")
        except InsufficientCredits:
            return Response({"detail": "You're out of credits.", "code": "no_credits"}, status=402)
        except AIUnavailable:
            return Response({"detail": "The AI can't be reached right now.", "code": "ai_unavailable"}, status=503)
        return Response({"rows": rows})
