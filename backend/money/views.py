import csv
import io
from datetime import date

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location, scope_to_locations
from audit.services import record
from core.files import check_upload, signed_url
from core.idempotency import idempotent
from metering.credits import InsufficientCredits

from . import services
from .models import MAIN_CATEGORIES, Budget, Expense, ExpenseCategory, RecurringExpense


def _location_ids(request):
    allowed = getattr(request, "allowed_location_ids", None)
    if loc := query_location(request):
        if allowed is not None and loc not in {str(x) for x in allowed}:
            raise PermissionDenied("That location is not yours.")
        return [loc]
    return list(allowed) if allowed is not None else None


class ExpenseCategorySerializer(serializers.ModelSerializer):
    main_label = serializers.CharField(source="get_main_display", read_only=True)

    class Meta:
        model = ExpenseCategory
        fields = ["id", "main", "main_label", "name", "is_active"]
        read_only_fields = ["id"]


class ExpenseSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    main = serializers.CharField(source="category.main", read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    created_by_name = serializers.SerializerMethodField()
    receipt_url = serializers.SerializerMethodField()
    mine = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        fields = ["id", "location", "location_name", "category", "category_name", "main", "kind", "status", "spent_on",
                  "amount_paise", "gst_paise", "vendor", "vendor_gstin", "bill_number", "paid_by", "note",
                  "receipt_url", "created_by", "mine", "created_by_name", "created_at", "decided_at", "paid_back_at", "void_reason",
                  "recurring", "due_on", "source", "source_ref"]
        read_only_fields = ["id", "status", "created_at", "decided_at", "paid_back_at", "void_reason", "recurring",
                            "due_on", "created_by", "source", "source_ref"]

    def get_created_by_name(self, e) -> str:
        return e.created_by.user.name if e.created_by_id and e.created_by.user else ""

    def get_receipt_url(self, e) -> str:
        return signed_url(e.receipt)

    def get_mine(self, e) -> bool:
        membership = getattr(self.context.get("request"), "membership", None)
        return bool(membership and e.created_by_id == membership.id)


class DecideIn(serializers.Serializer):
    approve = serializers.BooleanField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class ExpenseVoidIn(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class ReceiptIn(serializers.Serializer):
    receipt = serializers.FileField()


class ExpenseViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                     viewsets.GenericViewSet):
    """Expenses, staff claims and petty cash. Never deleted; cancelled with a reason."""

    perms = {"list": ("money.expenses.view", "money.claims.submit"), "retrieve": ("money.expenses.view", "money.claims.submit"),
             "create": ("money.expenses.manage", "money.claims.submit"), "decide": "money.expenses.approve",
             "pay_back": "money.expenses.approve", "void": "money.expenses.approve",
             "receipt": ("money.expenses.manage", "money.claims.submit"), "read_receipt": ("money.expenses.manage",
                                                                                            "money.claims.submit"),
             "export": "money.expenses.view"}
    pin_allowed = True
    serializer_class = ExpenseSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Expense.all_objects.none()
        qs = scope_to_locations(self.request, Expense.objects.select_related("category", "location", "created_by__user"))
        if "money.expenses.view" not in self.request.perms:
            qs = qs.filter(created_by=self.request.membership)  # staff see their own claims
        p = self.request.query_params
        if s := p.get("status"):
            qs = qs.filter(status=s)
        if k := p.get("kind"):
            qs = qs.filter(kind=k)
        if m := p.get("month"):
            try:
                y, mo = (int(x) for x in m.split("-"))
                first, nxt = services.month_range(y, mo)
                qs = qs.filter(spent_on__gte=first, spent_on__lt=nxt)
            except ValueError:
                raise ValidationError({"month": "Use YYYY-MM."}) from None
        if loc := query_location(self.request):
            qs = qs.filter(location_id=loc)
        return qs

    @extend_schema(parameters=[
        OpenApiParameter("status", str, description="approved | pending (a claim waiting) | rejected | void"),
        OpenApiParameter("kind", str, description="bill | petty (cash from the drawer) | claim (staff paid)"),
        OpenApiParameter("month", str, description="YYYY-MM (every month if left out)"),
        OpenApiParameter("location", str, description="Outlet id (or 'this' when the person works at one outlet)")])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @idempotent
    def create(self, request, *args, **kwargs):
        ser = ExpenseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        if not location_in_scope(request, d["location"].id):
            raise PermissionDenied("That location is not yours.")
        with transaction.atomic():
            expense = services.create_expense(d, request.membership, request.perms)
        body = dict(ExpenseSerializer(expense, context={"request": request}).data)
        # Over its monthly budget now? Say so with the saved expense (the screen and the AI both show it).
        body["budget_warning"] = services.budget_warning(expense.category.main) if expense.category_id else ""
        return Response(body, status=201)

    @extend_schema(request=DecideIn, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        ser = DecideIn(data=request.data)
        ser.is_valid(raise_exception=True)
        e = services.decide(self.get_object(), ser.validated_data["approve"], request.membership, request.perms,
                            ser.validated_data["reason"])
        return Response(ExpenseSerializer(e, context={"request": request}).data)

    @extend_schema(request=None, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"], url_path="pay-back")
    @idempotent
    def pay_back(self, request, pk=None):
        return Response(ExpenseSerializer(services.pay_back(self.get_object(), request.membership, request.perms),
                                          context={"request": request}).data)

    @extend_schema(request=ExpenseVoidIn, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        ser = ExpenseVoidIn(data=request.data)
        ser.is_valid(raise_exception=True)
        e = services.void(self.get_object(), ser.validated_data["reason"], request.membership, request.perms)
        return Response(ExpenseSerializer(e, context={"request": request}).data)

    @extend_schema(request={"multipart/form-data": ReceiptIn}, responses=ExpenseSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def receipt(self, request, pk=None):
        expense = self.get_object()
        f = request.data.get("receipt")
        check_upload(f, "receipt")
        expense.receipt.save(f"{expense.id}-{f.name}"[-80:], f, save=True)
        return Response(ExpenseSerializer(expense, context={"request": request}).data)

    @extend_schema(request={"multipart/form-data": ReceiptIn}, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="read-receipt", parser_classes=[MultiPartParser, JSONParser])
    def read_receipt(self, request):
        """AI reads a receipt photo and returns a filled-in expense to check. Nothing is saved."""
        from ai.llm import AIUnavailable

        f = request.data.get("receipt")
        if f is None or f.size > 5_000_000 or f.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise ValidationError({"receipt": "Use a JPEG, PNG or WEBP photo under 5 MB."})
        try:
            draft = services.read_receipt(f.read(), f.content_type)
        except InsufficientCredits:
            return Response({"detail": "You're out of credits.", "code": "no_credits"}, status=402)
        except AIUnavailable:
            return Response({"detail": "The AI can't be reached right now.", "code": "ai_unavailable"}, status=503)
        category = ExpenseCategory.objects.filter(main=draft["main_category"], is_active=True).first()
        draft["category"] = str(category.id) if category else None
        return Response(draft)

    @extend_schema(parameters=[OpenApiParameter("month", str)], responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=False, methods=["get"])
    def export(self, request):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Date", "Location", "Group", "Category", "Vendor", "Vendor GSTIN", "Bill no.", "Paid by", "Kind",
                    "Status", "Total (Rs)", "GST (Rs)", "Note"])
        for e in self.get_queryset().exclude(status=Expense.Status.VOID):
            w.writerow([e.spent_on, e.location.name, e.category.get_main_display(), e.category.name, e.vendor,
                        e.vendor_gstin, e.bill_number, e.paid_by, e.kind, e.status, f"{e.amount_paise / 100:.2f}",
                        f"{e.gst_paise / 100:.2f}", e.note])
        resp = HttpResponse(buf.getvalue(), content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="expenses-{request.query_params.get("month", "all")}.csv"'
        return resp


class CategoryViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                      viewsets.GenericViewSet):
    perms = {"read": ("money.expenses.view", "money.claims.submit"), "write": "money.expenses.manage"}
    pin_allowed = True
    serializer_class = ExpenseCategorySerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ExpenseCategory.all_objects.none()
        return ExpenseCategory.objects.all()


class RecurringSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecurringExpense
        fields = ["id", "name", "location", "category", "amount_paise", "frequency", "starts_on", "vendor", "is_active"]
        read_only_fields = ["id"]


class PayRecurringIn(serializers.Serializer):
    due_on = serializers.DateField()
    paid_by = serializers.ChoiceField(choices=Expense.PaidBy.choices, default="upi")


class RecurringViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                       viewsets.GenericViewSet):
    """Rent, electricity, salaries, subscriptions: bills that come back every week, month, quarter or year."""

    perms = {"read": "money.expenses.view", "write": "money.expenses.manage", "status": "money.expenses.view",
             "pay": "money.expenses.manage"}
    serializer_class = RecurringSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return RecurringExpense.all_objects.none()
        return scope_to_locations(self.request, RecurringExpense.objects.all())

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def status(self, request):
        return Response(services.recurring_status(location_ids=_location_ids(request)))

    @extend_schema(request=PayRecurringIn, responses={201: ExpenseSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def pay(self, request, pk=None):
        ser = PayRecurringIn(data=request.data)
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            e = services.pay_recurring(self.get_object(), ser.validated_data["due_on"], request.membership,
                                       request.perms, ser.validated_data["paid_by"])
        return Response(ExpenseSerializer(e, context={"request": request}).data, status=201)


class BudgetIn(serializers.Serializer):
    main = serializers.ChoiceField(choices=MAIN_CATEGORIES)
    amount_paise = serializers.IntegerField(min_value=0)


class BudgetsView(AppViewMixin, APIView):
    perms = {"read": "money.expenses.view", "write": "money.expenses.manage"}

    @extend_schema(responses=BudgetIn(many=True))
    def get(self, request):
        return Response([{"main": b.main, "amount_paise": b.amount_paise}
                         for b in Budget.objects.filter(location__isnull=True)])

    @extend_schema(request=BudgetIn, responses=BudgetIn(many=True))
    def put(self, request):
        ser = BudgetIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if d["amount_paise"] == 0:
            Budget.objects.filter(main=d["main"], location__isnull=True).delete()
        else:
            Budget.objects.update_or_create(main=d["main"], location=None, defaults={"amount_paise": d["amount_paise"]})
        record("money.budget_set", summary=f"Monthly budget for {d['main']}: ₹{d['amount_paise'] / 100:,.0f}")
        return self.get(request)


class ProfitView(AppViewMixin, APIView):
    """The monthly profit and loss, and a statement of several months."""

    perms = {"read": "money.profit.view"}

    @extend_schema(parameters=[OpenApiParameter("month", str, description="YYYY-MM"),
                               OpenApiParameter("months", int, description="How many months up to `month`"),
                               OpenApiParameter("location", str)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        today = timezone.localdate()
        raw = request.query_params.get("month") or f"{today:%Y-%m}"
        try:
            year, month = (int(x) for x in raw.split("-"))
            date(year, month, 1)
        except ValueError:
            raise ValidationError({"month": "Use YYYY-MM."}) from None
        count = max(1, min(12, int(request.query_params.get("months", 1))))
        locs = _location_ids(request)
        months = []
        y, m = year, month
        for _ in range(count):
            months.append(services.profit_and_loss(y, m, locs))
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        return Response({"months": list(reversed(months))})


class BillIn(serializers.Serializer):
    file = serializers.FileField()


class ReadBillView(AppViewMixin, APIView):
    """Upload any bill: the AI says whether it's a stock purchase or an expense and drafts it. Nothing is saved."""

    perms = {"write": ("money.expenses.manage", "inventory.stock.manage")}
    parser_classes = [MultiPartParser]

    @extend_schema(request={"multipart/form-data": BillIn}, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from ai.llm import AIUnavailable

        from . import bills

        f = request.data.get("file")
        kinds = (*bills.IMAGE_TYPES, "application/pdf")
        if f is None or f.size > 8_000_000 or f.content_type not in kinds:
            raise ValidationError({"file": "Use a photo (JPEG, PNG, WEBP) or a PDF under 8 MB."})
        try:
            draft = bills.read(f.read(), f.content_type)
        except InsufficientCredits:
            return Response({"detail": "You're out of credits.", "code": "no_credits"}, status=402)
        except AIUnavailable:
            return Response({"detail": "The AI can't be reached right now.", "code": "ai_unavailable"}, status=503)
        # Say where it can go for this person.
        draft["can_save"] = ("inventory.stock.manage" in request.perms if draft["kind"] == "stock_purchase"
                             else "money.expenses.manage" in request.perms)
        return Response(draft)


class CaPackView(AppViewMixin, APIView):
    """For your CA: GST return figures (GSTR-1, GSTR-3B), registers, cash book, dues and profit for a month or a
    quarter. ?download=1 returns the ZIP of spreadsheets to send."""

    perms = {"read": ("reports.data.export", "money.profit.view")}

    @extend_schema(parameters=[OpenApiParameter("month", str, description="YYYY-MM"),
                               OpenApiParameter("quarter", str, description="YYYY-Q1..Q4 (financial year)"),
                               OpenApiParameter("location", str),
                               OpenApiParameter("download", bool)],
                   responses={200: OpenApiTypes.OBJECT, (200, "application/zip"): OpenApiTypes.BINARY})
    def get(self, request):
        from django.http import HttpResponse

        from . import ca

        try:
            start, end, label = ca.period(request.query_params.get("month", ""), request.query_params.get("quarter", ""))
        except (ValueError, KeyError):
            raise ValidationError({"detail": "Use month=YYYY-MM or quarter=YYYY-Q1..Q4."}) from None
        ids = _location_ids(request)
        if request.query_params.get("download") in ("1", "true"):
            data = ca.zip_pack(start, end, label, request.tenant.name, ids)
            resp = HttpResponse(data, content_type="application/zip")
            safe = "".join(ch if ch.isalnum() else "-" for ch in f"{request.tenant.name}-{label}").strip("-")
            resp["Content-Disposition"] = f'attachment; filename="{safe}-accounts-pack.zip"'
            from audit.services import record

            record("reports.ca_pack_downloaded", summary=f"Accounts pack for {label} downloaded")
            return resp
        return Response({"label": label, **ca.public(ca.build(start, end, ids, label))})
