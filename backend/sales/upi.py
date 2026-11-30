"""UPI that confirms itself (Cashfree): a QR for the exact bill amount, and a check that it was paid.

The counter shows the QR; the app asks every few seconds whether it was paid (no public webhook is needed, so it
works on a laptop). In sandbox, "simulate" pays it, so the flow can be shown without a real bank account.
"""

import json
import logging
import urllib.error
import urllib.request
import uuid

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from metering.services import record_cost

log = logging.getLogger(__name__)
API_VERSION = "2026-01-01"


class UpiUnavailable(Exception):
    pass


def _cfg() -> dict:
    return settings.CASHFREE


def available() -> bool:
    c = _cfg()
    return bool(c["APP_ID"] and c["SECRET_KEY"])


def sandbox() -> bool:
    return _cfg()["ENV"] != "production"


def _call(method: str, path: str, body: dict | None = None, extra: dict | None = None) -> dict:
    if not available():
        raise UpiUnavailable("not set up")
    base = "https://sandbox.cashfree.com/pg" if sandbox() else "https://api.cashfree.com/pg"
    headers = {"x-client-id": _cfg()["APP_ID"], "x-client-secret": _cfg()["SECRET_KEY"], "x-api-version": API_VERSION,
               "Content-Type": "application/json", "x-request-id": uuid.uuid4().hex, **(extra or {})}
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = (e.read() or b"")[:300]
        log.warning("Cashfree %s %s returned %s: %s", method, path, e.code, detail)
        raise UpiUnavailable(f"cashfree returned {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise UpiUnavailable(str(e)) from None


def create_qr(online, phone: str = "") -> None:
    """Make the Cashfree order for this amount and get its UPI QR."""
    digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
    order = _call("POST", "/orders", {
        "order_id": online.gateway_order_id, "order_amount": round(online.amount_paise / 100, 2), "order_currency": "INR",
        "customer_details": {"customer_id": "c" + uuid.uuid4().hex[:12],
                             "customer_phone": digits if len(digits) == 10 else "9999999999"},
        "order_note": online.note[:200] if len(online.note) >= 3 else "Bill payment",
    }, extra={"x-idempotency-key": str(online.id)})
    pay = _call("POST", "/orders/sessions", {
        "payment_session_id": order["payment_session_id"], "payment_method": {"upi": {"channel": "qrcode"}}},
        extra={"x-client-device": "desktop", "x-client-os": "others", "x-client-browser": "others"})
    qr = ((pay.get("data") or {}).get("payload") or {}).get("qrcode") or ""
    if not qr.startswith("data:image/"):
        raise UpiUnavailable("no QR in the response")
    online.qr, online.gateway_payment_id = qr, str(pay.get("cf_payment_id") or "")
    online.save(update_fields=["qr", "gateway_payment_id", "updated_at"])
    record_cost(feature="payments.upi", module="sales", provider="cashfree", sku="upi.qr", quantities={"transactions": 1})


def start_qr(location, amount_paise: int, membership, phone: str = "", note: str = "", minutes: int = 15):
    """A new QR for this amount at this outlet (the Sell screen and Focus mode both use it). On failure the payment
    is marked failed and UpiUnavailable is raised, so the caller can offer cash or card instead."""
    from datetime import timedelta

    from .models import OnlinePayment

    op = OnlinePayment.objects.create(location=location, amount_paise=amount_paise, note=note[:200],
                                      gateway_order_id="VID" + uuid.uuid4().hex[:24], created_by=membership,
                                      expires_at=timezone.now() + timedelta(minutes=minutes))
    try:
        create_qr(op, phone)
    except UpiUnavailable:
        op.status = OnlinePayment.Status.FAILED
        op.save(update_fields=["status", "updated_at"])
        raise
    return op


def refresh(online):
    """Ask Cashfree whether it was paid; record the bank reference when it was."""
    if online.status not in ("pending",):
        return online
    if online.expires_at and timezone.now() > online.expires_at:
        online.status = "expired"
        online.save(update_fields=["status", "updated_at"])
        return online
    payments = _call("GET", f"/orders/{online.gateway_order_id}/payments")
    for p in payments if isinstance(payments, list) else []:
        status = p.get("payment_status")
        if status == "SUCCESS":
            if int(round(float(p.get("payment_amount") or 0) * 100)) != online.amount_paise:
                log.error("Cashfree paid amount differs for %s", online.id)
                continue
            online.status, online.paid_at = "paid", timezone.now()
            online.bank_reference = str(p.get("bank_reference") or "")[:60]
            online.gateway_payment_id = str(p.get("cf_payment_id") or online.gateway_payment_id)
            online.save(update_fields=["status", "paid_at", "bank_reference", "gateway_payment_id", "updated_at"])
            return online
        if status in ("FAILED", "USER_DROPPED", "CANCELLED", "VOID"):
            online.status = "failed"
            online.save(update_fields=["status", "updated_at"])
            return online
    return online


def simulate(online, success: bool = True) -> None:
    """Sandbox only: pretend the customer paid (or not), to show the flow without a real bank."""
    if not sandbox():
        raise ValidationError({"detail": "Only in the sandbox."})
    if not online.gateway_payment_id:
        raise ValidationError({"detail": "This QR has no payment yet."})
    _call("POST", "/simulate", {"entity": "PAYMENTS", "entity_id": online.gateway_payment_id,
                                "entity_simulation": {"payment_status": "SUCCESS" if success else "FAILED",
                                                      "payment_error_code": ""}})
