import re

import phonenumbers
from django.core.exceptions import ValidationError

from .india import GST_STATES

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def normalize_phone(raw: str, region: str = "IN") -> str:
    """Return the phone number in E.164 (+919876543210). Raises ValidationError if invalid."""
    try:
        parsed = phonenumbers.parse(str(raw or "").strip(), region)
    except phonenumbers.NumberParseException as exc:
        raise ValidationError("Enter a valid phone number.") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ValidationError("Enter a valid phone number.")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def mask_phone(e164: str) -> str:
    """+919876543210 -> +91 ••••• 43210"""
    if not e164 or len(e164) < 6:
        return e164 or ""
    return f"{e164[:3]} ••••• {e164[-5:]}"


def gstin_check_char(first14: str) -> str:
    """The GSTIN check character (mod-36 checksum over the first 14 characters)."""
    total = 0
    for i, ch in enumerate(first14):
        product = _GSTIN_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def validate_gstin(value: str, state_code: str | None = None) -> str:
    """Validate format, state code and checksum. Returns the normalised (upper-case) GSTIN."""
    gstin = (value or "").strip().upper()
    if not _GSTIN_RE.match(gstin):
        raise ValidationError("GSTIN must be 15 characters, like 29ABCDE1234F1Z5.")
    if gstin[:2] not in GST_STATES:
        raise ValidationError("GSTIN starts with an unknown state code.")
    if gstin_check_char(gstin[:14]) != gstin[14]:
        raise ValidationError("This GSTIN's check digit is wrong. Please re-check it.")
    if state_code and gstin[:2] != state_code:
        raise ValidationError(f"This GSTIN is registered in {GST_STATES[gstin[:2]]}, not this location's state.")
    return gstin
