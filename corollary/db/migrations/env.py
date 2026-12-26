"""Alembic environment.

The database URL comes from ``corollary.db.session.database_url()`` unless
alembic.ini or a caller overrides it, so ``alembic upgrade head`` and the
running engine can never open different files.

``render_as_batch`` makes ``--autogenerate`` emit batch operations, because
SQLite cannot ALTER a column in place.
"""

from logging.config import fileConfig

from alembic import context

from corollary.db.models import Base
from corollary.db.session import create_db_engine, database_url

config = context.config

if config.config_file_name is not None:
    # ``fileConfig`` defaults ``disable_existing_loggers`` to True, which
    # switches off existing ``corollary.*`` loggers and silences rule 8's
    # rejection log when ``upgrade head`` runs in the engine's process.
    # ``test_migrating_does_not_silence_the_engines_loggers`` pins it.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    configured = config.get_main_option("sqlalchemy.url", default=None)
    if configured:
        return configured
    return database_url()


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # create_db_engine rather than engine_from_config: it carries the WAL and
    # foreign-key pragmas, so a migration runs against the same SQLite
    # configuration the engine uses.
    connectable = create_db_engine(_url())
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
