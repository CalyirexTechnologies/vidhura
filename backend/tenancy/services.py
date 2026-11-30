"""Provisioning and session building."""

import hashlib
import secrets
import uuid
from datetime import timedelta

from django.utils import timezone
from django.utils.text import slugify
from rest_framework.exceptions import ValidationError

from access.services import install_roles
from audit.services import record
from catalog import starter as catalog_starter
from core.context import tenant_context, user_context
from metering import credits
from tasks import starter as tasks_starter

from .models import Device, Location, Membership, Tenant, TenantModule
from .modules import CORE_MODULE_KEYS, HOME_NAV, MODULES, NAV_GROUPS
from .templates import TEMPLATES, own_words, vocabulary_for

TRIAL_DAYS = 14


def enabled_modules() -> frozenset[str]:
    """Core modules plus the switched-on optional ones, for the active tenant."""
    switched = TenantModule.objects.filter(enabled=True).values_list("key", flat=True)
    return CORE_MODULE_KEYS | frozenset(switched)


def _unique_code(name: str) -> str:
    base = "".join(ch for ch in name.upper() if ch.isalnum())[:4] or "LOC"
    code, n = base, 1
    while Location.objects.filter(code=code).exists():
        n += 1
        code = f"{base}{n}"
    return code


def create_location(**fields) -> Location:
    if not fields.get("code"):
        fields["code"] = _unique_code(fields.get("name", ""))
    return Location.objects.create(**fields)


def create_business(*, owner, name: str, template_key: str, location: dict, language: str = "en",
                    modules: list[str] | None = None, business_kind: str = "", words: dict | None = None) -> Tenant:
    """Sign-up: business + first location + roles + owner membership + modules + trial credits.

    `modules` (switchable keys, already checked) replaces the template's own set; `business_kind` and `words` are the
    owner's names for what they run and for their customers and items ("Not listed" businesses)."""
    template = TEMPLATES.get(template_key)
    if template is None or not template.available:
        raise ValidationError({"template": "Choose one of the available business types."})
    switched_on = set(template.modules if modules is None else modules)

    tenant_id = uuid.uuid4()
    # Provision as the new tenant: RLS WITH CHECK requires the rows to belong to the active tenant.
    with tenant_context(tenant_id, owner.id):
        tenant = Tenant.objects.create(
            id=tenant_id,
            name=name.strip(),
            # Random suffix: other tenants' slugs are invisible under RLS, so we cannot check for clashes.
            slug=f"{slugify(name)[:50] or 'business'}-{secrets.token_hex(3)}",
            template=template.key,
            business_kind=business_kind.strip()[:60],
            vocabulary=own_words(words or {}),
            default_language=language,
            created_by=owner,
            trial_ends_at=timezone.now() + timedelta(days=TRIAL_DAYS),
        )
        roles = install_roles(template.roles, template.role_names)
        first = create_location(**location)
        membership = Membership.objects.create(user=owner, role=roles["owner"], all_locations=True)
        tasks_starter.install(template.key, first, roles)  # checklists, cleanup lists, tables/chairs (M26, M27)
        catalog_starter.install(template.key)  # a starter menu / service list to edit (M4)
        from sales.models import SalesSettings
        from sales.services import TOKEN_TEMPLATES

        SalesSettings.objects.create(token_numbers=template.key in TOKEN_TEMPLATES)  # cafés call out tokens
        from people.services import install_starter as install_people

        install_people()  # leave types and attendance rules
        from money.services import install_starter as install_money

        install_money()  # expense categories
        TenantModule.objects.bulk_create(
            [TenantModule(tenant_id=tenant_id, key=key, enabled=key in switched_on)
             for key, mod in MODULES.items() if not mod.core]
        )
        credits.grant(credits.TRIAL_CREDITS * 1000, note="Welcome credits")
        with tenant_context(tenant_id, owner.id, membership.id):
            after = {"template": template.key, "first_location": first.name}
            if tenant.business_kind:
                after.update(business_kind=tenant.business_kind, modules=sorted(switched_on))
            record("business.created", entity=tenant,
                   summary=f"{tenant.name} created ({tenant.business_kind or template.label})", after=after)
    return tenant


def hash_device_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_device_token(tenant_id) -> str:
    """'<tenant id>.<secret>': the tenant part lets PIN sign-in find the business before RLS opens."""
    return f"{tenant_id}.{secrets.token_urlsafe(32)}"


