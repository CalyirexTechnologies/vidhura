from django.db.models import F, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.response import Response

from access.api import AppViewMixin
from audit.services import record
from core.idempotency import idempotent
from core.validators import mask_phone, normalize_phone
from messaging.serializers import (
    CustomerMessageSerializer,
    MessagePreviewSerializer,
    SendMessageSerializer,
    SendResultSerializer,
)
from tenancy.models import Location

from . import services
from .models import Customer, CustomerPhone, CustomerService, KhataEntry

_LOOSE = (("th", "t"), ("sh", "s"), ("dh", "d"), ("bh", "b"), ("kh", "k"), ("gh", "g"), ("ph", "f"), ("jh", "j"),
          ("ch", "c"), ("aa", "a"), ("ee", "i"), ("oo", "u"), ("w", "v"), ("z", "j"), ("y", "i"))


def _loose(name: str) -> str:
    """A spelling-tolerant form of a name: "Preetha" and "Preeta" both become "prita"."""
    s = "".join(ch for ch in (name or "").lower() if ch.isalpha())
    for a, b in _LOOSE:
        s = s.replace(a, b)
    return "".join(ch for i, ch in enumerate(s) if i == 0 or ch != s[i - 1])  # double letters count once


class Duplicate(APIException):
    """The customer is already saved: says who, and gives their record, instead of adding them twice."""

    status_code = 409
    default_code = "duplicate"

    def __init__(self, customer: Customer, what: str):
        super().__init__({"detail": services.duplicate_words(customer, what),
                          "existing": {"id": str(customer.id), "name": customer.name, "phone": customer.phone}})


class PhoneInSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    label = serializers.ChoiceField(choices=CustomerPhone.Label.choices, required=False,
                                    help_text="mobile, whatsapp, home, work or other")


class PhoneOutSerializer(serializers.Serializer):
    phone = serializers.CharField()
    label = serializers.CharField(help_text="main for the main number")
    primary = serializers.BooleanField()
    position = serializers.IntegerField(help_text="1 = the first (main) number, 2 = the second...")


class ServiceLinkSerializer(serializers.ModelSerializer):
    item = serializers.UUIDField(source="item_id", read_only=True)
    name = serializers.CharField(source="item.name", read_only=True)
    kind = serializers.CharField(source="item.kind", read_only=True)

    class Meta:
        model = CustomerService
        fields = ["id", "item", "name", "kind", "source", "times", "last_used_at", "note", "created_at"]
        read_only_fields = fields


