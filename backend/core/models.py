"""Base models. Every row a business owns inherits TenantModel (spec §4.2, layer 1)."""

import uuid

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from .context import CrossTenantWrite, TenantContextMissing, current_tenant_id

# Default policy for every tenant table: rows are visible and writable only for the active tenant.
# app_tenant() reads the transaction-local setting written by core.context; no setting -> no rows.
TENANT_ISOLATION = (
    "tenant_isolation",
    'CREATE POLICY tenant_isolation ON "{table}" '
    "USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant())",
)


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TenantManager(models.Manager):
    """Default manager: always scoped to the active tenant. With no tenant it raises (fail closed)."""

    def get_queryset(self):
        tenant_id = current_tenant_id()
        if tenant_id is None:
            raise TenantContextMissing(f"{self.model.__name__} was queried without an active tenant")
        return super().get_queryset().filter(tenant_id=tenant_id)


class TenantModel(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, related_name="+", editable=False)

    # Unfiltered by the app, but still filtered by row-level security in the database.
    # Use only for deliberate cross-tenant reads that RLS allows (e.g. "my memberships").
    all_objects = models.Manager()
    objects = TenantManager()  # the default (see Meta.default_manager_name)

    class Meta:
        abstract = True
        base_manager_name = "all_objects"
        default_manager_name = "objects"

    def save(self, *args, **kwargs):
        active = current_tenant_id()
        if not self.tenant_id:
            if active is None:
                raise TenantContextMissing(f"Cannot save {type(self).__name__} without an active tenant")
            self.tenant_id = active
        elif active is not None and str(self.tenant_id) != active:
            raise CrossTenantWrite(f"Refusing to save {type(self).__name__} for another tenant")
        super().save(*args, **kwargs)

    @classmethod
    def rls_policies(cls) -> list[tuple[str, str]]:
        return [TENANT_ISOLATION]


class IdempotencyKey(TenantModel):
    """One money- or stock-moving request, so a double tap or a retry replays it instead of doing it twice."""

    key = models.CharField(max_length=64)
    scope = models.CharField(max_length=160, help_text="Method and path the key was first used for")
    status_code = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Empty while it is being done")
    body = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=["tenant", "key"], name="uniq_idempotency_key")]

    def __str__(self) -> str:
        return f"{self.scope} ({self.key})"
