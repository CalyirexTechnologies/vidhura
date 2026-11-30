"""Sign-up by voice (ai/onboarding_voice.py): a voice key for someone setting up a business, no business needed."""

import json
import time
from unittest import mock

import pytest

from ai import onboarding_voice
from ai.realtime import SCRIPT_HINT

pytestmark = pytest.mark.django_db

SESSION = "/api/ai/realtime/onboarding-session/"
USAGE = "/api/ai/realtime/onboarding-usage/"


@pytest.fixture
def openai(settings):
    """OpenAI's client_secrets call, mocked: returns a test key and keeps what was sent."""
    settings.OPENAI = {**settings.OPENAI, "API_KEY": "sk-test", "REALTIME_MODEL": "gpt-realtime-2.1",
                       "REALTIME_VOICE": "marin", "REALTIME_TRANSCRIBE": "gpt-4o-mini-transcribe"}
    sent = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"value": "ek_test", "expires_at": 1_800_000_000}).encode()

    def urlopen(req, timeout=None):
        sent.append({"url": req.full_url, "body": json.loads(req.data)})
        return Reply()

    with mock.patch.object(onboarding_voice.urllib.request, "urlopen", side_effect=urlopen):
        yield sent


def test_needs_sign_in(api, openai):
    r = api().post(SESSION, {"language": "en"}, format="json")
    assert r.status_code in (401, 403)
    assert api().post(USAGE, {"usage": {}}, format="json").status_code in (401, 403)
    assert openai == []


def test_mints_without_a_business(api, make_user, openai):
    person = make_user("New Owner")  # no business yet, and no X-Tenant-Id header
    r = api(person).post(SESSION, {"language": "kn"}, format="json")
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["client_secret"] == "ek_test"
    assert body["model"] == "gpt-realtime-2.1" and body["voice"] == "marin"
    assert body["max_seconds"] == 600
    session = openai[0]["body"]["session"]
    assert openai[0]["url"].endswith("/v1/realtime/client_secrets")
    # The same audio set-up as Focus mode.
    assert session["audio"]["input"]["noise_reduction"] == {"type": "near_field"}
    assert session["audio"]["input"]["turn_detection"] == {"type": "semantic_vad", "eagerness": "low"}
    assert session["audio"]["input"]["transcription"]["prompt"] == SCRIPT_HINT
    assert session["audio"]["input"]["transcription"]["language"] == "kn"
    assert session["audio"]["output"]["voice"] == "marin"
    # Sign-up tools only: nothing that reads or changes a business.
    names = {t["name"] for t in session["tools"]}
    assert {"search_business", "choose_business", "enter_manually", "set_kind", "set_not_listed", "set_owner",
            "set_language", "set_outlets", "review", "create_business"} <= names
    assert not names & {"sales_summary", "confirm_action", "create_bill", "open_screen", "read"}
    kinds = next(t for t in session["tools"] if t["name"] == "set_kind")["parameters"]["properties"]["kind"]["enum"]
    assert "cafe" in kinds and "custom" not in kinds and "services" not in kinds


def test_other_languages_are_refused(api, make_user, openai):
    r = api(make_user()).post(SESSION, {"language": "ta"}, format="json")
    assert r.status_code == 400
    assert openai == []


def test_one_session_every_30_seconds(api, make_user, openai):
    person, other = make_user("A"), make_user("B")
    assert api(person).post(SESSION, {}, format="json").status_code == 201
    again = api(person).post(SESSION, {}, format="json")
    assert again.status_code == 429
    assert again.json()["code"] == "throttled"
    assert 1 <= again.json()["retry_after"] <= 30
    assert again["Retry-After"]
    assert api(other).post(SESSION, {}, format="json").status_code == 201  # per person
    assert len(openai) == 2
    with mock.patch.object(onboarding_voice.time, "time", return_value=time.time() + 31):
        from django.core.cache import cache

        cache.delete(f"onb-voice:last:{person.pk}")  # locmem keeps its own clock: expire it as time would
        assert api(person).post(SESSION, {}, format="json").status_code == 201


def test_no_key_means_unavailable(api, make_user, settings):
    settings.OPENAI = {**settings.OPENAI, "API_KEY": ""}
    r = api(make_user()).post(SESSION, {}, format="json")
    assert r.status_code == 503
    assert r.json()["code"] == "realtime_unavailable"


def test_usage_is_metered_with_no_business(api, make_user, settings):
    from metering.models import CostEvent, CreditEntry

    settings.OPENAI = {**settings.OPENAI, "REALTIME_MODEL": "gpt-realtime-2.1"}
    person = make_user("New Owner")
    usage = {"input_token_details": {"text_tokens": 900, "audio_tokens": 300, "cached_tokens": 100},
             "output_token_details": {"text_tokens": 40, "audio_tokens": 500}}
    r = api(person).post(USAGE, {"usage": usage}, format="json")
    assert r.status_code == 200, r.content
    assert r.json() == {"ok": True, "stop": False}
    event = CostEvent.objects.get(feature=onboarding_voice.FEATURE)
    assert event.tenant_id is None and event.user_id == person.id  # the platform pays for sign-up
    assert event.provider == "openai" and event.sku == "gpt-realtime-2.1"
    assert event.quantities == {"text_input_tokens": 900, "audio_input_tokens": 300, "cached_input_tokens": 100,
                                "text_output_tokens": 40, "audio_output_tokens": 500}
    assert event.cost_inr_paise > 0
    assert not CreditEntry.all_objects.filter(cost_event=event).exists()  # no credits used
    # An empty reply records nothing.
    api(person).post(USAGE, {"usage": {}}, format="json")
    assert CostEvent.objects.filter(feature=onboarding_voice.FEATURE).count() == 1


def test_usage_says_stop_after_ten_minutes(api, make_user, openai):
    person = make_user()
    assert api(person).post(SESSION, {}, format="json").status_code == 201
    assert api(person).post(USAGE, {"usage": {}}, format="json").json()["stop"] is False
    with mock.patch.object(onboarding_voice.time, "time", return_value=time.time() + 601):
        assert api(person).post(USAGE, {"usage": {}}, format="json").json()["stop"] is True


def test_instructions_languages_and_confirm_before_create():
    text = onboarding_voice.instructions("hi")
    for language in ("English", "Hindi", "Kannada", "Telugu"):
        assert language in text
    assert "never Urdu" in text
    assert "Shall I set it up?" in text
    assert "Never call create_business without that yes" in text
    assert "Only a clear yes" in text
    assert "Never invent a detail" in text
    assert "in Hindi" in text  # the greeting is in the screen's language
    create = next(t for t in onboarding_voice.tool_specs() if t["name"] == "create_business")
    assert "clearly said yes" in create["description"]
