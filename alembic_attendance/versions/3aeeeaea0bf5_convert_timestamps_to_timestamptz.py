"""Convert all timestamp columns to timestamptz (UTC).

Revision ID: 3aeeeaea0bf5
Revises: cf9e80f216a5
Create Date: 2026-05-13

Rationale
---------
Every "moment in time" column in this DB was previously declared as
``TIMESTAMP WITHOUT TIME ZONE``. Postgres stores those as naked wall-clock
values with no offset. Even though our application has been writing UTC
values into them, the API responses came out as naive ISO strings, which
browsers interpret as local time -- causing wrong times on the frontend.

This migration converts every ``timestamp without time zone`` column in the
``public`` schema to ``timestamptz`` and tags the existing values as UTC
(``AT TIME ZONE 'UTC'``). Existing data has already been verified to be UTC,
so this is a metadata-only reinterpretation -- the underlying instant in time
does not change.

The migration is data-driven (via ``information_schema``) so it stays in sync
with whatever timestamp columns currently exist in the schema, including any
that are added by hand or by other migrations.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = "3aeeeaea0bf5"
down_revision = "cf9e80f216a5"
branch_labels = None
depends_on = None


UPGRADE_SQL = """
DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT table_schema, table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND data_type = 'timestamp without time zone'
        ORDER BY table_name, column_name
    LOOP
        EXECUTE format(
            'ALTER TABLE %I.%I ALTER COLUMN %I TYPE timestamptz USING %I AT TIME ZONE ''UTC''',
            r.table_schema, r.table_name, r.column_name, r.column_name
        );
    END LOOP;
END $$;
"""

DOWNGRADE_SQL = """
DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT table_schema, table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND data_type = 'timestamp with time zone'
        ORDER BY table_name, column_name
    LOOP
        EXECUTE format(
            'ALTER TABLE %I.%I ALTER COLUMN %I TYPE timestamp USING %I AT TIME ZONE ''UTC''',
            r.table_schema, r.table_name, r.column_name, r.column_name
        );
    END LOOP;
END $$;
"""


def upgrade():
    op.execute(UPGRADE_SQL)


def downgrade():
    op.execute(DOWNGRADE_SQL)
