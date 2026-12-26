"""Cheap SQLite files for the tests that build one each.

Thousands of tests build the whole schema in a file of their own. Built for
real, that is 36 ``CREATE TABLE``s and their indexes, each forced to disk, and
it cost more than everything the tests then did (measured 2026-12-24 on the
dev machine, per database):

    ``create_all()`` as the app runs it     165 ms
    the same with ``synchronous=OFF``        51 ms
    a copy of a file built that way once     13 ms

:func:`fast_databases` does both, for tests only, and ``tests/conftest.py``
turns it on for the session. :func:`create_migrated` is the same copy for a
fixture that wants the schema Alembic builds: replaying every migration took
about 280 ms per test. A test of the migrating itself, such as an upgrade from
an older revision, still calls ``command.upgrade``.

Two things keep the copies honest:

- **Each template is what the real build wrote**, ``create_all()`` or
  ``upgrade head``, through the app's own ``create_db_engine``, once per
  process. A test comparing one's DDL with the other's still compares real
  output.
- **``synchronous=OFF`` gives up surviving a power cut and nothing else.**
  Locking, WAL, isolation and what another connection sees do not change. The
  app never sets the pragma, so it keeps SQLite's full durability;
  ``tests/test_fast_databases.py`` pins that from outside this patch.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, event

from corollary.db.models import Base
from corollary.db.session import create_db_engine, sqlite_url

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"

#: Where the running session keeps its templates; None outside ``fast_databases``.
_templates: Path | None = None


def _skip_fsync(dbapi_connection: Any, connection_record: Any) -> None:
    dbapi_connection.execute("PRAGMA synchronous=OFF")


def new_sqlite_file(bind: Any) -> Path | None:
    """The file ``bind`` would create, or None when a copy would not do.

    Only a file that does not exist yet can be replaced by a copy. An existing
    one may hold rows or an open handle, and a memory database has no file.
    An engine that ``create_db_engine`` did not build would write a rollback
    journal file, and the template is WAL.
    """
    if not isinstance(bind, Engine) or bind.dialect.name != "sqlite":
        return None
    if not any(listener.__module__ == create_db_engine.__module__ for listener in bind.pool.dispatch.connect):
        return None
    database = bind.url.database
    if not database or database == ":memory:" or database.startswith("file:"):
        return None
    path = Path(database)
    return path if path.parent.is_dir() and not path.exists() else None


def build_template(build: Callable[[Engine], None], template: Path) -> None:
    """Write ``build``'s schema to ``template``, which appears only once it is whole."""
    with tempfile.TemporaryDirectory(dir=template.parent) as scratch:
        building = Path(scratch) / "schema.db"
        engine = create_db_engine(sqlite_url(building))
        try:
            build(engine)
        finally:
            engine.dispose()
        # The last close folds the WAL into the file. One left over would
        # leave tables out of every copy.
        wal = building.with_name(building.name + "-wal")
        assert not wal.exists(), f"{wal} outlived the template's last connection"
        building.replace(template)


def migrate(engine: Engine) -> None:
    """``alembic upgrade head`` on the engine's file, for real."""
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("sqlalchemy.url", engine.url.render_as_string(hide_password=False))
    command.upgrade(config, "head")


def create_migrated(path: Path) -> Engine:
    """An engine on a new database at ``path``, as ``alembic upgrade head`` leaves it."""
    assert _templates is not None, "fast_databases() is not on"
    assert not path.exists(), f"{path} already exists"
    template = _templates / "migrated.db"
    if not template.exists():
        build_template(migrate, template)
    shutil.copyfile(template, path)
    return create_db_engine(sqlite_url(path))


@contextmanager
def fast_databases(directory: Path) -> Iterator[None]:
    """Until exit, ``Base.metadata.create_all(engine)`` copies a template kept
    in ``directory``, as :func:`create_migrated` does, and no SQLite connection
    waits for the disk."""
    global _templates
    metadata = Base.metadata
    build = metadata.create_all
    template = directory / "schema.db"

    def create_all(bind: Any, *args: Any, **kwargs: Any) -> None:
        path = None if args or kwargs else new_sqlite_file(bind)
        if path is None:
            build(bind, *args, **kwargs)
            return
        if not template.exists():
            build_template(build, template)
        shutil.copyfile(template, path)

    event.listen(Engine, "connect", _skip_fsync)
    outer, _templates = _templates, directory
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(metadata, "create_all", create_all)
            yield
    finally:
        _templates = outer
        event.remove(Engine, "connect", _skip_fsync)
