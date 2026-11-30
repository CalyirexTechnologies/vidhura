from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    CustomerMessageViewSet,
    MessageTemplateViewSet,
    WhatsAppLogoutView,
    WhatsAppTestView,
    WhatsAppView,
)

router = SimpleRouter()
router.register("message-templates", MessageTemplateViewSet, basename="message-template")
router.register("messages", CustomerMessageViewSet, basename="customer-message")

urlpatterns = [
    path("whatsapp/", WhatsAppView.as_view()),
    path("whatsapp/logout/", WhatsAppLogoutView.as_view()),
    path("whatsapp/test/", WhatsAppTestView.as_view()),
    *router.urls,
]
