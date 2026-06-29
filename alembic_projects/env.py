import os
import sys

# Add project root to sys.path so 'app' can be imported
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from logging.config import fileConfig

from alembic import context
from sqlalchemy import event, pool

import app.config  # noqa: F401
from app.database.sqlalchemy_models import ProjectsBase
from app.models import model  # noqa: F401

config = context.config
fileConfig(config.config_file_name)

target_metadata = ProjectsBase.metadata

# Which schema to migrate into: "public" for dev, "demo" for the demo env.
# Same dev database, different folder (schema). Controlled via DB_SCHEMA.
DB_SCHEMA = os.getenv("DB_SCHEMA", "public")

# Projects DB connection string
PROJECTS_DB_HOST = os.getenv("PROJECTS_DB_HOST")
PROJECTS_DB_PORT = os.getenv("PROJECTS_DB_PORT", "6543")
PROJECTS_DB_USER = os.getenv("PROJECTS_DB_USER")
PROJECTS_DB_PASSWORD = os.getenv("PROJECTS_DB_PASSWORD")
PROJECTS_DB_NAME = os.getenv("PROJECTS_DB_NAME")

if all(
    [
        PROJECTS_DB_HOST,
        PROJECTS_DB_PORT,
        PROJECTS_DB_USER,
        PROJECTS_DB_PASSWORD,
        PROJECTS_DB_NAME,
    ]
):
    PROJECTS_DB_URL = f"postgresql://{PROJECTS_DB_USER}:{PROJECTS_DB_PASSWORD}@{PROJECTS_DB_HOST}:{PROJECTS_DB_PORT}/{PROJECTS_DB_NAME}"
else:
    PROJECTS_DB_URL = None


def run_migrations_offline():
    context.configure(
        url=PROJECTS_DB_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        version_table_schema=DB_SCHEMA,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    from sqlalchemy import create_engine, text

    connectable = create_engine(
        PROJECTS_DB_URL,
        poolclass=pool.NullPool,
    )

    # Supabase's pooler (Supavisor) strips the libpq `options` startup param,
    # so pin the schema explicitly on connect. For DB_SCHEMA="public" this is a
    # no-op. Migrations run on the session pooler, so this SET stays isolated.
    @event.listens_for(connectable, "connect")
    def _set_search_path(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute(f"SET search_path TO {DB_SCHEMA}, public")
        cursor.close()

    with connectable.connect() as connection:
        # Make `upgrade head` self-contained: create the schema if missing.
        if DB_SCHEMA != "public":
            connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{DB_SCHEMA}"'))
            connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            version_table_schema=DB_SCHEMA,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
