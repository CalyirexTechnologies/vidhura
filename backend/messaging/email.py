"""Email: bills, offers to people who signed up, and the daily report. Sent through the business's Gmail/Workspace
account (SMTP with an app password). Until that is set up, emails are kept as previews: logged, shown in the app,
never sent. Every email is metered like WhatsApp and SMS."""

import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils.html import escape

from metering.services import record_cost

log = logging.getLogger("messaging.email")


class EmailFailed(Exception):
    pass


def ready() -> bool:
    return bool(settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD)


def from_address() -> str:
    """The sender address: SMTP_FROM when set (needed for Amazon SES, whose SMTP user isn't an address), else the
    Gmail/Workspace account itself."""
    from email.utils import parseaddr

    # SMTP_FROM may be written "Name <address>": callers add the business's own name, so return just the address.
    raw = getattr(settings, "EMAIL_FROM", "") or settings.EMAIL_HOST_USER
    return parseaddr(raw)[1] or raw


def send(to: str, subject: str, text: str, html: str | None = None, *, feature: str, module: str,
         from_name: str = "Vidhura", reply_to: str = "", unsubscribe_url: str = "",
         attachments: list[tuple[str, bytes, str]] | None = None, headers: dict | None = None) -> str:
    """Send one email. Returns 'email' when sent, 'preview' when email isn't set up yet."""
    from .models import EmailMessage

    to = (to or "").strip()
    if "@" not in to:
        raise EmailFailed("Not an email address.")
    status = "preview"
    error = ""
    if ready():
        extra = {**(headers or {}), **({"List-Unsubscribe": f"<{unsubscribe_url}>"} if unsubscribe_url else {})}
        msg = EmailMultiAlternatives(subject=subject[:200], body=text, to=[to], headers=extra,
                                     from_email=f"{from_name} <{from_address()}>",
                                     reply_to=[reply_to] if reply_to else None)
        if html:
            msg.attach_alternative(html, "text/html")
        for filename, content, mimetype in attachments or []:
            msg.attach(filename, content, mimetype)
        try:
            msg.send(fail_silently=False)
            status = "sent"
        except Exception as exc:  # noqa: BLE001 - SMTP raises many kinds; report one way
            status, error = "failed", str(exc)[:300]
            log.warning("Email to %s failed: %s", to, exc)
    else:
        log.info("EMAIL PREVIEW to %s: %s\n%s", to, subject, text[:500])
    EmailMessage.objects.create(to=to, subject=subject[:200], body=text[:5000], html=(html or "")[:20000],
                                feature=feature, status=status, error=error)
    record_cost(feature=feature, module=module, provider="gmail" if status == "sent" else "dev-echo",
                sku="email.message", quantities={"messages": 1}, simulated=status != "sent")
    if status == "failed":
        raise EmailFailed(error)
    return "email" if status == "sent" else "preview"


# One design for every email Vidhura sends (bills, messages to customers, offers, the daily report, the hourly
# pulse): tables and inline styles only, so Gmail, Outlook and Apple Mail show it the same in light and dark mode.
# Warm neutrals; the brand orange only on the business's initial and on a button.
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
INK, INK_2, MUTED, RULE, PAPER, WASH, ACCENT = "#1d1a16", "#4a443d", "#857c72", "#ebe4da", "#ffffff", "#f4f0ea", "#e32e12"


def p(text_html: str, *, size: int = 15, color: str = INK_2, margin: str = "0 0 14px", weight: int = 400) -> str:
    """One paragraph in the shared style (the words already escaped)."""
    return (f'<p style="margin:{margin};font-family:{FONT};font-size:{size}px;line-height:1.6;color:{color};'
            f'font-weight:{weight}">{text_html}</p>')


def paragraphs(text: str) -> str:
    """Plain words (as the owner typed them) as paragraphs, line by line, unchanged."""
    return "".join(p(escape(line)) for line in (text or "").split("\n") if line.strip())


def button(label: str, url: str) -> str:
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:6px 0 4px"><tr>'
            f'<td style="border-radius:999px;background:{ACCENT}"><a href="{escape(url)}" style="display:inline-block;'
            f'padding:13px 26px;font-family:{FONT};font-size:15px;font-weight:700;color:#ffffff;text-decoration:none;'
            f'border-radius:999px">{escape(label)}</a></td></tr></table>')


def layout(business: str, heading: str, body_html: str, footer_html: str = "", *, outlet: str = "",
           preheader: str = "", bare: bool = False) -> str:
    """The shared email shell: the business's initial and name, a white card with the heading and body, a quiet
    footer (footer_html first: an unsubscribe line or address stays as the caller wrote it). bare: the body brings
    its own padding and title (the hourly pulse)."""
    initial = escape((business or "V").strip()[:1].upper() or "V")
    hidden = (f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">'
              f'{escape(preheader)}</div>') if preheader else ""
    where = (f'<div style="font-family:{FONT};font-size:13px;line-height:1.4;color:{MUTED}">{escape(outlet)}</div>'
             if outlet else "")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark"><title>{escape(heading)}</title></head>
<body style="margin:0;padding:0;background:{WASH};-webkit-text-size-adjust:100%">{hidden}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{WASH}">
<tr><td align="center" style="padding:28px 12px 36px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px">
<tr><td style="padding:0 6px 16px"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
<td width="40" height="40" align="center" valign="middle" style="width:40px;height:40px;background:{ACCENT};
border-radius:11px;font-family:{FONT};font-size:18px;font-weight:800;line-height:40px;color:#ffffff">{initial}</td>
<td style="padding-left:12px"><div style="font-family:{FONT};font-size:16px;font-weight:700;line-height:1.3;
color:{INK}">{escape(business)}</div>{where}</td></tr></table></td></tr>
<tr><td style="background:{PAPER};border:1px solid {RULE};border-radius:18px;padding:{"0" if bare else "28px 28px 26px"}">
{"" if bare else f'<h1 style="margin:0 0 16px;font-family:{FONT};font-size:22px;line-height:1.3;font-weight:800;color:{INK}">{escape(heading)}</h1>'}
{body_html}</td></tr>
<tr><td style="padding:18px 12px 0;text-align:center;font-family:{FONT};font-size:12px;line-height:1.7;color:{MUTED}">
{footer_html}{"<br>" if footer_html else ""}Sent by {escape(business)} with Vidhura</td></tr>
</table></td></tr></table></body></html>"""
