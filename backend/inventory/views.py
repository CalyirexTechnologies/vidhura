from decimal import Decimal

from django.db import transaction
from django.db.models import Count
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location, scope_to_locations
from core.files import check_upload, signed_url
from core.idempotency import idempotent
from metering.credits import InsufficientCredits
from tenancy.models import Location

from . import services
from .models import (
    CountLine,
    Movement,
    Purchase,
    PurchaseLine,
    PurchaseOrder,
    PurchaseOrderLine,
    RecipeLine,
    StockCount,
    StockItem,
    Supplier,
    SupplierEntry,
)

VIEW, MANAGE = "inventory.stock.view", "inventory.stock.manage"


def Qty(**kw):  # noqa: N802 - a field factory
    return serializers.DecimalField(max_digits=14, decimal_places=4, coerce_to_string=False, **kw)


def _location_ids(request):
    allowed = getattr(request, "allowed_location_ids", None)
    if loc := query_location(request):
        if allowed is not None and loc not in {str(x) for x in allowed}:
            raise PermissionDenied("That location is not yours.")
        return [loc]
    return list(allowed) if allowed is not None else None


def _location(request, value) -> Location:
    loc = value if isinstance(value, Location) else Location.objects.filter(id=value).first() if value else None
    if loc is None:
        allowed = getattr(request, "allowed_location_ids", None)
        qs = Location.objects.filter(is_active=True).order_by("created_at")
        loc = (qs.filter(id__in=allowed) if allowed is not None else qs).first()
    if loc is None or not location_in_scope(request, loc.id):
        raise PermissionDenied("That location is not yours.")
    return loc


# ---- stock items ----------------------------------------------------------------------------------------------------------

class StockItemSerializer(serializers.ModelSerializer):
    cost_per_unit_paise = Qty(required=False, allow_null=True)
    par_level = Qty(required=False, allow_null=True)
    warn_level = Qty(required=False, allow_null=True)
    pack_size = Qty(required=False)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True, default="")
    sold_item_name = serializers.CharField(source="sold_item.name", read_only=True, default="")
    used_in = serializers.SerializerMethodField()

    class Meta:
        model = StockItem
        fields = ["id", "name", "kind", "unit", "group", "cost_per_unit_paise", "par_level", "warn_level", "pack_size",
                  "pack_name", "supplier", "supplier_name", "shelf_life_days", "sold_item", "sold_item_name",
                  "is_active", "used_in"]
        read_only_fields = ["id", "sold_item"]

    def get_used_in(self, s) -> int:
        return getattr(s, "used_in", 0)

    def to_representation(self, s):
        data = super().to_representation(s)
        request = self.context.get("request")
        if request is not None and "inventory.stock.view" not in getattr(request, "perms", ()):
            data["cost_per_unit_paise"] = None  # front-line staff see names and units, not costs
        return data


