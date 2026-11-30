from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from access.api import AppViewMixin, scope_to_locations
from core.context import tenant_context

from . import services
from .models import Feedback


class PublicIn(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class PublicThrottle(AnonRateThrottle):
    rate = "30/hour"


class PublicFeedbackView(APIView):
    """The customer's 'Rate your visit' page. No sign-in: the signed link from the bill is the key."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [PublicThrottle]

    def _order(self, token):
        from sales.models import Order

        data = services.read_token(token)
        return data["t"], lambda: Order.objects.select_related("location").filter(id=data["o"]).first()

    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="public_feedback_get")
    def get(self, request, token: str):
        tenant_id, find = self._order(token)
        with tenant_context(tenant_id):
            order = find()
            if order is None:
                raise NotFound("This bill isn't there any more.")
            return Response(services.public_view(order))

    @extend_schema(request=PublicIn, responses=OpenApiTypes.OBJECT, operation_id="public_feedback_post")
    def post(self, request, token: str):
        tenant_id, find = self._order(token)
        ser = PublicIn(data=request.data)
        ser.is_valid(raise_exception=True)
        with tenant_context(tenant_id):
            order = find()
            if order is None:
                raise NotFound("This bill isn't there any more.")
            fb = services.submit(order, ser.validated_data["rating"], ser.validated_data["comment"])
            url = services.google_review_url(order.location) if fb.rating >= 4 else ""
            return Response({"thanks": True, "rating": fb.rating, "google_url": url}, status=201)


class GoogleTapView(APIView):
    """The customer tapped through to Google: counted, so the owner sees how many reviews the bills bring."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [PublicThrottle]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT, operation_id="public_feedback_google")
    def post(self, request, token: str):
        data = services.read_token(token)
        with tenant_context(data["t"]):
            Feedback.objects.filter(order_id=data["o"], rating__gte=4).update(went_to_google=True)
        return Response({"ok": True})


class FeedbackSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True, default="")
    bill_number = serializers.CharField(source="order.bill_number", read_only=True, default="")

    class Meta:
        model = Feedback
        fields = ["id", "rating", "comment", "status", "reply", "went_to_google", "customer", "customer_name",
                  "bill_number", "created_at"]
        read_only_fields = ["id", "rating", "comment", "went_to_google", "customer", "created_at"]


class FeedbackViewSet(AppViewMixin, mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """What customers said after their visit. Mark things resolved, with what was done."""

    perms = {"read": ("customers.records.view", "reports.sales.view"), "write": "customers.records.manage"}
    serializer_class = FeedbackSerializer
    pagination_class = None
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Feedback.all_objects.none()
        qs = scope_to_locations(self.request, Feedback.objects.select_related("customer", "order"))
        if r := self.request.query_params.get("rating"):
            qs = qs.filter(rating=r)
        if d := self.request.query_params.get("days"):
            from datetime import timedelta

            from django.utils import timezone

            qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=max(1, min(365, int(d)))))
        return qs[:100]

    @extend_schema(parameters=[OpenApiParameter("rating", int), OpenApiParameter("days", int)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)


class SummaryView(AppViewMixin, APIView):
    """Customer feedback in sum: average rating, how many were happy, ratings by stars, complaints to fix and recent comments."""

    perms = {"read": ("customers.records.view", "reports.sales.view")}

    @extend_schema(parameters=[OpenApiParameter("days", int)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        allowed = getattr(request, "allowed_location_ids", None)
        return Response(services.summary(max(7, min(365, int(request.query_params.get("days", 30)))),
                                         list(allowed) if allowed is not None else None))
