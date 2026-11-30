from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    CategoryViewSet,
    ImportView,
    ItemExtrasViewSet,
    ItemViewSet,
    ModifierGroupViewSet,
    ReadMenuView,
)

router = SimpleRouter()
router.register("catalog/categories", CategoryViewSet, basename="category")
router.register("catalog/items", ItemViewSet, basename="item")
router.register("catalog/item-extras", ItemExtrasViewSet, basename="item-extras")
router.register("catalog/addon-groups", ModifierGroupViewSet, basename="addon-group")
urlpatterns = [
    path("catalog/import/", ImportView.as_view()),
    path("catalog/import/read/", ReadMenuView.as_view()),
    *router.urls,
]
