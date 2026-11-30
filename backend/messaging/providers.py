"""MSG91 delivery: SMS via the Flow API, WhatsApp via approved templates.

Endpoints and payload shapes follow MSG91's public API documentation. Uses the standard library only.
"""

import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger("messaging")


class DeliveryError(Exception):
    pass


def post_json(url: str, payload: dict, headers: dict, timeout: int = 15) -> tuple[int, dict]:
    """One HTTPS POST. Tests replace this function; nothing else talks to the network."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={**headers, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https URLs)
            text = response.read().decode() or "{}"
            status = response.status
    except urllib.error.HTTPError as exc:
        text, status = exc.read().decode() or "{}", exc.code
    try:
        body = json.loads(text)
    except ValueError:
        body = {"raw": text}
    return status, body if isinstance(body, dict) else {"raw": body}


def _digits(e164: str) -> str:
    return e164.lstrip("+")


class Msg91:
    SMS_FLOW_URL = "https://control.msg91.com/api/v5/flow"
    SMS_DLT_URL = "https://api.msg91.com/api/sendhttp.php"
    WHATSAPP_BULK_URL = "https://api.msg91.com/api/v5/whatsapp/whatsapp-outbound-message/bulk/"

    def __init__(self, cfg: dict):
        if not cfg.get("MSG91_AUTH_KEY"):
            raise DeliveryError("MSG91_AUTH_KEY is not set")
        self.cfg = cfg

    def _headers(self) -> dict:
        return {"authkey": self.cfg["MSG91_AUTH_KEY"]}

    def sms(self, phone: str, template_id: str, variables: dict) -> None:
        """DLT-approved SMS template via the Flow API. `variables` fill the template's ##vars##."""
        payload = {"template_id": template_id, "short_url": "0", "recipients": [{"mobiles": _digits(phone), **variables}]}
        status, body = post_json(self.SMS_FLOW_URL, payload, self._headers())
        if status != 200 or body.get("type") == "error":
            raise DeliveryError(f"MSG91 SMS failed ({status}): {body.get('message') or body}")

    def sms_dlt(self, phone: str, sender: str, dlt_template_id: str, text: str) -> None:
        """A transactional SMS by its DLT template ID: `text` must match the approved template exactly."""
        import urllib.error
        import urllib.parse
        import urllib.request

        digits = _digits(phone)
        q = urllib.parse.urlencode({"authkey": self.cfg["MSG91_AUTH_KEY"], "mobiles": digits, "message": text,
                                    "sender": sender, "route": "4", "country": "91", "DLT_TE_ID": dlt_template_id})
        try:
            with urllib.request.urlopen(f"{self.SMS_DLT_URL}?{q}", timeout=15) as r:
                body = r.read().decode("utf-8", "replace").strip()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise DeliveryError(f"MSG91 SMS failed: {exc}") from None
        # Success is a request id (letters and digits); anything else is MSG91 explaining what went wrong.
        if not body or not body.isalnum() or len(body) < 16:
            raise DeliveryError(f"MSG91 SMS failed: {body[:200]}")

    def whatsapp_template(self, phone: str, template: str, params: list, *, language: str = "en",
                          button_param: str | None = None) -> None:
        """Pre-approved WhatsApp template. Authentication templates also take the code as a button param."""
        components = {f"body_{i}": {"type": "text", "value": str(v)} for i, v in enumerate(params, 1)}
        if button_param is not None:
            components["button_1"] = {"subtype": "url", "type": "text", "value": str(button_param)}
        payload = {
            "integrated_number": self.cfg["MSG91_WA_NUMBER"],
            "content_type": "template",
            "payload": {
                "messaging_product": "whatsapp",
                "type": "template",
                "template": {
                    "name": template,
                    "language": {"code": language, "policy": "deterministic"},
                    "to_and_components": [{"to": [_digits(phone)], "components": components}],
                },
            },
        }
        status, body = post_json(self.WHATSAPP_BULK_URL, payload, self._headers())
        if status not in (200, 202) or body.get("type") == "error" or body.get("hasError"):
            raise DeliveryError(f"MSG91 WhatsApp failed ({status}): {body.get('message') or body}")
