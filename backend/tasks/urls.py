from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import ChecklistTemplatesView, ChecklistViewSet, TaskViewSet

router = SimpleRouter()
router.register("tasks", TaskViewSet, basename="task")
router.register("checklists", ChecklistViewSet, basename="checklist")
urlpatterns = [path("checklists/templates/", ChecklistTemplatesView.as_view()), *router.urls]
