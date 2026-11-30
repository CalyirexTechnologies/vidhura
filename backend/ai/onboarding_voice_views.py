"""Sign-up by voice (ai/onboarding_voice.py): a key for the voice session, and metering for each reply.

Signed in, no business needed (the business is what is being set up). Counter PIN sessions can't use these.
"""

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from access.api import AppViewMixin

from . import onboarding_voice


class OnboardingVoiceIn(serializers.Serializer):
    language = serializers.ChoiceField(choices=list(onboarding_voice.LANGUAGES.items()), default="en",
                                       help_text="The language the sign-up screen is in")


class OnboardingVoiceOut(serializers.Serializer):
    client_secret = serializers.CharField(help_text="A short-lived OpenAI Realtime key for this one session")
    expires_at = serializers.IntegerField(allow_null=True)
    model = serializers.CharField()
    voice = serializers.CharField()
    max_seconds = serializers.IntegerField(help_text="Hang up after this long")


class OnboardingVoiceUsageIn(serializers.Serializer):
    usage = serializers.DictField()


class OnboardingVoiceUsageOut(serializers.Serializer):
    ok = serializers.BooleanField()
    stop = serializers.BooleanField(help_text="The session has run its 10 minutes: hang up")


class OnboardingVoiceSessionView(AppViewMixin, APIView):
    """Sign-up by voice: a short-lived key for Vidhura to ask the sign-up questions (OpenAI Realtime over WebRTC).
    One every 30 seconds per person."""

    tenant_required = False

    @extend_schema(request=OnboardingVoiceIn, responses={201: OnboardingVoiceOut})
    def post(self, request):
        ser = OnboardingVoiceIn(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            out = onboarding_voice.mint(request.user, ser.validated_data["language"])
        except onboarding_voice.OnboardingVoiceThrottled as exc:
            response = Response({"detail": f"Voice set-up was just started. Try again in {exc.retry_after} seconds.",
                                 "code": "throttled", "retry_after": exc.retry_after}, status=429)
            response["Retry-After"] = str(exc.retry_after)
            return response
        except onboarding_voice.RealtimeUnavailable:
            return Response({"detail": "Voice isn't available right now. You can fill the form in by hand.",
                             "code": "realtime_unavailable"}, status=503)
        return Response(out, status=201)


class OnboardingVoiceUsageView(AppViewMixin, APIView):
    """Meter one sign-up voice reply (tokens as OpenAI reported them). The platform pays for sign-up."""

    tenant_required = False

    @extend_schema(request=OnboardingVoiceUsageIn, responses=OnboardingVoiceUsageOut)
    def post(self, request):
        ser = OnboardingVoiceUsageIn(data=request.data)
        ser.is_valid(raise_exception=True)
        onboarding_voice.record_usage(ser.validated_data["usage"])
        return Response({"ok": True, "stop": onboarding_voice.over_time(request.user)})
