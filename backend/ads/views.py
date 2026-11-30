from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope
from audit.services import record
from core.files import check_upload

from . import services
from .models import CATEGORIES, SLOTS, Ad

DESIGN = "receipt_ads.receipts.design"
ACCEPT = "receipt_ads.advertisers.accept"


class AdSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    views_month = serializers.SerializerMethodField()
    earned_month_paise = serializers.SerializerMethodField()

    class Meta:
        model = Ad
        fields = ["id", "kind", "advertiser", "advertiser_contact", "title", "body", "cta", "code", "url", "image_url",
                  "slots", "category", "status", "starts_on", "ends_on", "pay", "rate_paise", "views_month",
                  "earned_month_paise", "created_at", "decided_at"]
        read_only_fields = ["id", "image_url", "views_month", "earned_month_paise", "created_at", "decided_at"]

    def get_image_url(self, a) -> str:
        return a.image.url if a.image else ""

    def _month(self):
        from django.utils import timezone

        today = timezone.localdate()
        return today.replace(day=1), today

    def get_views_month(self, a) -> int:
        from django.db.models import Sum

        start, _ = self._month()
        return a.stats.filter(day__gte=start).aggregate(v=Sum("views"))["v"] or 0

    def get_earned_month_paise(self, a) -> int:
        return services.earnings(a, *self._month())

    def validate(self, attrs):
        services.validate({**({"slots": self.instance.slots, "category": self.instance.category} if self.instance else {}),
                           **attrs})
        return attrs


class AdDecideIn(serializers.Serializer):
    approve = serializers.BooleanField()


class AdImageIn(serializers.Serializer):
    image = serializers.FileField()


class AdViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Our own promotions and partner brands' ads, on the customer screen and the bills."""

    perms = {"read": (DESIGN, ACCEPT), "write": DESIGN, "decide": ACCEPT, "image": DESIGN}
    serializer_class = AdSerializer
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Ad.all_objects.none()
        return Ad.objects.all()

    def perform_create(self, serializer):
        extra = {}
        if serializer.validated_data.get("kind") == Ad.Kind.PARTNER and ACCEPT not in self.request.perms:
            extra["status"] = Ad.Status.PENDING  # a partner ad waits for someone who may accept advertisers
        ad = serializer.save(created_by=self.request.membership, **extra)
        record("ads.created", entity=ad, summary=f"Ad added: {ad.title}")

    def perform_update(self, serializer):
        ad = serializer.instance
        wants_live = serializer.validated_data.get("status") == Ad.Status.LIVE
        if (wants_live and ad.kind == Ad.Kind.PARTNER and ad.status in (Ad.Status.PENDING, Ad.Status.REJECTED)
                and ACCEPT not in self.request.perms):
            raise PermissionDenied("A partner's ad needs approval from someone who accepts advertisers.")
        serializer.save()

    def perform_destroy(self, instance):
        record("ads.removed", entity=instance, summary=f"Ad removed: {instance.title}")
        instance.delete()

    @extend_schema(request=AdDecideIn, responses=AdSerializer)
    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        """Say yes or no to a partner brand's ad."""
        ser = AdDecideIn(data=request.data)
        ser.is_valid(raise_exception=True)
        return Response(AdSerializer(services.decide(self.get_object(), ser.validated_data["approve"],
                                                     request.membership)).data)

    @extend_schema(request={"multipart/form-data": AdImageIn}, responses=AdSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def image(self, request, pk=None):
        ad = self.get_object()
        f = request.data.get("image")
        check_upload(f, "image")
        if not str(getattr(f, "content_type", "")).startswith("image/"):
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"image": "Use a photo (JPEG, PNG or WEBP)."})
        ad.image.save(f"{ad.id}-{f.name}"[-80:], f, save=True)
        return Response(AdSerializer(ad).data)


class AdSettingsIO(serializers.Serializer):
    enabled = serializers.BooleanField()
    partners = serializers.BooleanField()
    blocked = serializers.ListField(child=serializers.ChoiceField(choices=list(CATEGORIES)), required=False, default=list)


class AdsOverviewView(AppViewMixin, APIView):
    """This month: live ads, views by place, and what partner ads earned. Plus the settings."""

    perms = {"read": (DESIGN, ACCEPT), "write": DESIGN}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        s = services.settings_()
        return Response({**services.overview(), "settings": {"enabled": s.enabled, "partners": s.partners,
                                                             "blocked": s.blocked},
                         "slots": list(SLOTS), "categories": list(CATEGORIES)})

    @extend_schema(request=AdSettingsIO, responses=OpenApiTypes.OBJECT)
    def put(self, request):
        ser = AdSettingsIO(data=request.data)
        ser.is_valid(raise_exception=True)
        s = services.settings_()
        s.enabled, s.partners, s.blocked = (ser.validated_data["enabled"], ser.validated_data["partners"],
                                            ser.validated_data["blocked"])
        s.save()
        record("ads.settings_changed", summary="Ad settings changed")
        return self.get(request)


class DisplayStateIn(serializers.Serializer):
    location = serializers.UUIDField()
    bill = serializers.DictField(required=False, allow_null=True,
                                 help_text="{lines: [{name, qty, total_paise}], total_paise, upi_qr?} or null")
    message = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)


class DisplayView(AppViewMixin, APIView):
    """The screen that faces the customer: the till pushes the bill being made; the screen polls it, with ads."""

    perms = {"read": "sales.checkout.use", "write": "sales.checkout.use"}
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("location", str, required=True), OpenApiParameter("tick", int)],
                   responses=OpenApiTypes.OBJECT)
    def get(self, request):
        import uuid

        try:
            loc = uuid.UUID(request.query_params.get("location", ""))
        except ValueError:
            raise PermissionDenied("Pick an outlet.") from None
        if not location_in_scope(request, loc):
            raise PermissionDenied("That location is not yours.")
        return Response(services.screen(request.membership.tenant_id, str(loc), int(request.query_params.get("tick") or 0)))

    @extend_schema(request=DisplayStateIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        ser = DisplayStateIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if not location_in_scope(request, d["location"]):
            raise PermissionDenied("That location is not yours.")
        services.push_state(request.membership.tenant_id, str(d["location"]), {"bill": d.get("bill"), "message": d["message"]})
        return Response({"ok": True})
