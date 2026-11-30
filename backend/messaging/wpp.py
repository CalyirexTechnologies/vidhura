"""WhatsApp from the business's own number, through the local WhatsApp bridge (WPPConnect / WhatsApp Web).

Free-form messages, no templates. Linked once by scanning a QR in Settings → WhatsApp. Offers are throttled by the
caller so the number isn't flagged for bulk sending."""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from metering.services import record_cost

log = logging.getLogger("messaging.wpp")


class BridgeDown(Exception):
    pass


def _cfg() -> dict:
    return settings.WHATSAPP


def enabled() -> bool:
    return _cfg().get("PROVIDER") == "wppconnect" and bool(_cfg().get("BRIDGE_URL"))


def _call(method: str, path: str, body: dict | None = None, timeout: int = 30) -> dict:
    cfg = _cfg()
    req = urllib.request.Request(cfg["BRIDGE_URL"].rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Bridge-Token": cfg.get("BRIDGE_TOKEN", "")})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read() or b"{}").get("error", "")
        except ValueError:
            detail = ""
        raise BridgeDown(detail or f"bridge returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise BridgeDown(f"the WhatsApp bridge isn't running ({e})") from None


def status() -> dict:
    """{state: starting|qr|connected|disconnected|error|off, phone, qr?}"""
    if not enabled():
        return {"state": "off", "phone": None}
    try:
        s = _call("GET", "/status", timeout=5)
        if s.get("state") != "error":
            s.pop("error", None)  # an old problem the bridge has since got past
        if s.get("state") in ("qr", "starting"):
            s["qr"] = _call("GET", "/qr", timeout=5).get("qr")
        return s
    except BridgeDown as e:
        return {"state": "down", "phone": None, "error": str(e)}


def connected() -> bool:
    return enabled() and status().get("state") == "connected"


def start() -> dict:
    return _call("POST", "/start", {})


def logout() -> dict:
    return _call("POST", "/logout", {})


def _allowed(phone: str) -> bool:
    """With an allow-list set (demos, where customers have made-up numbers), only those numbers get messages."""
    allow = _cfg().get("ALLOW_ONLY") or set()
    return not allow or "".join(ch for ch in phone if ch.isdigit())[-10:] in allow


HELD_ALLOWLIST = "held back: this number isn't on the allow-list (WHATSAPP_ALLOW_ONLY)"


def _guard(phone: str, allow_unlisted: bool = False) -> None:
    """Only the allow-list is skipped with allow_unlisted (the owner said yes to this one number): never anything else."""
    if _allowed(phone):
        return
    if allow_unlisted:
        log.warning("WhatsApp to %s sent outside WHATSAPP_ALLOW_ONLY: the owner confirmed it", phone)
        return
    log.info("WhatsApp to %s held back: not on WHATSAPP_ALLOW_ONLY", phone)
    raise BridgeDown(HELD_ALLOWLIST)


def send_text(phone: str, text: str, *, feature: str, module: str, allow_unlisted: bool = False) -> str:
    _guard(phone, allow_unlisted)
    out = _call("POST", "/send", {"to": phone, "text": text})
    record_cost(feature=feature, module=module, provider="wppconnect", sku="whatsapp.message", quantities={"messages": 1})
    return str(out.get("id") or "")


def send_file(phone: str, base64_data_url: str, filename: str, caption: str, *, feature: str, module: str,
              allow_unlisted: bool = False) -> str:
    _guard(phone, allow_unlisted)
    out = _call("POST", "/send-file", {"to": phone, "base64": base64_data_url, "filename": filename, "caption": caption},
                timeout=60)
    record_cost(feature=feature, module=module, provider="wppconnect", sku="whatsapp.message", quantities={"messages": 1})
    return str(out.get("id") or "")


# WhatsApp's own ack levels (WPPConnect AckType) and what they mean for a message we sent.
ACK_STATUS = {0: "queued", 1: "sent", 2: "delivered", 3: "read", 4: "read", 5: "read"}


def ack_status(ack) -> str:
    """'queued' | 'sent' | 'delivered' | 'read' | 'failed', or '' when WhatsApp hasn't said."""
    if not isinstance(ack, int):
        return ""
    return "failed" if ack < 0 else ACK_STATUS.get(ack, "sent")


def send_message(phone: str, text: str, *, file: tuple[str, str] | None = None, feature: str, module: str,
                 allow_unlisted: bool = False) -> dict:
    """One message to one number, with an optional file ((filename, base64 data URL); the text is its caption; an
    image file shows inline). Returns {id, ack} as the bridge reports them (ack is None from a bridge that doesn't
    report it yet). Raises BridgeDown, starting "held back:" when the allow-list stopped it before anything was sent;
    allow_unlisted (the owner confirmed this number) skips only the allow-list."""
    _guard(phone, allow_unlisted)
    if file:
        out = _call("POST", "/send-file", {"to": phone, "base64": file[1], "filename": file[0], "caption": text},
                    timeout=60)
    else:
        out = _call("POST", "/send", {"to": phone, "text": text})
    record_cost(feature=feature, module=module, provider="wppconnect", sku="whatsapp.message", quantities={"messages": 1})
    ack = out.get("ack")
    return {"id": str(out.get("id") or ""), "ack": ack if isinstance(ack, int) else None}


def message_status(message_id: str) -> dict:
    """{id, ack} for a message we sent, from the bridge. Raises BridgeDown (also when the bridge is too old to say)."""
    if not enabled():
        raise BridgeDown("WhatsApp from your own number isn't set up")
    try:
        return _call("GET", "/message?id=" + urllib.parse.quote(message_id, safe=""), timeout=8)
    except BridgeDown as exc:
        if "404" in str(exc) or str(exc) == "Not found.":
            raise BridgeDown("the WhatsApp bridge doesn't report delivery yet (restart it to update)") from None
        raise
