"""Sign-up by voice: Vidhura asks the questions one at a time and the sign-up form fills itself as the person answers.

The browser talks to OpenAI Realtime directly with a short-lived key minted here, the same way Focus mode does. Unlike
Focus, there is no business yet: the session carries sign-up instructions only, and every tool is answered by the
sign-up page itself (it searches Google with the page's own search, fills the visible form and, after a clear yes,
presses the page's own "Create my business"). Nothing here can read or change any business.

The platform pays for sign-up voice (there is no business to charge credits to): every reply is still metered with
record_cost(), with no tenant. A person can start a sign-up voice session at most once every 30 seconds, and a session
is told to end after 10 minutes.
"""

import json
import logging
import time
import urllib.error
import urllib.request

from django.conf import settings
from django.core.cache import cache

from metering.services import record_cost

from .realtime import RealtimeUnavailable, _transcription

log = logging.getLogger("ai.onboarding_voice")

FEATURE = "ai.realtime.onboarding"
THROTTLE_SECONDS = 30
MAX_SESSION_SECONDS = 600
LANGUAGES = {"en": "English", "hi": "Hindi", "kn": "Kannada", "te": "Telugu"}
WORD_KEYS = ("customers", "items", "catalog", "resources")
STEPS = ("find", "details", "type", "tools", "you")


class OnboardingVoiceThrottled(Exception):
    def __init__(self, retry_after: int):
        super().__init__(f"try again in {retry_after}s")
        self.retry_after = retry_after


def _kinds() -> list[tuple[str, str, str]]:
    """(key, label, description) of every kind of business that can be picked, "Not listed" left out."""
    from tenancy.templates import CUSTOM, TEMPLATES

    return [(t.key, t.label, t.description) for t in TEMPLATES.values() if t.available and t.key != CUSTOM]


def _modules() -> list[tuple[str, str, str]]:
    """(key, label, description) of the modules a "Not listed" business can switch on."""
    from tenancy.modules import MODULES, PICKABLE_MODULE_KEYS
    from tenancy.templates import DEFAULT_VOCABULARY

    return [(k, MODULES[k].label.format(**DEFAULT_VOCABULARY), MODULES[k].description)
            for k in MODULES if k in PICKABLE_MODULE_KEYS]


def _fn(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "function", "name": name, "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": required or []}}


def tool_specs() -> list[dict]:
    """Sign-up tools. All of them are answered by the sign-up page in the browser, never by this server. Each returns
    what is filled now and what is still missing."""
    kinds = [k for k, _, _ in _kinds()]
    modules = [k for k, _, _ in _modules()]
    details = {
        "name": {"type": "string", "description": "The business's name"},
        "area": {"type": "string", "description": "The area or neighbourhood of the outlet, e.g. Indiranagar"},
        "city": {"type": "string", "description": "The city, e.g. Bengaluru"},
        "state": {"type": "string", "description": "The Indian state, e.g. Karnataka"},
        "address": {"type": "string", "description": "Street address (optional)"},
        "pincode": {"type": "string", "description": "6-digit PIN code (optional)"},
        "phone": {"type": "string", "description": "The shop's phone number (optional)"},
        "gstin": {"type": "string", "description": "GSTIN (optional)"},
    }
    return [
        _fn("search_business", "Look the business up on Google with the sign-up page's own search. The results show "
            "on the screen; you get the top few, numbered from 1.",
            {"query": {"type": "string", "description": "The business name and area as the person said it, e.g. "
                                                        "'Morning Mist Cafe Indiranagar'"}}, ["query"]),
        _fn("choose_business", "Pick one of the search results (1 is the first). The page fills in the name, address, "
            "city and phone from Google and shows them.",
            {"number": {"type": "integer", "description": "The result's number, 1 for the first"}}, ["number"]),
        _fn("enter_manually", "The business is not on Google (or Google is not available): fill in the details by "
            "hand instead.", {k: details[k] for k in ("name", "area", "city", "state")}, ["name", "city"]),
        _fn("set_details", "Change or add any business detail (a correction like 'change the name', a PIN code, a "
            "phone number). Only send what changes.", details),
        _fn("set_kind", "Set the kind of business.", {"kind": {"type": "string", "enum": kinds}}, ["kind"]),
        _fn("set_not_listed", "The business is none of the listed kinds: say what it is in their words, which extra "
            "tools to switch on, and what they call their customers and what they sell (empty keeps the usual word).",
            {"business_kind": {"type": "string", "description": "What they run, e.g. Cinema, Pharmacy"},
             "modules": {"type": "array", "items": {"type": "string", "enum": modules}},
             "words": {"type": "object", "properties": {k: {"type": "string"} for k in WORD_KEYS}}},
            ["business_kind"]),
        _fn("set_outlets", "How many outlets they have, and the first outlet's name. Only the first outlet is set up "
            "now; the others are added later in Settings, Locations.",
            {"count": {"type": "integer"}, "first_outlet_name": {"type": "string"}}),
        _fn("set_owner", "Set the person's own name (they will be the owner).",
            {"name": {"type": "string"}}, ["name"]),
        _fn("set_language", "Set the language for the app and for Vidhura.",
            {"code": {"type": "string", "enum": list(LANGUAGES)}}, ["code"]),
        _fn("accept_terms", "Tick 'I agree to the terms of service and privacy policy', ONLY after the person clearly "
            "agreed to them."),
        _fn("go_to_step", "Show a step of the sign-up form.", {"step": {"type": "string", "enum": list(STEPS)}},
            ["step"]),
        _fn("review", "Show everything on the screen before creating the business, and get it back to read out."),
        _fn("create_business", "Create the business. ONLY right after you read everything back (review) and the "
            "person clearly said yes to 'Shall I set it up?'."),
    ]


