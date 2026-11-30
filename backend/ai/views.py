from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin
from metering import credits
from metering.credits import InsufficientCredits

from . import action_tools, actions, agent, analysis, history, voice
from .history_views import default_location
from .llm import AIUnavailable
from .models import Brief, Conversation, PendingAction, Proposal


class ProposalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Proposal
        fields = ["id", "kind", "status", "title", "summary", "evidence", "impact_paise", "payload", "created_at",
                  "decided_at", "expires_at"]


class TurnIn(serializers.Serializer):
    role = serializers.ChoiceField(choices=["user", "assistant"])
    text = serializers.CharField(allow_blank=True)


class AskIn(serializers.Serializer):
    message = serializers.CharField(max_length=2000)
    history = TurnIn(many=True, required=False, default=list)
    language = serializers.ChoiceField(choices=agent.REPLY_LANGUAGE_CHOICES, default="en")
    spoken = serializers.BooleanField(required=False, help_text="Asked by voice: keep the reply short to read aloud")
    screen = serializers.CharField(required=False, allow_blank=True, max_length=60,
                                   help_text="The screen the person is on, e.g. sell")
    conversation = serializers.UUIDField(
        required=False,
        help_text="Carry on this saved conversation: its messages are the history (`history` is then ignored) and "
                  "this question and the answer are added to it. Left out, a new conversation is started, except "
                  "for a question from Focus (screen 'focus'), which keeps its own visit.")


class ActionOut(serializers.ModelSerializer):
    class Meta:
        model = PendingAction
        fields = ["id", "kind", "summary", "status", "result", "params", "created_at", "decided_at"]


class AskOut(serializers.Serializer):
    reply = serializers.CharField()
    tools_used = serializers.ListField(child=serializers.CharField())
    proposals = ProposalSerializer(many=True)
    actions = ActionOut(many=True)
    navigate = serializers.CharField(allow_null=True)
    visuals = serializers.ListField(child=serializers.DictField(), required=False,
                                    help_text="Cards for what was asked: [{type: tool name, data: its figures}]")
    bill = serializers.DictField(allow_null=True, required=False,
                                 help_text="A dictated order for the Sell screen: {lines: [{item, name, qty, note, price_paise, sold_out}], table: {id, name}|null, guests, phone}")
    drafts = serializers.DictField(allow_null=True, required=False,
                                   help_text="Drafts Vidhura prepared to review: {drafts: [{id, kind, title}], review}")
    credits_used = serializers.DecimalField(max_digits=14, decimal_places=3,
                                            help_text="Credits this answer used (every model call it took)")
    credits_value_paise = serializers.IntegerField(help_text="What those credits are worth at the pack price, in paise")
    conversation = serializers.UUIDField(required=False,
                                         help_text="The saved conversation this question and answer went into")
    question_message = serializers.UUIDField(required=False, allow_null=True,
                                             help_text="The saved question, to attach its voice note to")
    answer_message = serializers.UUIDField(required=False, allow_null=True,
                                           help_text="The saved answer, to attach the reply read aloud to")


class BriefOut(serializers.Serializer):
    day = serializers.DateField()
    language = serializers.CharField()
    text = serializers.CharField()


def _is_uuid(value) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _location_ids(request):
    allowed = getattr(request, "allowed_location_ids", None)
    return list(allowed) if allowed is not None else None


