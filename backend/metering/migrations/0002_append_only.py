"""Cost events and credit entries are financial records: append-only at the database level (spec §18)."""

from django.db import migrations

BLOCK_FN = """
CREATE OR REPLACE FUNCTION block_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [("metering", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql=[
                BLOCK_FN,
                "CREATE TRIGGER costevent_append_only BEFORE UPDATE OR DELETE ON metering_costevent "
                "FOR EACH ROW EXECUTE FUNCTION block_mutation();",
                "CREATE TRIGGER creditentry_append_only BEFORE UPDATE OR DELETE ON metering_creditentry "
                "FOR EACH ROW EXECUTE FUNCTION block_mutation();",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS costevent_append_only ON metering_costevent;",
                "DROP TRIGGER IF EXISTS creditentry_append_only ON metering_creditentry;",
            ],
        )
    ]
