"""Give it to Vidhura: read anything into drafts, then edit, approve or discard each one."""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin
from core.files import signed_url
from metering.credits import InsufficientCredits

from . import entry
from .llm import AIUnavailable
from .models import EntryDraft

USE = ("ai.chat.use", "inventory.wastage.record", "money.claims.submit", "tasks.items.manage")


class DraftOut(serializers.ModelSerializer):
    kind_label = serializers.SerializerMethodField()
    file_url = serializers.SerializerMethodField()
    href = serializers.SerializerMethodField()

    class Meta:
        model = EntryDraft
        fields = ["id", "batch", "kind", "kind_label", "title", "data", "note", "source", "source_name", "file_url",
                  "status", "error", "result_id", "href", "created_at", "decided_at"]

    def get_kind_label(self, d) -> str:
        k = entry.KINDS.get(d.kind)
        return k.label if k else d.kind

    def get_file_url(self, d) -> str:
        return signed_url(d.file)

    def get_href(self, d) -> str:
        """Where the saved record lives (after approval)."""
        k = entry.KINDS.get(d.kind)
        return k.href if k and d.status == EntryDraft.Status.SAVED else ""


class ReadIn(serializers.Serializer):
    text = serializers.CharField(required=False, allow_blank=True, default="", max_length=6000)
    files = serializers.ListField(child=serializers.FileField(), required=False, default=list, max_length=5)
    source = serializers.ChoiceField(choices=["text", "voice", "file", "chat"], required=False, default="text")


class DataIn(serializers.Serializer):
    data = serializers.DictField()


class ApproveIn(serializers.Serializer):
    data = serializers.DictField(required=False, help_text="The edited form; leave out to save as it is")


class ApproveAllIn(serializers.Serializer):
    ids = serializers.ListField(child=serializers.UUIDField(), max_length=100)


def _ai_problem(exc):
    if isinstance(exc, InsufficientCredits):
        return Response({"detail": "Out of credits. Top up to keep using Vidhura.", "code": "insufficient_credits"},
                        status=402)
    return Response({"detail": "Vidhura can't read that right now. Try again in a minute.", "code": "ai_unavailable"},
                    status=503)


def _locations(request):
    allowed = getattr(request, "allowed_location_ids", None)
    return [str(x) for x in allowed] if allowed is not None else None


class EntryKindsView(AppViewMixin, APIView):
    """What Vidhura can add, the form for each, and the pick-lists for their fields."""

    perms = {"read": USE}
    pin_allowed = True

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({"kinds": entry.kinds_for(request.perms),
                         "options": entry.options(request.perms, _locations(request))})


class EntryReadView(AppViewMixin, APIView):
    """Give Vidhura text and/or up to 5 files (photos, PDFs, CSV). It prepares drafts; nothing is saved yet."""

    perms = {"write": USE}
    pin_allowed = True
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @extend_schema(request={"multipart/form-data": ReadIn, "application/json": ReadIn}, responses=DraftOut(many=True))
    def post(self, request):
        ser = ReadIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        files = request.FILES.getlist("files") if hasattr(request, "FILES") else []
        try:
            drafts = entry.read(text=d["text"], files=files, membership=request.membership, perms=request.perms,
                                location_ids=_locations(request), source="file" if files else d["source"])
        except (AIUnavailable, InsufficientCredits) as exc:
            return _ai_problem(exc)
        return Response(DraftOut(drafts, many=True).data, status=201)


class EntryListView(AppViewMixin, APIView):
    perms = {"read": USE}
    pin_allowed = True

    @extend_schema(parameters=[OpenApiParameter("status", str), OpenApiParameter("batch", str)],
                   responses=DraftOut(many=True))
    def get(self, request):
        qs = EntryDraft.objects.filter(created_by=request.membership)
        status = request.query_params.get("status", "draft")
        if status != "all":
            qs = qs.filter(status=status)
        if batch := request.query_params.get("batch"):
            qs = qs.filter(batch=batch)
        return Response(DraftOut(qs[:200], many=True).data)


class EntryApproveAllView(AppViewMixin, APIView):
    """Approve several drafts at once; each one saves or fails on its own."""

    perms = {"write": USE}
    pin_allowed = True

    @extend_schema(request=ApproveAllIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        ser = ApproveAllIn(data=request.data)
        ser.is_valid(raise_exception=True)
        saved, failed = [], []
        for d in EntryDraft.objects.filter(id__in=ser.validated_data["ids"], created_by=request.membership,
                                           status=EntryDraft.Status.DRAFT):
            try:
                saved.append(DraftOut(entry.approve(d, request)).data)
            except ValidationError as exc:
                failed.append({"id": str(d.id), "title": d.title, "detail": exc.detail.get("detail", ""),
                               "errors": exc.detail.get("errors", {})})
        return Response({"saved": saved, "failed": failed})


class EntryDraftView(AppViewMixin, APIView):
    perms = {"read": USE, "write": USE}
    pin_allowed = True

    def _get(self, request, pk) -> EntryDraft:
        d = EntryDraft.objects.filter(id=pk, created_by=request.membership).first()
        if d is None:
            raise NotFound("Draft not found.")
        return d

    @extend_schema(request=DataIn, responses=DraftOut)
    def patch(self, request, pk):
        """Save edits to the form without adding it yet."""
        d = self._get(request, pk)
        if d.status != EntryDraft.Status.DRAFT:
            raise ValidationError({"detail": "This draft was already saved or discarded."})
        ser = DataIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d.data = ser.validated_data["data"]
        d.title = entry._title(entry.KINDS[d.kind], d.data, entry.options(frozenset()))
        d.save(update_fields=["data", "title", "updated_at"])
        return Response(DraftOut(d).data)

    @extend_schema(request=ApproveIn, responses=DraftOut, parameters=[
        OpenApiParameter("action", str, OpenApiParameter.QUERY, enum=["approve", "discard"], required=True)])
    def post(self, request, pk):
        """?action=approve saves it for real (with the edited form if given); ?action=discard drops it."""
        d = self._get(request, pk)
        what = request.query_params.get("action")
        if what == "discard":
            if d.status == EntryDraft.Status.DRAFT:
                d.status = EntryDraft.Status.DISCARDED
                d.save(update_fields=["status", "updated_at"])
            return Response(DraftOut(d).data)
        if what != "approve":
            raise ValidationError({"action": "approve or discard"})
        ser = ApproveIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            return Response(DraftOut(entry.approve(d, request, ser.validated_data.get("data"))).data)
        except ValidationError as exc:  # answered, not raised: the error stays on the draft
            return Response(exc.detail, status=400)
