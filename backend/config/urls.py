from django.conf import settings
from django.http import JsonResponse
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView

from core.files import serve_public_media, serve_signed


def health(_request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("api/health/", health),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/files/<str:token>/", serve_signed),  # private files: short-lived signed links only
    path("api/auth/", include("accounts.urls")),
    path("api/", include("tenancy.urls")),
    path("api/", include("access.urls")),
    path("api/", include("audit.urls")),
    path("api/", include("tasks.urls")),
    path("api/", include("resources.urls")),
    path("api/", include("catalog.urls")),
    path("api/", include("customers.urls")),
    path("api/", include("sales.urls")),
    path("api/", include("ai.urls")),
    path("api/", include("people.urls")),
    path("api/", include("home.urls")),
    path("api/", include("money.urls")),
    path("api/", include("inventory.urls")),
    path("api/", include("integrations.urls")),
    path("api/", include("loyalty.urls")),
    path("api/", include("cctv.urls")),
    path("api/", include("vision.urls")),
    path("api/", include("marketing.urls")),
    path("api/", include("feedback.urls")),
    path("api/", include("compliance.urls")),
    path("api/", include("metering.urls")),
    path("api/", include("ads.urls")),
    path("api/", include("messaging.urls")),
]

if settings.DEBUG:
    # Public media (menu photos) in development. Receipts and invoices are never served here.
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve_public_media)]
