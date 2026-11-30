from django.urls import path

from . import views

urlpatterns = [
    path("loyalty/program/", views.ProgramView.as_view()),
    path("loyalty/overview/", views.OverviewView.as_view()),
    path("loyalty/customers/<uuid:customer_id>/", views.CustomerPointsView.as_view()),
]
