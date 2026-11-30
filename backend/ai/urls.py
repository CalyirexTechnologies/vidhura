from django.urls import path
from rest_framework.routers import SimpleRouter

from .entry_views import EntryApproveAllView, EntryDraftView, EntryKindsView, EntryListView, EntryReadView
from .history_views import ConversationViewSet
from .onboarding_voice_views import OnboardingVoiceSessionView, OnboardingVoiceUsageView
from .views import (
    ActionViewSet,
    AskView,
    BriefView,
    ProposalViewSet,
    RealtimeSessionView,
    RealtimeToolView,
    RealtimeUsageView,
    SpeakView,
    TranscribeView,
    VoiceInfoView,
)

router = SimpleRouter()
router.register("ai/proposals", ProposalViewSet, basename="proposal")
router.register("ai/actions", ActionViewSet, basename="ai-action")
router.register("ai/conversations", ConversationViewSet, basename="ai-conversation")

urlpatterns = [
    path("ai/ask/", AskView.as_view()),
    path("ai/realtime/session/", RealtimeSessionView.as_view()),
    path("ai/realtime/tool/", RealtimeToolView.as_view()),
    path("ai/realtime/usage/", RealtimeUsageView.as_view()),
    path("ai/realtime/onboarding-session/", OnboardingVoiceSessionView.as_view()),
    path("ai/realtime/onboarding-usage/", OnboardingVoiceUsageView.as_view()),
    path("ai/entries/", EntryListView.as_view()),
    path("ai/entries/kinds/", EntryKindsView.as_view()),
    path("ai/entries/read/", EntryReadView.as_view()),
    path("ai/entries/approve-all/", EntryApproveAllView.as_view()),
    path("ai/entries/<uuid:pk>/", EntryDraftView.as_view()),
    path("ai/brief/", BriefView.as_view()),
    path("ai/voice/", VoiceInfoView.as_view()),
    path("ai/voice/transcribe/", TranscribeView.as_view()),
    path("ai/voice/speak/", SpeakView.as_view()),
    *router.urls,
]
