from django.contrib.postgres.fields import ArrayField
from django.db import models

from core.models import TenantModel


class Role(TenantModel):
    """A named bundle of permission patterns, per business (spec §6.1). System roles come from templates."""

    class Scope(models.TextChoices):
        ALL = "all", "All locations"
        ASSIGNED = "assigned", "Assigned locations"

    key = models.SlugField(max_length=40)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    is_system = models.BooleanField(default=False)
    assignable = models.BooleanField(default=True)
    rank = models.PositiveSmallIntegerField(default=50, help_text="Lower is more powerful; owner is 0")
    default_scope = models.CharField(max_length=10, choices=Scope.choices, default=Scope.ASSIGNED)
    permissions = ArrayField(models.CharField(max_length=80), default=list, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ["rank", "name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "key"], name="uniq_role_key_per_tenant")]

    @classmethod
    def rls_policies(cls):
        from core.models import TENANT_ISOLATION

        # A person may read the roles they hold in any business (for the business switcher and for
        # resolving their membership before a business is active). Nothing else crosses tenants.
        return [
            TENANT_ISOLATION,
            (
                "role_holder_read",
                'CREATE POLICY role_holder_read ON "{table}" FOR SELECT USING (EXISTS ('
                'SELECT 1 FROM tenancy_membership m WHERE m.role_id = "{table}".id '
                "AND m.user_id = app_user() AND m.status = 'active'))",
            ),
        ]

    def __str__(self) -> str:
        return self.name