def _unavailable(exc) -> Response:
    if isinstance(exc, InsufficientCredits):
        return Response({"detail": "You're out of credits. Top up in Settings → Credits.", "code": "no_credits"},
                        status=status.HTTP_402_PAYMENT_REQUIRED)
    return Response({"detail": "The AI Manager can't be reached right now. Try again in a minute.",
                     "code": "ai_unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class AskView(AppViewMixin, APIView):
    perms = {"write": "ai.chat.use"}

    @extend_schema(request=AskIn, responses=AskOut)
    def post(self, request):
        ser = AskIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        conversation, turns = None, d["history"]
        if d.get("conversation"):
            conversation = Conversation.objects.filter(id=d["conversation"], membership=request.membership).first()
            if conversation is None:
                raise NotFound("That conversation isn't there any more.")
            turns = history.recent_turns(conversation)
        try:
            result = agent.ask(d["message"], tenant=request.tenant, history=turns, language=d["language"],
                               location_ids=_location_ids(request), membership=request.membership,
                               perms=request.perms, spoken=d.get("spoken", False), screen=d.get("screen", ""))
        except (AIUnavailable, InsufficientCredits) as exc:
            return _unavailable(exc)
        open_ = Proposal.objects.filter(status=Proposal.Status.OPEN)[:10]
        actions_ = ActionOut(PendingAction.objects.filter(id__in=[a["action_id"] for a in result["actions"]]),
                             many=True).data
        out = {**result, "actions": actions_, "proposals": ProposalSerializer(open_, many=True).data,
               **credits.spent(credits.used_in_request())}
        # Saved only once answered: a failed question is asked again, not kept. Focus keeps its own visit.
        if conversation is None and d.get("screen") != "focus":
            conversation = history.start(request.membership, language=d["language"],
                                         location_id=default_location(request))
        if conversation is not None:
            asked, answered = history.append(conversation, [
                {"role": "user", "text": history.shown_question(d["message"])},
                {"role": "assistant", "text": result["reply"], "card": history.card_for_answer({**result, "actions": actions_})},
            ])
            out["conversation"] = conversation.id
            out["question_message"] = asked.id if asked else None
            out["answer_message"] = answered.id if answered else None
        return Response(out)


class BriefView(AppViewMixin, APIView):
    perms = {"read": "ai.chat.use"}

    @extend_schema(parameters=[OpenApiParameter("language", str), OpenApiParameter("refresh", bool)],
                   responses=BriefOut)
    def get(self, request):
        language = request.query_params.get("language", "en")
        if language not in agent.LANGUAGES:
            language = "en"
        day = timezone.localdate()
        cached = Brief.objects.filter(day=day, language=language).first()
        if cached and request.query_params.get("refresh") not in ("1", "true"):
            return Response({"day": day, "language": language, "text": cached.text})
        try:
            text = agent.brief(tenant=request.tenant, language=language, location_ids=_location_ids(request),
                               perms=request.perms)
        except (AIUnavailable, InsufficientCredits) as exc:
            return _unavailable(exc)
        Brief.objects.update_or_create(day=day, language=language, defaults={"text": text})
        return Response({"day": day, "language": language, "text": text})


class ProposalViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    perms = {"list": "ai.proposals.view", "refresh": "ai.proposals.view", "apply": "ai.proposals.approve",
             "undo": "ai.proposals.approve", "dismiss": "ai.proposals.approve"}
    serializer_class = ProposalSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Proposal.all_objects.none()
        qs = Proposal.objects.all()
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        return qs[:50]

    @extend_schema(parameters=[OpenApiParameter("status", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=None, responses=ProposalSerializer(many=True))
    @action(detail=False, methods=["post"])
    def refresh(self, request):
        analysis.find_opportunities(request.tenant, _location_ids(request))
        return Response(ProposalSerializer(Proposal.objects.filter(status=Proposal.Status.OPEN), many=True).data)

    def _get(self, pk):
        return Proposal.objects.get(id=pk)

    @extend_schema(request=None, responses=ProposalSerializer)
    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        return Response(ProposalSerializer(actions.apply(self._get(pk), request.membership)).data)

    @extend_schema(request=None, responses=ProposalSerializer)
    @action(detail=True, methods=["post"])
    def undo(self, request, pk=None):
        return Response(ProposalSerializer(actions.undo(self._get(pk), request.membership)).data)

    @extend_schema(request=None, responses=ProposalSerializer)
    @action(detail=True, methods=["post"])
    def dismiss(self, request, pk=None):
        return Response(ProposalSerializer(actions.dismiss(self._get(pk), request.membership)).data)


class ActionViewSet(AppViewMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Actions the AI offered to do. Each happens only when someone confirms it, with their own permissions."""

    perms = {"list": "ai.chat.use", "confirm": "ai.chat.use", "cancel": "ai.chat.use"}
    serializer_class = ActionOut
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PendingAction.all_objects.none()
        qs = PendingAction.objects.all()
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        return qs[:30]

    @extend_schema(parameters=[OpenApiParameter("status", str)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(request=None, responses=ActionOut)
    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        done = action_tools.confirm(self._action(pk), request.membership, request.perms,
                                    _location_ids(request))
        return Response(ActionOut(done).data)

    @extend_schema(request=None, responses=ActionOut)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return Response(ActionOut(action_tools.cancel(self._action(pk))).data)

    def _action(self, pk) -> PendingAction:
        found = PendingAction.objects.select_for_update().filter(id=pk).first() if _is_uuid(pk) else None
        if found is None:
            raise NotFound("That action isn't there any more.")
        return found


# ---- voice --------------------------------------------------------------------------------------------------------------

class VoiceInfoOut(serializers.Serializer):
    available = serializers.BooleanField()
    languages = serializers.ListField(child=serializers.CharField())


class TranscribeIn(serializers.Serializer):
    audio = serializers.FileField()
    seconds = serializers.FloatField(required=False, min_value=0, max_value=600)
    language = serializers.CharField(required=False, allow_blank=True, default="")


class TranscribeOut(serializers.Serializer):
    text = serializers.CharField(allow_blank=True)
    language = serializers.CharField(allow_null=True)


class SpeakIn(serializers.Serializer):
    text = serializers.CharField(max_length=4000)
    language = serializers.CharField(default="en")


def _voice_unavailable(exc) -> Response:
    if isinstance(exc, InsufficientCredits):
        return _unavailable(exc)
    return Response({"detail": "Voice can't be reached right now. Type instead, or try again in a minute.",
                     "code": "voice_unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class VoiceInfoView(AppViewMixin, APIView):
    """Whether server voice is set up, so the app can fall back to the browser's own speech when it isn't."""

    perms = {"read": "ai.chat.use"}

    @extend_schema(responses=VoiceInfoOut)
    def get(self, request):
        return Response({"available": voice.available(), "languages": sorted(voice.LANGUAGES)})


class TranscribeView(AppViewMixin, APIView):
    """Speech to text: a short recorded question (up to 30 seconds). The audio is not kept."""

    perms = {"write": "ai.chat.use"}
    parser_classes = [MultiPartParser]

    @extend_schema(request={"multipart/form-data": TranscribeIn}, responses=TranscribeOut)
    def post(self, request):
        ser = TranscribeIn(data=request.data)
        ser.is_valid(raise_exception=True)
        f = ser.validated_data["audio"]
        kind = (getattr(f, "content_type", "") or "").split(";")[0]
        if f.size > voice.MAX_AUDIO_BYTES or not (kind.startswith("audio/") or kind == "video/webm"):
            return Response({"audio": "Send a short voice clip (under 30 seconds)."}, status=400)
        try:
            result = voice.transcribe(f.read(), kind, seconds=ser.validated_data.get("seconds"),
                                      language=ser.validated_data["language"] or None)
        except (voice.VoiceUnavailable, InsufficientCredits) as exc:
            return _voice_unavailable(exc)
        return Response(result)


CREDIT_HEADERS = [
    OpenApiParameter("X-Credits-Used", str, OpenApiParameter.HEADER, response=[200],
                     description="Credits reading it aloud used, e.g. 2.400"),
    OpenApiParameter("X-Credits-Value-Paise", int, OpenApiParameter.HEADER, response=[200],
                     description="What those credits are worth at the pack price, in paise"),
]


class SpeakView(AppViewMixin, APIView):
    """Text to speech: the AI Manager's reply read aloud, as MP3. What it cost comes in the X-Credits-* headers."""

    perms = {"write": "ai.chat.use"}

    @extend_schema(request=SpeakIn, responses={(200, "audio/mpeg"): bytes}, parameters=CREDIT_HEADERS)
    def post(self, request):
        ser = SpeakIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            audio = voice.speak(ser.validated_data["text"], ser.validated_data["language"])
        except (voice.VoiceUnavailable, InsufficientCredits) as exc:
            return _voice_unavailable(exc)
        except ValueError as exc:
            return Response({"text": str(exc)}, status=400)
        response = HttpResponse(audio, content_type="audio/mpeg")
        response["Cache-Control"] = "no-store"
        cost = credits.spent(credits.used_in_request())
        response["X-Credits-Used"] = str(cost["credits_used"])
        response["X-Credits-Value-Paise"] = str(cost["credits_value_paise"])
        return response


class RealtimeSessionIn(serializers.Serializer):
    language = serializers.ChoiceField(choices=agent.REPLY_LANGUAGE_CHOICES, required=False)


class RealtimeToolIn(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    arguments = serializers.CharField(required=False, allow_blank=True, help_text="The JSON the voice model sent")


class RealtimeUsageIn(serializers.Serializer):
    usage = serializers.DictField()
    model = serializers.CharField(required=False, allow_blank=True)


class RealtimeUsageOut(serializers.Serializer):
    ok = serializers.BooleanField()
    credits_used = serializers.DecimalField(max_digits=14, decimal_places=3,
                                            help_text="Credits this voice reply used")
    credits_value_paise = serializers.IntegerField(help_text="What those credits are worth at the pack price, in paise")


class RealtimeSessionView(AppViewMixin, APIView):
    """Focus mode: a short-lived key for two-way voice with Vidhura (OpenAI Realtime over WebRTC)."""

    perms = {"write": "ai.chat.use"}
    pin_allowed = True

    @extend_schema(request=RealtimeSessionIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from .realtime import RealtimeUnavailable, mint

        ser = RealtimeSessionIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            out = mint(request.tenant, request.membership, ser.validated_data.get("language") or "en")
        except RealtimeUnavailable:
            return Response({"detail": "Voice isn't available right now. Try again in a minute.",
                             "code": "realtime_unavailable"}, status=503)
        except InsufficientCredits as exc:
            return _unavailable(exc)
        return Response(out, status=201)


class RealtimeToolView(AppViewMixin, APIView):
    """Run a tool the voice model asked for, with this person's permissions (actions still wait for a yes)."""

    perms = {"write": "ai.chat.use"}
    pin_allowed = True

    @extend_schema(request=RealtimeToolIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        import json

        from . import suggestions
        from .operations import acting_as
        from .realtime import run_tool

        ser = RealtimeToolIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            args = json.loads(ser.validated_data.get("arguments") or "{}") or {}
        except ValueError:
            args = {}
        with acting_as(request):  # app operations run in this same sign-in (a counter PIN session stays one)
            out = run_tool(ser.validated_data["name"], args, tenant=request.tenant, membership=request.membership,
                           perms=request.perms, location_ids=_location_ids(request))
            # A job just finished: the one thing worth bringing up now (if any) rides on the result.
            suggestions.after_tool(ser.validated_data["name"], out, request.membership, request.perms,
                                   _location_ids(request))
        out["actions"] = ActionOut(out.get("actions") or [], many=True).data
        return Response(out)


class RealtimeUsageView(AppViewMixin, APIView):
    """Meter one Focus mode voice reply (tokens as OpenAI reported them) and say what it used."""

    perms = {"write": "ai.chat.use"}
    pin_allowed = True

    @extend_schema(request=RealtimeUsageIn, responses=RealtimeUsageOut)
    def post(self, request):
        from .realtime import record_usage

        ser = RealtimeUsageIn(data=request.data)
        ser.is_valid(raise_exception=True)
        record_usage(ser.validated_data["usage"], ser.validated_data.get("model") or "")
        return Response({"ok": True, **credits.spent(credits.used_in_request())})
