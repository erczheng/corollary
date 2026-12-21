"""``analyst_consensus``, ``analyst_consensus_fetch`` (step 9, U8): migration and models.

Spec ``2026-12-20-phase-3-step-9-social-consensus.md``, *Database* and S10.
Autogenerate does not compare CHECK constraints, so every CHECK case runs
against both builds -- ``alembic upgrade head`` and ``create_all()``. Column
parity is ``tests/db/test_migrations.py::test_upgrade_head_matches_the_models``.
The rules no CHECK can see (which leaders are due, what is served) are the
store's, in ``tests/data/test_consensus_store.py``.
"""

from collections.abc import Iterator
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import Script, ScriptDirectory
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from corollary.data.consensus import ConsensusOutcome
from corollary.db.models import (
    CONSENSUS_OUTCOMES,
    AnalystConsensus,
    AnalystConsensusFetch,
    Base,
)
from corollary.db.session import create_db_engine, sqlite_url

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"
MIGRATION_SUFFIX = "_analyst_consensus.py"
TABLES = {"analyst_consensus", "analyst_consensus_fetch"}
AT = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def _config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(params=["models", "migration"])
def any_engine(request: pytest.FixtureRequest, db_path: Path) -> Iterator[Engine]:
    url = sqlite_url(db_path)
    if request.param == "migration":
        command.upgrade(_config(url), "head")
        eng = create_db_engine(url)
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


def _period(**overrides: Any) -> AnalystConsensus:
    fields: dict[str, Any] = {
        "symbol": "AAPL",
        "period": date(2026, 12, 1),
        "strong_buy": 12,
        "buy": 20,
        "hold": 8,
        "sell": 1,
        "strong_sell": 0,
        "fetched_at": AT,
    }
    fields.update(overrides)
    return AnalystConsensus(**fields)


def _fetch(**overrides: Any) -> AnalystConsensusFetch:
    fields: dict[str, Any] = {
        "symbol": "AAPL",
        "fetched_at": AT,
        "outcome": "ok",
        "periods": 4,
    }
    fields.update(overrides)
    return AnalystConsensusFetch(**fields)


def _insert_period_sql(eng: Engine, period_sql: str, counts: str = "1, 1, 1, 1, 1") -> None:
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_consensus "
                "(symbol, period, strong_buy, buy, hold, sell, strong_sell, fetched_at) "
                f"VALUES ('AAPL', {period_sql}, {counts}, '2026-12-21 12:00:00.000000')"
            )
        )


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
        names = set(inspect(eng).get_table_names())
        assert TABLES & names == set()
        # Only this revision's tables went: the one below it is intact.
        assert "social_bucket" in names
        command.upgrade(cfg, "head")
        assert TABLES <= set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def test_the_outcomes_are_the_consensus_modules() -> None:
    assert CONSENSUS_OUTCOMES == tuple(outcome.value for outcome in ConsensusOutcome)


# ------------------------------------------------------------------ admitted


def test_rows_at_the_boundaries_are_admitted(any_engine: Engine) -> None:
    _add(
        any_engine,
        # every count zero is a stored period (S10), not a refusal
        _period(strong_buy=0, buy=0, hold=0, sell=0, strong_sell=0),
        _period(period=date(2026, 11, 1)),
        _fetch(),
        _fetch(symbol="BRK.B", outcome="no_coverage", periods=0),
    )
    with Session(any_engine) as sess:
        assert len(sess.scalars(select(AnalystConsensus)).all()) == 2
        row = sess.get(AnalystConsensusFetch, "BRK.B")
        assert row is not None and row.outcome == "no_coverage" and row.fetched_at == AT


def test_period_and_fetched_at_round_trip(any_engine: Engine) -> None:
    _add(any_engine, _period())
    with Session(any_engine) as sess:
        row = sess.scalars(select(AnalystConsensus)).one()
        assert row.period == date(2026, 12, 1)
        assert type(row.period) is date
        assert row.fetched_at == AT and row.fetched_at.tzinfo is not None


# ------------------------------------------------------------------- refused


@pytest.mark.parametrize(
    "period",
    [
        pytest.param(date(2026, 12, 2), id="second-of-month"),
        pytest.param(date(2026, 12, 31), id="last-of-month"),
    ],
)
def test_a_period_off_the_first_is_refused(any_engine: Engine, period: date) -> None:
    with pytest.raises(IntegrityError):
        _add(any_engine, _period(period=period))


@pytest.mark.parametrize(
    "period_sql",
    [
        pytest.param("'garbage'", id="not-a-date"),
        pytest.param("'2026-12-01 00:00:00'", id="an-instant"),
        pytest.param("2461000", id="a-julian-day-number"),
        pytest.param("'2026-13-01'", id="no-such-month"),
    ],
)
def test_a_period_that_is_not_a_date_text_is_refused(any_engine: Engine, period_sql: str) -> None:
    with pytest.raises(IntegrityError):
        _insert_period_sql(any_engine, period_sql)


@pytest.mark.parametrize("column", ["strong_buy", "buy", "hold", "sell", "strong_sell"])
def test_a_negative_count_is_refused(any_engine: Engine, column: str) -> None:
    with pytest.raises(IntegrityError):
        _add(any_engine, _period(**{column: -1}))


@pytest.mark.parametrize("position", range(5))
def test_a_fractional_count_is_refused(any_engine: Engine, position: int) -> None:
    # INTEGER affinity stores 1.5 as REAL without complaint; typeof() refuses it.
    counts = ["1"] * 5
    counts[position] = "1.5"
    with pytest.raises(IntegrityError):
        _insert_period_sql(any_engine, "'2026-12-01'", ", ".join(counts))


def test_one_row_per_symbol_and_period(any_engine: Engine) -> None:
    _add(any_engine, _period())
    with pytest.raises(IntegrityError):
        _add(any_engine, _period(hold=9))


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"outcome": "failed"}, id="a-failure-is-never-a-fetch"),
        pytest.param({"outcome": "OK"}, id="wrong-case"),
        pytest.param({"periods": -1}, id="negative-periods"),
        pytest.param({"outcome": "ok", "periods": 0}, id="ok-with-no-period"),
        pytest.param({"outcome": "no_coverage", "periods": 2}, id="no-coverage-with-periods"),
    ],
)
def test_fetch_checks_refuse(any_engine: Engine, overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        _add(any_engine, _fetch(**overrides))


def test_fetch_periods_refuses_a_fraction(any_engine: Engine) -> None:
    with any_engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO analyst_consensus_fetch (symbol, fetched_at, outcome, periods) "
                "VALUES ('AAPL', '2026-12-21 12:00:00.000000', 'ok', 1.5)"
            )
        )


def test_one_fetch_row_per_symbol(any_engine: Engine) -> None:
    _add(any_engine, _fetch())
    with pytest.raises(IntegrityError):
        _add(any_engine, _fetch(periods=3))
