from rest_framework import serializers

from .catalog import CATALOG
from .models import Role
from .policy import expand


class RoleSerializer(serializers.ModelSerializer):
    permissions = serializers.SerializerMethodField()
    member_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Role
        fields = ["id", "key", "name", "description", "is_system", "assignable", "rank", "default_scope",
                  "permissions", "member_count"]

    def get_permissions(self, role) -> list[str]:
        return sorted(expand(role.permissions))


class PermissionSerializer(serializers.Serializer):
    code = serializers.CharField()
    module = serializers.CharField()
    label = serializers.CharField()
    sensitive = serializers.BooleanField()

    @staticmethod
    def all() -> list[dict]:
        return [{"code": p.code, "module": p.module, "label": p.label, "sensitive": p.sensitive} for p in CATALOG.values()]
