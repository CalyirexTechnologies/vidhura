"""Licences & renewals: FSSAI, trade licence, fire NOC, insurance... and when each one runs out."""

import uuid
from datetime import date

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from access.api import AppViewMixin, location_in_scope
from audit.services import record

from . import catalogue
from .models import Licence
from .services import close_task, long_date, sync, sync_all, visible

# Owners, admins and managers: anyone who sees business settings, or who runs the outlet's to-do list.
READ = ("business.settings.view", "tasks.items.manage")
WRITE = ("business.settings.manage", "tasks.items.manage")
KIND_CHOICES = [(k.key, k.label) for k in catalogue.KINDS.values()]


class LicenceSerializer(serializers.ModelSerializer):
    label = serializers.CharField(read_only=True, help_text="Its own name, or the catalogue's")
    location_name = serializers.SerializerMethodField()
    expires = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    days_left = serializers.SerializerMethodField()
    remind_from = serializers.SerializerMethodField()
    hint = serializers.SerializerMethodField()
    document_url = serializers.SerializerMethodField()
    document_name = serializers.SerializerMethodField()
    task = serializers.SerializerMethodField()

    class Meta:
        model = Licence
        fields = ["id", "kind", "name", "label", "number", "issued_by", "location", "location_name", "issued_on",
                  "expires_on", "expires", "remind_days_before", "remind_from", "status", "days_left", "hint",
                  "document_url", "document_name", "note", "renewed_at", "task", "created_at", "updated_at"]
        read_only_fields = fields

    def _today(self) -> date:
        return self.context.get("today") or timezone.localdate()

    def get_location_name(self, licence) -> str:
        """The outlet's name; empty for the whole business."""
        return licence.location.name if licence.location_id else ""

    def get_expires(self, licence) -> bool:
        """False for registrations that never expire (GST): details only, no reminders."""
        return catalogue.expires(licence.kind)

    @extend_schema_field(serializers.ChoiceField(choices=Licence.Status.choices))
    def get_status(self, licence):
        """expired, expiring (inside the reminder window) or ok."""
        return licence.status(self._today())

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_days_left(self, licence):
        """Days until it expires; negative once it has expired; null when it never expires."""
        return licence.days_left(self._today())

    @extend_schema_field(serializers.DateField(allow_null=True))
    def get_remind_from(self, licence):
        """The day reminders start (expiry date minus the reminder days)."""
        return licence.remind_from()

    def get_hint(self, licence) -> str:
        """How to renew it, from the catalogue."""
        return catalogue.get(licence.kind).hint

    def get_document_url(self, licence) -> str:
        """A private link to the licence photo or PDF that works for 15 minutes; empty when none is attached."""
        from core.files import signed_url

        return signed_url(licence.document)

    def get_document_name(self, licence) -> str:
        return licence.document.name.rsplit("/", 1)[-1] if licence.document else ""

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_task(self, licence):
        """The open renewal task on To-do, if any."""
        task = licence.task if licence.task_id else None
        return str(task.id) if task is not None and task.status == "open" else None


class LicenceWrite(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KIND_CHOICES, required=False,
                                   help_text="Which licence, from the catalogue; custom for anything else")
    name = serializers.CharField(max_length=120, required=False, allow_blank=True,
                                 help_text="Its own name; needed when kind is custom")
    number = serializers.CharField(max_length=60, required=False, allow_blank=True, help_text="Licence number")
    issued_by = serializers.CharField(max_length=120, required=False, allow_blank=True)
    location = serializers.UUIDField(required=False, allow_null=True,
                                     help_text="The outlet it is for; empty means the whole business")
    issued_on = serializers.DateField(required=False, allow_null=True)
    expires_on = serializers.DateField(required=False, allow_null=True,
                                       help_text="When it runs out; not needed for GST registration")
    remind_days_before = serializers.IntegerField(required=False, min_value=0, max_value=365,
                                                  help_text="Start reminding this many days before it expires")
    note = serializers.CharField(required=False, allow_blank=True)


class RenewIn(serializers.Serializer):
    expires_on = serializers.DateField(help_text="The new expiry date")
    issued_on = serializers.DateField(required=False, allow_null=True,
                                      help_text="When the renewed licence was issued; default today")
    number = serializers.CharField(max_length=60, required=False, allow_blank=True,
                                   help_text="The new licence number, only if it changed")


class DocumentIn(serializers.Serializer):
    document = serializers.FileField(help_text="A photo (JPEG, PNG, WEBP) or PDF under 8 MB")


