"""Sending OTPs and invites. Every message is metered (spec §18); dev mode never sends anything."""

import logging

from django.conf import settings

from metering.services import record_cost

from .providers import DeliveryError, Msg91

log = logging.getLogger("messaging")


def _cfg() -> dict:
    return settings.MESSAGING


def is_dev() -> bool:
    return _cfg()["MODE"] == "dev"


def _send(*, phone: str, feature: str, whatsapp_template: str, whatsapp_params: list, sms_template: str,
          sms_vars: dict, otp_button: str | None = None, channels=None) -> str:
    """Try each channel in order (WhatsApp first, SMS fallback). Returns the channel used."""
    cfg = _cfg()
    client = Msg91(cfg)
    errors = []
    for channel in channels or cfg["CHANNELS"]:
        try:
            if channel == "whatsapp" and cfg["MSG91_WA_NUMBER"] and whatsapp_template:
                client.whatsapp_template(phone, whatsapp_template, whatsapp_params, language=cfg["MSG91_WA_LANGUAGE"],
                                         button_param=otp_button)
                sku = "whatsapp.authentication" if feature == "auth.otp" else "whatsapp.utility"
                record_cost(feature=feature, module="business", provider="msg91", sku=sku, quantities={"messages": 1})
                return "whatsapp"
            if channel == "sms" and sms_template:
                client.sms(phone, sms_template, sms_vars)
                record_cost(feature=feature, module="business", provider="msg91", sku="sms.transactional",
                            quantities={"messages": 1})
                return "sms"
        except (DeliveryError, OSError) as exc:
            log.warning("%s via %s failed: %s", feature, channel, exc)
            errors.append(f"{channel}: {exc}")
    raise DeliveryError("; ".join(errors) or "No delivery channel is configured")


def send_otp(phone: str, code: str) -> str:
    if is_dev():
        log.info("DEV OTP for %s: %s", phone, code)
        record_cost(feature="auth.otp", module="business", provider="dev-echo", sku="otp.message",
                    quantities={"messages": 1}, simulated=True)
        return "dev"
    cfg = _cfg()
    return _send(
        phone=phone, feature="auth.otp",
        whatsapp_template=cfg["MSG91_WA_OTP_TEMPLATE"], whatsapp_params=[code],
        otp_button=code if cfg["MSG91_WA_OTP_HAS_BUTTON"] else None,
        sms_template=cfg["MSG91_SMS_OTP_TEMPLATE_ID"], sms_vars={cfg["MSG91_SMS_OTP_VAR"]: code},
    )


def wpp_live() -> bool:
    """WhatsApp is linked on the business's own number (the local bridge)."""
    from . import wpp

    return wpp.enabled() and wpp.connected()


def send_marketing(phone: str, body: str) -> str:
    """An offer or win-back message to a customer who opted in. Uses the business's credits."""
    if wpp_live():
        from . import wpp
        from .compose import wa_frame

        wpp.send_text(phone, wa_frame(body), feature="whatsapp.marketing", module="marketing")
        return "whatsapp"
    if is_dev():
        log.info("DEV MARKETING to %s: %s", phone, body)
        record_cost(feature="whatsapp.marketing", module="marketing", provider="dev-echo", sku="otp.message",
                    quantities={"messages": 1}, simulated=True)
        return "dev"
    cfg = _cfg()
    template = cfg.get("MSG91_WA_MARKETING_TEMPLATE", "")
    if not (cfg["MSG91_WA_NUMBER"] and template):
        raise DeliveryError("No approved WhatsApp marketing template is configured")
    Msg91(cfg).whatsapp_template(phone, template, [body], language=cfg["MSG91_WA_LANGUAGE"])
    record_cost(feature="whatsapp.marketing", module="marketing", provider="msg91", sku="whatsapp.marketing",
                quantities={"messages": 1})
    return "whatsapp"


