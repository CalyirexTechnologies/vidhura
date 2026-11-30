from django.urls import path

from .views import PermissionCatalogView, RoleListView, RoleModuleLevelsView, RoleModulesView

urlpatterns = [
    path("roles/", RoleListView.as_view(), name="roles"),
    path("roles/modules/", RoleModulesView.as_view()),
    path("roles/<uuid:pk>/modules/", RoleModuleLevelsView.as_view()),
    path("permissions/", PermissionCatalogView.as_view(), name="permissions"),
]