class LicenceKindOut(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    issuer = serializers.CharField(allow_blank=True, help_text="Who usually issues it")
    months = serializers.IntegerField(allow_null=True, help_text="Typical validity in months; null = never expires")
    expires = serializers.BooleanField()
    remind_days = serializers.IntegerField(help_text="How many days before expiry to start renewing")
    hint = serializers.CharField()
    suggested = serializers.BooleanField(help_text="Usually needed by this type of business")


def _snapshot(licence) -> dict:
    return {"kind": licence.kind, "name": licence.name, "number": licence.number, "issued_by": licence.issued_by,
            "location": str(licence.location_id) if licence.location_id else None,
            "issued_on": licence.issued_on, "expires_on": licence.expires_on,
            "remind_days_before": licence.remind_days_before, "note": licence.note}


def _expiry_words(licence) -> str:
    return f", expires {long_date(licence.expires_on)}" if licence.expires_on else ""


class LicenceViewSet(AppViewMixin, viewsets.GenericViewSet):
    """Licences, registrations and certificates the business renews, and when each one expires."""

    perms = {"read": READ, "write": WRITE}
    serializer_class = LicenceSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Licence.all_objects.none()
        return visible(Licence.objects.select_related("location", "task"), self.request)

    def _get(self, pk) -> Licence:
        try:
            licence = self.get_queryset().filter(id=uuid.UUID(str(pk))).first()
        except ValueError:
            licence = None
        if licence is None:
            raise NotFound("Licence not found.")
        return licence

    def _out(self, licence, code=status.HTTP_200_OK) -> Response:
        licence = self.get_queryset().get(id=licence.id)
        return Response(LicenceSerializer(licence).data, status=code)

    def _check_location(self, location_id) -> None:
        from tenancy.models import Location

        if location_id is None:
            if getattr(self.request, "allowed_location_ids", None) is not None:
                raise PermissionDenied("Only someone who works at every outlet can change whole-business licences.")
            return
        if not Location.objects.filter(id=location_id).exists() or not location_in_scope(self.request, location_id):
            raise ValidationError({"location": "That outlet is not yours."})

    def _apply(self, data: dict, licence: Licence | None) -> Licence:
        """Check the merged values and copy them onto the licence (new or existing). Not saved."""
        new = licence is None
        licence = licence or Licence()
        if not new:
            self._check_location(licence.location_id)  # editing a licence of an outlet that isn't yours
        if new or "location" in data:
            self._check_location(data.get("location"))
        kind = catalogue.get(data.get("kind") or (catalogue.CUSTOM if new else licence.kind))
        fields = {**{f: getattr(licence, f) for f in ("name", "number", "issued_by", "issued_on", "expires_on",
                                                       "note")}, **data}
        if kind.key == catalogue.CUSTOM and not (fields.get("name") or "").strip():
            raise ValidationError({"name": "Give it a name, or pick one from the list."})
        if kind.months is None:
            fields["expires_on"] = None  # GST registration: details only, no reminders
        elif fields.get("expires_on") is None:
            raise ValidationError({"expires_on": "When does it expire?"})
        if fields.get("issued_on") and fields.get("expires_on") and fields["issued_on"] > fields["expires_on"]:
            raise ValidationError({"issued_on": "The issue date must be before the expiry date."})
        if new and "remind_days_before" not in data:
            fields["remind_days_before"] = kind.remind_days or 30
        fields["kind"] = kind.key
        if "location" in fields:
            fields["location_id"] = fields.pop("location")
        for field, value in fields.items():
            setattr(licence, field, value.strip() if isinstance(value, str) else value)
        return licence

    @extend_schema(
        summary="List licences and when they expire",
        parameters=[
            OpenApiParameter("status", str, enum=["expired", "expiring", "ok"],
                             description="Only expired ones, ones expiring soon (inside their reminder window), or ok"),
            OpenApiParameter("expires_by", str, description="YYYY-MM-DD: only those that run out "
                             "on or before this day (expired ones included)"),
            OpenApiParameter("expires_from", str, description="YYYY-MM-DD: only those that run out on or after this day"),
            OpenApiParameter("location", str, description="An outlet's id: its licences and the whole-business ones"),
        ],
        responses=LicenceSerializer(many=True),
    )
    def list(self, request):
        """List licences (licenses, permits) like FSSAI, trade licence, fire NOC or insurance, and when they expire.

        Each has its status (expired, expiring soon, ok) and the days left. Filter by status, by expiry dates or by outlet.
        """
        sync_all()
        qs = self.get_queryset()
        params = request.query_params
        for key, lookup in (("expires_by", "expires_on__lte"), ("expires_from", "expires_on__gte")):
            if raw := params.get(key):
                try:
                    qs = qs.filter(**{lookup: date.fromisoformat(raw)})
                except ValueError:
                    raise ValidationError({key: "Use YYYY-MM-DD."}) from None
        if location := params.get("location"):
            try:
                qs = qs.filter(location_id__in=[uuid.UUID(location)]) | qs.filter(location__isnull=True)
            except ValueError:
                raise ValidationError({"location": "Unknown location."}) from None
        rows = list(qs)
        if wanted := params.get("status"):
            rows = [x for x in rows if x.status() == wanted]
        return Response(LicenceSerializer(rows, many=True).data)

    @extend_schema(summary="Show one licence", responses=LicenceSerializer)
    def retrieve(self, request, pk=None):
        """One licence: its number, dates, status and the private link to its document."""
        return Response(LicenceSerializer(self._get(pk)).data)

    @extend_schema(summary="Add a licence with its expiry date", request=LicenceWrite,
                   responses={201: LicenceSerializer})
    def create(self, request):
        """Add a licence, permit or certificate with its expiry date, so Vidhura reminds you before it runs out."""
        ser = LicenceWrite(data=request.data)
        ser.is_valid(raise_exception=True)
        licence = self._apply(dict(ser.validated_data), None)
        licence.save()
        sync(licence)
        record("licence.added", entity=licence, summary=f"Licence added: {licence.label}{_expiry_words(licence)}",
               after=_snapshot(licence))
        return self._out(licence, status.HTTP_201_CREATED)

    @extend_schema(summary="Change a licence", request=LicenceWrite, responses=LicenceSerializer)
    def partial_update(self, request, pk=None):
        """Change a licence's number, outlet, dates or reminder days. A later expiry date counts as renewed."""
        licence = self._get(pk)
        before, old_expiry = _snapshot(licence), licence.expires_on
        ser = LicenceWrite(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        self._apply(dict(ser.validated_data), licence)
        renewed = bool(old_expiry and licence.expires_on and licence.expires_on > old_expiry)
        if renewed:
            licence.renewed_at = timezone.now()
        licence.save()
        if renewed:
            close_task(licence, request.membership, renewed=True)
        sync(licence)
        record("licence.renewed" if renewed else "licence.updated", entity=licence,
               summary=f"Licence {'renewed' if renewed else 'changed'}: {licence.label}{_expiry_words(licence)}",
               before=before, after=_snapshot(licence))
        return self._out(licence)

    @extend_schema(summary="Mark a licence renewed with its new expiry date", request=RenewIn,
                   responses=LicenceSerializer)
    @action(detail=True, methods=["post"])
    def renew(self, request, pk=None):
        """Mark a licence (license, permit) renewed with its new expiry date; its reminder on To-do closes by itself."""
        licence = self._get(pk)
        self._check_location(licence.location_id)
        ser = RenewIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        today = timezone.localdate()
        if not catalogue.expires(licence.kind):
            raise ValidationError({"expires_on": f"{licence.label} doesn't expire, so there's nothing to renew."})
        if d["expires_on"] <= today:
            raise ValidationError({"expires_on": "The new expiry date must be after today."})
        if licence.expires_on and d["expires_on"] <= licence.expires_on:
            raise ValidationError({"expires_on": "The new expiry date must be after the current one "
                                                 f"({long_date(licence.expires_on)})."})
        before = _snapshot(licence)
        licence.issued_on = d.get("issued_on") or today
        licence.expires_on = d["expires_on"]
        if d.get("number"):
            licence.number = d["number"].strip()
        licence.renewed_at = timezone.now()
        licence.save()
        close_task(licence, request.membership, renewed=True)
        sync(licence)
        record("licence.renewed", entity=licence,
               summary=f"Licence renewed: {licence.label}, now valid till {long_date(licence.expires_on)}",
               before=before, after=_snapshot(licence))
        return self._out(licence)

    @extend_schema(summary="Attach the licence photo or PDF", request={"multipart/form-data": DocumentIn},
                   responses=LicenceSerializer)
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def document(self, request, pk=None):
        """Attach a photo or PDF of the licence. It stays private: it opens only through a short-lived signed link."""
        from core.files import check_upload

        licence = self._get(pk)
        self._check_location(licence.location_id)
        f = request.data.get("document")
        check_upload(f, "document")
        licence.document.save(f"{licence.id}-{f.name}"[-80:], f, save=True)
        record("licence.updated", entity=licence, summary=f"Licence document attached: {licence.label}")
        return self._out(licence)

    @extend_schema(summary="Remove a licence", responses={204: None})
    def destroy(self, request, pk=None):
        """Remove a licence that no longer applies (a closed outlet, a duplicate)."""
        licence = self._get(pk)
        self._check_location(licence.location_id)
        close_task(licence, renewed=False)
        record("licence.removed", entity=licence, summary=f"Licence removed: {licence.label}", before=_snapshot(licence))
        licence.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(summary="Licences a business like this usually needs", responses=LicenceKindOut(many=True))
    @action(detail=False, methods=["get"])
    def catalogue(self, request):
        """Licences a business like this usually needs, with who issues them, how long they last and how to renew."""
        template = request.tenant.template if request.tenant else ""
        return Response(LicenceKindOut([
            {"key": k.key, "label": k.label, "issuer": k.issuer, "months": k.months, "expires": k.months is not None,
             "remind_days": k.remind_days, "hint": k.hint, "suggested": fits}
            for k, fits in catalogue.for_business(template)], many=True).data)
