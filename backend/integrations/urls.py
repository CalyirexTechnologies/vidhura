from django.urls import path

from . import views

urlpatterns = [
    path("integrations/google/places/", views.PlaceSearchView.as_view()),
    path("integrations/google/places/<str:place_id>/", views.PlaceDetailsView.as_view()),
    path("integrations/google/link/", views.LinkView.as_view()),
    path("integrations/google/reviews/", views.ReviewsView.as_view()),
]
