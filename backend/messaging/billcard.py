"""The bill as a picture for WhatsApp and email, and the short, warm words that go with it.

The picture is the app's own bill page in its card mode (/b/<token>?card=1), screenshotted by the headless browser
already on this machine (Edge or Chrome): nothing is installed for it. One picture per bill (kept until the bill
changes). With no browser, or a slow (8 s) or failed render, image() returns None and the PDF goes instead: a send
never waits on the picture.

Links: a message never carries a LAN, loopback or dev address. public_base() is WEB_URL only when people outside
this network can open it; otherwise the words leave the link out (the picture is the bill)."""

from __future__ import annotations

import ipaddress
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone

log = logging.getLogger("messaging.billcard")

TIMEOUT = 8.0  # seconds for the whole render
WIDTH = 500  # CSS pixels (the picture is twice that); headless windows are never narrower
BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/microsoft-edge",
)
EMOJI = {"cafe": "\u2615", "restaurant": "\U0001f37d\ufe0f", "bakery": "\U0001f950", "salon": "\u2728",
         "spa": "\u2728", "retail": "\U0001f6cd\ufe0f", "kirana": "\U0001f6cd\ufe0f", "pharmacy": "\U0001f48a"}
METHODS = {"upi": "UPI", "cash": "cash", "card": "card", "udhaar": "udhaar (on account)", "other": "other"}


# ---- links ---------------------------------------------------------------------------------------------------------

