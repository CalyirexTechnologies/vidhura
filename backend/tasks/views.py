from datetime import date, timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Prefetch, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin, location_in_scope, query_location, scope_to_locations
from audit.services import record
from tenancy.models import Location

from .models import Checklist, ChecklistItem, Task, TaskItem
from .services import (
    ProofClosed,
    _aware,
    add_photo,
    ensure_day,
    proof_day,
    proof_deadline,
    save_progress,
    score,
    sign_off,
    visible_tasks,
)


class TaskItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    text = serializers.CharField()
    reading_label = serializers.CharField()
    done = serializers.BooleanField()
    reading = serializers.CharField(allow_blank=True)
    help_text = serializers.CharField(allow_blank=True)
    reading_min = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True)
    reading_max = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True)
    photo_required = serializers.BooleanField()
    critical = serializers.BooleanField()
    photo_url = serializers.CharField(allow_blank=True)
    photo_by_name = serializers.CharField(allow_blank=True, help_text="Who took the photo")
    photo_at = serializers.DateTimeField(allow_null=True)
    photo_late = serializers.BooleanField(help_text="Added after the photo deadline, by a manager")
    problem = serializers.BooleanField()
    problem_note = serializers.CharField(allow_blank=True)


class TaskSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()
    overdue = serializers.SerializerMethodField()
    location_name = serializers.CharField(source="location.name", read_only=True)
    resource_name = serializers.CharField(source="resource.name", read_only=True, default="")
    done_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = ["id", "kind", "title", "note", "location", "location_name", "resource", "resource_name", "run_date",
                  "due_at", "priority", "status", "overdue", "done_at", "done_by_name", "items", "grace_minutes",
                  "late", "needs_signoff", "signed_off_at", "signed_off_by_name", "problems", "proof_by", "link"]

    signed_off_by_name = serializers.SerializerMethodField()
    link = serializers.SerializerMethodField()

    def get_link(self, task) -> str:
        """Where this task is acted on when it isn't ticked off here (a licence renewal: the licence); else empty."""
        if task.kind != Task.Kind.SYSTEM:
            return ""
        from compliance.services import link_for_task

        return link_for_task(task)
    problems = serializers.SerializerMethodField()
    proof_by = serializers.SerializerMethodField()

    @extend_schema_field(serializers.DateTimeField(allow_null=True))
    def get_proof_by(self, task):
        """Proof photos are taken until this time (checklists only); after it only a manager can add them."""
        deadline = proof_deadline(task)
        return serializers.DateTimeField().to_representation(deadline) if deadline else None

    def get_signed_off_by_name(self, task) -> str:
        return task.signed_off_by.user.name if task.signed_off_by_id and task.signed_off_by.user else ""

    def get_problems(self, task) -> int:
        return sum(1 for i in task.items.all() if i.problem)

    @extend_schema_field(TaskItemSerializer(many=True))
    def get_items(self, task):
        from core.files import signed_url

        return TaskItemSerializer([
            {"id": i.id, "text": i.text, "reading_label": i.reading_label, "done": i.done, "reading": i.reading,
             "help_text": i.help_text, "reading_min": i.reading_min, "reading_max": i.reading_max,
             "photo_required": i.photo_required, "critical": i.critical, "photo_url": signed_url(i.photo),
             "photo_by_name": i.photo_by.user.name if i.photo_by_id and i.photo_by.user else "",
             "photo_at": i.photo_at, "photo_late": i.photo_late, "problem": i.problem, "problem_note": i.problem_note}
            for i in task.items.all()
        ], many=True).data

    def get_overdue(self, task) -> bool:
        """Past its due time and the grace minutes."""
        return (task.status == Task.Status.OPEN and task.due_at is not None
                and task.due_at + timedelta(minutes=task.grace_minutes) < timezone.now())

    def get_done_by_name(self, task) -> str:
        return task.done_by.user.name if task.done_by_id and task.done_by.user else ""


class TaskPhotoIn(serializers.Serializer):
    photo = serializers.FileField()


