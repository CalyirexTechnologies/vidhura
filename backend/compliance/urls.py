from rest_framework.routers import SimpleRouter

from .views import LicenceViewSet

router = SimpleRouter()
router.register("licences", LicenceViewSet, basename="licence")
urlpatterns = router.urls
