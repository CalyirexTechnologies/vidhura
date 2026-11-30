from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
                    BoardView,
                    ClockView,
                    LeaveTypeViewSet,
                    LeaveViewSet,
                    PayProfilesView,
                    PayrollView,
                    ShiftViewSet,
)

router = SimpleRouter()
router.register("people/shifts", ShiftViewSet, basename="shift")
router.register("people/leave-types", LeaveTypeViewSet, basename="leave-type")
router.register("people/leave", LeaveViewSet, basename="leave")

urlpatterns = [
    path("people/clock/", ClockView.as_view()),
    path("people/board/", BoardView.as_view()),
    path("people/pay/", PayProfilesView.as_view()),
    path("people/payroll/", PayrollView.as_view()),
    *router.urls,
]