def find_device(token: str) -> Device | None:
    """Call inside the device's tenant context."""
    return Device.objects.select_related("location").filter(token_hash=hash_device_token(token), is_active=True).first()


def activate_invites(user) -> int:
    """Invited memberships become active the first time the person opens the app (spec §5)."""
    with user_context(user.id):
        pending = list(Membership.all_objects.filter(user=user, status=Membership.Status.INVITED)
                       .values_list("id", "tenant_id"))
    for membership_id, tenant_id in pending:
        with tenant_context(tenant_id, user.id, membership_id):
            membership = Membership.objects.get(id=membership_id)
            membership.status = Membership.Status.ACTIVE
            membership.joined_at = timezone.now()
            membership.save(update_fields=["status", "joined_at", "updated_at"])
            record("member.joined", entity=membership, summary=f"{user.name or user.phone} joined")
    return len(pending)


def build_nav(enabled: frozenset[str], perms: frozenset[str], vocab: dict, scope: str = "user") -> list[dict]:
    groups = {key: {"key": key, "label": label, "items": []} for key, label in NAV_GROUPS}
    groups["home"]["items"].append(_nav_item(HOME_NAV, vocab))
    for module in MODULES.values():
        if module.key not in enabled:
            continue
        for item in module.nav:
            if item.perms and not (set(item.perms) & perms):
                continue
            if scope == "pin" and not item.front_line:
                continue  # counter sessions only see front-line screens
            if not item.available:
                continue  # only screens that work; nothing half-built in the menu
            groups[item.group]["items"].append(_nav_item(item, vocab, module.key))
    return [g for g in groups.values() if g["items"]]


# Vidhura's own staff only (never a role in a business): real AI costs against credits, across every business.
PLATFORM_COSTS_NAV = {"key": "platform.costs", "label": "AI costs (staff)", "href": "/app/platform/costs",
                      "available": True, "module": ""}


def staff_nav(groups: list[dict], request) -> list[dict]:
    if request.session_scope != "user" or not getattr(request.user, "is_platform_staff", False):
        return groups
    settings_group = next((g for g in groups if g["key"] == "settings"), None)
    if settings_group is None:
        settings_group = {"key": "settings", "label": dict(NAV_GROUPS)["settings"], "items": []}
        groups.append(settings_group)
    settings_group["items"].append(dict(PLATFORM_COSTS_NAV))
    return groups


def _nav_item(item, vocab: dict, module: str = "") -> dict:
    return {"key": item.key, "label": item.label.format(**vocab), "href": item.href,
            "available": item.available, "module": module}


def build_session(request) -> dict:
    membership, tenant = request.membership, request.tenant
    vocab = vocabulary_for(tenant)
    enabled = enabled_modules()
    locations = Location.objects.filter(is_active=True)
    if request.allowed_location_ids is not None:
        locations = locations.filter(id__in=request.allowed_location_ids)
    trial_days_left = None
    if tenant.trial_ends_at:
        trial_days_left = max(0, (tenant.trial_ends_at - timezone.now()).days)
    return {
        "scope": request.session_scope,
        "tenant": {
            "id": str(tenant.id), "name": tenant.name, "template": tenant.template,
            "business_kind": tenant.business_kind, "currency": tenant.currency,
            "timezone": tenant.timezone, "default_language": tenant.default_language, "vocabulary": vocab,
            "trial_days_left": trial_days_left,
        },
        "membership": {
            "id": str(membership.id), "title": membership.title, "all_locations": membership.all_locations,
            "role": {"key": membership.role.key, "name": membership.role.name},
            "location_ids": [str(i) for i in (request.allowed_location_ids or [])],
            "has_pin": bool(membership.pin_hash),
        },
        "permissions": sorted(request.perms),
        "modules": [
            {"key": m.key, "label": m.label.format(**vocab), "spec": m.spec, "core": m.core,
             "enabled": m.key in enabled, "available": m.available}
            for m in MODULES.values()
        ],
        "nav": staff_nav(build_nav(enabled, request.perms, vocab, request.session_scope), request),
        "locations": [{"id": str(loc.id), "name": loc.name, "code": loc.code, "city": loc.city} for loc in locations],
    }
