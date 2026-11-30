"""One-time passwords for sign-in. Codes are never stored in plain text."""

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from messaging import service as messaging
from messaging.providers import DeliveryError

from .models import OtpChallenge

log = logging.getLogger("accounts.otp")


class OtpThrottled(Exception):
    pass


class OtpDeliveryUnavailable(Exception):
    pass


def _hash(phone: str, code: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def issue(phone: str, ip: str | None = None) -> tuple[str, str]:
    """Make a sign-in code and deliver it. Returns (code, how): 'whatsapp' or 'sms' (sent privately), 'screen'
    (development: the login screen fills it in) or 'message' (the usual WhatsApp/SMS templates)."""
    cfg = settings.OTP
    since = timezone.now() - timedelta(hours=1)
    if OtpChallenge.objects.filter(phone=phone, created_at__gte=since).count() >= cfg["MAX_PER_HOUR"]:
        raise OtpThrottled
    code = f"{secrets.randbelow(10 ** cfg['LENGTH']):0{cfg['LENGTH']}d}"
    OtpChallenge.objects.create(
        phone=phone,
        code_hash=_hash(phone, code),
        expires_at=timezone.now() + timedelta(seconds=cfg["TTL_SECONDS"]),
        ip=ip,
    )
    if phone in cfg["WHATSAPP_NUMBERS"]:
        if _whatsapp_code(phone, code):
            return code, "whatsapp"
        if not settings.DEBUG:
            raise OtpDeliveryUnavailable("WhatsApp isn't linked")
    if phone in cfg["SMS_NUMBERS"]:
        try:
            messaging.send_otp_sms(phone, code)
            return code, "sms"
        except DeliveryError as exc:
            log.warning("SMS code for %s not sent (%s)", phone, exc)
            if not settings.DEBUG:
                raise OtpDeliveryUnavailable(str(exc)) from exc
    if may_echo():
        log.info("Sign-in code for %s shown on screen (dev)", phone)
        return code, "screen"  # development: the login screen fills the code in, whatever WhatsApp is set to
    try:
        messaging.send_otp(phone, code)  # metered inside; dev mode logs instead of sending
    except DeliveryError as exc:
        log.error("OTP delivery failed for %s: %s", phone, exc)
        raise OtpDeliveryUnavailable(str(exc)) from exc
    return code, "message"


def _whatsapp_code(phone: str, code: str) -> bool:
    """The code on WhatsApp from the business's own linked number (the local bridge). False if it couldn't go."""
    from messaging import wpp

    if not messaging.wpp_live():
        log.warning("WhatsApp code for %s not sent: WhatsApp isn't linked", phone)
        return False
    minutes = settings.OTP["TTL_SECONDS"] // 60
    try:
        wpp.send_text(phone, f"{code} is your Vidhura sign-in code. It expires in {minutes} minutes. "
                             "Never share it with anyone.", feature="auth.otp", module="business")
        return True
    except wpp.BridgeDown as exc:
        log.warning("WhatsApp code for %s not sent (%s)", phone, exc)
        return False


def may_echo(phone: str = "") -> bool:
    """Show the code in the API response only in development. Never in production."""
    return bool(settings.OTP["DEV_ECHO"] and settings.DEBUG)


def verify(phone: str, code: str) -> bool:
    """Check the latest live code. Every attempt counts, right or wrong."""
    cfg = settings.OTP
    challenge = (
        OtpChallenge.objects.filter(phone=phone, consumed_at__isnull=True, expires_at__gt=timezone.now())
        .order_by("-created_at")
        .first()
    )
    if challenge is None or challenge.attempts >= cfg["MAX_ATTEMPTS"]:
        return False
    challenge.attempts += 1
    ok = hmac.compare_digest(challenge.code_hash, _hash(phone, str(code).strip()))
    if ok:
        challenge.consumed_at = timezone.now()
    challenge.save(update_fields=["attempts", "consumed_at"])
    return ok
