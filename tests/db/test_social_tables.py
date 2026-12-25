"""``social_bucket``, ``social_cursor``, ``social_coverage`` (step 9, U3): migration and models.

Spec ``2026-12-20-phase-3-step-9-social-consensus.md``, *Database*. Autogenerate
does not compare CHECK constraints, so every CHECK case runs against both
builds -- ``alembic upgrade head`` and ``create_all()``. Column parity is
``tests/db/test_migrations.py::test_upgrade_head_matches_the_models``. The
rules no CHECK can see (the 30-minute grid, the cursor never rewinding) are
the store's, in ``tests/data/news/test_social_store.py``.
"""

from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import Script, ScriptDirectory
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from corollary.db.models import Base, SocialBucket, SocialCoverage, SocialCursor
from corollary.db.session import create_db_engine, sqlite_url
from tests.fast_databases import create_migrated

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"
MIGRATION_SUFFIX = "_social_tables.py"
TABLES = {"social_bucket", "social_cursor", "social_coverage"}
START = datetime(2026, 12, 18, 14, 30, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)


def _config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(params=["models", "migration"])
def any_engine(request: pytest.FixtureRequest, db_path: Path) -> Iterator[Engine]:
    url = sqlite_url(db_path)
    if request.param == "migration":
        eng = create_migrated(db_path)
    else:
        eng = create_db_engine(url)
        Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _this_migration() -> Script:
    scripts = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    found = [s for s in scripts.walk_revisions() if Path(s.path).name.endswith(MIGRATION_SUFFIX)]
    assert len(found) == 1, f"expected one *{MIGRATION_SUFFIX} migration, found {found}"
    return found[0]


def _add(eng: Engine, *rows: object) -> None:
    with Session(eng) as sess:
        sess.add_all(rows)
        sess.commit()


def _bucket(**overrides: Any) -> SocialBucket:
    fields: dict[str, Any] = {
        "ticker": "AAPL",
        "bucket_start": START,
        "mentions": 3,
        "bullish": 1,
        "bearish": 1,
        "first_id": 100,
    }
    fields.update(overrides)
    return SocialBucket(**fields)


def _cursor(**overrides: Any) -> SocialCursor:
    fields: dict[str, Any] = {
        "ticker": "AAPL",
        "last_id": 100,
        "more": False,
        "last_polled_at": START,
        "no_progress": 0,
        "stalled_since": None,
    }
    fields.update(overrides)
    return SocialCursor(**fields)


def _coverage(**overrides: Any) -> SocialCoverage:
    fields: dict[str, Any] = {"ticker": "AAPL", "start_at": START, "end_at": LATER}
    fields.update(overrides)
    return SocialCoverage(**fields)


# ----------------------------------------------------------------- migration


def test_the_migration_revises_the_revision_numbered_before_it() -> None:
    script = _this_migration()
    number = Path(script.path).name.removesuffix(MIGRATION_SUFFIX)
    assert script.revision == number
    assert script.down_revision == f"{int(number) - 1:04d}"


def test_the_migration_goes_up_down_and_up(db_path: Path) -> None:
    script = _this_migration()
    cfg = _config(sqlite_url(db_path))
    command.upgrade(cfg, "head")
    eng = create_db_engine(sqlite_url(db_path))
    try:
        assert TABLES <= set(inspect(eng).get_table_names())
        assert script.down_revision is not None
        command.downgrade(cfg, str(script.down_revision))
        assert TABLES & set(inspect(eng).get_table_names()) == set()
        command.upgrade(cfg, "head")
        assert TABLES <= set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def test_coverage_ticker_is_indexed(any_engine: Engine) -> None:
    indexes = inspect(any_engine).get_indexes("social_coverage")
    assert [ix["column_names"] for ix in indexes] == [["ticker"]]


# ------------------------------------------------------------------ admitted