class MovementSerializer(serializers.ModelSerializer):
    qty = Qty()
    unit_cost_paise = Qty(allow_null=True)
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    unit = serializers.CharField(source="stock_item.unit", read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    by = serializers.SerializerMethodField()
    bill_number = serializers.CharField(source="order.bill_number", read_only=True, default="")

    class Meta:
        model = Movement
        fields = ["id", "at", "kind", "qty", "unit", "unit_cost_paise", "reason", "note", "stock_item",
                  "stock_item_name", "location", "location_name", "by", "bill_number", "purchase", "count"]

    def get_by(self, m) -> str:
        return m.created_by.user.name if m.created_by_id and m.created_by.user else ""


class ReadyIn(serializers.Serializer):
    items = serializers.ListField(child=serializers.UUIDField(), min_length=1)


class StockItemViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                       mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Ingredients, consumables and ready-to-sell goods. Never deleted; switched off instead."""

    # Front-line staff pick items to record wastage or count them, so they may list items (not costs or levels).
    perms = {"list": (VIEW, "inventory.wastage.record", "inventory.count.do"), "read": VIEW, "write": MANAGE,
             "levels": VIEW, "movements": VIEW, "ready_to_sell": MANAGE}
    pin_allowed = True
    serializer_class = StockItemSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return StockItem.all_objects.none()
        return StockItem.objects.select_related("supplier", "sold_item").annotate(
            used_in=Count("recipe_lines__item", distinct=True))

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def levels(self, request):
        """On hand, days left, out / low / ok, and how much to reorder."""
        return Response(services.levels(_location_ids(request)))

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=MovementSerializer(many=True))
    @action(detail=True, methods=["get"])
    def movements(self, request, pk=None):
        qs = scope_to_locations(request, Movement.objects.filter(stock_item=self.get_object()).select_related(
            "stock_item", "location", "created_by__user", "order"))
        if loc := query_location(request):
            qs = qs.filter(location_id=loc)
        return Response(MovementSerializer(qs[:60], many=True).data)

    @extend_schema(request=ReadyIn, responses=StockItemSerializer(many=True))
    @action(detail=False, methods=["post"], url_path="ready-to-sell")
    def ready_to_sell(self, request):
        """Track stock for items sold as they are (a soap, a bottle): one stock item and a one-piece recipe each."""
        from catalog.models import Item

        ser = ReadyIn(data=request.data)
        ser.is_valid(raise_exception=True)
        made = []
        with transaction.atomic():
            for item in Item.objects.filter(id__in=ser.validated_data["items"], is_active=True):
                stock = StockItem.objects.filter(sold_item=item).first()
                if stock is None:
                    name = item.name if not StockItem.objects.filter(name=item.name).exists() else f"{item.name} (sold)"
                    stock = StockItem.objects.create(name=name, kind=StockItem.Kind.READY, unit=StockItem.Unit.PC,
                                                     group=item.category.name if item.category_id else "",
                                                     sold_item=item, cost_per_unit_paise=item.cost_paise)
                RecipeLine.objects.get_or_create(item=item, variant=None, stock_item=stock, defaults={"qty": 1})
                made.append(stock)
        return Response(StockItemSerializer(made, many=True).data, status=201)


# ---- suppliers ------------------------------------------------------------------------------------------------------------

@extend_schema_field(OpenApiTypes.OBJECT)
class _NextDelivery(serializers.Field):
    def to_representation(self, s):
        return services.next_delivery(s)


class SupplierSerializer(serializers.ModelSerializer):
    next_delivery = _NextDelivery(source="*", read_only=True)
    class Meta:
        model = Supplier
        fields = ["id", "name", "phone", "gstin", "credit_days", "lead_days", "min_order_paise", "upi_id", "note",
                  "is_active", "delivery_days", "order_cutoff", "next_delivery"]
        read_only_fields = ["id"]

    def validate_gstin(self, v):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from core.validators import validate_gstin

        v = (v or "").strip().upper()
        if not v:
            return ""
        try:
            return validate_gstin(v)
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.messages) from None

    def validate_delivery_days(self, v):
        if not isinstance(v, list) or any(not isinstance(d, int) or not 0 <= d <= 6 for d in v):
            raise serializers.ValidationError("Weekdays as numbers, 0 = Monday to 6 = Sunday.")
        return sorted(set(v))


class SupplierEntrySerializer(serializers.ModelSerializer):
    by = serializers.SerializerMethodField()

    class Meta:
        model = SupplierEntry
        fields = ["id", "on", "kind", "amount_paise", "method", "reference", "note", "purchase", "by"]

    def get_by(self, e) -> str:
        return e.created_by.user.name if e.created_by_id and e.created_by.user else ""


class PayIn(serializers.Serializer):
    amount_paise = serializers.IntegerField(min_value=1)
    method = serializers.ChoiceField(choices=["cash", "upi", "bank", "card"], default="upi")
    reference = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)


class SupplierViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                      mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Suppliers: who the business buys from, their phone, GSTIN, credit days, UPI ID and delivery days."""

    perms = {"read": VIEW, "write": MANAGE, "balances": VIEW, "ledger": VIEW, "pay": MANAGE}
    serializer_class = SupplierSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Supplier.all_objects.none()
        return Supplier.objects.all()

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def balances(self, request):
        return Response(services.supplier_balances())

    @extend_schema(responses=SupplierEntrySerializer(many=True))
    @action(detail=True, methods=["get"])
    def ledger(self, request, pk=None):
        entries = self.get_object().entries.select_related("created_by__user")[:100]
        return Response(SupplierEntrySerializer(entries, many=True).data)

    @extend_schema(request=PayIn, responses=SupplierEntrySerializer)
    @action(detail=True, methods=["post"])
    @idempotent
    def pay(self, request, pk=None):
        ser = PayIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        entry = services.pay_supplier(self.get_object(), d["amount_paise"], d["method"], d["reference"], d["note"],
                                      request.membership)
        return Response(SupplierEntrySerializer(entry).data, status=201)


# ---- recipes --------------------------------------------------------------------------------------------------------------

class RecipeLineIO(serializers.Serializer):
    variant = serializers.UUIDField(required=False, allow_null=True)
    stock_item = serializers.UUIDField()
    qty = Qty(min_value=Decimal("0.0001"))
    stock_item_name = serializers.CharField(read_only=True)
    unit = serializers.CharField(read_only=True)
    cost_paise = serializers.IntegerField(read_only=True, allow_null=True)


class RecipeIn(serializers.Serializer):
    lines = RecipeLineIO(many=True)


def _recipe_payload(item) -> dict:
    lines = list(RecipeLine.objects.filter(item=item).select_related("stock_item", "variant"))
    sizes = [None] + [v for v in item.variants.all() if v.is_active]
    by_size = []
    for v in sizes:
        own = [r for r in lines if (r.variant_id == (v.id if v else None))]
        used = own or ([r for r in lines if r.variant_id is None] if v else [])
        cost = services.recipe_cost(used)
        price = v.price_paise if v else item.price_paise
        if v is None and len(sizes) > 1 and not own:
            continue
        by_size.append({"variant": str(v.id) if v else None, "name": v.name if v else item.name, "price_paise": price,
                        "recipe_cost_paise": cost, "cost_paise": (v.cost_paise if v else item.cost_paise),
                        "uses_shared_recipe": bool(v and not own and used)})
    return {
        "item": str(item.id), "name": item.name, "price_paise": item.price_paise,
        "lines": [{"variant": str(r.variant_id) if r.variant_id else None, "stock_item": str(r.stock_item_id),
                   "stock_item_name": r.stock_item.name, "unit": r.stock_item.unit, "qty": r.qty,
                   "cost_paise": int(r.qty * r.stock_item.cost_per_unit_paise)
                   if r.stock_item.cost_per_unit_paise is not None else None} for r in lines],
        "sizes": by_size,
    }


class RecipesView(AppViewMixin, APIView):
    """Every sellable item with whether it has a recipe and what the recipe costs."""

    perms = {"read": VIEW}

    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="inventory_recipes_list")
    def get(self, request):
        from catalog.models import Item

        items = Item.objects.filter(is_active=True, is_combo=False).select_related("category").prefetch_related(
            "variants").annotate(lines=Count("recipe_lines")).order_by("category__position", "name")
        recipes = services._recipes([i.id for i in items])
        out = []
        for i in items:
            lines = services._lines_for(recipes, i.id, None) or next(
                (recipes[k] for k in recipes if k[0] == str(i.id)), [])
            out.append({"item": str(i.id), "name": i.name, "category": i.category.name if i.category_id else "",
                        "kind": i.kind, "price_paise": i.price_paise, "cost_paise": i.cost_paise,
                        "has_recipe": i.lines > 0, "lines": i.lines, "recipe_cost_paise": services.recipe_cost(lines)})
        return Response(out)


