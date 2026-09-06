"""
Alembic migration environment for AI Dietitian.

Pulls the URL and the metadata from the application itself, so there is exactly
one source of truth for both. Import backend.models.db_models before touching
`target_metadata` — an unimported model is an invisible model, and autogenerate
would cheerfully write a migration that drops its table.
"""
from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool

from backend.services.database import (  # noqa: E402
    DATABASE_URL,
    IS_SQLITE,
    Base,
    build_engine,
)
from backend.models import db_models  # noqa: F401,E402  (registers all tables)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))

target_metadata = Base.metadata


def _common_options() -> dict:
    return {
        "target_metadata": target_metadata,
        "compare_type": True,             # catch VARCHAR(50) -> VARCHAR(120)
        "compare_server_default": True,
        # SQLite cannot ALTER most things; batch mode rebuilds the table instead.
        "render_as_batch": IS_SQLITE,
    }


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a DB connection (`alembic upgrade head --sql`)."""
    context.configure(
        url=DATABASE_URL,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **_common_options(),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live connection."""
    connectable = build_engine(DATABASE_URL, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, **_common_options())
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
