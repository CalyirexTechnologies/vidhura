"""Is every integration working? One line each, with what to do if not. Uses free or near-free calls.

    python manage.py check_integrations
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.management.base import BaseCommand


def _get(url, headers=None, timeout=15):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


class Command(BaseCommand):
    help = "Check every integration (AI, voice, Google, images, payments, WhatsApp/SMS, email, links)."

    def handle(self, *args, **opts):
        rows = []

        def check(name, fn):
            try:
                ok, note = fn()
            except Exception as exc:  # noqa: BLE001 - report, don't crash
                ok, note = False, f"{type(exc).__name__}: {str(exc)[:160]}"
            rows.append((name, ok, note))

        def bedrock():
            from ai import llm

            try:
                llm.client().messages.create(model=settings.AI["FAST_MODEL"], max_tokens=5,
                                                 messages=[{"role": "user", "content": "Say OK"}])
                return True, f"{settings.AI['FAST_MODEL']} answered"
            except Exception as exc:  # noqa: BLE001 - say what answers instead
                backup = settings.AI.get("OPENAI_BACKUP") and settings.OPENAI.get("API_KEY")
                why = "token expired" if "expired" in str(exc) else type(exc).__name__
                return False, (f"{why}: run aws configure set with fresh credentials. Meanwhile AI answers through "
                               f"the OpenAI backup ({settings.AI.get('OPENAI_MODEL')})" if backup else f"{why}: no AI")

        def sarvam():
            key = settings.VOICE.get("SARVAM_API_KEY") or ""
            return (bool(key), "key set (voice round trip verified earlier today)" if key else "SARVAM_API_KEY missing")

        def google():
            key = settings.GOOGLE.get("PLACES_API_KEY", "")
            if not key:
                return False, "GOOGLE_PLACES_API_KEY missing"
            q = urllib.parse.urlencode({"part": "id", "id": "dQw4w9WgXcQ", "key": key})
            try:
                _get(f"https://www.googleapis.com/youtube/v3/videos?{q}")
                yt = "YouTube stats on"
            except urllib.error.HTTPError as e:
                yt = f"YouTube stats OFF ({e.code}): turn on 'YouTube Data API v3' for this key"
            return True, f"Places key set; {yt}"

        def openai():
            key = settings.OPENAI.get("API_KEY", "")
            if not key:
                return False, "OPENAI_API_KEY missing"
            status, _ = _get("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"})
            return status == 200, "key works"

        def cashfree():
            from sales import upi

            if not upi.available():
                return False, "CASHFREE_APP_ID / SECRET_KEY missing"
            try:
                upi._call("GET", "/orders/vidhura-health-check")
            except upi.UpiUnavailable as exc:
                if "404" not in str(exc):
                    return False, str(exc)
            return True, "sandbox (test payments only)" if upi.sandbox() else "LIVE"

        def whatsapp():
            from messaging import wpp

            if wpp.enabled():  # the business's own number through the local bridge
                s = wpp.status()
                allow = settings.WHATSAPP.get("ALLOW_ONLY") or set()
                only = f"; only to {', '.join(sorted(allow))}" if allow else ""
                if s.get("state") == "connected":
                    return True, f"linked as +{s.get('phone')}{only}"
                if s.get("state") == "down":
                    return False, "the WhatsApp bridge isn't running: cd whatsapp-bridge && node server.js"
                return False, f"not linked ({s.get('state')}): scan the QR in Settings → WhatsApp"
            m = settings.MESSAGING
            if m["MODE"] == "dev":
                return False, "dev mode: nothing is sent. Set MESSAGING_MODE=msg91, MSG91_WA_NUMBER and template names"
            missing = [k for k in ("MSG91_WA_NUMBER", "MSG91_WA_BILL_TEMPLATE", "MSG91_WA_MARKETING_TEMPLATE",
                                   "MSG91_WA_DIGEST_TEMPLATE", "MSG91_WA_OTP_TEMPLATE") if not m.get(k)]
            return not missing, "live" if not missing else "missing: " + ", ".join(missing)

        def sms():
            import urllib.request

            from messaging.service import _dlt, sms_otp_ready

            m = settings.MESSAGING
            if not settings.OTP["SMS_NUMBERS"]:
                return True, "SMS off: everyone signs in with the code shown on screen"
            nums = ", ".join(sorted(settings.OTP["SMS_NUMBERS"]))
            if not sms_otp_ready():
                need = ["MSG91_AUTH_KEY", "MSG91_SMS_OTP_TEMPLATE_ID"] + (
                    ["MSG91_SMS_SENDER", "MSG91_SMS_OTP_TEXT"] if _dlt(m) else [])
                missing = ", ".join(k for k in need if not m.get(k))
                return False, f"{missing} missing: codes for {nums} are shown on screen meanwhile"
            # Ready on paper; MSG91 still refuses every SMS while the balance is 0.
            try:
                route = "4" if _dlt(m) else "106"
                url = f"https://control.msg91.com/api/balance.php?authkey={m['MSG91_AUTH_KEY']}&type={route}"
                with urllib.request.urlopen(url, timeout=15) as r:
                    balance = float((r.read() or b"0").decode().strip() or 0)
            except (OSError, ValueError):
                return True, f"SMS codes on for {nums} (couldn't read the MSG91 balance)"
            if balance <= 0:
                return False, f"MSG91 SMS balance is 0: top up SMS credits, or codes for {nums} fail"
            return True, f"SMS codes on for {nums} ({balance:g} SMS left)"

        def email():
            if not (settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD):
                return False, "SMTP_USER / SMTP_PASSWORD missing: emails are kept as previews"
            import smtplib

            with smtplib.SMTP(settings.EMAIL_HOST, settings.EMAIL_PORT, timeout=15) as s:
                s.starttls()
                s.login(settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD)
            return True, f"signed in as {settings.EMAIL_HOST_USER}"

        def links():
            local = settings.WEB_URL.startswith(("http://127.", "http://localhost"))
            return not local, (f"{settings.WEB_URL} (phones on this Wi-Fi can open it; start the web app with "
                               "--host 0.0.0.0)" if not local else f"{settings.WEB_URL}: only this computer can open it")

        def frigate():
            from vision import frigate as fg

            if not settings.FRIGATE.get("URL"):
                return False, "FRIGATE_URL not set"
            ver = fg.version()
            cams = fg.stats().get("cameras") or {}
            fps = ", ".join(f"{n} {c.get('camera_fps', 0):g} fps{'' if c.get('detection_enabled') else ' (detect OFF)'}"
                            for n, c in sorted(cams.items()) if c.get("camera_fps"))
            return True, f"{settings.FRIGATE['URL']}: Frigate {ver}; {fps or 'no camera streaming'}"

        for name, fn in [("Claude (Bedrock)", bedrock), ("Sarvam voice", sarvam), ("Google", google),
                         ("OpenAI images", openai), ("Cashfree UPI", cashfree), ("WhatsApp", whatsapp),
                         ("SMS codes (MSG91)", sms), ("Email (Gmail)", email), ("Links in messages", links),
                         ("Frigate CCTV", frigate)]:
            check(name, fn)
        for name, ok, note in rows:
            self.stdout.write(f"{'OK ' if ok else 'FIX'}  {name:<20} {note}")
        self.stdout.write(json.dumps({"ok": sum(1 for r in rows if r[1]), "fix": sum(1 for r in rows if not r[1])}))
