from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    BusinessCreateView,
    CreditsView,
    DeviceViewSet,
    LocationViewSet,
    MemberViewSet,
    MeView,
    ModuleChoicesView,
    ModuleViewSet,
    SessionView,
    StatesView,
    TemplatesView,
)

router = SimpleRouter()
router.register("locations", LocationViewSet, basename="location")
router.register("members", MemberViewSet, basename="member")
router.register("modules", ModuleViewSet, basename="module")
router.register("devices", DeviceViewSet, basename="device")

urlpatterns = [
    path("me/", MeView.as_view(), name="me"),
    path("templates/", TemplatesView.as_view(), name="templates"),
    path("meta/states/", StatesView.as_view(), name="states"),
    path("meta/modules/", ModuleChoicesView.as_view(), name="module-choices"),
    path("businesses/", BusinessCreateView.as_view(), name="business-create"),
    path("session/", SessionView.as_view(), name="session"),
    path("credits/", CreditsView.as_view(), name="credits"),
    *router.urls,
]
