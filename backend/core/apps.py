from django.apps import AppConfig
from django.db.models.signals import post_migrate


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Platform core"

    def ready(self) -> None:
        from .rls import on_post_migrate

        # Runs after ALL migrations, so every tenant table exists. Re-applies policies every time,
        # so a new tenant model can never ship without row-level security.
        post_migrate.connect(on_post_migrate, sender=self, dispatch_uid="core.apply_rls")
