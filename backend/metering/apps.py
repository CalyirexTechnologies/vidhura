from django.apps import AppConfig


class MeteringConfig(AppConfig):
    name = "metering"
    verbose_name = "Cost metering (spec §18)"
    default_auto_field = "django.db.models.BigAutoField"
