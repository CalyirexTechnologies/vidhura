from django.db.models import Count, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from .api import AppViewMixin
from .models import Role
from .serializers import PermissionSerializer, RoleSerializer


class RoleListView(AppViewMixin, ListAPIView):
    perms = {"read": "people.members.view"}
    serializer_class = RoleSerializer
    pagination_class = None

    def get_queryset(self):
        # Explicit order: Django does not apply Meta.ordering to GROUP BY (annotated) queries.
        return Role.objects.annotate(
            member_count=Count("memberships", filter=Q(memberships__status="active"))
        ).order_by("rank", "name")


class PermissionCatalogView(AppViewMixin, APIView):
    """Every permission a role can have, by module, in plain words."""

    perms = {"read": "people.members.view"}

    @extend_schema(responses=PermissionSerializer(many=True))
    def get(self, request):
        return Response(PermissionSerializer.all())


class LevelsIn(serializers.Serializer):
    levels = serializers.DictField(child=serializers.ChoiceField(choices=["off", "view", "use", "manage"]),
                                   help_text='{"sales": "use", "money": "off"}')


class NewRoleIn(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    copy_from = serializers.UUIDField(required=False, allow_null=True)
    levels = serializers.DictField(child=serializers.ChoiceField(choices=["off", "view", "use", "manage"]),
                                   required=False, default=dict)


def _grid(request):
    from tenancy.services import enabled_modules

    from .module_levels import grid

    roles = Role.objects.annotate(member_count=Count("memberships", filter=Q(memberships__status="active"))
                                  ).order_by("rank", "name")
    from tenancy.templates import vocabulary_for

    return grid(roles, set(enabled_modules()), vocabulary_for(request.tenant))


class RoleModulesView(AppViewMixin, APIView):
    """Every role as a grid of modules: Off, View, Use or Manage. Nobody can give more than their own role has."""

    perms = {"read": "people.members.view", "write": "people.roles.manage"}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(_grid(request))

    @extend_schema(request=NewRoleIn, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        """A new role, starting from a copy of another (or from nothing)."""
        from audit.services import record

        from .module_levels import set_levels

        ser = NewRoleIn(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        base = Role.objects.filter(id=d["copy_from"]).first() if d.get("copy_from") else None
        from django.utils.text import slugify

        key = slugify(d["name"])[:30] or "role"
        n, unique = 1, key
        while Role.objects.filter(key=unique).exists():
            n += 1
            unique = f"{key}-{n}"
        rank = max(base.rank if base else 50, request.membership.role.rank + 1)
        role = Role.objects.create(key=unique, name=d["name"], description=f"Based on {base.name}" if base else "",
                                   rank=rank, permissions=list(base.permissions) if base and base.key != "owner" else [])
        record("role.created", entity=role, summary=f"Role {role.name} added")
        if d["levels"]:
            set_levels(role, d["levels"], request.membership)
        return Response(_grid(request), status=201)


class RoleModuleLevelsView(AppViewMixin, APIView):
    perms = {"write": "people.roles.manage"}

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def delete(self, request, pk):
        """Remove a role you made, once nobody has it."""
        from audit.services import record

        role = Role.objects.filter(id=pk).first()
        if role is None:
            raise NotFound("Role not found.")
        if role.is_system:
            raise ValidationError({"detail": "Built-in roles can't be removed; change their modules instead."})
        if role.memberships.filter(status="active").exists():
            raise ValidationError({"detail": "Someone still has this role. Give them another role first."})
        record("role.removed", entity=role, summary=f"Role {role.name} removed")
        role.delete()
        return Response(_grid(request))

    @extend_schema(request=LevelsIn, responses=OpenApiTypes.OBJECT)
    def put(self, request, pk):
        from .module_levels import set_levels

        role = Role.objects.filter(id=pk).first()
        if role is None:
            raise NotFound("Role not found.")
        ser = LevelsIn(data=request.data)
        ser.is_valid(raise_exception=True)
        set_levels(role, ser.validated_data["levels"], request.membership)
        return Response(_grid(request))