class ProofItemOut(serializers.Serializer):
    id = serializers.UUIDField()
    text = serializers.CharField()
    photo_required = serializers.BooleanField()
    photo_url = serializers.CharField(allow_blank=True)
    photo_by_name = serializers.CharField(allow_blank=True)
    photo_at = serializers.DateTimeField(allow_null=True)
    state = serializers.ChoiceField(choices=["on_time", "late", "added_later", "missing", "waiting"])
    problem = serializers.BooleanField()
    problem_note = serializers.CharField(allow_blank=True)


class ProofTaskOut(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    kind = serializers.CharField()
    location = serializers.UUIDField()
    location_name = serializers.CharField()
    run_date = serializers.DateField()
    due_at = serializers.DateTimeField(allow_null=True)
    proof_by = serializers.DateTimeField(allow_null=True)
    status = serializers.CharField()
    done_by_name = serializers.CharField(allow_blank=True)
    done_at = serializers.DateTimeField(allow_null=True)
    items = ProofItemOut(many=True)


class ProofTotalsOut(serializers.Serializer):
    on_time = serializers.IntegerField()
    late = serializers.IntegerField()
    added_later = serializers.IntegerField()
    missing = serializers.IntegerField()
    waiting = serializers.IntegerField()


class ProofDayOut(serializers.Serializer):
    date = serializers.DateField()
    totals = ProofTotalsOut()
    tasks = ProofTaskOut(many=True)


class ProgressItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    done = serializers.BooleanField(default=False)
    reading = serializers.CharField(max_length=60, required=False, allow_blank=True)
    problem = serializers.BooleanField(required=False)
    problem_note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class ProgressSerializer(serializers.Serializer):
    items = ProgressItemSerializer(many=True, required=False, default=list,
                                   help_text="This task's own item ids (each task's items in the task list)")
    note = serializers.CharField(required=False, allow_blank=True, default="")
    complete = serializers.BooleanField(default=False, help_text="Finish the task (every item must be done)")
    all_done = serializers.BooleanField(required=False, help_text="The whole task is done: tick every item left and "
                                                                  "finish it (proof photos must be taken first)")


class OneOffSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    location = serializers.UUIDField()
    due_at = serializers.DateTimeField(required=False, allow_null=True)
    priority = serializers.ChoiceField(choices=["normal", "high"], default="normal")
    assignee_member = serializers.UUIDField(required=False, allow_null=True)


def _all_done(task, data: dict) -> dict:
    """"The whole task is done": every item still open is ticked and the task finished, in one go. An item that needs
    a proof photo or a reading can't be ticked by a word: nothing is saved and the refusal says which and why."""
    if task.status != Task.Status.OPEN:
        raise ValidationError({"detail": "This task is already finished."})
    given = {str(e["id"]): e for e in data.get("items") or []}
    photos, readings, items = [], [], list(data.get("items") or [])
    for item in task.items.all():
        entry = given.get(str(item.id))
        if item.done and entry is None:
            continue
        if item.photo_required and not item.photo:
            photos.append(item.text)
        elif item.reading_label and not str((entry or {}).get("reading") or item.reading or "").strip():
            readings.append(f"{item.text} ({item.reading_label})")
        elif entry is None:
            items.append({"id": item.id, "done": True})
        else:
            entry["done"] = True
    if photos or readings:
        said = []
        if photos:
            said.append("These need a proof photo first (take it on the Tasks screen): " + ", ".join(photos[:4]) + ".")
        if readings:
            said.append("These need a reading first: " + ", ".join(readings[:4]) + ".")
        raise ValidationError({"detail": " ".join(said), "missing": photos + readings})
    return {**data, "items": items, "complete": True}


class TaskViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Today's to-do list (spec M27). Front-line: works in a counter PIN session too."""

    perms = {"list": ("tasks.items.view", "tasks.items.view_own"), "create": "tasks.items.manage",
             "progress": "tasks.items.complete", "photo": "tasks.items.complete", "sign_off": "tasks.items.manage",
             "score": ("tasks.items.view", "tasks.logs.view"), "proof": ("tasks.items.view", "tasks.items.view_own")}
    pin_allowed = True
    serializer_class = TaskSerializer
    pagination_class = None

    def _day(self) -> date:
        raw = self.request.query_params.get("date")
        try:
            return date.fromisoformat(raw) if raw else timezone.localdate()
        except ValueError:
            raise ValidationError({"date": "Use YYYY-MM-DD."}) from None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Task.all_objects.none()
        items = TaskItem.objects.select_related("photo_by__user")
        qs = Task.objects.select_related("location", "resource", "done_by__user").prefetch_related(
            Prefetch("items", queryset=items))
        qs = scope_to_locations(self.request, qs)
        return visible_tasks(qs, self.request.membership, self.request.perms)

    def _location_ids(self, request) -> list:
        """The outlets asked for (?location=, else every one this person works at)."""
        locations = scope_to_locations(request, Location.objects.filter(is_active=True), field="id")
        if location := query_location(request):
            try:
                return list(locations.filter(id=location).values_list("id", flat=True))
            except (ValueError, DjangoValidationError):
                raise ValidationError({"location": "Unknown location."}) from None
        return list(locations.values_list("id", flat=True))

    @extend_schema(parameters=[
        OpenApiParameter("date", str, description="The day, YYYY-MM-DD (today if left out)"),
        OpenApiParameter("location", str, description="Outlet id (or 'this' when the person works at one outlet)")])
    def list(self, request):
        day = self._day()
        location_ids = self._location_ids(request)
        ensure_day(day, location_ids)
        if day == timezone.localdate():
            from compliance.services import sync_all

            sync_all()  # licence renewals that are due (one open task each)
        qs = self.get_queryset().filter(location_id__in=location_ids).filter(
            Q(run_date=day) | Q(status=Task.Status.OPEN, run_date__lt=day, kind=Task.Kind.ONE_OFF)
            | Q(kind=Task.Kind.SYSTEM, status=Task.Status.OPEN, run_date__lte=day)
            | Q(kind=Task.Kind.SYSTEM, done_at__date=day)
        )
        return Response(TaskSerializer(qs, many=True).data)

    @extend_schema(request=OneOffSerializer, responses=TaskSerializer)
    def create(self, request):
        ser = OneOffSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if not location_in_scope(request, d["location"]):
            raise PermissionDenied("That location is not yours.")
        task = Task.objects.create(kind=Task.Kind.ONE_OFF, title=d["title"], location_id=d["location"],
                                   run_date=timezone.localdate(), due_at=d.get("due_at"), priority=d["priority"],
                                   assignee_member_id=d.get("assignee_member"), created_by=request.membership)
        task.items.create(position=0, text=d["title"])
        record("task.created", entity=task, summary=f"Task added: {task.title}")
        return Response(TaskSerializer(task).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ProgressSerializer, responses=TaskSerializer)
    @action(detail=True, methods=["post"])
    def progress(self, request, pk=None):
        task = self.get_queryset().filter(id=pk).first()
        if task is None:
            raise ValidationError({"detail": "Task not found."})
        ser = ProgressSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = dict(ser.validated_data)
        if data.pop("all_done", False):
            data = _all_done(task, data)
        if task.kind == Task.Kind.SYSTEM and data.get("complete"):
            from compliance.services import link_for_task

            if link_for_task(task):
                raise ValidationError({"detail": "This closes by itself once the licence is marked renewed. "
                                                 "Enter the new expiry date under Licences & renewals."})
        save_progress(task, request.membership, **data)
        if task.kind == Task.Kind.CLEANUP and task.status == Task.Status.DONE and task.resource_id:
            from resources.services import transition

            transition(task.resource, "ready", request.membership, request.perms)
        task.refresh_from_db()
        return Response(TaskSerializer(task).data)

    @extend_schema(request={"multipart/form-data": TaskPhotoIn}, responses=TaskSerializer,
                   parameters=[OpenApiParameter("item", str, OpenApiParameter.QUERY, required=True)])
    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def photo(self, request, pk=None):
        """A photo for one item (proof it was done, or of the problem). ?item=<item id>

        Proof photos are taken only on the list's own day, before its "photos by" time. Owners and managers can still
        add them later (to a finished list too); those are marked as added later.
        """
        from core.files import check_upload

        manager = "tasks.items.manage" in request.perms
        task = self.get_queryset().filter(id=pk).first()
        if task is None or (task.status != Task.Status.OPEN and not manager):
            raise ValidationError({"detail": "Task not found or already finished."})
        item = next((i for i in task.items.all() if str(i.id) == request.query_params.get("item")), None)
        if item is None:
            raise ValidationError({"item": "Unknown checklist item."})
        f = request.data.get("photo")
        check_upload(f, "photo")
        try:
            add_photo(task, item, f, request.membership, can_add_late=manager)
        except ProofClosed as refused:
            # A plain response, not an exception: the refusal stays in the audit log (exceptions roll back).
            return Response({"detail": str(refused), "code": "proof_closed"}, status=status.HTTP_400_BAD_REQUEST)
        task = self.get_queryset().get(id=task.id)
        return Response(TaskSerializer(task).data)

    @extend_schema(parameters=[OpenApiParameter("date", str), OpenApiParameter("location", str)],
                   responses=ProofDayOut)
    @action(detail=False, methods=["get"])
    def proof(self, request):
        """Proof photos for one day, grouped by list: who took each and when, and which are late or missing.

        Managers see every list at their outlets; everyone else only the lists that are theirs.
        """
        day = self._day()
        location_ids = self._location_ids(request)
        if day == timezone.localdate():
            ensure_day(day, location_ids)
        qs = self.get_queryset().filter(location_id__in=location_ids, run_date=day).order_by(
            "due_at", "title", "location__name")
        return Response(ProofDayOut({"date": day, **proof_day(qs)}).data)

    @extend_schema(request=None, responses=TaskSerializer)
    @action(detail=True, methods=["post"], url_path="sign-off")
    def sign_off(self, request, pk=None):
        task = self.get_queryset().filter(id=pk).first()
        if task is None:
            raise ValidationError({"detail": "Task not found."})
        sign_off(task, request.membership)
        task.refresh_from_db()
        return Response(TaskSerializer(task).data)

    @extend_schema(parameters=[OpenApiParameter("days", int)], responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def score(self, request):
        """How well checklists were kept: on time, late, missed and problems, per list and per person."""
        days = max(1, min(int(request.query_params.get("days") or 7), 60))
        allowed = getattr(request, "allowed_location_ids", None)
        return Response(score(days, list(allowed) if allowed is not None else None))


class ChecklistItemInSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=200)
    reading_label = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    help_text = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    reading_min = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True,
                                           default=None)
    reading_max = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True,
                                           default=None)
    photo_required = serializers.BooleanField(required=False, default=False)
    critical = serializers.BooleanField(required=False, default=False)


class ChecklistItemOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    text = serializers.CharField()
    reading_label = serializers.CharField(allow_blank=True)
    help_text = serializers.CharField(allow_blank=True)
    reading_min = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True)
    reading_max = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True)
    photo_required = serializers.BooleanField()
    critical = serializers.BooleanField()


class ChecklistSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()
    item_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Checklist
        fields = ["id", "name", "kind", "recurrence", "weekdays", "day_of_month", "due_time", "location",
                  "assignee_role", "assignee_member", "grace_minutes", "proof_by", "needs_signoff", "resource_kind",
                  "is_active", "position", "items", "item_count"]

    @extend_schema_field(ChecklistItemOutSerializer(many=True))
    def get_items(self, c):
        return [{"id": str(i.id), "text": i.text, "reading_label": i.reading_label, "help_text": i.help_text,
                 "reading_min": i.reading_min, "reading_max": i.reading_max, "photo_required": i.photo_required,
                 "critical": i.critical} for i in c.items.all()]


class ChecklistWriteSerializer(serializers.ModelSerializer):
    items = ChecklistItemInSerializer(many=True, required=False)

    class Meta:
        model = Checklist
        fields = ["name", "kind", "recurrence", "weekdays", "day_of_month", "due_time", "location", "assignee_role",
                  "assignee_member", "grace_minutes", "proof_by", "needs_signoff", "resource_kind", "is_active",
                  "position", "items"]