class CustomerSerializer(serializers.ModelSerializer):
    all_phones = serializers.SerializerMethodField()
    phones = serializers.SerializerMethodField()
    services = serializers.SerializerMethodField()
    ready_for = serializers.SerializerMethodField()
    home_location_name = serializers.CharField(source="home_location.name", read_only=True, default="")
    segment = serializers.SerializerMethodField()
    flags = serializers.SerializerMethodField()
    udhaar_paise = serializers.SerializerMethodField()
    udhaar = serializers.SerializerMethodField()
    loyalty_points = serializers.SerializerMethodField()
    other_phones = serializers.ListField(
        child=PhoneInSerializer(), write_only=True, required=False, max_length=5,
        help_text="More numbers after the main one, e.g. [{phone: 9123456780}]. A change replaces them all")
    location = serializers.UUIDField(write_only=True, required=False, allow_null=True,
                                     help_text="The outlet the customer belongs to (this outlet if left out)")

    class Meta:
        model = Customer
        fields = ["id", "phone", "name", "email", "all_phones", "phones", "services", "ready_for", "source", "home_location",
                  "home_location_name", "birthday_day", "birthday_month", "marketing_opt_in", "consent_source",
                  "notes", "credit_limit_paise", "visits", "spend_paise", "first_visit_at", "last_visit_at",
                  "segment", "flags", "udhaar_paise", "udhaar", "loyalty_points", "other_phones", "location"]
        read_only_fields = ["id", "consent_source", "visits", "spend_paise", "first_visit_at", "last_visit_at",
                            "source", "home_location"]

    def _contact(self) -> bool:
        request = self.context.get("request")
        return bool(request and "customers.contact.view" in getattr(request, "perms", ()))

    def to_representation(self, customer):
        data = super().to_representation(customer)
        if not self._contact():
            data["phone"] = mask_phone(customer.phone)
        return data

    def get_all_phones(self, c) -> list[str]:
        """Every number in order: the first (main) number, then the second..."""
        return [n["phone"] for n in self.get_phones(c)]

    @extend_schema_field(PhoneOutSerializer(many=True))
    def get_phones(self, c) -> list[dict]:
        out = services.numbers(c)
        if not self._contact():
            out = [{**n, "phone": mask_phone(n["phone"])} for n in out]
        return out

    @extend_schema_field(ServiceLinkSerializer(many=True))
    def get_services(self, c) -> list[dict]:
        return ServiceLinkSerializer(c.service_links.all(), many=True).data

    def get_ready_for(self, c) -> list[str]:
        """billing, udhaar, whatsapp, email, loyalty, offers: what the customer can be used for now."""
        return services.ready_for(c)

    def validate_other_phones(self, value):
        out = []
        for row in value:
            try:
                out.append((normalize_phone(row["phone"]), row.get("label") or "mobile"))
            except Exception as exc:  # noqa: BLE001
                raise serializers.ValidationError(f"{row['phone']} isn't a valid phone number.") from exc
        return out

    def validate_email(self, value):
        return (value or "").strip().lower()

    def validate_location(self, value):
        if value is None:
            return None
        outlet = Location.objects.filter(id=value, is_active=True).first()
        if outlet is None:
            raise serializers.ValidationError("That outlet isn't in this business.")
        return outlet

    def get_segment(self, c) -> str:
        return services.segment(c)

    def get_flags(self, c) -> list[str]:
        return services.flags(c)

    def get_udhaar_paise(self, c) -> int:
        return c.khata_balance_paise

    def get_loyalty_points(self, c) -> int:
        from loyalty.services import balance

        return balance(c)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_udhaar(self, c) -> dict:
        """Balance, owed since, days owed, credit limit and what's left, over the limit or not."""
        return services.khata_status(c)

    def validate_phone(self, value):
        try:
            return normalize_phone(value)
        except Exception as exc:  # noqa: BLE001
            raise serializers.ValidationError("Enter a valid phone number.") from exc


class KhataEntrySerializer(serializers.ModelSerializer):
    bill_number = serializers.CharField(source="order.bill_number", read_only=True, default="")

    class Meta:
        model = KhataEntry
        fields = ["id", "kind", "amount_paise", "method", "note", "bill_number", "created_at"]


class CustomerDetailSerializer(CustomerSerializer):
    messages = serializers.SerializerMethodField()
    khata = serializers.SerializerMethodField()
    recent_bills = serializers.SerializerMethodField()

    class Meta(CustomerSerializer.Meta):
        fields = [*CustomerSerializer.Meta.fields, "messages", "khata", "recent_bills"]

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_messages(self, c) -> list[dict]:
        """The latest messages sent to this customer and what happened to each."""
        from messaging.serializers import CustomerMessageSerializer

        if not self._contact():
            return []
        return CustomerMessageSerializer(c.messages.select_related("customer", "sent_by__user")[:20], many=True,
                                         context=self.context).data

    def get_khata(self, c) -> list[dict]:
        return KhataEntrySerializer(c.khata_entries.select_related("order").order_by("-created_at")[:50], many=True).data

    def get_recent_bills(self, c) -> list[dict]:
        from sales.models import Order

        orders = Order.objects.filter(customer=c).exclude(status=Order.Status.OPEN).order_by("-created_at")[:20]
        return [{"id": str(o.id), "bill_number": o.bill_number, "status": o.status, "total_paise": o.total_paise,
                 "paid_at": o.paid_at} for o in orders]


class WriteOffSerializer(serializers.Serializer):
    amount_paise = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=200)


class CollectSerializer(serializers.Serializer):
    amount_paise = serializers.IntegerField(min_value=1)
    method = serializers.ChoiceField(choices=["cash", "upi", "card"])
    note = serializers.CharField(required=False, allow_blank=True, default="")


class LookupSerializer(serializers.Serializer):
    phone = serializers.CharField()


class AddPhoneSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    label = serializers.ChoiceField(choices=CustomerPhone.Label.choices, required=False)
    primary = serializers.BooleanField(required=False, help_text="Make it the main number")


class RemovePhoneSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)