class RecipeView(AppViewMixin, APIView):
    """A menu item's recipe: the stock each one uses, by size."""

    perms = {"read": VIEW, "write": MANAGE}

    def _item(self, item_id):
        from catalog.models import Item

        item = Item.objects.prefetch_related("variants").filter(id=item_id).first()
        if item is None:
            raise ValidationError({"detail": "No such item."})
        return item

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, item_id):
        return Response(_recipe_payload(self._item(item_id)))

    @extend_schema(request=RecipeIn, responses=OpenApiTypes.OBJECT)
    def put(self, request, item_id):
        """Replace the item's recipe. Its cost then follows the recipe."""
        item = self._item(item_id)
        ser = RecipeIn(data=request.data)
        ser.is_valid(raise_exception=True)
        variants = {v.id for v in item.variants.all()}
        stock = {s.id: s for s in StockItem.objects.filter(id__in=[ln["stock_item"] for ln in ser.validated_data["lines"]])}
        with transaction.atomic():
            RecipeLine.objects.filter(item=item).delete()
            seen = set()
            for ln in ser.validated_data["lines"]:
                if ln["stock_item"] not in stock:
                    raise ValidationError({"lines": "One of the stock items doesn't exist."})
                if ln.get("variant") and ln["variant"] not in variants:
                    raise ValidationError({"lines": "That size isn't on this item."})
                key = (ln.get("variant"), ln["stock_item"])
                if key in seen:
                    raise ValidationError({"lines": f"{stock[ln['stock_item']].name} is in the recipe twice."})
                seen.add(key)
                RecipeLine.objects.create(item=item, variant_id=ln.get("variant"), stock_item=stock[ln["stock_item"]],
                                          qty=ln["qty"])
            changed = services.sync_item_costs([item.id], request.membership)
        return Response({**_recipe_payload(self._item(item_id)), "cost_changes": changed})


