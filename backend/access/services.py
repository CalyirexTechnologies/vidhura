from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import Role
from .policy import expand
from .roles import SYSTEM_ROLES


def install_roles(role_keys, name_overrides: dict | None = None) -> dict[str, Role]:
    """Create the system roles a template asks for, inside the active tenant."""
    overrides = name_overrides or {}
    installed = {}
    for key in role_keys:
        tpl = SYSTEM_ROLES[key]
        installed[key] = Role.objects.create(
            key=tpl.key,
            name=overrides.get(key, tpl.name),
            description=tpl.description,
            is_system=True,
            assignable=tpl.assignable,
            rank=tpl.rank,
            default_scope=tpl.scope,
            permissions=list(tpl.grants),
        )
    return installed


def assert_can_assign(actor, role: Role, *, all_locations: bool, location_ids) -> None:
    """Spec §6.3: nobody grants a role above their own, or permissions they do not hold,
    and a manager scoped to some locations can only assign people within those locations."""
    if not role.assignable:
        raise ValidationError({"role_id": "This role is reserved for the system."})
    if actor.role.key == "owner":
        return
    if role.rank < actor.role.rank:
        raise PermissionDenied("You cannot give someone a role above your own.")
    if not expand(role.permissions) <= expand(actor.role.permissions):
        raise PermissionDenied("That role has permissions you do not have.")
    if not actor.all_locations:
        if all_locations:
            raise PermissionDenied("You can only assign people to your own locations.")
        if not set(location_ids) <= set(actor.location_ids()):
            raise PermissionDenied("You can only assign people to your own locations.")
