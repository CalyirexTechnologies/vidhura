from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("inventory/items", views.StockItemViewSet, basename="stock-item")
router.register("inventory/suppliers", views.SupplierViewSet, basename="supplier")
router.register("inventory/purchases", views.PurchaseViewSet, basename="purchase")
router.register("inventory/orders", views.PurchaseOrderViewSet, basename="purchase-order")
router.register("inventory/counts", views.CountViewSet, basename="stock-count")

urlpatterns = [
    path("inventory/overview/", views.OverviewView.as_view()),
    path("inventory/wastage/", views.WastageView.as_view()),
    path("inventory/recipes/", views.RecipesView.as_view()),
    path("inventory/recipes/<uuid:item_id>/", views.RecipeView.as_view()),
    *router.urls,
]
