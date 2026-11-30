"""The audit log is append-only: the database itself refuses UPDATE and DELETE (spec M12)."""

from django.db import migrations

BLOCK_FN = """
CREATE OR REPLACE FUNCTION block_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql=[
                BLOCK_FN,
                "CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON audit_auditlog "
                "FOR EACH ROW EXECUTE FUNCTION block_mutation();",
            ],
            reverse_sql=["DROP TRIGGER IF EXISTS audit_append_only ON audit_auditlog;"],
        )
    ]
