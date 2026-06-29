import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from logging.config import fileConfig
from alembic import context
from sqlalchemy import pool, event

from app.database.sqlalchemy_models import EmployeesBase
from app.models import model  # noqa: F401
import app.config  # noqa: F401

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
fileConfig(config.config_file_name)

target_metadata = EmployeesBase.metadata

# Which schema to migrate into: "public" for dev, "demo" for the demo env.
# Same dev database, different folder (schema). Controlled via DB_SCHEMA.
DB_SCHEMA = os.getenv("DB_SCHEMA", "public")

# Employees DB connection string
EMPLOYEES_DB_HOST = os.getenv("EMPLOYEES_DB_HOST")
EMPLOYEES_DB_PORT = os.getenv("EMPLOYEES_DB_PORT", "6543")
EMPLOYEES_DB_USER = os.getenv("EMPLOYEES_DB_USER")
EMPLOYEES_DB_PASSWORD = os.getenv("EMPLOYEES_DB_PASSWORD")
EMPLOYEES_DB_NAME = os.getenv("EMPLOYEES_DB_NAME")

if all(
    [
        EMPLOYEES_DB_HOST,
        EMPLOYEES_DB_PORT,
        EMPLOYEES_DB_USER,
        EMPLOYEES_DB_PASSWORD,
        EMPLOYEES_DB_NAME,
    ]
):
    EMPLOYEES_DB_URL = f"postgresql://{EMPLOYEES_DB_USER}:{EMPLOYEES_DB_PASSWORD}@{EMPLOYEES_DB_HOST}:{EMPLOYEES_DB_PORT}/{EMPLOYEES_DB_NAME}"
else:
    EMPLOYEES_DB_URL = None

def run_migrations_offline():
    context.configure(
        url=EMPLOYEES_DB_URL,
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
        EMPLOYEES_DB_URL,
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
