"""tests/fast_databases.py: the shortcut every database test now stands on.

If the copy differed from a real build, or leaked from one test into another,
thousands of tests would be checking the wrong database and still pass.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import Engine, MetaData, create_engine, text

from corollary.db.models import Base
from corollary.db.session import create_db_engine, sqlite_url
from tests.fast_databases import build_template, create_migrated, migrate, new_sqlite_file

Build = Callable[[Engine], None]


def _engine(path: Path) -> Engine:
    return create_db_engine(sqlite_url(path))


def _rows(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every row of every table, less the columns that record when it was written."""
    plain = sqlite3.connect(path)
    found = {}
    for (table,) in plain.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        rows = plain.execute(f'SELECT * FROM "{table}"')
        kept = [i for i, column in enumerate(rows.description) if not column[0].endswith("_at")]
        found[table] = [tuple(row[i] for i in kept) for row in rows]
    plain.close()
    return found


def _unordered(objects: list[tuple[str, ...]]) -> list[tuple[object, ...]]:
    """The same objects with their DDL's lines sorted. Alembic's batch mode
    writes a rebuilt table's constraints and indexes in no fixed order, so two
    real upgrades differ in it too."""
    return sorted((*names, sorted(line.strip(", ") for line in sql.split("\n"))) for *names, sql in objects)


def _built(path: Path, build: Build) -> tuple[list[tuple[str, ...]], str]:
    """Every object's DDL in the order it was written, and the file's journal mode.

    The mode is read by a plain connection: the app's own sets it on connect,
    so it would answer ``wal`` for any file.
    """
    engine = _engine(path)
    build(engine)
    with engine.connect() as conn:
        objects = conn.execute(text("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY rowid"))
        found = [tuple(str(value) for value in row) for row in objects]
    engine.dispose()
    plain = sqlite3.connect(path)
    (mode,) = plain.execute("PRAGMA journal_mode").fetchone()
    plain.close()
    return found, mode


def _really_create_all(engine: Engine) -> None:
    """SQLAlchemy's own ``create_all``, past the session's patch."""
    MetaData.create_all(Base.metadata, engine)


def test_the_copy_is_what_a_real_build_writes(tmp_path: Path) -> None:
    copied = _built(tmp_path / "copied.db", Base.metadata.create_all)
    built = _built(tmp_path / "built.db", _really_create_all)
    assert copied == built
    assert len(copied[0]) > len(Base.metadata.tables) > 0


def test_a_migrated_copy_is_what_a_real_upgrade_writes(tmp_path: Path) -> None:
    create_migrated(tmp_path / "copied.db").dispose()
    copied, copied_mode = _built(tmp_path / "copied.db", lambda engine: None)
    upgraded, upgraded_mode = _built(tmp_path / "upgraded.db", migrate)
    assert _unordered(copied) == _unordered(upgraded)
    assert copied_mode == upgraded_mode == "wal"
    rows = _rows(tmp_path / "copied.db")
    assert rows == _rows(tmp_path / "upgraded.db")
    assert rows["alembic_version"] and rows["risk_limit"]  # the revision, and what the migrations seed


def test_a_migrated_copy_never_replaces_a_database(tmp_path: Path) -> None:
    (tmp_path / "kept.db").touch()
    with pytest.raises(AssertionError, match="already exists"):
        create_migrated(tmp_path / "kept.db")


def test_an_engine_the_app_did_not_build_gets_a_real_build(tmp_path: Path) -> None:
    """Its file keeps SQLite's rollback journal, and the template is WAL. A test
    that a script never switches a database to WAL would pass on the copy
    whatever the script did."""
    path = tmp_path / "plain.db"
    engine = create_engine(sqlite_url(path))
    assert new_sqlite_file(engine) is None
    Base.metadata.create_all(engine)
    engine.dispose()
    plain = sqlite3.connect(path)
    assert plain.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    plain.close()


def test_a_template_whose_build_failed_is_never_copied(tmp_path: Path) -> None:
    template = tmp_path / "schema.db"

    def fails_partway(engine: Engine) -> None:
        MetaData.create_all(Base.metadata, engine, tables=[Base.metadata.tables["risk_limit"]])
        raise RuntimeError("disk full")

    with pytest.raises(RuntimeError, match="disk full"):
        build_template(fails_partway, template)
    assert not template.exists()
    build_template(_really_create_all, template)
    assert _built(template, lambda engine: None) == _built(tmp_path / "built.db", _really_create_all)


def test_a_row_in_one_copy_is_in_no_other(tmp_path: Path) -> None:
    first, second = _engine(tmp_path / "first.db"), _engine(tmp_path / "second.db")
    Base.metadata.create_all(first)
    with first.begin() as conn:
        conn.execute(text("CREATE TABLE leaked (x INTEGER)"))
    Base.metadata.create_all(second)
    with second.connect() as conn:
        names = set(conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars())
    first.dispose()
    second.dispose()
    assert "leaked" not in names
    assert set(Base.metadata.tables) <= names


def test_a_database_that_already_exists_is_added_to_not_replaced(tmp_path: Path) -> None:
    engine = _engine(tmp_path / "kept.db")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE kept (x INTEGER)"))
        conn.execute(text("INSERT INTO kept VALUES (7)"))
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT x FROM kept")).scalar_one() == 7
        assert conn.execute(text("SELECT count(*) FROM risk_limit")).scalar_one() == 0
    engine.dispose()


def test_only_a_sqlite_file_that_does_not_exist_yet_is_copied(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh.db"
    assert new_sqlite_file(_engine(fresh)) == fresh
    fresh.touch()
    assert new_sqlite_file(_engine(fresh)) is None
    assert new_sqlite_file(create_db_engine("sqlite+pysqlite:///:memory:")) is None
    assert new_sqlite_file(create_db_engine("sqlite+pysqlite://")) is None
    # A missing directory is SQLite's error to raise, not a copy's.
    assert new_sqlite_file(_engine(tmp_path / "missing" / "x.db")) is None
    with _engine(tmp_path / "bound.db").connect() as conn:
        assert new_sqlite_file(conn) is None


_APP_DURABILITY = """
import sys
from sqlalchemy import text
from corollary.db.session import create_db_engine, sqlite_url

with create_db_engine(sqlite_url(sys.argv[1])).connect() as conn:
    print(conn.execute(text("PRAGMA synchronous")).scalar_one())
"""


def test_only_the_tests_skip_the_disk(tmp_path: Path) -> None:
    """The app's own connections stay at 2, SQLite's ``FULL``.

    Asked in a child process, where no conftest has run. The halt row and the
    ledger have to survive the power cuts this machine really has.
    """
    with _engine(tmp_path / "here.db").connect() as conn:
        assert conn.execute(text("PRAGMA synchronous")).scalar_one() == 0
    done = subprocess.run(
        [sys.executable, "-c", _APP_DURABILITY, str(tmp_path / "app.db")],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "2"


def test_arguments_to_create_all_go_to_the_real_one(tmp_path: Path) -> None:
    engine = _engine(tmp_path / "one.db")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables["risk_limit"]])
    with engine.connect() as conn:
        names = conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars().all()
    engine.dispose()
    assert [name for name in names if not name.startswith("sqlite_")] == ["risk_limit"]
