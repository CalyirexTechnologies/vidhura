"""Frigate's HTTP API, read-only: the version, camera stats, zone names, person events and the latest frame.

Frigate runs on the outlet's own box (settings.FRIGATE["URL"], e.g. an SSH tunnel on 127.0.0.1). Its auth is off on
that local address, so there is nothing secret to send. Nothing here changes Frigate. The camera's stream credentials
live only in Frigate's own config; only zone names and detect settings are ever read from it.

Self-hosted: no per-call cost, so nothing to meter.
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

PAGE = 500
FRAME_HEIGHTS = (360, 480, 720)


class FrigateUnavailable(Exception):
    """Frigate (or the tunnel to it) didn't answer, or answered with something unusable."""


def _conf() -> dict:
    return getattr(settings, "FRIGATE", {}) or {}


def _context() -> ssl.SSLContext | None:
    url = _conf().get("URL", "")
    if not url.startswith("https://"):
        return None
    ctx = ssl.create_default_context()
    if not _conf().get("VERIFY_TLS", False):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # Frigate's own self-signed certificate on a local address
    return ctx


def _get(path: str, params: dict | None = None, timeout: float | None = None) -> tuple[bytes, str]:
    base = _conf().get("URL", "").rstrip("/")
    if not base:
        raise FrigateUnavailable("FRIGATE_URL is not set")
    url = f"{base}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    req = urllib.request.Request(url, headers={"Accept": "*/*", "User-Agent": "vidhura-frigate/1"})
    try:
        with urllib.request.urlopen(req, context=_context(), timeout=timeout or _conf().get("TIMEOUT", 8)) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        raise FrigateUnavailable(f"The CCTV analytics device answered {exc.code} for {path}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise FrigateUnavailable(f"The CCTV analytics device can't be reached ({type(exc).__name__}: {str(reason)[:120]})") from None


def _json(path: str, params: dict | None = None):
    body, _ = _get(path, params)
    try:
        return json.loads(body)
    except ValueError:
        raise FrigateUnavailable(f"The CCTV analytics device sent something that isn't JSON for {path}") from None


def version() -> str:
    body, _ = _get("/api/version")
    return body.decode("utf-8", "replace").strip()[:40]


def stats() -> dict:
    return _json("/api/stats")


def cameras_config() -> dict:
    """Only the harmless parts of every camera's config: zone names, detect on/off and fps. Nothing else is kept
    (stream addresses and credentials never leave this function)."""
    cfg = _json("/api/config")
    out = {}
    for name, cam in (cfg.get("cameras") or {}).items():
        detect = (cam or {}).get("detect") or {}
        out[str(name)] = {"zones": sorted(((cam or {}).get("zones") or {}).keys()),
                          "detect_enabled": detect.get("enabled"), "detect_fps": detect.get("fps"), "exists": True}
    return out


def camera_config(camera: str) -> dict:
    return cameras_config().get(camera) or {"zones": [], "detect_enabled": None, "detect_fps": None, "exists": False}


def events(camera: str, after: float, now: float | None = None, label: str = "person") -> list[dict]:
    """Every `label` event on the camera that started after `after` (epoch seconds), newest first, all pages."""
    now = now or time.time()
    out, before = [], None
    while True:
        q = {"camera": camera, "label": label, "after": f"{after:.0f}", "limit": PAGE, "include_thumbnails": 0}
        if before:
            q["before"] = before
        page = _json("/api/events", q)
        if not isinstance(page, list):
            raise FrigateUnavailable("The CCTV analytics device's event list wasn't a list")
        out += page
        if len(page) < PAGE:
            return out
        before = min(e["start_time"] for e in page)


def latest_frame(camera: str, height: int = 480) -> bytes:
    """The camera's latest frame as a JPEG, `height` px tall (360, 480 or 720)."""
    h = height if height in FRAME_HEIGHTS else 480
    body, ctype = _get(f"/api/{urllib.parse.quote(camera, safe='')}/latest.jpg", {"h": h})
    if not ctype.startswith("image/") or not body:
        raise FrigateUnavailable("The CCTV analytics device didn't send a picture")
    return body
