"""Private files (expense receipts, supplier invoices, voice notes with Vidhura) are never public. A person who can see the record gets a
link signed by the server that works for 15 minutes; /media/ does not serve these folders.

Menu photos stay public under /media/: they are meant to be seen by customers.
"""

import mimetypes

from django.conf import settings
from django.core import signing
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.views.static import serve

PRIVATE_PREFIXES = ("receipts/", "invoices/", "tasks/", "entries/", "voice/", "licences/", "cctv/")
SAFE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"}
# Voice notes play in the page, so they are served as audio (by extension: the system's own guesses vary).
AUDIO_TYPES = {".webm": "audio/webm", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg"}
# A camera's test video plays on loop in the Cameras page (camera evidence frames are plain JPEGs).
VIDEO_TYPES = {".webm": "video/webm", ".mp4": "video/mp4"}
UPLOAD_TYPES = SAFE_TYPES
SALT = "vidhura.private-file"
TTL_SECONDS = 15 * 60


def signed_url(field) -> str:
    if not field:
        return ""
    return f"/api/files/{signing.dumps({'n': field.name}, salt=SALT, compress=True)}/"


def serve_signed(request, token: str):
    try:
        name = signing.loads(token, salt=SALT, max_age=TTL_SECONDS).get("n", "")
    except signing.BadSignature:  # also covers an expired link
        raise Http404 from None
    if not name.startswith(PRIVATE_PREFIXES) or ".." in name or not default_storage.exists(name):
        raise Http404
    ext = name[name.rfind("."):].lower() if "." in name else ""
    audio = AUDIO_TYPES.get(ext) if name.startswith("voice/") else VIDEO_TYPES.get(ext) if name.startswith(
        "cctv/videos/") else None
    kind = audio or mimetypes.guess_type(name)[0] or ""
    safe = kind in SAFE_TYPES or audio is not None
    response = FileResponse(default_storage.open(name, "rb"), as_attachment=not safe,
                            content_type=kind if safe else "application/octet-stream")
    response["Cache-Control"] = "private, max-age=300"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"
    return response


def serve_public_media(request, path: str):
    """Development only: menu photos and other public media; never the private folders."""
    if path.startswith(PRIVATE_PREFIXES):
        raise Http404
    return serve(request, path, document_root=settings.MEDIA_ROOT)


def check_upload(f, field: str = "file") -> None:
    from rest_framework.exceptions import ValidationError

    if f is None or f.size > 8_000_000 or (getattr(f, "content_type", "") or "") not in UPLOAD_TYPES:
        raise ValidationError({field: "Attach a photo (JPEG, PNG, WEBP) or a PDF under 8 MB."})