# ---- purchases ------------------------------------------------------------------------------------------------------------

class PurchaseLineIO(serializers.ModelSerializer):
    qty = Qty(min_value=Decimal("0.0001"))
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    unit = serializers.CharField(source="stock_item.unit", read_only=True)

    class Meta:
        model = PurchaseLine
        fields = ["stock_item", "stock_item_name", "unit", "qty", "amount_paise", "gst_paise", "expiry_on"]


class PurchaseSerializer(serializers.ModelSerializer):
    lines = PurchaseLineIO(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True, default="")
    location_name = serializers.CharField(source="location.name", read_only=True)
    order_number = serializers.IntegerField(source="order.number", read_only=True, default=None)
    invoice_url = serializers.SerializerMethodField()

    class Meta:
        model = Purchase
        fields = ["id", "location", "location_name", "supplier", "supplier_name", "order", "order_number", "status",
                  "invoice_number", "invoice_date", "subtotal_paise", "gst_paise", "total_paise", "note",
                  "invoice_url", "posted_at", "reversed_at", "reverse_reason", "lines", "created_at"]
        read_only_fields = ["id", "status", "subtotal_paise", "gst_paise", "total_paise", "posted_at", "reversed_at",
                            "reverse_reason", "created_at"]

    def get_invoice_url(self, p) -> str:
        return signed_url(p.invoice_file)


