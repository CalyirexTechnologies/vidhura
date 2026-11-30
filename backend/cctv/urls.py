from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("cctv/cameras", views.CameraViewSet, basename="camera")
router.register("cctv/alerts", views.AlertViewSet, basename="camera-alert")

urlpatterns = [
    path("cctv/overview/", views.OverviewView.as_view()),
    *router.urls,
]