class LinkServiceSerializer(serializers.Serializer):
    item = serializers.UUIDField(help_text="The service or plan (find it with read catalog_items_list)")
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class UnlinkServiceSerializer(serializers.Serializer):
    item = serializers.UUIDField()


class CustomerViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                      mixins.UpdateModelMixin, viewsets.GenericViewSet):
    perms = {"read": "customers.records.view", "write": "customers.records.manage",
             "lookup": ("customers.records.view", "sales.checkout.use"), "collect": "payments.entries.record",
             "write_off": "customers.khata.writeoff",
             # Messages need the full number: only people who may see customers' contact details send them.
             "message_preview": "customers.contact.view", "send_message": "customers.contact.view",
             "messages": "customers.contact.view"}
    pin_allowed = True  # the counter looks customers up while billing
    serializer_class = CustomerSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Customer.all_objects.none()
        qs = Customer.objects.select_related("home_location").prefetch_related("other_phones", "service_links__item")
        if q := self.request.query_params.get("q", "").strip():
            # By name, email or any of their numbers ("98765", "+91 98765 43210", "43210").
            digits = "".join(ch for ch in q if ch.isdigit())
            match = Q(name__icontains=q) | Q(email__icontains=q)
            if len(digits) >= 4:
                tail = digits[-10:]
                match |= Q(phone__contains=tail) | Q(id__in=CustomerPhone.objects.filter(
                    phone__contains=tail).values("customer_id"))
            found = qs.filter(match)
            if not found.exists() and len(digits) < 4:
                # Spoken or typed spellings of Indian names vary ("Preeta" for "Preetha", "Vijaya"/"Vijayaa"):
                # compare loosened names before saying nobody matches.
                want = _loose(q)
                ids = [c_id for c_id, name in Customer.objects.values_list("id", "name") if want and want in _loose(name)]
                found = qs.filter(id__in=ids)
            qs = found
        # Most recent visit first; people who have never visited go last, not first (Postgres puts NULLs first).
        return qs.order_by(F("last_visit_at").desc(nulls_last=True), "name")

    def get_serializer_class(self):
        return CustomerDetailSerializer if self.action == "retrieve" else CustomerSerializer

    @extend_schema(parameters=[
        OpenApiParameter("q", str, description="A name, email or phone number (or its last digits)"),
        OpenApiParameter("segment", str, description="new | regular | occasional | slipping | lapsed | prospect | "
                                                     "big_spender | birthday_week")])
    def list(self, request, *args, **kwargs):
        wanted = request.query_params.get("segment")
        qs = self.get_queryset()
        if wanted:
            today = timezone.localdate()
            ids = [c.id for c in qs if services.segment(c, today) == wanted or wanted in services.flags(c, today)]
            qs = qs.filter(id__in=ids)
        page = self.paginate_queryset(qs)
        ser = self.get_serializer(page if page is not None else qs, many=True)
        return self.get_paginated_response(ser.data) if page is not None else Response(ser.data)

    def _outlet(self, given):
        """The outlet a new customer belongs to: the one given, else the person's (or the business's) only outlet."""
        if given is not None:
            return given
        outlets = Location.objects.filter(is_active=True)
        membership = getattr(self.request, "membership", None)
        if membership is not None and not membership.all_locations:
            outlets = outlets.filter(id__in=membership.location_ids())
        ids = list(outlets.values_list("id", flat=True)[:2])
        return outlets.get(id=ids[0]) if len(ids) == 1 else None

    def perform_create(self, serializer):
        d = serializer.validated_data
        others = d.pop("other_phones", None) or []
        outlet = self._outlet(d.pop("location", None))
        dupe = services.duplicate_of(phones=[d["phone"], *[p for p, _ in others]], email=d.get("email", ""))
        if dupe:
            raise Duplicate(*dupe)
        # Vidhura's confirmed actions carry an "ai-" request id: the customer was added by voice or chat.
        by_vidhura = (self.request.headers.get("Idempotency-Key") or "").startswith("ai-")
        customer = serializer.save(source=Customer.Source.VIDHURA if by_vidhura else Customer.Source.MANUAL,
                                   home_location=outlet, created_by=getattr(self.request, "membership", None))
        if others:
            services.set_numbers(customer, customer.phone, others)
        record("customer.created", entity=customer, summary=f"Customer added: {customer.name or 'unnamed'}"
               + (f" at {outlet.name}" if outlet else ""))

    def perform_update(self, serializer):
        d = serializer.validated_data
        customer = serializer.instance
        others = d.pop("other_phones", None)
        main = d.pop("phone", None)
        outlet = d.pop("location", None)
        if outlet is not None:
            d["home_location"] = outlet
        email = d.get("email")
        if email:
            dupe = services.duplicate_of(phones=[], email=email, exclude=customer)
            if dupe:
                raise Duplicate(*dupe)
        if main is not None or others is not None:
            current = [(p.phone, p.label) for p in customer.other_phones.all()]
            try:
                services.set_numbers(customer, main or customer.phone, current if others is None else others)
            except ValidationError as exc:
                found = services.duplicate_of(phones=[main or customer.phone, *[p for p, _ in (others or [])]],
                                              exclude=customer)
                if found:
                    raise Duplicate(*found) from exc
                raise
        before = serializer.instance.marketing_opt_in
        customer = serializer.save()
        if customer.marketing_opt_in != before:
            customer.consent_source = Customer.ConsentSource.COUNTER
            customer.consent_at = timezone.now()
            customer.save(update_fields=["consent_source", "consent_at", "updated_at"])
            record("customer.consent_changed", entity=customer,
                   summary=f"Marketing consent {'given' if customer.marketing_opt_in else 'withdrawn'}")

    @extend_schema(request=LookupSerializer, responses=CustomerSerializer)
    @action(detail=False, methods=["post"])
    def lookup(self, request):
        """'Welcome back': find a customer by phone at the counter."""
        ser = LookupSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        customer = services.by_phone(ser.validated_data["phone"])  # any of their numbers
        if customer is None:
            raise NotFound("No customer with that number.")
        return Response(CustomerSerializer(customer, context={"request": request}).data)

    @extend_schema(request=CollectSerializer, responses=CustomerSerializer)
    @action(detail=True, methods=["post"])
    @idempotent
    def collect(self, request, pk=None):
        customer = self.get_object()
        ser = CollectSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        services.khata_collect(customer, d["amount_paise"], d["method"], by=request.membership, note=d["note"])
        return Response(CustomerSerializer(customer, context={"request": request}).data)

    @extend_schema(request=WriteOffSerializer, responses=CustomerSerializer)
    @action(detail=True, methods=["post"], url_path="write-off")
    @idempotent
    def write_off(self, request, pk=None):
        customer = self.get_object()
        ser = WriteOffSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        services.khata_write_off(customer, ser.validated_data["amount_paise"], ser.validated_data["reason"],
                                 by=request.membership)
        return Response(CustomerSerializer(customer, context={"request": request}).data)

    # ---- numbers, services, messages -------------------------------------------------------------------------------

    def _detail(self, customer):
        customer = self.get_queryset().get(id=customer.id)
        return Response(CustomerDetailSerializer(customer, context={"request": self.request}).data)

    @extend_schema(request=AddPhoneSerializer, responses=CustomerDetailSerializer)
    @action(detail=True, methods=["post"], url_path="add-phone")
    def add_phone(self, request, pk=None):
        """Give a customer another number (or a new main number). A number another customer has is refused."""
        customer = self.get_object()
        ser = AddPhoneSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        try:
            e164 = normalize_phone(d["phone"])
        except Exception as exc:  # noqa: BLE001
            raise ValidationError({"phone": "Enter a valid phone number."}) from exc
        dupe = services.duplicate_of(phones=[e164], exclude=customer)
        if dupe:
            raise Duplicate(*dupe)
        services.add_number(customer, e164, d.get("label") or "mobile", primary=bool(d.get("primary")))
        record("customer.phone_added", entity=customer,
               summary=f"Number added for {customer.name or customer.phone}: {mask_phone(e164)}")
        return self._detail(customer)

    @extend_schema(request=RemovePhoneSerializer, responses=CustomerDetailSerializer)
    @action(detail=True, methods=["post"], url_path="remove-phone")
    def remove_phone(self, request, pk=None):
        """Take one of a customer's numbers off (the next one becomes the main number if it was the main one)."""
        customer = self.get_object()
        ser = RemovePhoneSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        services.remove_number(customer, ser.validated_data["phone"])
        record("customer.phone_removed", entity=customer, summary=f"A number removed for {customer.name or 'a customer'}")
        return self._detail(customer)

    @extend_schema(request=LinkServiceSerializer, responses=CustomerDetailSerializer)
    @action(detail=True, methods=["post"], url_path="link-service")
    def link_service(self, request, pk=None):
        """Link a customer to one of the business's services or plans (a membership, a package, a regular service)."""
        from catalog.models import Item

        customer = self.get_object()
        ser = LinkServiceSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        item = Item.objects.filter(id=ser.validated_data["item"], is_active=True).first()
        if item is None:
            raise ValidationError({"item": "That service isn't on your menu or price list."})
        by_vidhura = (request.headers.get("Idempotency-Key") or "").startswith("ai-")
        services.link_service(customer, item, source=CustomerService.Source.VIDHURA if by_vidhura else
                              CustomerService.Source.MANUAL, location=customer.home_location,
                              note=ser.validated_data.get("note", ""))
        return self._detail(customer)

    @extend_schema(request=UnlinkServiceSerializer, responses=CustomerDetailSerializer)
    @action(detail=True, methods=["post"], url_path="unlink-service")
    def unlink_service(self, request, pk=None):
        customer = self.get_object()
        ser = UnlinkServiceSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        link = customer.service_links.select_related("item").filter(item_id=ser.validated_data["item"]).first()
        if link is None:
            raise ValidationError({"item": "That service isn't linked to this customer."})
        record("customer.service_unlinked", entity=customer,
               summary=f"{customer.name or customer.phone} unlinked from {link.item.name}")
        link.delete()
        return self._detail(customer)

    @extend_schema(
        parameters=[
            OpenApiParameter("channel", str, required=True, enum=["whatsapp", "email"]),
            OpenApiParameter("to", str, description="The number (or 1, 2 for the first or second number) or email; "
                                                    "left out with several numbers, the preview asks which"),
            OpenApiParameter("template", str, description="A template's id or name, e.g. payment reminder"),
            OpenApiParameter("text", str, description="The person's own words instead of a template"),
            OpenApiParameter("subject", str, description="Email subject (the template's if left out)"),
            OpenApiParameter("bill", str, description="Attach a bill: last, a bill's id or number, or none"),
            OpenApiParameter("purpose", str, enum=["transactional", "promotional"],
                             description="For your own words: promotional for an offer"),
        ],
        responses=MessagePreviewSerializer)
    @action(detail=True, methods=["get"], url_path="message-preview")
    def message_preview(self, request, pk=None):
        """See a WhatsApp or email message to this customer exactly as it would go (template filled in, which number,
        the bill attached) and anything that would stop it. Sends nothing."""
        from messaging.compose import compose

        customer = self.get_object()
        q = request.query_params
        return Response(compose(customer, channel=q.get("channel", ""), to=q.get("to", ""), template=q.get("template"),
                                text=q.get("text"), subject=q.get("subject"), bill=q.get("bill"),
                                purpose=q.get("purpose", "")))

    @extend_schema(request=SendMessageSerializer, responses=SendResultSerializer)
    @action(detail=True, methods=["post"], url_path="send-message")
    @idempotent
    def send_message(self, request, pk=None):
        """Send a WhatsApp or email message to this customer, exactly as previewed, to exactly that number or email.
        `sent` is false when it was held back or failed, with the reason in `error`."""
        from messaging import outbox

        customer = self.get_object()
        ser = SendMessageSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if d.get("allow_unlisted"):
            outbox.check_override(request.membership)
        msg = outbox.send(customer, channel=d["channel"], to=d["to"], template=d.get("template") or None,
                          text=d.get("text") or None, subject=d.get("subject") or None, bill=d.get("bill") or None,
                          purpose=d.get("purpose", ""), fingerprint=d.get("fingerprint", ""),
                          membership=request.membership, allow_unlisted=d.get("allow_unlisted", False))
        return Response(SendResultSerializer(msg, context={"request": request}).data)

    @extend_schema(responses=CustomerMessageSerializer(many=True))
    @action(detail=True, methods=["get"])
    def messages(self, request, pk=None):
        """This customer's messages, newest first, and whether each was delivered (WhatsApp ticks are checked again)."""
        from messaging import outbox

        customer = self.get_object()
        rows = list(customer.messages.select_related("customer", "sent_by__user")[:30])
        for m in rows[:5]:
            outbox.refresh(m)
        return Response(CustomerMessageSerializer(rows, many=True, context={"request": request}).data)

