from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location
from tenancy.models import Location

from . import google, services


def _unavailable() -> Response:
    return Response({"detail": "Google can't be reached right now. Fill this in by hand.", "code": "google_unavailable"},
                    status=503)


class PlaceSearchView(AppViewMixin, APIView):
    """Find the business on Google while signing up (no business exists yet), or when adding a location."""

    tenant_required = False

    @extend_schema(parameters=[OpenApiParameter("q", str), OpenApiParameter("session", str)],
                   responses=OpenApiTypes.OBJECT, operation_id="integrations_google_places_search")
    def get(self, request):
        if not google.available():
            return Response({"available": False, "results": []})
        try:
            results = google.search(request.query_params.get("q", ""), request.query_params.get("session", ""))
        except google.PlacesUnavailable:
            return _unavailable()
        return Response({"available": True, "results": results})


class PlaceDetailsView(AppViewMixin, APIView):
    """A place's name, address, map pin, phone, hours, rating and the business type it looks like."""

    tenant_required = False

    @extend_schema(parameters=[OpenApiParameter("session", str)], responses=OpenApiTypes.OBJECT)
    def get(self, request, place_id: str):
        try:
            return Response(google.details(place_id, request.query_params.get("session", "")))
        except google.PlacesUnavailable:
            return _unavailable()


class LinkIn(serializers.Serializer):
    location = serializers.UUIDField()
    place_id = serializers.CharField(max_length=300)


class LinkView(AppViewMixin, APIView):
    """Connect a location to its Google listing, to show its rating and reviews."""

    perms = {"write": "business.locations.manage"}

    @extend_schema(request=LinkIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        ser = LinkIn(data=request.data)
        ser.is_valid(raise_exception=True)
        location = Location.objects.filter(id=ser.validated_data["location"]).first()
        if location is None:
            raise ValidationError({"location": "No such location."})
        if not location_in_scope(request, location.id):
            raise PermissionDenied("That location is not yours.")
        try:
            services.link(location, ser.validated_data["place_id"])
        except google.PlacesUnavailable:
            return _unavailable()
        return Response(services.summary([str(location.id)], refresh_stale=False)[0], status=201)


class ReviewsView(AppViewMixin, APIView):
    """Google rating and the latest reviews for each linked location (refreshed every 12 hours)."""

    perms = {"read": ("reports.sales.view", "customers.records.view")}

    @extend_schema(parameters=[OpenApiParameter("location", str)], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        allowed = getattr(request, "allowed_location_ids", None)
        ids = [loc] if (loc := query_location(request)) else (
            [str(x) for x in allowed] if allowed is not None else None)
        if ids and allowed is not None and not set(ids) <= {str(x) for x in allowed}:
            raise PermissionDenied("That location is not yours.")
        return Response({"available": google.available(), "places": services.summary(ids)})
