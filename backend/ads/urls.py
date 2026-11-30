from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import AdsOverviewView, AdViewSet, DisplayView

router = SimpleRouter()
router.register("ads/items", AdViewSet, basename="ad")
urlpatterns = [
    path("ads/", AdsOverviewView.as_view()),
    path("display/", DisplayView.as_view()),
    *router.urls,
]
