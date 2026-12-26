"""Running a migration must not switch off the loggers already built.

Separate from ``test_migrations.py`` because this is not a claim about the
schema. That file asks whether the migrated database matches the models; this
one asks what running a migration does to the rest of the process, which is a
different question that happens to have the same trigger.

See ``corollary/db/migrations/env.py`` for why ``disable_existing_loggers=False``
is required.
"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from corollary.db.session import sqlite_url

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

#: Two of the engine's loggers, named rather than sampled: these are the ones
#: rule 8's rejection records travel through.
ENGINE_LOGGERS = ("corollary.engine.ledger", "corollary.engine.grouping")


def test_migrating_does_not_silence_the_engines_loggers(db_path: Path) -> None:
    loggers = [logging.getLogger(name) for name in ENGINE_LOGGERS]
    saved = [logger.disabled for logger in loggers]
    for logger in loggers:
        logger.disabled = False
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", sqlite_url(db_path))
        command.upgrade(cfg, "head")

        still_on = {logger.name: logger.disabled for logger in loggers}
        assert still_on == {name: False for name in ENGINE_LOGGERS}
    finally:
        for logger, was in zip(loggers, saved):
            logger.disabled = was
