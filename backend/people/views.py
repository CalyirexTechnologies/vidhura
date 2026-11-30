import uuid
from datetime import date

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, scope_to_locations
from audit.services import record
from tenancy.models import Location

from . import services
from .models import ClockEvent, LeaveRequest, LeaveType, Shift


def _day(request) -> date:
    raw = request.query_params.get("date")
    try:
        return date.fromisoformat(raw) if raw else timezone.localdate()
    except ValueError:
        raise ValidationError({"date": "Use YYYY-MM-DD."}) from None


def _location_ids(request):
    allowed = getattr(request, "allowed_location_ids", None)
    return list(allowed) if allowed is not None else None


class ClockIn(serializers.Serializer):
    location = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=ClockEvent.Kind.choices)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
    selfie = serializers.CharField(required=False, allow_blank=True, default="")
    note = serializers.CharField(required=False, allow_blank=True, default="")


class ClockOut(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name", read_only=True)

    class Meta:
        model = ClockEvent
        fields = ["id", "kind", "at", "source", "location", "location_name", "distance_m"]


class MeOut(serializers.Serializer):
    clocked_in = serializers.BooleanField()
    since = serializers.DateTimeField(allow_null=True)
    today = ClockOut(many=True)
    shift_today = serializers.DictField(allow_null=True)
    month = serializers.DictField()


class BoardRow(serializers.Serializer):
    member_id = serializers.CharField()
    name = serializers.CharField()
    role = serializers.CharField()
    shift = serializers.DictField(allow_null=True)
    location = serializers.CharField(allow_null=True)
    first_in = serializers.CharField(allow_null=True)
    last_out = serializers.CharField(allow_null=True)
    clocked_in = serializers.BooleanField()
    minutes_worked = serializers.IntegerField()
    status = serializers.CharField()
    late_minutes = serializers.IntegerField()
    selfie = serializers.BooleanField()


class ClockView(AppViewMixin, APIView):
    """Clock in or out: from your own phone (inside the geofence, with a selfie) or at the counter with your PIN."""

    perms = {"write": "people.attendance.clock", "read": "people.attendance.clock"}
    pin_allowed = True

    @extend_schema(responses=MeOut)
    def get(self, request):
        m = request.membership
        today = timezone.localdate()
        start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()))
        events = list(ClockEvent.objects.filter(membership=m, at__gte=start).select_related("location"))
        last = events[-1] if events else None
        shift = Shift.objects.filter(membership=m, day=today).first()
        return Response({
            "clocked_in": bool(last and last.kind == ClockEvent.Kind.IN),
            "since": last.at if last and last.kind == ClockEvent.Kind.IN else None,
            "today": ClockOut(events, many=True).data,
            "shift_today": {"start": shift.start.strftime("%H:%M"), "end": shift.end.strftime("%H:%M"),
                            "location": shift.location.name} if shift else None,
            "month": services.month_summary(m, today.year, today.month),
        })

    @extend_schema(request=ClockIn, responses=ClockOut)
    def post(self, request):
        ser = ClockIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = Location.objects.filter(id=d["location"], is_active=True).first()
        if location is None or not location_in_scope(request, location.id):
            raise PermissionDenied("That location is not yours.")
        source = ClockEvent.Source.COUNTER if request.session_scope == "pin" else ClockEvent.Source.PHONE
        event = services.clock(request.membership, location, d["kind"], source=source, latitude=d.get("latitude"),
                               longitude=d.get("longitude"), selfie=d["selfie"], note=d["note"])
        return Response(ClockOut(event).data, status=201)


class BoardView(AppViewMixin, APIView):
    """Who is in, late, not in yet or on leave, for a day."""

    perms = {"read": "people.attendance.view"}

    @extend_schema(parameters=[OpenApiParameter("date", str, description="The day, YYYY-MM-DD (today if left out)")],
                   responses=BoardRow(many=True))
    def get(self, request):
        return Response(services.day_board(_day(request), _location_ids(request)))


class ShiftSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    class Meta:
        model = Shift
        fields = ["id", "membership", "name", "location", "day", "start", "end", "note"]
        read_only_fields = ["id"]

    def get_name(self, s) -> str:
        return (s.membership.user.name if s.membership.user_id else "") or s.membership.title

    def validate(self, attrs):
        if attrs.get("end") and attrs.get("start") and attrs["end"] <= attrs["start"]:
            raise serializers.ValidationError({"end": "The shift must end after it starts."})
        return attrs


class ShiftViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                   mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """The rota. Everyone with a shift can see the week; managers plan it."""

    perms = {"read": ("people.shifts.view", "people.shifts.manage"), "write": "people.shifts.manage"}
    pin_allowed = True
    serializer_class = ShiftSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Shift.all_objects.none()
        qs = scope_to_locations(self.request, Shift.objects.select_related("membership__user"))
        if self.action != "list":
            return qs  # editing or deleting a shift works in any week
        start = _day(self.request) if self.request.query_params.get("date") else timezone.localdate()
        start = start - timezone.timedelta(days=start.weekday())
        qs = qs.filter(day__gte=start, day__lt=start + timezone.timedelta(days=7))
        if who := self.request.query_params.get("membership"):
            try:
                qs = qs.filter(membership_id=uuid.UUID(str(who)))
            except ValueError:
                raise ValidationError({"membership": "Give the team member's id (from the list of members)."}) from None
        return qs

    @extend_schema(parameters=[
        OpenApiParameter("date", str, description="Any day YYYY-MM-DD: shows that day's week, Mon-Sun (this week if "
                                                  "left out)"),
        OpenApiParameter("membership", str, description="Only this team member's shifts (their id)")])
    def list(self, request, *args, **kwargs):
        """The rota: every shift in one week (Monday to Sunday), with who, the outlet, the day and the times."""
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        if not location_in_scope(self.request, serializer.validated_data["location"].id):
            raise PermissionDenied("That location is not yours.")
        shift = serializer.save()
        record("shift.planned", entity=shift, summary=f"Shift planned for {shift.day}")


def _leave_for(request, member_id):
    """Who a leave request is for: the person asking, or someone on their team when they may approve leave."""
    from tenancy.models import Membership

    if not member_id or str(member_id) == str(request.membership.id):
        return request.membership
    if "people.leave.approve" not in request.perms:
        raise PermissionDenied("You can ask for leave only for yourself.")
    who = Membership.objects.filter(id=member_id, status=Membership.Status.ACTIVE).first()
    if who is None:
        raise ValidationError({"membership": "That person isn't on the team."})
    allowed = getattr(request, "allowed_location_ids", None)
    if allowed is not None and not who.all_locations and not set(who.location_ids()) & set(allowed):
        raise PermissionDenied("That person doesn't work at your outlets.")
    return who


class LeaveTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveType
        fields = ["id", "name", "days_per_year", "paid", "is_active"]


class LeaveRequestSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    leave_type_name = serializers.CharField(source="leave_type.name", read_only=True)
    days = serializers.FloatField(read_only=True)

    class Meta:
        model = LeaveRequest
        fields = ["id", "membership", "name", "leave_type", "leave_type_name", "start_date", "end_date", "half_day",
                  "days", "reason", "status", "decided_at", "created_at"]
        read_only_fields = ["id", "membership", "status", "decided_at", "created_at"]

    def get_name(self, r) -> str:
        return (r.membership.user.name if r.membership.user_id else "") or r.membership.title


class LeaveRequestIn(LeaveRequestSerializer):
    membership = serializers.UUIDField(required=False, help_text="Who it is for, when a manager files it for someone "
                                                                 "on the team. Yourself if left out")

    class Meta(LeaveRequestSerializer.Meta):
        read_only_fields = ["id", "status", "decided_at", "created_at"]


class LeaveBalanceOut(serializers.Serializer):
    leave_type = serializers.UUIDField()
    name = serializers.CharField()
    days_per_year = serializers.FloatField()
    left = serializers.FloatField()


class LeaveTypeViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Kinds of leave (casual, sick, earned): the days each allows a year and whether it is paid."""

    perms = {"read": ("people.leave.request", "people.leave.approve")}
    pin_allowed = True
    serializer_class = LeaveTypeSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return LeaveType.all_objects.none()
        return LeaveType.objects.filter(is_active=True)

    @extend_schema(responses=LeaveBalanceOut(many=True))
    @action(detail=False, methods=["get"])
    def balances(self, request):
        year = timezone.localdate().year
        return Response([{"leave_type": lt.id, "name": lt.name, "days_per_year": float(lt.days_per_year),
                          "left": services.leave_balance(request.membership, lt, year)}
                         for lt in self.get_queryset()])


class LeaveViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """Your leave requests; managers also see and decide everyone's."""

    perms = {"list": ("people.leave.request", "people.leave.approve"), "create": "people.leave.request",
             "approve": "people.leave.approve", "reject": "people.leave.approve",
             "cancel": ("people.leave.request", "people.leave.approve")}
    pin_allowed = True
    serializer_class = LeaveRequestSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return LeaveRequest.all_objects.none()
        qs = LeaveRequest.objects.select_related("membership__user", "leave_type")
        if "people.leave.approve" not in self.request.perms or self.request.query_params.get("mine"):
            qs = qs.filter(membership=self.request.membership)
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        return qs

    @extend_schema(parameters=[
        OpenApiParameter("status", str, description="requested | approved | rejected | cancelled"),
        OpenApiParameter("mine", bool, description="Only your own leave (managers see everyone's otherwise)")])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=LeaveRequestIn, responses={201: LeaveRequestSerializer})
    def create(self, request, *args, **kwargs):
        """Ask for leave: for yourself, or (a manager who approves leave) for someone on the team."""
        ser = LeaveRequestIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        who = _leave_for(request, d.get("membership"))
        req = services.request_leave(who, d["leave_type"], d["start_date"], d["end_date"],
                                     d.get("half_day", False), d.get("reason", ""))
        return Response(LeaveRequestSerializer(req).data, status=201)

    @extend_schema(request=None, responses=LeaveRequestSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return Response(LeaveRequestSerializer(
            services.decide_leave(self.get_object(), True, request.membership, request.perms)).data)

    @extend_schema(request=None, responses=LeaveRequestSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return Response(LeaveRequestSerializer(
            services.decide_leave(self.get_object(), False, request.membership, request.perms)).data)

    @extend_schema(request=None, responses=LeaveRequestSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        req = self.get_object()
        if req.membership_id != request.membership.id and "people.leave.approve" not in request.perms:
            raise PermissionDenied("You can only cancel your own leave.")
        if req.status not in (LeaveRequest.Status.REQUESTED, LeaveRequest.Status.APPROVED):
            raise ValidationError({"detail": "This leave can't be cancelled."})
        req.status = LeaveRequest.Status.CANCELLED
        req.save(update_fields=["status", "updated_at"])
        record("leave.cancelled", entity=req, summary="Leave cancelled")
        return Response(LeaveRequestSerializer(req).data)


# ---- pay and salaries ---------------------------------------------------------------------------------------------------

class PayProfileIO(serializers.Serializer):
    membership = serializers.UUIDField()
    basis = serializers.ChoiceField(choices=["monthly", "daily", "hourly"])
    amount_paise = serializers.IntegerField(min_value=0)
    working_days = serializers.IntegerField(min_value=1, max_value=31, default=26)
    commission_pct = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100,
                                              required=False, help_text="Commission on the services they do, %")


class PayRunIn(serializers.Serializer):
    month = serializers.RegexField(r"^\d{4}-\d{2}$")
    members = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


def _month(value: str | None) -> tuple[int, int]:
    from django.utils import timezone

    if not value:
        today = timezone.localdate()
        return today.year, today.month
    try:
        y, m = (int(x) for x in value.split("-"))
        if not 1 <= m <= 12:
            raise ValueError
        return y, m
    except ValueError:
        raise ValidationError({"month": "Use YYYY-MM."}) from None


class PayProfilesView(AppViewMixin, APIView):
    """Set how each person is paid."""

    perms = {"read": "people.pay.view", "write": "people.members.manage"}

    @extend_schema(responses=PayProfileIO(many=True))
    def get(self, request):
        from .models import PayProfile

        return Response([{"membership": str(p.membership_id), "basis": p.basis, "amount_paise": p.amount_paise,
                          "working_days": p.working_days, "commission_pct": p.commission_pct}
                         for p in PayProfile.objects.all()])

    @extend_schema(request=PayProfileIO, responses=PayProfileIO)
    def put(self, request):
        from tenancy.models import Membership

        from .models import PayProfile

        ser = PayProfileIO(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if not Membership.objects.filter(id=d["membership"]).exists():
            raise ValidationError({"membership": "No such person."})
        PayProfile.objects.update_or_create(membership_id=d["membership"], defaults={
            "basis": d["basis"], "amount_paise": d["amount_paise"], "working_days": d["working_days"],
            "commission_pct": d.get("commission_pct") or 0})
        record("people.pay_set", summary=f"Pay set: {d['basis']} ₹{d['amount_paise'] / 100:,.0f}")
        return Response({**d, "membership": str(d["membership"])})

    @extend_schema(parameters=[OpenApiParameter("membership", str)], responses=None)
    def delete(self, request):
        from .models import PayProfile

        PayProfile.objects.filter(membership_id=request.query_params.get("membership")).delete()
        record("people.pay_removed", summary="Pay setting removed")
        return Response(status=204)


class PayrollView(AppViewMixin, APIView):
    """This month's salaries from attendance, and paying them into Expenses."""

    perms = {"read": "people.pay.view", "write": ("money.expenses.manage",)}

    @extend_schema(parameters=[OpenApiParameter("month", str)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from .payroll import pay_run

        y, m = _month(request.query_params.get("month"))
        rows = pay_run(y, m)
        return Response({"month": f"{y}-{m:02d}", "people": rows,
                         "total_paise": sum(r["earned_paise"] for r in rows),
                         "unpaid_paise": sum(r["earned_paise"] for r in rows if not r["paid"])})

    @extend_schema(request=PayRunIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from .payroll import pay_salaries

        ser = PayRunIn(data=request.data)
        ser.is_valid(raise_exception=True)
        y, m = _month(ser.validated_data["month"])
        made = pay_salaries(y, m, [str(x) for x in ser.validated_data["members"]] or None, request.membership,
                            request.perms)
        return Response({"paid": made, "total_paise": sum(r["earned_paise"] for r in made)}, status=201)
