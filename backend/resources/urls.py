from rest_framework.routers import SimpleRouter

from .views import FloorViewSet, ResourceViewSet

router = SimpleRouter()
router.register("resources", ResourceViewSet, basename="resource")
router.register("floors", FloorViewSet, basename="floor")
urlpatterns = router.urls
