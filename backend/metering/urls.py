from django.urls import path

from . import views

urlpatterns = [
    path("credits/packs/", views.PacksView.as_view()),
    path("credits/buy/", views.BuyView.as_view()),
    path("credits/purchases/", views.PurchaseListView.as_view()),
    path("credits/purchases/<uuid:pk>/", views.PurchaseView.as_view()),
    path("credits/usage/", views.UsageView.as_view()),
    path("credits/usage/export/", views.UsageExportView.as_view()),
    path("platform/costs/", views.PlatformCostsView.as_view()),
]
