from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("vision/cameras", views.FrigateCameraViewSet, basename="frigate-camera")
router.register("vision/visits", views.VisitViewSet, basename="table-visit")

urlpatterns = [
    path("vision/cameras/<uuid:pk>/frame.jpg", views.FrameView.as_view(), name="frigate-frame"),
    path("vision/timings/", views.TimingsView.as_view()),
    path("vision/occupancy/", views.OccupancyView.as_view()),
    *router.urls,
]
