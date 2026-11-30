from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin
from audit.services import record

from . import services
from .models import Entry, Program


class ProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = Program
        fields = ["is_active", "points_per_100", "point_value_paise", "min_redeem_points", "max_redeem_pct",
                  "welcome_points", "birthday_points"]


class ProgramView(AppViewMixin, APIView):
    """The loyalty rules. The till reads them; the owner sets them."""

    perms = {"read": ("loyalty.programs.manage", "loyalty.rewards.redeem", "sales.checkout.use"),
             "write": "loyalty.programs.manage"}
    pin_allowed = True

    @extend_schema(responses=ProgramSerializer)
    def get(self, request):
        return Response(ProgramSerializer(services.program()).data)

    @extend_schema(request=ProgramSerializer, responses=ProgramSerializer)
    def put(self, request):
        program = services.program()
        ser = ProgramSerializer(program, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        record("loyalty.program_changed", entity=program, summary="Loyalty rules changed", after=ser.data)
        return Response(ser.data)


class OverviewView(AppViewMixin, APIView):
    """Loyalty at a glance: members, points out there and what they are worth, earned and used recently, and top members."""

    perms = {"read": ("loyalty.programs.manage", "reports.sales.view")}

    @extend_schema(parameters=[OpenApiParameter("days", int)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(services.overview(max(7, min(365, int(request.query_params.get("days", 30))))))


class EntryOut(serializers.ModelSerializer):
    bill_number = serializers.CharField(source="order.bill_number", read_only=True, default="")

    class Meta:
        model = Entry
        fields = ["id", "kind", "points", "note", "bill_number", "created_at"]


class AdjustIn(serializers.Serializer):
    points = serializers.IntegerField()
    note = serializers.CharField(max_length=200)


class CustomerPointsView(AppViewMixin, APIView):
    """One customer's points and history; the owner can add or take away points with a reason."""

    perms = {"read": ("loyalty.programs.manage", "loyalty.rewards.redeem", "customers.records.view"),
             "write": "loyalty.programs.manage"}
    pin_allowed = True

    def _customer(self, customer_id):
        from customers.models import Customer

        c = Customer.objects.filter(id=customer_id).first()
        if c is None:
            raise NotFound("No such customer.")
        return c

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, customer_id):
        c = self._customer(customer_id)
        p = services.program()
        points = services.balance(c)
        return Response({"points": points, "value_paise": points * p.point_value_paise,
                         "entries": EntryOut(c.loyalty_entries.select_related("order")[:50], many=True).data})

    @extend_schema(request=AdjustIn, responses=OpenApiTypes.OBJECT)
    def post(self, request, customer_id):
        c = self._customer(customer_id)
        ser = AdjustIn(data=request.data)
        ser.is_valid(raise_exception=True)
        services.adjust(c, ser.validated_data["points"], ser.validated_data["note"], request.membership)
        return self.get(request, customer_id)