def send_invite(phone: str, business: str, inviter: str) -> str:
    """'<inviter> added you to <business>. Sign in with this number.' Costs us, never the client's credits."""
    if wpp_live():
        from django.conf import settings

        from . import wpp

        wpp.send_text(phone, f"{inviter} added you to {business} on Vidhura. Sign in with this number at "
                             f"{settings.WEB_URL}/login", feature="auth.invite", module="people")
        return "whatsapp"
    if is_dev():
        log.info("DEV INVITE to %s: %s added you to %s", phone, inviter, business)
        record_cost(feature="auth.invite", module="people", provider="dev-echo", sku="otp.message",
                    quantities={"messages": 1}, simulated=True)
        return "dev"
    cfg = _cfg()
    return _send(
        phone=phone, feature="auth.invite",
        whatsapp_template=cfg["MSG91_WA_INVITE_TEMPLATE"], whatsapp_params=[inviter, business],
        sms_template=cfg["MSG91_SMS_INVITE_TEMPLATE_ID"], sms_vars={"inviter": inviter, "business": business},
    )


def whatsapp_ready(template_setting: str) -> bool:
    """One WhatsApp feature is live when there is a key, a number and its approved template (each on its own)."""
    cfg = _cfg()
    return bool(cfg.get("MSG91_AUTH_KEY") and cfg.get("MSG91_WA_NUMBER") and cfg.get(template_setting))


def whatsapp_bills_ready() -> bool:
    """Bills can go out from the business's WhatsApp number on their own (linked number, or bill template)."""
    return wpp_live() or whatsapp_ready("MSG91_WA_BILL_TEMPLATE")


def send_bill(phone: str, params: list[str]) -> str:
    """The digital bill on WhatsApp (a utility message, metered)."""
    if not whatsapp_bills_ready():
        raise DeliveryError("WhatsApp bills aren't set up")
    cfg = _cfg()
    Msg91(cfg).whatsapp_template(phone, cfg["MSG91_WA_BILL_TEMPLATE"], params, language=cfg["MSG91_WA_LANGUAGE"])
    record_cost(feature="whatsapp.utility", module="sales", provider="msg91", sku="whatsapp.utility",
                quantities={"messages": 1})
    return "whatsapp"


def _dlt(cfg) -> bool:
    """A 19-digit DLT template ID means the DLT route (sender + exact text), not an MSG91 flow ID."""
    return str(cfg.get("MSG91_SMS_OTP_TEMPLATE_ID", "")).isdigit()


def sms_otp_ready() -> bool:
    cfg = _cfg()
    if not (cfg.get("MSG91_AUTH_KEY") and cfg.get("MSG91_SMS_OTP_TEMPLATE_ID")):
        return False
    return bool(cfg.get("MSG91_SMS_SENDER") and cfg.get("MSG91_SMS_OTP_TEXT")) if _dlt(cfg) else True


def send_otp_sms(phone: str, code: str) -> str:
    """A real SMS code for a chosen number, whatever the messaging mode (metered)."""
    if not sms_otp_ready():
        raise DeliveryError("No SMS OTP template is set (MSG91_SMS_OTP_TEMPLATE_ID)")
    cfg = _cfg()
    ten = "".join(ch for ch in phone if ch.isdigit())[-10:]
    if _dlt(cfg):
        text = cfg["MSG91_SMS_OTP_TEXT"].replace("##code##", code).replace("##otp##", code).replace("##number##", ten)
        Msg91(cfg).sms_dlt(phone, cfg["MSG91_SMS_SENDER"], cfg["MSG91_SMS_OTP_TEMPLATE_ID"], text)
    else:
        Msg91(cfg).sms(phone, cfg["MSG91_SMS_OTP_TEMPLATE_ID"], {cfg["MSG91_SMS_OTP_VAR"]: code, "number": ten})
    record_cost(feature="auth.otp", module="business", provider="msg91", sku="sms.transactional",
                quantities={"messages": 1})
    return "sms"
