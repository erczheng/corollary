"""Cheap SQLite files for the tests that build one each.

Thousands of tests build the whole schema in a file of their own. Built for
real, that is 36 ``CREATE TABLE``s and their indexes, each forced to disk, and
it cost more than everything the tests then did (measured 2026-12-24 on the
dev machine, per database):

    ``create_all()`` as the app runs it     165 ms
    the same with ``synchronous=OFF``        51 ms
    a copy of a file built that way once     13 ms

:func:`fast_databases` does both, for tests only, and ``tests/conftest.py``
turns it on for the session. Two things keep it honest:

- **The template is what the real ``create_all()`` wrote**, through the app's
  own ``create_db_engine``, once per process. A test comparing its DDL with
  Alembic's still compares the models' real output.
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
from sqlalchemy import Engine, event

from corollary.db.models import Base
from corollary.db.session import create_db_engine, sqlite_url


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


@contextmanager
def fast_databases(directory: Path) -> Iterator[None]:
    """Until exit, ``Base.metadata.create_all(engine)`` copies a template kept
    in ``directory``, and no SQLite connection waits for the disk."""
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
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(metadata, "create_all", create_all)
            yield
    finally:
        event.remove(Engine, "connect", _skip_fsync)
