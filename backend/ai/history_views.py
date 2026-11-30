"""Conversation history API: each person's own chats with Vidhura (Ask page) and Focus visits, with voice notes.

Everything is scoped to the signed-in membership in the queryset, so another person's conversation is simply not
there (404), owners included. Voice notes are private files: a message carries a short-lived signed link to its own.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Exists, OuterRef, Q, Subquery
from django.db.models.functions import Left
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from access.api import AppViewMixin
from core.files import signed_url

from . import agent, history
from .models import Conversation, ConversationMessage

ROLES = ["user", "assistant"]
DETAIL_MESSAGES = 500


class ConversationCardSerializer(serializers.Serializer):
    kind = serializers.CharField(max_length=40, help_text="A figure's tool name (sales_summary), or action, drafts, order...")
    title = serializers.CharField(max_length=120, required=False, allow_blank=True)
    kinds = serializers.ListField(child=serializers.CharField(max_length=40), required=False, max_length=6,
                                  help_text="Every card kind when an answer showed several")


class MessageOut(serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=ROLES)
    card = ConversationCardSerializer(allow_null=True)
    audio_url = serializers.SerializerMethodField(help_text="The voice note: a signed link that works for 15 minutes")

    class Meta:
        model = ConversationMessage
        fields = ["id", "role", "text", "card", "audio_url", "audio_seconds", "created_at"]

    def get_audio_url(self, m) -> str | None:
        return signed_url(m.audio) or None


def _latest_question(conv) -> str:
    text = getattr(conv, "last_question_text", None)
    if text is None:  # a single conversation (start, rename, append): one small query
        text = (conv.messages.filter(role="user").exclude(text="").order_by("-seq")
                .values_list("text", flat=True).first())
    return history.cut(history.flat(text or ""), history.SNIPPET_CHARS)


class ConversationOut(serializers.ModelSerializer):
    location = serializers.UUIDField(source="location_id", allow_null=True, read_only=True)
    last_question = serializers.SerializerMethodField(help_text="The person's latest message, cut short")
    has_voice = serializers.SerializerMethodField(help_text="Some messages have voice notes")

    class Meta:
        model = Conversation
        fields = ["id", "source", "title", "language", "last_question", "snippet", "message_count", "has_voice",
                  "started_at", "updated_at", "location"]
        read_only_fields = fields
        extra_kwargs = {"snippet": {"help_text": "Vidhura's latest reply, cut short"}}

    def get_last_question(self, c) -> str:
        return _latest_question(c)

    def get_has_voice(self, c) -> bool:
        found = getattr(c, "voice", None)
        return bool(found) if found is not None else c.messages.exclude(audio="").exists()


class AppendOut(ConversationOut):
    message_ids = serializers.ListField(child=serializers.UUIDField(allow_null=True), read_only=True,
                                        help_text="The saved message for each one sent, in order (null: it was empty)")

    class Meta(ConversationOut.Meta):
        fields = [*ConversationOut.Meta.fields, "message_ids"]
        read_only_fields = fields


class AudioIn(serializers.Serializer):
    audio = serializers.FileField(help_text="webm, ogg, mp4 or mpeg audio, under 8 MB")
    seconds = serializers.FloatField(required=False, min_value=0, max_value=3600)


class ConversationDetailOut(ConversationOut):
    messages = MessageOut(many=True, source="recent", read_only=True)

    class Meta(ConversationOut.Meta):
        fields = [*ConversationOut.Meta.fields, "messages"]
        read_only_fields = fields


class ConversationStartIn(serializers.Serializer):
    source = serializers.ChoiceField(choices=Conversation.Source.choices, default=Conversation.Source.ASK)
    language = serializers.ChoiceField(choices=agent.REPLY_LANGUAGE_CHOICES, default="en")
    title = serializers.CharField(max_length=200, required=False, allow_blank=True,
                                  help_text="Usually left out: the first question becomes the title")
    location = serializers.UUIDField(required=False, allow_null=True, help_text="The outlet in use, if any")


class ConversationRenameIn(serializers.Serializer):
    title = serializers.CharField(max_length=120)


class MessageIn(serializers.Serializer):
    role = serializers.ChoiceField(choices=ROLES)
    text = serializers.CharField(max_length=history.MAX_TEXT, allow_blank=True)
    card = ConversationCardSerializer(required=False, allow_null=True)


class MessagesIn(serializers.Serializer):
    messages = MessageIn(many=True, max_length=50, allow_empty=False)


class ConversationPagination(PageNumberPagination):
    page_size = 30


def default_location(request):
    """The outlet a conversation happened at, when there is only one it could be."""
    from tenancy.models import Location

    allowed = getattr(request, "allowed_location_ids", None)
    if allowed is not None:
        return next(iter(allowed)) if len(allowed) == 1 else None
    ids = list(Location.objects.values_list("id", flat=True)[:2])
    return ids[0] if len(ids) == 1 else None


class ConversationViewSet(AppViewMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin,
                          viewsets.GenericViewSet):
    """This person's conversations with Vidhura, newest first. Nobody else's are reachable, whatever their role."""

    perms = {"read": "ai.chat.use", "write": "ai.chat.use"}
    pin_allowed = True  # Focus mode runs in counter PIN sessions too; each PIN session is one membership
    serializer_class = ConversationOut
    pagination_class = ConversationPagination
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Conversation.all_objects.none()
        qs = Conversation.objects.filter(membership=self.request.membership)
        if self.action != "list":
            return qs
        mine = ConversationMessage.objects.filter(conversation=OuterRef("pk"))
        qs = qs.filter(message_count__gt=0).annotate(
            last_question_text=Subquery(mine.filter(role="user").exclude(text="").order_by("-seq")
                                        .annotate(head=Left("text", 400)).values("head")[:1]),
            voice=Exists(mine.exclude(audio="")))  # a Focus visit where nothing was said isn't worth a row
        p = self.request.query_params
        if (source := p.get("source")) in Conversation.Source.values:
            qs = qs.filter(source=source)
        if q := (p.get("q") or "").strip()[:100]:
            words = Q(title__icontains=q) | Q(id__in=ConversationMessage.objects.filter(text__icontains=q)
                                                 .values("conversation_id"))
            qs = qs.filter(words)
        return qs.order_by("-updated_at")

    def get_serializer_class(self):
        return ConversationDetailOut if self.action == "retrieve" else ConversationOut

    @extend_schema(parameters=[OpenApiParameter("source", str, enum=Conversation.Source.values),
                               OpenApiParameter("q", str, description="Words in the title or any message")])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        conv = self.get_object()
        conv.recent = list(conv.messages.order_by("-seq")[:DETAIL_MESSAGES])[::-1]
        return Response(ConversationDetailOut(conv).data)

    @extend_schema(request=ConversationStartIn, responses={201: ConversationOut})
    def create(self, request):
        ser = ConversationStartIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        location = d.get("location")
        allowed = getattr(request, "allowed_location_ids", None)
        if location is not None and allowed is not None and location not in allowed:
            raise ValidationError({"location": "That outlet isn't one of yours."})
        if location is not None and allowed is None:
            from tenancy.models import Location

            if not Location.objects.filter(id=location).exists():
                raise ValidationError({"location": "That outlet isn't one of yours."})
        conv = history.start(request.membership, source=d["source"], language=d["language"],
                             location_id=location if location is not None else default_location(request),
                             title=d.get("title") or "")
        return Response(ConversationOut(conv).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ConversationRenameIn, responses=ConversationOut)
    def partial_update(self, request, *args, **kwargs):
        conv = self.get_object()
        ser = ConversationRenameIn(data=request.data)
        ser.is_valid(raise_exception=True)
        title = history.cut(ser.validated_data["title"], 120)
        if not title:
            raise ValidationError({"title": "Give it a name."})
        conv.title = title
        conv.save(update_fields=["title"])  # renaming doesn't move it up the list
        return Response(ConversationOut(conv).data)

    @extend_schema(request=MessagesIn, responses=AppendOut)
    @action(detail=True, methods=["post"])
    def messages(self, request, pk=None):
        """Add one or more messages, in order (Focus sends what was heard and said in small batches)."""
        conv = self.get_object()
        ser = MessagesIn(data=request.data)
        ser.is_valid(raise_exception=True)
        saved = history.append(conv, ser.validated_data["messages"])
        conv.message_ids = [m.id if m else None for m in saved]
        return Response(AppendOut(conv).data)

    @extend_schema(request={"multipart/form-data": AudioIn}, responses={201: MessageOut},
                   parameters=[OpenApiParameter("mid", OpenApiTypes.UUID, OpenApiParameter.PATH)])
    @action(detail=True, methods=["post"], url_path=r"messages/(?P<mid>[^/.]+)/audio", parser_classes=[MultiPartParser])
    def audio(self, request, pk=None, mid=None):
        """Keep the voice note for one message: what the person said, or Vidhura's reply as it was read aloud."""
        conv = self.get_object()
        try:
            message = conv.messages.filter(id=mid).first()
        except DjangoValidationError:
            message = None
        if message is None:
            raise NotFound("That message isn't there.")
        ser = AudioIn(data=request.data)
        ser.is_valid(raise_exception=True)
        f = ser.validated_data["audio"]
        kind = history.audio_kind(f)
        if kind is None:
            raise ValidationError({"audio": "Send a voice note (webm, ogg, mp4 or mpeg audio) under 8 MB."})
        history.attach_audio(message, f, kind, ser.validated_data.get("seconds"))
        return Response(MessageOut(message).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        names = list(instance.messages.exclude(audio="").values_list("audio", flat=True))
        instance.delete()
        history.forget_audio(names)  # the voice notes go with it