def test_rows_at_the_boundaries_are_admitted(any_engine: Engine) -> None:
    _add(
        any_engine,
        # bullish + bearish == mentions, mentions == 1, first_id == 1
        _bucket(mentions=1, bullish=1, bearish=0, first_id=1),
        _bucket(ticker="HD", mentions=2, bullish=0, bearish=2),
        _cursor(last_id=1, no_progress=0),
        _cursor(ticker="HD", more=True, no_progress=5, stalled_since=LATER),
        # a zero-length interval: start == end
        _coverage(end_at=START),
    )
    with Session(any_engine) as sess:
        assert len(sess.scalars(select(SocialBucket)).all()) == 2
        hd = sess.get(SocialCursor, "HD")
        assert hd is not None and hd.stalled_since == LATER and hd.more is True


def test_ids_beyond_32_bits_round_trip(any_engine: Engine) -> None:
    big = 2**40 + 7
    _add(any_engine, _bucket(first_id=big), _cursor(last_id=big))
    with Session(any_engine) as sess:
        assert sess.scalars(select(SocialBucket.first_id)).one() == big
        assert sess.scalars(select(SocialCursor.last_id)).one() == big


def test_no_progress_defaults_to_zero(any_engine: Engine) -> None:
    with any_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO social_cursor (ticker, last_id, more, last_polled_at) "
                "VALUES ('AAPL', 5, 0, '2026-12-18 14:30:00.000000')"
            )
        )
    with Session(any_engine) as sess:
        row = sess.get(SocialCursor, "AAPL")
        assert row is not None and row.no_progress == 0 and row.stalled_since is None


# ------------------------------------------------------------------- refused


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"mentions": 0, "bullish": 0, "bearish": 0}, id="zero-mentions"),
        pytest.param({"bullish": -1}, id="negative-bullish"),
        pytest.param({"bearish": -1}, id="negative-bearish"),
        pytest.param({"mentions": 2, "bullish": 2, "bearish": 1}, id="labelled-over-mentions"),
        pytest.param({"first_id": 0}, id="zero-first-id"),
        pytest.param({"first_id": -5}, id="negative-first-id"),
    ],
)
def test_bucket_checks_refuse(any_engine: Engine, overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        _add(any_engine, _bucket(**overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"last_id": 0}, id="zero-last-id"),
        pytest.param({"last_id": -1}, id="negative-last-id"),
        pytest.param({"no_progress": -1}, id="negative-no-progress"),
    ],
)
def test_cursor_checks_refuse(any_engine: Engine, overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        _add(any_engine, _cursor(**overrides))


def test_coverage_refuses_an_end_before_its_start(any_engine: Engine) -> None:
    with pytest.raises(IntegrityError):
        _add(any_engine, _coverage(start_at=LATER, end_at=START))


@pytest.mark.parametrize("column", ["mentions", "bullish", "bearish", "first_id"])
def test_bucket_counts_refuse_a_fraction(any_engine: Engine, column: str) -> None:
    # INTEGER affinity stores 1.5 as REAL without complaint; the typeof()
    # CHECK is what refuses it.
    values = {"mentions": "3", "bullish": "1", "bearish": "1", "first_id": "100"}
    values[column] = "1.5"
    with any_engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO social_bucket "
                "(ticker, bucket_start, mentions, bullish, bearish, first_id) "
                f"VALUES ('AAPL', '2026-12-18 14:30:00.000000', {values['mentions']}, "
                f"{values['bullish']}, {values['bearish']}, {values['first_id']})"
            )
        )


def test_one_bucket_per_ticker_and_start(any_engine: Engine) -> None:
    _add(any_engine, _bucket())
    with pytest.raises(IntegrityError):
        _add(any_engine, _bucket(mentions=1, bullish=0, bearish=0))


def test_one_cursor_per_ticker(any_engine: Engine) -> None:
    _add(any_engine, _cursor())
    with pytest.raises(IntegrityError):
        _add(any_engine, _cursor(last_id=200))