class ReasonIn(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class FileIn(serializers.Serializer):
    file = serializers.FileField()


class PurchaseViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                      mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Goods received. A draft is checked against the invoice, then posted: stock in, costs updated, supplier owed."""

    perms = {"read": VIEW, "write": MANAGE, "post_draft": MANAGE, "reverse": "inventory.po.approve",
             "read_invoice": MANAGE, "attach": MANAGE}
    serializer_class = PurchaseSerializer
    http_method_names = ["get", "post", "put", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Purchase.all_objects.none()
        qs = scope_to_locations(self.request, Purchase.objects.select_related("supplier", "location", "order")
                                .prefetch_related("lines__stock_item"))
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        if sup := self.request.query_params.get("supplier"):
            qs = qs.filter(supplier_id=sup)
        return qs

    @extend_schema(parameters=[OpenApiParameter("status", str), OpenApiParameter("supplier", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def _save(self, request, purchase=None):
        ser = PurchaseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        lines = d.pop("lines")
        d["location"] = _location(request, d.get("location"))
        with transaction.atomic():
            p = services.save_purchase(d, lines, request.membership, purchase)
        return Response(PurchaseSerializer(p).data, status=200 if purchase else 201)

    def create(self, request, *args, **kwargs):
        return self._save(request)

    def update(self, request, *args, **kwargs):
        return self._save(request, self.get_object())

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="post")
    @idempotent
    def post_draft(self, request, pk=None):
        with transaction.atomic():
            p = Purchase.objects.select_for_update().get(id=self.get_object().id)
            result = services.post_purchase(p, request.membership, request.perms)
        return Response({"purchase": PurchaseSerializer(self.get_object()).data, **result})

    @extend_schema(request=ReasonIn, responses=PurchaseSerializer)
    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        ser = ReasonIn(data=request.data)
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            p = services.reverse_purchase(self.get_object(), ser.validated_data["reason"], request.membership,
                                          request.perms)
        return Response(PurchaseSerializer(p).data)

    @extend_schema(request={"multipart/form-data": FileIn}, responses=PurchaseSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def attach(self, request, pk=None):
        p = self.get_object()
        f = request.data.get("file")
        check_upload(f)
        p.invoice_file.save(f"{p.id}-{f.name}"[-80:], f, save=True)
        return Response(PurchaseSerializer(p).data)

    @extend_schema(request={"multipart/form-data": FileIn}, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="read-invoice", parser_classes=[MultiPartParser, JSONParser])
    def read_invoice(self, request):
        """AI reads a supplier invoice photo into purchase lines to check. Nothing is saved."""
        from ai.llm import AIUnavailable

        f = request.data.get("file")
        if f is None or f.size > 5_000_000 or f.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise ValidationError({"file": "Use a JPEG, PNG or WEBP photo under 5 MB."})
        try:
            return Response(services.read_invoice(f.read(), f.content_type))
        except InsufficientCredits:
            return Response({"detail": "You're out of credits.", "code": "no_credits"}, status=402)
        except AIUnavailable:
            return Response({"detail": "The AI can't be reached right now.", "code": "ai_unavailable"}, status=503)


# ---- purchase orders ------------------------------------------------------------------------------------------------------

class OrderLineIO(serializers.ModelSerializer):
    qty = Qty(min_value=Decimal("0.0001"))
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    unit = serializers.CharField(source="stock_item.unit", read_only=True)
    pack_name = serializers.CharField(source="stock_item.pack_name", read_only=True)

    class Meta:
        model = PurchaseOrderLine
        fields = ["stock_item", "stock_item_name", "unit", "pack_name", "qty", "expected_cost_paise"]
        read_only_fields = ["expected_cost_paise"]


class PurchaseOrderSerializer(serializers.ModelSerializer):
    lines = OrderLineIO(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    supplier_phone = serializers.CharField(source="supplier.phone", read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    total_paise = serializers.SerializerMethodField()
    message = serializers.SerializerMethodField()
    whatsapp_url = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = ["id", "number", "supplier", "supplier_name", "supplier_phone", "location", "location_name",
                  "status", "expected_on", "note", "sent_at", "created_at", "lines", "total_paise", "message",
                  "whatsapp_url"]
        read_only_fields = ["id", "number", "status", "sent_at", "created_at"]

    def get_total_paise(self, po) -> int:
        return sum(ln.expected_cost_paise or 0 for ln in po.lines.all())

    def get_message(self, po) -> str:
        return services.order_message(po)

    def get_whatsapp_url(self, po) -> str:
        return services.whatsapp_link(po)


class ReceiveLineIn(serializers.Serializer):
    stock_item = serializers.UUIDField()
    qty = Qty(min_value=Decimal("0"))


class ReceiveIn(serializers.Serializer):
    lines = ReceiveLineIn(many=True, required=False, default=list,
                          help_text="What actually arrived; leave out to receive everything still due")


class FromSuggestionIn(serializers.Serializer):
    supplier = serializers.UUIDField()
    location = serializers.UUIDField(required=False, allow_null=True)


class PurchaseOrderViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                           viewsets.GenericViewSet):
    """Purchase orders to suppliers: what was ordered, from whom, and whether it was sent or received."""

    perms = {"read": VIEW, "write": MANAGE, "suggestions": VIEW, "from_suggestions": MANAGE, "sent": MANAGE,
             "receive": MANAGE, "cancel": MANAGE, "expiring": VIEW}
    serializer_class = PurchaseOrderSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PurchaseOrder.all_objects.none()
        qs = scope_to_locations(self.request, PurchaseOrder.objects.select_related("supplier", "location")
                                .prefetch_related("lines__stock_item"))
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        return qs

    @extend_schema(parameters=[OpenApiParameter("status", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        ser = PurchaseOrderSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        with transaction.atomic():
            po = services.create_order(d["supplier"], _location(request, d.get("location")), d["lines"],
                                       request.membership, d.get("note", ""), d.get("expected_on"))
        return Response(PurchaseOrderSerializer(po).data, status=201)

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def suggestions(self, request):
        """What to order now, by supplier, from what is out or running low."""
        return Response(services.suggestions(_location_ids(request)))

    @extend_schema(request=FromSuggestionIn, responses=PurchaseOrderSerializer)
    @action(detail=False, methods=["post"], url_path="from-suggestions")
    def from_suggestions(self, request):
        ser = FromSuggestionIn(data=request.data)
        ser.is_valid(raise_exception=True)
        location = _location(request, ser.validated_data.get("location"))
        group = next((g for g in services.suggestions([str(location.id)])
                      if g["supplier"] == str(ser.validated_data["supplier"])), None)
        if group is None:
            raise ValidationError({"detail": "Nothing needs ordering from this supplier right now."})
        with transaction.atomic():
            po = services.create_order(Supplier.objects.get(id=group["supplier"]), location,
                                       [{"stock_item": ln["stock_item"], "qty": ln["qty"]} for ln in group["lines"]],
                                       request.membership)
        return Response(PurchaseOrderSerializer(po).data, status=201)

    @extend_schema(request=None, responses=PurchaseOrderSerializer)
    @action(detail=True, methods=["post"])
    def sent(self, request, pk=None):
        from django.utils import timezone

        po = self.get_object()
        if po.status == PurchaseOrder.Status.DRAFT:
            po.status, po.sent_at = PurchaseOrder.Status.SENT, timezone.now()
            po.save(update_fields=["status", "sent_at", "updated_at"])
        return Response(PurchaseOrderSerializer(po).data)

    @extend_schema(request=ReceiveIn, responses=PurchaseSerializer)
    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        ser = ReceiveIn(data=request.data or {})
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            purchase = services.receive_order(self.get_object(), request.membership, ser.validated_data["lines"] or None)
        return Response(PurchaseSerializer(purchase).data, status=201)

    @extend_schema(request=None, responses=PurchaseOrderSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        po = self.get_object()
        if po.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.SENT):
            raise ValidationError({"detail": "Only an order not yet received can be cancelled."})
        po.status = PurchaseOrder.Status.CANCELLED
        po.save(update_fields=["status", "updated_at"])
        return Response(PurchaseOrderSerializer(po).data)


# ---- wastage --------------------------------------------------------------------------------------------------------------

class WastageIn(serializers.Serializer):
    location = serializers.UUIDField(required=False, allow_null=True)
    stock_item = serializers.UUIDField()
    qty = Qty(min_value=Decimal("0.0001"))
    reason = serializers.ChoiceField(choices=Movement.Reason.choices)
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)


class WastageView(AppViewMixin, APIView):
    perms = {"read": VIEW, "write": (MANAGE, "inventory.wastage.record")}
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("location", str), OpenApiParameter("days", int)],
                   responses=MovementSerializer(many=True))
    def get(self, request):
        from datetime import timedelta

        from django.utils import timezone

        days = max(1, min(90, int(request.query_params.get("days", 7))))
        qs = Movement.objects.filter(kind=Movement.Kind.WASTAGE, at__gte=timezone.now() - timedelta(days=days))
        ids = _location_ids(request)
        if ids is not None:
            qs = qs.filter(location_id__in=ids)
        return Response(MovementSerializer(qs.select_related("stock_item", "location", "created_by__user")[:200],
                                           many=True).data)

    @extend_schema(request=WastageIn, responses=MovementSerializer)
    def post(self, request):
        ser = WastageIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        stock = StockItem.objects.filter(id=d["stock_item"]).first()
        if stock is None:
            raise ValidationError({"stock_item": "No such stock item."})
        m = services.record_wastage(_location(request, d.get("location")), stock, d["qty"], d["reason"], d["note"],
                                    request.membership)
        return Response(MovementSerializer(m).data, status=201)


# ---- counts ---------------------------------------------------------------------------------------------------------------

class CountLineIO(serializers.ModelSerializer):
    counted = Qty(allow_null=True)
    book = Qty(read_only=True, allow_null=True)
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    unit = serializers.CharField(source="stock_item.unit", read_only=True)
    group = serializers.CharField(source="stock_item.group", read_only=True)

    class Meta:
        model = CountLine
        fields = ["stock_item", "stock_item_name", "unit", "group", "counted", "book", "reason"]


class CountSerializer(serializers.ModelSerializer):
    lines = CountLineIO(many=True, read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    started_by_name = serializers.SerializerMethodField()
    counted_lines = serializers.SerializerMethodField()

    class Meta:
        model = StockCount
        fields = ["id", "location", "location_name", "status", "full", "note", "started_by_name", "created_at",
                  "finished_at", "counted_lines", "lines"]
        read_only_fields = ["id", "status", "full", "created_at", "finished_at"]

    def get_started_by_name(self, c) -> str:
        return c.started_by.user.name if c.started_by_id and c.started_by.user else ""

    def get_counted_lines(self, c) -> int:
        return sum(1 for ln in c.lines.all() if ln.counted is not None)


class StartCountIn(serializers.Serializer):
    location = serializers.UUIDField(required=False, allow_null=True)
    items = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)


class SaveCountIn(serializers.Serializer):
    lines = serializers.ListField(child=serializers.DictField())


class CountViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Counting stock: a full count or a spot check. What is counted is the truth."""

    perms = {"read": (VIEW, "inventory.count.do"), "create": (MANAGE, "inventory.count.do"),
             "save": (MANAGE, "inventory.count.do"),
             "finish": MANAGE, "cancel": MANAGE}
    pin_allowed = True
    serializer_class = CountSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return StockCount.all_objects.none()
        return scope_to_locations(self.request, StockCount.objects.select_related("location", "started_by__user")
                                  .prefetch_related("lines__stock_item"))

    @extend_schema(request=StartCountIn, responses=CountSerializer)
    def create(self, request):
        ser = StartCountIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = _location(request, d.get("location"))
        if StockCount.objects.filter(location=location, status=StockCount.Status.OPEN).exists():
            raise ValidationError({"detail": "A count is already open here. Finish or cancel it first."})
        count = services.start_count(location, request.membership, d["items"] or None, d["note"])
        return Response(CountSerializer(count).data, status=201)

    @extend_schema(request=SaveCountIn, responses=CountSerializer)
    @action(detail=True, methods=["post"])
    def save(self, request, pk=None):
        ser = SaveCountIn(data=request.data)
        ser.is_valid(raise_exception=True)
        entries = []
        for e in ser.validated_data["lines"]:
            f = CountLineIO(data={"counted": e.get("counted"), "reason": e.get("reason", "")}, partial=True)
            f.is_valid(raise_exception=True)
            entries.append({"stock_item": e.get("stock_item"), "counted": f.validated_data.get("counted"),
                            "reason": f.validated_data.get("reason", "")})
        services.save_count(self.get_object(), entries)
        return Response(CountSerializer(self.get_queryset().get(id=pk)).data)

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        with transaction.atomic():
            result = services.finish_count(self.get_object(), request.membership)
        return Response({**result, "count": CountSerializer(self.get_queryset().get(id=pk)).data})

    @extend_schema(request=None, responses=CountSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        count = self.get_object()
        if count.status != StockCount.Status.OPEN:
            raise ValidationError({"detail": "This count is finished."})
        count.status = StockCount.Status.CANCELLED
        count.save(update_fields=["status", "updated_at"])
        return Response(CountSerializer(count).data)


class OverviewView(AppViewMixin, APIView):
    """The stock screen's summary: out and low, value, wastage, price rises, suppliers owed, orders to place."""

    perms = {"read": VIEW}

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(services.stock_overview(_location_ids(request)))