def is_public(base: str) -> bool:
    """False for localhost, *.local, private (10.x, 172.16-31.x, 192.168.x), loopback and link-local addresses."""
    host = (urlsplit(base or "").hostname or "").lower()
    if not host or host == "localhost" or host.endswith((".local", ".localhost", ".lan", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host  # a real domain name
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified)


def public_base() -> str:
    """WEB_URL when it can be opened from a customer's phone anywhere, else ''."""
    base = (settings.WEB_URL or "").rstrip("/")
    return base if is_public(base) else ""


def render_base() -> str:
    """Where this server itself opens the bill page to take its picture (never put in a message)."""
    return (getattr(settings, "BILL_IMAGE_BASE", "") or os.environ.get("BILL_IMAGE_BASE")
            or "http://127.0.0.1:5173").rstrip("/")


# ---- the words -----------------------------------------------------------------------------------------------------

def _when(order) -> str:
    if not order.paid_at:
        return ""
    t = timezone.localtime(order.paid_at)
    return f"{t.day} {t:%b}, {t.hour % 12 or 12}:{t:%M} {'am' if t.hour < 12 else 'pm'}"


def paid_by(order) -> str:
    methods = []
    for p in order.payments.all():
        word = METHODS.get(p.method, p.method)
        if word not in methods:
            methods.append(word)
    return " and ".join(methods)


def caption(order, customer=None, *, business: str = "", template: str = "", attached: bool = True) -> str:
    """The WhatsApp words that go with the bill's picture: short and warm, WhatsApp's own bold, two or three emoji,
    and no link unless it is public. attached=False: the words alone (sent by hand from the till's phone), with the
    public bill link when there is one."""
    from tenancy.models import Tenant

    from .compose import money

    if not business or not template:
        tenant = Tenant.objects.filter(id=order.tenant_id).first()
        business = business or (tenant.name if tenant else "")
        template = template or (tenant.template if tenant else "")
    name = ((customer.name if customer is not None else "") or order.customer_name or "").strip().split(" ")[0]
    emoji = EMOJI.get(template, "")
    how = paid_by(order)
    lines = [f"*{business}*" + (f" {emoji}" if emoji else ""),
             f"Thank you for visiting, {name}!" if name else "Thank you for visiting!",
             "",
             f"\U0001f9fe Bill {order.bill_number}" + (f" \u00b7 {_when(order)}" if order.paid_at else ""),
             f"*{money(order.total_paise)}*" + (f" paid by {how}" if how else ""),
             ""]
    if not attached:
        base = public_base()
        if base:
            from sales.services import bill_link

            lines.append(f"Your bill: {bill_link(order)}")
        else:
            lines.append("See you again soon!")
        return "\n".join(lines)
    link = rate_link(order)
    if link:
        lines.append(f"Your bill is attached. \u2b50 Tell us how we did: {link}")
    else:
        lines.append("Your bill is attached. \u2b50 Reply here to tell us how we did.")
    return "\n".join(lines)


def rate_link(order) -> str:
    """A short public link to rate the visit for the WhatsApp words, or ''. There is no short-link service yet and
    the signed link is long, so the words ask for a reply instead (the email's button carries the link)."""
    return ""


# ---- the picture ---------------------------------------------------------------------------------------------------

def browser() -> str:
    given = getattr(settings, "BILL_IMAGE_BROWSER", "") or os.environ.get("BILL_IMAGE_BROWSER", "")
    if given == "off":  # tests, or a server that should always send the PDF
        return ""
    for path in ((given,) if given else ()) + BROWSERS:
        if path and Path(path).exists():
            return path
    return shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium") or ""


def _cache_dir() -> Path:
    d = Path(getattr(settings, "BILL_IMAGE_DIR", "") or Path(tempfile.gettempdir()) / "vidhura-billcards")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _height(order) -> int:
    """The picture's height in CSS pixels: the bill page's own blocks as measured at 500 px wide (header 48, summary
    240, the printed bill about 515 plus 34 a line, the ad 256, footer 16, 20 between blocks, 44 of padding), and a
    little to spare. Too tall leaves some background at the bottom; too short makes the page shrink itself to fit."""
    from ads.services import pick

    lines = list(order.lines.all())
    rows = sum(2 if len(getattr(ln, "name", "") or "") > 26 else 1 for ln in lines)
    h = 878 + 34 * rows + 68
    if pick("ebill", order.bill_seq or 0) is not None:
        h += 276  # the same ad as the bill page
    if order.customer_id:
        h += 215  # their name on the bill, and their points
    if public_base():
        h += 30  # the scan-to-rate code is taller than the reply line
    return h


def page_answers(token: str) -> bool:
    """The page reads the bill through the web server: if that isn't answering right now (restarting, not running),
    the picture would show an error, so the PDF goes instead and nothing is kept."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"{render_base()}/api/public/bills/{token}/?card=1", timeout=6) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001 - any failure means: no picture this time
        return False


def image(order) -> bytes | None:
    """The bill as a PNG (1000 pixels wide), from the cache or freshly made; None if it can't be made in time."""
    stamp = int(order.updated_at.timestamp()) if getattr(order, "updated_at", None) else 0
    cached = _cache_dir() / f"{order.tenant_id}-{order.id}-{stamp}.png"
    if cached.exists() and cached.stat().st_size > 1000:
        return cached.read_bytes()
    exe = browser()
    if not exe:
        log.info("No headless browser for bill %s: the PDF goes instead", order.bill_number)
        return None
    from feedback.services import link_token

    height = _height(order)
    token = link_token(order)
    url = f"{render_base()}/b/{token}?card=1&h={height}"
    if not page_answers(token):
        log.info("Bill %s picture skipped, the bill page isn't answering: the PDF goes instead", order.bill_number)
        return None
    work = Path(tempfile.mkdtemp(prefix="billcard-"))
    shot = work / "bill.png"
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", "--hide-scrollbars", "--force-device-scale-factor=2",
             f"--window-size={WIDTH},{height}", "--virtual-time-budget=5000",
             f"--user-data-dir={work / 'profile'}", f"--screenshot={shot}", url],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Edge on Windows hands over to another process and returns at once: wait for the picture itself.
        last = -1
        while time.monotonic() - started < TIMEOUT:
            if shot.exists():
                size = shot.stat().st_size
                if size > 1000 and size == last:
                    break
                last = size
            time.sleep(0.25)
        else:
            log.warning("Bill %s picture took over %ss: the PDF goes instead", order.bill_number, TIMEOUT)
            proc.kill()
            return None
        data = shot.read_bytes()
        if not data.startswith(b"\x89PNG"):
            return None
        tmp = cached.with_suffix(".part")
        tmp.write_bytes(data)
        os.replace(tmp, cached)
        log.info("Bill %s picture made in %.1fs", order.bill_number, time.monotonic() - started)
        return data
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Bill %s picture failed (%s): the PDF goes instead", order.bill_number, exc)
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)