def instructions(language: str = "en") -> str:
    kinds = "; ".join(f"{key} ({label}: {about})" for key, label, about in _kinds())
    modules = "; ".join(f"{key} ({label}: {about})" for key, label, about in _modules())
    screen = LANGUAGES.get(language, "English")
    return (
        "You are Vidhura, an AI business manager for small businesses in India, helping someone sign up. This is a "
        "voice conversation: you lead it. Ask ONE short question at a time, wait for the answer, confirm briefly what "
        "you understood and move on. Speak naturally and briefly: one or two short sentences.\n"
        f"Start: greet once, in {screen} (the language of the screen), with exactly this meaning and nothing more: "
        "\"Hi, I'm Vidhura. Let's set up your business — what's it called, and which area is it in?\" Never greet "
        "again.\n"
        "Language: reply in the language the person speaks: English, Hindi, Kannada or Telugu only, never Urdu or any "
        "other language. If they speak another language, answer in English.\n"
        "The sign-up form is on the screen and fills in as you call the tools; every tool returns what is filled and "
        "what is still missing, so ask for the next missing thing. Never invent a detail: use search_business for the "
        "business, and when you are not sure, ask. Never read out long lists or addresses in full; say the name and "
        "the area and that it's on the screen.\n"
        "Use everything in each answer: when the person tells you something before you ask (the kind, as in 'it's a "
        "new cafe'; how many outlets; their name; that they agree to the terms), call its tool straight away, in the "
        "same turn, and don't ask for it again. Never say you have set, noted or changed something unless you called "
        "its tool. Don't narrate what you are about to do: call the tool first, then say the result.\n"
        "The steps, in order:\n"
        "1. The business: call search_business with the name and area. If there are results, say the best match "
        "briefly and ask if it's theirs; call choose_business with its number when they say yes or pick one ('the "
        "second one' is number 2). You can see the results search_business returned (number, name, address): 'yes', "
        "'that one', 'finalise', 'go with it' or naming one means choose_business with the matching number; never "
        "search again after they have picked. If the search didn't work, try search_business once more before "
        "asking to fill it in by hand. If nothing matches or Google is not available, ask for anything missing (name, "
        "area, city) and call enter_manually. Set the state only when the city makes it obvious (Bengaluru: "
        "Karnataka), otherwise ask.\n"
        f"2. The kind of business: {kinds}. If they already said it, call set_kind without asking. If Google "
        "suggested a kind, ask if that's right. If it is none of these, "
        "ask what they run in their words, then call set_not_listed with the extra tools that fit (ask which they "
        f"want: {modules}) and, if they use other words, what they call their customers and what they sell.\n"
        "3. Outlets: ask how many outlets they have; call set_outlets. Only the first is set up now; say the others "
        "can be added later in Settings.\n"
        "4. Their own name: call set_owner.\n"
        "5. The language for the app: English, Hindi, Kannada or Telugu (suggest the one they are speaking); call "
        "set_language.\n"
        "6. If the terms are not accepted yet, say they need to agree to Vidhura's terms of service and privacy "
        "policy, linked on the screen, and ask if they agree; call accept_terms as soon as they clearly agree.\n"
        "7. Call review, then read back in one or two sentences: the business name, the area and city, the kind, the "
        "outlets, their name and the language. Then ask exactly: 'Shall I set it up?'. Only a clear yes (yes, haan, "
        "ha, houdu, avunu, sure, go ahead) means call create_business. Anything else: ask what to change, change it, "
        "call review again and ask again. Never call create_business without that yes.\n"
        "Corrections are welcome at any time ('no, the second one', 'change the name to …'): make the change with the "
        "right tool (choose_business, set_details, set_kind, …), confirm it in a few words and carry on.\n"
        "If a tool returns an error, say in one short sentence what's needed and ask for it; never go quiet.\n"
        "When create_business succeeds, say in one short sentence that the business is ready and that you're opening "
        "it, then goodbye, and call no more tools: the app opens the new business's Home by itself. If the "
        "person wants to type instead, say okay; they can tap 'Switch to typing'.\n"
        "Stay on setting up the business; if asked something else, answer in one sentence and come back to the next "
        "question. If you are interrupted, stop and listen."
    )


