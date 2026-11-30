from django.urls import path

from .views import (
    AccessView,
    LogoutView,
    OtpRequestView,
    OtpVerifyView,
    PinLoginView,
    PinRosterView,
    RefreshView,
)

urlpatterns = [
    path("access/", AccessView.as_view(), name="sign-in-access"),
    path("otp/request/", OtpRequestView.as_view(), name="otp-request"),
    path("otp/verify/", OtpVerifyView.as_view(), name="otp-verify"),
    path("refresh/", RefreshView.as_view(), name="token-refresh"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("pin/roster/", PinRosterView.as_view(), name="pin-roster"),
    path("pin/login/", PinLoginView.as_view(), name="pin-login"),
]