class ChecklistViewSet(AppViewMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                       viewsets.GenericViewSet):
    """Managing the lists themselves (managers)."""

    perms = {"read": "tasks.checklists.manage", "write": "tasks.checklists.manage"}
    serializer_class = ChecklistSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Checklist.all_objects.none()
        return Checklist.objects.prefetch_related("items").annotate(item_count=Count("items")).order_by("position", "name")

    def get_serializer_class(self):
        return ChecklistWriteSerializer if self.action in ("create", "update", "partial_update") else ChecklistSerializer

    def _write_items(self, checklist, items):
        if items is None:
            return
        ChecklistItem.objects.filter(checklist=checklist).delete()
        for i, item in enumerate(items):
            ChecklistItem.objects.create(checklist=checklist, position=i, text=item["text"],
                                         reading_label=item.get("reading_label", ""),
                                         help_text=item.get("help_text", ""), reading_min=item.get("reading_min"),
                                         reading_max=item.get("reading_max"),
                                         photo_required=item.get("photo_required", False),
                                         critical=item.get("critical", False))

    @extend_schema(request=ChecklistWriteSerializer, responses=ChecklistSerializer)
    def create(self, request):
        ser = ChecklistWriteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        items = ser.validated_data.pop("items", [])
        checklist = Checklist.objects.create(**ser.validated_data)
        self._write_items(checklist, items)
        record("checklist.created", entity=checklist, summary=f"Checklist added: {checklist.name}")
        return Response(ChecklistSerializer(self.get_queryset().get(id=checklist.id)).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ChecklistWriteSerializer, responses=ChecklistSerializer)
    def partial_update(self, request, pk=None):
        checklist = self.get_object()
        ser = ChecklistWriteSerializer(checklist, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        items = ser.validated_data.pop("items", None)
        for field, value in ser.validated_data.items():
            setattr(checklist, field, value)
        checklist.save()
        self._write_items(checklist, items)
        if "proof_by" in ser.validated_data:
            # A new photo deadline counts from today's list on (unlike the steps, which start from the next run).
            for task in Task.objects.filter(checklist=checklist, kind=Task.Kind.CHECKLIST,
                                            run_date__gte=timezone.localdate()):
                task.proof_by = _aware(task.run_date, checklist.proof_by)
                task.save(update_fields=["proof_by", "updated_at"])
        record("checklist.updated", entity=checklist, summary=f"Checklist changed: {checklist.name}")
        return Response(ChecklistSerializer(self.get_queryset().get(id=checklist.id)).data)


class ChecklistTemplateItemOut(serializers.Serializer):
    text = serializers.CharField()
    reading_label = serializers.CharField(allow_blank=True)


class ChecklistTemplateOut(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.CharField()
    recurrence = serializers.CharField()
    due_time = serializers.CharField(allow_null=True)
    about = serializers.CharField()
    items = serializers.IntegerField()
    installed = serializers.BooleanField()


class InstallTemplateIn(serializers.Serializer):
    key = serializers.CharField()


class ChecklistTemplatesView(AppViewMixin, APIView):
    """Ready-made checklists (food safety, temperatures, machine care...) to add in one tap."""

    perms = {"read": "tasks.checklists.manage", "write": "tasks.checklists.manage"}

    @extend_schema(responses=ChecklistTemplateOut(many=True))
    def get(self, request):
        from .starter import LIBRARY

        have = set(Checklist.objects.values_list("name", flat=True))
        kind = request.tenant.template if request.tenant else ""
        return Response([{"key": k, "name": t["name"], "kind": t["kind"], "recurrence": t["recurrence"],
                          "due_time": t["due"].strftime("%H:%M") if t["due"] else None, "about": t["about"],
                          "items": len(t["items"]), "installed": t["name"] in have} for k, t in LIBRARY.items()
                         if not t.get("for") or kind in t["for"]])

    @extend_schema(request=InstallTemplateIn, responses={201: ChecklistSerializer})
    def post(self, request):
        from .starter import install_template

        ser = InstallTemplateIn(data=request.data)
        ser.is_valid(raise_exception=True)
        checklist = install_template(ser.validated_data["key"])
        record("checklist.created", entity=checklist, summary=f"Checklist added from the library: {checklist.name}")
        checklist = Checklist.objects.prefetch_related("items").annotate(item_count=Count("items")).get(id=checklist.id)
        return Response(ChecklistSerializer(checklist).data, status=status.HTTP_201_CREATED)
