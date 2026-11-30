"""Postgres row-level security (spec §4.2, layer 2).

Every model that defines rls_policies() gets ENABLE + FORCE ROW LEVEL SECURITY and exactly the
policies it declares. FORCE makes the policies apply to the table owner too, and the app's DB role
is not a superuser and not BYPASSRLS, so nothing the app runs can skip them.
"""

from django.apps import apps
from django.db import connections

SQL_FUNCTIONS = [
    "CREATE OR REPLACE FUNCTION app_tenant() RETURNS uuid LANGUAGE sql STABLE "
    "AS $$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid $$",
    "CREATE OR REPLACE FUNCTION app_user() RETURNS uuid LANGUAGE sql STABLE "
    "AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$",
]


def rls_models() -> list:
    return [
        m
        for m in apps.get_models()
        if hasattr(m, "rls_policies") and m._meta.managed and not m._meta.proxy
    ]


def apply_rls(using: str = "default") -> None:
    with connections[using].cursor() as cur:
        for sql in SQL_FUNCTIONS:
            cur.execute(sql)
        for model in rls_models():
            table = model._meta.db_table
            cur.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
            cur.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
            cur.execute(
                "SELECT policyname FROM pg_policies WHERE schemaname = current_schema() AND tablename = %s",
                [table],
            )
            for (name,) in cur.fetchall():
                cur.execute(f'DROP POLICY "{name}" ON "{table}"')
            for _name, template in model.rls_policies():
                cur.execute(template.format(table=table))


def on_post_migrate(sender, using="default", **kwargs) -> None:
    apply_rls(using)
