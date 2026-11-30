from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("feedback", views.FeedbackViewSet, basename="feedback")

urlpatterns = [
    path("feedback/summary/", views.SummaryView.as_view()),
    path("public/feedback/<str:token>/", views.PublicFeedbackView.as_view()),
    path("public/feedback/<str:token>/google/", views.GoogleTapView.as_view()),
    *router.urls,
]
