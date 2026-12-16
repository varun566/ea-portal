from django.db import migrations

# Django already refuses to change ledger rows. This makes Postgres refuse too, so the
# rule also holds for psql, scripts, and any other client.
FORWARD = """
CREATE FUNCTION abroad_ledger_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ledger entries are append-only (% blocked)', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER ledger_append_only
BEFORE UPDATE OR DELETE ON abroad_ledgerentry
FOR EACH ROW EXECUTE FUNCTION abroad_ledger_append_only();
"""

REVERSE = """
DROP TRIGGER ledger_append_only ON abroad_ledgerentry;
DROP FUNCTION abroad_ledger_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [("abroad", "0002_roles")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
