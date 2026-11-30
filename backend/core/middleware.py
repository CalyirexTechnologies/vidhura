from django.http import JsonResponse

from . import context

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def client_ip(request) -> str | None:
    # Behind the production proxy this becomes X-Forwarded-For from a trusted hop (Phase 1b).
    return request.META.get("REMOTE_ADDR")


class RequestContextMiddleware:
    """Gives each request an id and IP for the audit log, and always clears the tenant context after."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        meta = context.RequestMeta(
            ip=client_ip(request),
            user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
        )
        context.set_request_meta(meta)
        try:
            response = self.get_response(request)
            response["X-Request-Id"] = meta.request_id
            return response
        finally:
            context.clear()


class CsrfHeaderMiddleware:
    """CSRF protection for cookie-authenticated APIs.

    Every state-changing /api/ call must carry `X-App-CSRF: 1`. A cross-site form cannot add custom
    headers, and a cross-origin fetch with one needs a CORS preflight that this API never grants.
    """

    HEADER = "HTTP_X_APP_CSRF"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.path.startswith("/api/")
            and request.method not in SAFE_METHODS
            and request.META.get(self.HEADER) != "1"
        ):
            return JsonResponse({"detail": "Missing X-App-CSRF header."}, status=403)
        return self.get_response(request)
