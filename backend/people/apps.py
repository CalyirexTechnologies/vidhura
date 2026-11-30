from django.apps import AppConfig


class PeopleConfig(AppConfig):
    name = "people"
    verbose_name = "People: attendance, shifts and leave (M2)"
    default_auto_field = "django.db.models.BigAutoField"
