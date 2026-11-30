"""Bring every existing business up to date after a release: roles, permissions, starter content.

Row-level security means no single query may touch several businesses. So the tenant list is read
through the read-only `platform` role, and every change is made inside that tenant's own context.
Idempotent: safe to run after every deploy.
    python manage.py upgrade_tenants
"""

from django.core.management.base import BaseCommand

from access.models import Role
from access.roles import SYSTEM_ROLES
from catalog import starter as catalog_starter
from core.context import tenant_context
from resources.models import Resource
from tasks import starter
from tasks.models import Checklist
from tenancy.models import Location, Tenant, TenantModule
from tenancy.modules import MODULES
from tenancy.templates import TEMPLATES


class Command(BaseCommand):
    help = "Sync system roles, modules and starter content into every existing business."

    def handle(self, *args, **options):
        tenants = list(Tenant.objects.using("platform").values_list("id", "name", "template"))
        for tenant_id, name, template_key in tenants:
            template = TEMPLATES.get(template_key)
            with tenant_context(tenant_id):
                changes = []
                for key in template.roles if template else []:
                    tpl = SYSTEM_ROLES[key]
                    role = Role.objects.filter(key=key).first()
                    if role is None:
                        Role.objects.create(key=key, name=template.role_names.get(key, tpl.name), description=tpl.description,
                                            is_system=True, assignable=tpl.assignable, rank=tpl.rank,
                                            default_scope=tpl.scope, permissions=list(tpl.grants))
                        changes.append(f"+role {key}")
                    elif role.is_system and key == "location_manager" and role.name == "Location Manager":
                        role.name, role.permissions = "Manager", list(tpl.grants)
                        role.save(update_fields=["name", "permissions", "updated_at"])
                        changes.append("~role Manager (renamed)")
                    elif role.is_system and list(role.permissions) != list(tpl.grants):
                        role.permissions = list(tpl.grants)
                        role.save(update_fields=["permissions", "updated_at"])
                        changes.append(f"~role {key}")
                for key, module in MODULES.items():
                    if not module.core and not TenantModule.objects.filter(key=key).exists():
                        TenantModule.objects.create(key=key, enabled=bool(template and key in template.modules))
                        changes.append(f"+module {key}")
                if template and not Checklist.objects.exists() and not Resource.objects.exists():
                    first = Location.objects.order_by("created_at").first()
                    if first:
                        roles = {r.key: r for r in Role.objects.all()}
                        starter.install(template.key, first, roles)
                        changes.append("+starter checklists and resources")
                from catalog.models import Item
                from sales.models import SalesSettings

                if template and not Item.objects.exists():
                    n = catalog_starter.install(template.key)
                    changes.append(f"+starter catalogue ({n} items)")
                from money.models import ExpenseCategory
                from money.services import install_starter as install_money
                from people.models import LeaveType
                from people.services import install_starter as install_people

                if not ExpenseCategory.objects.exists():
                    install_money()
                    changes.append("+expense categories")
                if not LeaveType.objects.exists():
                    install_people()
                    changes.append("+leave types")
                from sales.services import TOKEN_TEMPLATES

                if not SalesSettings.objects.exists():
                    SalesSettings.objects.create(token_numbers=template_key in TOKEN_TEMPLATES)
                    changes.append("+billing settings")
            self.stdout.write(f"{name}: {', '.join(changes) or 'up to date'}")
