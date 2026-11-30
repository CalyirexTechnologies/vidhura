"""Safe retries for actions that move money or stock (spec §0: idempotency).

The app sends an `Idempotency-Key` header (a fresh random id per action, reused on a retry). The first request with
a key does the work and stores its response; a repeat (a double tap, or a retry after a dropped connection) gets the
same response back without doing it again. Every request runs in one transaction, so a second request with the same
key waits on the unique index until the first commits, then replays. Failed requests store nothing.
"""

from functools import wraps

from django.db import IntegrityError, transaction
from rest_framework.response import Response

HEADER = "Idempotency-Key"


def idempotent(view_method):
    @wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        from .models import IdempotencyKey

        key = (request.headers.get(HEADER) or "").strip()[:64]
        if not key:
            return view_method(self, request, *args, **kwargs)
        scope = f"{request.method} {request.path}"[:160]
        try:
            with transaction.atomic():
                record = IdempotencyKey.objects.create(key=key, scope=scope)
        except IntegrityError:
            record = IdempotencyKey.objects.filter(key=key).first()
            if record is None or record.scope != scope:
                return Response({"detail": "This request id was already used for something else."}, status=422)
            if record.status_code is None:
                return Response({"detail": "Still working on this. Please wait a moment."}, status=409)
            response = Response(record.body, status=record.status_code)
            response["Idempotent-Replay"] = "true"
            return response
        response = view_method(self, request, *args, **kwargs)
        if 200 <= response.status_code < 300 and isinstance(getattr(response, "data", None), dict | list):
            record.status_code, record.body = response.status_code, response.data
            record.save(update_fields=["status_code", "body", "updated_at"])
        else:
            record.delete()  # nothing happened, so a retry should really try again
        return response

    return wrapper
