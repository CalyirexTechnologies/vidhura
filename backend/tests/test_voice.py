"""Voice: speech to text and text to speech through the provider, metered, with a clean fallback when it's off."""

import base64

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.context import tenant_context

from .test_sales import shop  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def sarvam(settings, monkeypatch):
    from ai import voice

    settings.VOICE = {**settings.VOICE, "SARVAM_API_KEY": "test-key", "TTS_PROVIDER": "sarvam"}
    calls = []

    def fake_post(url, body, content_type, timeout=30):
        calls.append((url, body, content_type))
        if url == voice.STT_URL:
            return {"transcript": " ಹಾಲು ಎಷ್ಟು ಉಳಿದಿದೆ? ", "language_code": "kn-IN", "language_probability": 0.98}
        return {"audios": [base64.b64encode(b"ID3fake-mp3").decode()]}

    monkeypatch.setattr(voice, "_post", fake_post)
    return calls


def test_a_spoken_question_becomes_text_and_the_reply_is_spoken(shop, api, sarvam):  # noqa: F811
    from metering.models import CostEvent

    owner = api(shop["owner"], shop["tenant"])
    assert owner.get("/api/ai/voice/").json()["available"] is True
    clip = SimpleUploadedFile("q.webm", b"\x1aE\xdf\xa3" + b"0" * 20000, content_type="audio/webm;codecs=opus")
    r = owner.post("/api/ai/voice/transcribe/", {"audio": clip, "seconds": "3.2"}, format="multipart")
    assert r.status_code == 200 and r.json() == {"text": "ಹಾಲು ಎಷ್ಟು ಉಳಿದಿದೆ?", "language": "kn"}
    assert b'name="language_code"\r\n\r\nunknown' in sarvam[0][1]  # the language is detected
    spoken = owner.post("/api/ai/voice/speak/", {"text": "ಹಾಲು 5 ಲೀಟರ್ ಉಳಿದಿದೆ.", "language": "kn"}, format="json")
    assert spoken.status_code == 200 and spoken["Content-Type"] == "audio/mpeg" and spoken.content == b"ID3fake-mp3"
    assert b'"language_code": "kn-IN"' in sarvam[1][1]
    with tenant_context(shop["tenant"].id):
        events = {e.feature: e for e in CostEvent.objects.filter(provider="sarvam")}
        assert events["voice.stt"].quantities == {"seconds": 5.0}  # never less than the clip's size suggests
        assert events["voice.tts"].quantities == {"characters": len("ಹಾಲು 5 ಲೀಟರ್ ಉಳಿದಿದೆ.")}


def test_replies_are_spoken_in_the_marin_voice_and_sarvam_steps_in_when_openai_fails(  # noqa: F811
        shop, api, settings, sarvam, monkeypatch):  # noqa: F811
    from ai import voice
    from metering.models import CostEvent

    settings.VOICE = {**settings.VOICE, "TTS_PROVIDER": "openai"}
    settings.OPENAI = {**settings.OPENAI, "API_KEY": "test-openai"}
    sent = []
    monkeypatch.setattr(voice, "_openai_post", lambda body: sent.append(body) or b"ID3marin")
    owner = api(shop["owner"], shop["tenant"])
    r = owner.post("/api/ai/voice/speak/", {"text": "Aaj 42 bill hue.", "language": "hi"}, format="json")
    assert r.status_code == 200 and r.content == b"ID3marin"
    assert sent[0]["voice"] == "marin" and "Hindi" in sent[0]["instructions"]
    with tenant_context(shop["tenant"].id):
        assert CostEvent.objects.filter(provider="openai", feature="voice.tts").count() == 1

    def down(body):
        raise voice.VoiceUnavailable("voice provider returned 500")

    monkeypatch.setattr(voice, "_openai_post", down)
    r = owner.post("/api/ai/voice/speak/", {"text": "Hello", "language": "en"}, format="json")
    assert r.status_code == 200 and r.content == b"ID3fake-mp3"  # Sarvam spoke instead


def test_voice_falls_back_cleanly_when_it_is_not_set_up(shop, api, settings):  # noqa: F811
    settings.VOICE = {**settings.VOICE, "SARVAM_API_KEY": ""}
    settings.OPENAI = {**settings.OPENAI, "API_KEY": ""}
    owner = api(shop["owner"], shop["tenant"])
    assert owner.get("/api/ai/voice/").json()["available"] is False
    r = owner.post("/api/ai/voice/speak/", {"text": "Hello", "language": "en"}, format="json")
    assert r.status_code == 503 and r.json()["code"] == "voice_unavailable"
    page = SimpleUploadedFile("x.html", b"<html>", content_type="text/html")
    assert owner.post("/api/ai/voice/transcribe/", {"audio": page}, format="multipart").status_code == 400


def test_a_question_in_any_indian_language_gets_a_reply_in_it(shop, api):  # noqa: F811
    from ai import agent

    with tenant_context(shop["tenant"].id):
        prompt = agent.system_prompt(shop["tenant"], "kn")
        assert "four languages: English, Hindi, Kannada and Telugu" in prompt and "reply in Kannada" in prompt
        assert "Never reply in Urdu" in prompt


def test_a_reply_is_spoken_in_the_language_it_is_written_in():
    from ai.voice import written_in

    assert written_in("आज की बिक्री ₹10,820 हुई।", "en") == "hi"
    assert written_in("ಇವತ್ತು 42 ಬಿಲ್ ಆಯ್ತು.", "en") == "kn"
    assert written_in("Aaj 42 bill hue.", "hi") == "hi"  # Hinglish in Roman letters keeps the chosen language
    assert written_in("Today 42 bills.", "en") == "en"