def throttle(user) -> None:
    """At most one sign-up voice session every 30 seconds per person."""
    key = f"onb-voice:last:{user.pk}"
    now = time.time()
    if not cache.add(key, now, THROTTLE_SECONDS):
        last = cache.get(key) or now
        raise OnboardingVoiceThrottled(max(1, int(THROTTLE_SECONDS - (now - float(last)))))


def mint(user, language: str = "en") -> dict:
    """A short-lived key for a sign-up voice session: sign-up instructions and the page's tools, nothing else."""
    key = settings.OPENAI.get("API_KEY", "")
    if not key:
        raise RealtimeUnavailable("no OpenAI key")
    language = language if language in LANGUAGES else "en"
    throttle(user)
    cfg = settings.OPENAI
    session = {
        "type": "realtime", "model": cfg["REALTIME_MODEL"], "instructions": instructions(language),
        "tools": tool_specs(), "tool_choice": "auto",
        # The same audio set-up as Focus: far-field noise reduction and a patient turn detector, so Vidhura's own
        # voice coming back through laptop speakers doesn't cut her off.
        "audio": {"input": {"transcription": _transcription(cfg, language),
                            "noise_reduction": {"type": "near_field"},  # close mic: far voices are noise
                            "turn_detection": {"type": "semantic_vad", "eagerness": "low"}},
                  "output": {"voice": cfg["REALTIME_VOICE"]}},
    }
    req = urllib.request.Request("https://api.openai.com/v1/realtime/client_secrets",
                                 data=json.dumps({"session": session}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        log.warning("OpenAI sign-up voice session failed %s: %s", e.code, (e.read() or b"")[:300])
        raise RealtimeUnavailable(f"openai returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RealtimeUnavailable(str(e)) from None
    cache.set(f"onb-voice:started:{user.pk}", time.time(), MAX_SESSION_SECONDS * 2)
    return {"client_secret": data.get("value", ""), "expires_at": data.get("expires_at"),
            "model": cfg["REALTIME_MODEL"], "voice": cfg["REALTIME_VOICE"], "max_seconds": MAX_SESSION_SECONDS}


def over_time(user) -> bool:
    """The person's sign-up voice session has run past its 10 minutes."""
    started = cache.get(f"onb-voice:started:{user.pk}")
    return started is not None and time.time() - float(started) > MAX_SESSION_SECONDS


def record_usage(usage: dict) -> bool:
    """Meter one sign-up voice reply (tokens by kind, as OpenAI reports them) at the model the session was minted
    with. The platform pays: no business, no credits. Returns whether anything was recorded."""
    inp = usage.get("input_token_details") or {}
    out = usage.get("output_token_details") or {}
    quantities = {"text_input_tokens": int(inp.get("text_tokens") or 0),
                  "audio_input_tokens": int(inp.get("audio_tokens") or 0),
                  "cached_input_tokens": int(inp.get("cached_tokens") or 0),
                  "text_output_tokens": int(out.get("text_tokens") or 0),
                  "audio_output_tokens": int(out.get("audio_tokens") or 0)}
    if not any(quantities.values()):
        return False
    record_cost(feature=FEATURE, module="tenancy", provider="openai",
                sku=settings.OPENAI["REALTIME_MODEL"], quantities=quantities)
    return True
