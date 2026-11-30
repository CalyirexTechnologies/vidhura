from django.apps import AppConfig


class TenancyConfig(AppConfig):
    name = "tenancy"
    verbose_name = "Businesses, locations and memberships"
    default_auto_field = "django.db.models.BigAutoField"
