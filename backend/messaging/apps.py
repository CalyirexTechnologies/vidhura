from django.apps import AppConfig


class MessagingConfig(AppConfig):
    name = "messaging"
    verbose_name = "Message delivery (OTP, invites)"
    default_auto_field = "django.db.models.BigAutoField"
