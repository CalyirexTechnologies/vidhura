"""Voice for the AI Manager: listen (speech to text) through Sarvam in 11 Indian languages, and speak the replies in
OpenAI's marin voice (Sarvam speaks when OpenAI is off or fails). Both are metered like every other paid call;
neither stores the audio.
"""

import base64
import json
import logging
import urllib.error
import urllib.request
import uuid

from django.conf import settings

from metering import credits
from metering.services import record_cost

log = logging.getLogger(__name__)

STT_URL = "https://api.sarvam.ai/speech-to-text"
TTS_URL = "https://api.sarvam.ai/text-to-speech"
OPENAI_TTS_URL = "https://api.openai.com/v1/audio/speech"
LANGUAGES = {"en", "hi", "kn", "te", "ta", "ml", "mr", "bn", "gu", "pa", "od"}
MAX_SECONDS = 30  # the quick (non-batch) API is for short clips
MAX_AUDIO_BYTES = 3_000_000
MAX_SPEAK_CHARS = 2500
LANGUAGE_NAMES = {"en": "Indian English", "hi": "Hindi", "kn": "Kannada", "te": "Telugu", "ta": "Tamil",
                  "ml": "Malayalam", "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "od": "Odia"}


class VoiceUnavailable(Exception):
    pass


def _cfg() -> dict:
    return settings.VOICE


def available() -> bool:
    return bool(_cfg()["SARVAM_API_KEY"])


def _post(url: str, body: bytes, content_type: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "api-subscription-key": _cfg()["SARVAM_API_KEY"], "Content-Type": content_type, "User-Agent": "vidhura"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = (e.read() or b"")[:300]
        log.warning("Sarvam %s returned %s: %s", url, e.code, detail)
        raise VoiceUnavailable(f"voice provider returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise VoiceUnavailable(str(e)) from None


def transcribe(audio: bytes, content_type: str, *, seconds: float | None = None, language: str | None = None) -> dict:
    """Speech to text. The language is detected unless one is given. Returns {text, language}."""
    if not available():
        raise VoiceUnavailable("no voice key")
    # Bill what the clip really is: the browser's duration when sent, never less than the size suggests
    # (bytes per second for each format at the low bitrates browsers and phones record at).
    rate = 16000 if "mpeg" in content_type or "mp3" in content_type else 32000 if "wav" in content_type \
        else 8000 if "mp4" in content_type or "aac" in content_type else 4000  # opus in webm/ogg
    by_size = len(audio) / rate
    secs = max(1.0, min(float(MAX_SECONDS), max(seconds or 0, by_size)))
    credits.ensure_available("voice.stt", {"seconds": secs})
    boundary = uuid.uuid4().hex
    fields = {"model": _cfg()["STT_MODEL"], "mode": "transcribe",
              "language_code": f"{language}-IN" if language in LANGUAGES else "unknown"}
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in fields.items()]
    ext = "webm" if "webm" in content_type else "ogg" if "ogg" in content_type else "mp4" if "mp4" in content_type \
        else "wav" if "wav" in content_type else "mp3"
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="clip.{ext}"\r\n'
                 f"Content-Type: {content_type}\r\n\r\n".encode() + audio + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    data = _post(STT_URL, b"".join(parts), f"multipart/form-data; boundary={boundary}")
    record_cost(feature="voice.stt", module="ai", provider="sarvam", sku=_cfg()["STT_MODEL"],
                quantities={"seconds": round(secs, 1)})
    code = (data.get("language_code") or "").split("-")[0]
    return {"text": (data.get("transcript") or "").strip(), "language": code if code in SUPPORTED else None}


# Unicode blocks of the Indian scripts, so a reply is spoken in the language it is written in.
_SCRIPTS = [((0x0900, 0x097F), "hi"), ((0x0C00, 0x0C7F), "te"), ((0x0C80, 0x0CFF), "kn")]
SUPPORTED = {"en", "hi", "kn", "te"}  # Vidhura speaks English, Hindi, Kannada and Telugu


def written_in(text: str, fallback: str) -> str:
    """The language a text is written in, from its script (Devanagari → Hindi, Kannada script → Kannada…). Roman
    letters keep the fallback, so Hinglish and English follow the person's chosen language."""
    counts: dict[str, int] = {}
    for ch in text:
        o = ord(ch)
        for (lo, hi), lang in _SCRIPTS:
            if lo <= o <= hi:
                counts[lang] = counts.get(lang, 0) + 1
                break
    if not counts:
        return fallback
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    letters = sum(1 for ch in text if ch.isalpha())
    return lang if n >= max(3, letters * 0.3) else fallback


def _openai_key() -> str:
    return settings.OPENAI.get("API_KEY", "")


def _openai_post(body: dict) -> bytes:
    req = urllib.request.Request(OPENAI_TTS_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {_openai_key()}", "Content-Type": "application/json", "User-Agent": "vidhura"})
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        log.warning("OpenAI speech returned %s: %s", e.code, (e.read() or b"")[:300])
        raise VoiceUnavailable(f"voice provider returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise VoiceUnavailable(str(e)) from None


def _speak_openai(text: str, lang: str) -> bytes:
    cfg = _cfg()
    audio = _openai_post({
        "model": cfg["OPENAI_TTS_MODEL"], "voice": cfg["OPENAI_TTS_VOICE"], "input": text, "response_format": "mp3",
        "instructions": f"Speak in {LANGUAGE_NAMES[lang]}. Speak up: bright, confident and well projected, warm and clear, "
                        "like a calm shop manager talking across a busy counter. "
                        "Say amounts in rupees naturally."})
    if not audio:
        raise VoiceUnavailable("no audio returned")
    record_cost(feature="voice.tts", module="ai", provider="openai", sku=cfg["OPENAI_TTS_MODEL"],
                quantities={"characters": len(text)})
    return audio


def speak(text: str, language: str) -> bytes:
    """Text to speech. Returns MP3 bytes."""
    use_openai = _cfg().get("TTS_PROVIDER") == "openai" and bool(_openai_key())
    if not (use_openai or available()):
        raise VoiceUnavailable("no voice key")
    text = " ".join(text.split())[:MAX_SPEAK_CHARS]
    if not text:
        raise ValueError("Nothing to say.")
    lang = written_in(text, language if language in LANGUAGES else "en")  # speak it in the language it is in
    credits.ensure_available("voice.tts", {"characters": len(text)})
    if use_openai:
        try:
            return _speak_openai(text, lang)
        except VoiceUnavailable:
            if not available():
                raise
            log.warning("OpenAI speech failed; Sarvam speaks this reply")
    data = _post(TTS_URL, json.dumps({
        "text": text, "language_code": f"{lang}-IN", "model": _cfg()["TTS_MODEL"], "speaker": _cfg()["TTS_SPEAKER"],
        "output_audio_codec": "mp3", "speech_sample_rate": 24000, "pace": _cfg()["TTS_PACE"],
    }).encode(), "application/json", timeout=45)
    audios = data.get("audios") or []
    if not audios:
        raise VoiceUnavailable("no audio returned")
    record_cost(feature="voice.tts", module="ai", provider="sarvam", sku=_cfg()["TTS_MODEL"],
                quantities={"characters": len(text)})
    return b"".join(base64.b64decode(a) for a in audios)
