import pkgutil
from importlib import import_module
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app.models
from app.config import database_connect_args, settings
from app.models import Base
from app.models.base import ShanghaiTimestamp
from migrations.ensure_db import ensure_sync_driver

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata
db_url = ensure_sync_driver(settings.db_url)
# Escape percent-encoded URL components for ConfigParser interpolation.
config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))


def load_module(paths: list, prefix=""):
    for _, name, _ in pkgutil.walk_packages(paths, prefix):
        import_module(name)


# Import every model so Alembic sees all tables in Base.metadata during autogeneration.
load_module(app.models.__path__, "app.models.")


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def render_item(type_, obj, autogen_context):
    if type_ == "type" and isinstance(obj, ShanghaiTimestamp):
        # Keep revisions independent of application-side timezone conversion.
        autogen_context.imports.add("from sqlalchemy.dialects import postgresql")
        return f"postgresql.{obj.impl!r}"
    return False


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=database_connect_args(db_url),
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_item=render_item)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
