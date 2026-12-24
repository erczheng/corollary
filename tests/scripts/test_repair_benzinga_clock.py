"""``scripts/repair_benzinga_clock.py`` on a temp database: no request, no key.

All rows SYNTHETIC. The vendor is a table of true times handed to the planner
in place of Finnhub, so what is pinned is the decision per row: an hour late,
four hours early, or left alone, and that a second run writes nothing.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from corollary.data.news.article import NewsProviderError
from corollary.db.models import Base, NewsArticle, NewsArticleTicker
from corollary.db.session import DATABASE_URL_ENV, create_db_engine, sqlite_url

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "repair_benzinga_clock.py"
#: When every story below was really published.
TRUE = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
MINUTE = timedelta(minutes=1)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("repair_benzinga_clock", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "repair_benzinga_clock", module)
    spec.loader.exec_module(module)
    return module


def stored(script: ModuleType, row_id: int, at: datetime, *, delay: timedelta) -> Any:
    """A row stored at ``at`` and ingested ``delay`` after its TRUE time."""
    return script.StoredRow(row_id, f"v{row_id}", at, TRUE + delay, ("NVDA",))


def plan_for(script: ModuleType, rows: Sequence[Any], vendor: Mapping[str, datetime]) -> Any:
    async def fetch(ticker: str, day: date) -> Mapping[str, datetime]:
        return vendor

    return asyncio.run(script.build_plan(rows, fetch))


def test_a_row_ingested_soon_after_its_stored_time_is_an_hour_late(script: ModuleType) -> None:
    row = stored(script, 1, TRUE + HOUR, delay=2 * HOUR)
    plan = plan_for(script, [row], {})
    assert plan.repairs == {1: TRUE}
    assert plan.requests == 0


def test_a_guarded_row_moves_four_hours_later(script: ModuleType) -> None:
    row = stored(script, 1, TRUE - 4 * HOUR, delay=20 * MINUTE)
    plan = plan_for(script, [row], {"v1": TRUE})
    assert plan.repairs == {1: TRUE}
    assert plan.guarded == 1


def test_an_old_row_that_only_looks_guarded_moves_an_hour_earlier(script: ModuleType) -> None:
    """Stored an hour late, first seen 5h20 after it was published: the same
    delay as a guarded row's. Only the vendor's time tells them apart."""
    row = stored(script, 1, TRUE + HOUR, delay=5 * HOUR + 20 * MINUTE)
    assert row.ambiguous
    plan = plan_for(script, [row], {"v1": TRUE})
    assert plan.repairs == {1: TRUE}
    assert plan.guarded == 0


@pytest.mark.parametrize("vendor", [{}, {"v1": TRUE + 7 * MINUTE}])
def test_a_row_the_vendor_does_not_settle_is_left_alone(
    script: ModuleType, vendor: Mapping[str, datetime]
) -> None:
    row = stored(script, 1, TRUE - 4 * HOUR, delay=20 * MINUTE)
    plan = plan_for(script, [row], vendor)
    assert plan.repairs == {}
    assert plan.unresolved == (row,)


def test_a_row_settled_by_hand_is_repaired_when_the_vendor_has_dropped_it(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(script, "SETTLED_BY_HAND", {"v1": script.GUARDED})
    row = stored(script, 1, TRUE - 4 * HOUR, delay=20 * MINUTE)
    plan = plan_for(script, [row], {})
    assert plan.repairs == {1: TRUE}
    assert plan.guarded == 1


@pytest.mark.parametrize("minutes_out", [0, 54])
def test_every_delay_the_guard_can_fire_at_is_ambiguous(
    script: ModuleType, minutes_out: int
) -> None:
    row = stored(script, 1, TRUE - 4 * HOUR, delay=minutes_out * MINUTE)
    assert row.ambiguous


def test_a_ticker_and_day_is_asked_for_once(script: ModuleType) -> None:
    calls: list[tuple[str, date]] = []

    async def fetch(ticker: str, day: date) -> Mapping[str, datetime]:
        calls.append((ticker, day))
        return {}

    rows = [stored(script, n, TRUE - 4 * HOUR, delay=20 * MINUTE) for n in (1, 2)]
    asyncio.run(script.build_plan(rows, fetch))
    assert calls == [("NVDA", TRUE.date())]


@pytest.mark.parametrize(("wrong", "contradicted"), [(1, False), (2, True)])
def test_the_vendor_check_allows_one_restamped_story_in_twenty(
    script: ModuleType, wrong: int, contradicted: bool
) -> None:
    late = [stored(script, n, TRUE + HOUR, delay=2 * HOUR) for n in range(1, 21)]
    guarded = stored(script, 99, TRUE - 4 * HOUR, delay=20 * MINUTE)
    vendor = {row.vendor_id: TRUE for row in (*late, guarded)}
    for n in range(1, wrong + 1):
        vendor[f"v{n}"] = TRUE + 7 * MINUTE
    plan = plan_for(script, [*late, guarded], vendor)
    assert (plan.checked, plan.mismatched) == (20, tuple(late[:wrong]))
    # A time the vendor contradicts is never written, whatever the share.
    assert plan.repairs.keys() == {*range(wrong + 1, 21), 99}
    assert plan.contradicted is contradicted


def test_a_reused_vendor_id_does_not_contradict_the_row(script: ModuleType) -> None:
    """RECORDED pattern: three stored rows' ids first came back on another
    day, with that day's time. Asking for the row's own day finds its own."""
    # Stored the day after the reused time that comes back first.
    late = script.StoredRow(
        1, "v1", TRUE + 25 * HOUR, TRUE + 26 * HOUR, ("NVDA",)
    )
    others = [stored(script, n, TRUE + HOUR, delay=2 * HOUR) for n in range(10, 30)]
    first = stored(script, 2, TRUE - 4 * HOUR, delay=20 * MINUTE)
    second = script.StoredRow(
        3, "v3", first.published_at + 48 * HOUR, first.ingested_at + 48 * HOUR, ("NVDA",)
    )

    async def fetch(ticker: str, day: date) -> Mapping[str, datetime]:
        shift = timedelta(days=(day - TRUE.date()).days)
        return {f"v{n}": TRUE + shift for n in (1, 2, 3, *range(10, 30))}

    plan = asyncio.run(script.build_plan([late, *others, first, second], fetch))
    assert plan.repairs == {
        1: TRUE + 24 * HOUR,
        2: TRUE,
        3: TRUE + 48 * HOUR,
        **{row.id: TRUE for row in others},
    }
    assert (plan.checked, plan.mismatched) == (21, ())


@pytest.mark.parametrize("delay", [2 * HOUR, 4 * HOUR + 20 * MINUTE])
def test_one_row_already_right_stops_the_run(script: ModuleType, delay: timedelta) -> None:
    """A cutoff set too late lets in rows the fixed decoder stored. A day of them
    is under the mismatch share, and most are never fetched, so one is enough,
    whether its delay reads as an hour late or as ambiguous."""
    late = [stored(script, n, TRUE + HOUR, delay=2 * HOUR) for n in range(1, 101)]
    right = stored(script, 200, TRUE, delay=delay)
    guarded = stored(script, 99, TRUE - 4 * HOUR, delay=20 * MINUTE)
    rows = [*late, right, guarded]
    plan = plan_for(script, rows, {row.vendor_id: TRUE for row in rows})
    assert plan.already_right == (right,)
    assert plan.contradicted


def test_too_few_rows_to_check_is_a_contradiction(script: ModuleType) -> None:
    row = stored(script, 1, TRUE + HOUR, delay=2 * HOUR)
    assert plan_for(script, [row], {}).contradicted


# --------------------------------------------------------------- the whole run

#: When the app was stopped to take the fix: rows ingested from here on are right.
UPDATED = TRUE + 10 * HOUR
LIVE = ["--ingested-before", "2026-12-17T00:00Z"]

#: vendor_id -> (stored time, minutes from TRUE to ingest); all repair to TRUE.
SEEDED: dict[str, tuple[datetime, timedelta]] = {
    **{f"late{n}": (TRUE + HOUR, 2 * HOUR) for n in range(20)},
    "guarded": (TRUE - 4 * HOUR, 20 * MINUTE),
    "old": (TRUE + HOUR, 5 * HOUR + 20 * MINUTE),
}


def _article(vendor_id: str, at: datetime, ingested: datetime, **overrides: Any) -> NewsArticle:
    fields: dict[str, Any] = {
        "vendor": "finnhub", "vendor_id": vendor_id, "feed": "finnhub_company",
        "url": f"https://example.com/{vendor_id}", "url_key": f"https://example.com/{vendor_id}",
        "headline": vendor_id, "headline_key": vendor_id, "publisher": "Benzinga",
        "published_at": at, "ingested_at": ingested,
    }  # fmt: skip
    return NewsArticle(**{**fields, **overrides})


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "corollary.db"
    engine = create_db_engine(sqlite_url(path))
    Base.metadata.create_all(engine)
    october = datetime(2026, 10, 30, 14, 0, tzinfo=timezone.utc)
    with Session(engine) as session:
        rows = [_article(key, at, TRUE + delay) for key, (at, delay) in SEEDED.items()]
        rows += [
            _article("yahoo", TRUE, TRUE + HOUR, publisher="Yahoo"),
            _article("market", TRUE, TRUE + HOUR, feed="finnhub_market"),
            _article("alpaca", TRUE, TRUE + HOUR, vendor="alpaca", feed="alpaca_news"),
            _article("edt", october, october + HOUR),
            _article("fixed", TRUE, UPDATED),
        ]
        session.add_all(rows)
        session.flush()
        session.add_all(NewsArticleTicker(article_id=r.id, ticker="NVDA") for r in rows)
        session.commit()
    engine.dispose()
    monkeypatch.setenv(DATABASE_URL_ENV, sqlite_url(path))
    return path


def _times(path: Path) -> dict[str, datetime]:
    engine = create_db_engine(sqlite_url(path))
    with Session(engine) as session:
        found = {a.vendor_id: a.published_at for a in session.scalars(select(NewsArticle))}
    engine.dispose()
    return found


def _planner(script: ModuleType) -> Callable[[Sequence[Any]], Awaitable[Any]]:
    async def fetch(ticker: str, day: date) -> Mapping[str, datetime]:
        return {key: TRUE for key in SEEDED}

    async def make_plan(rows: Sequence[Any]) -> Any:
        return await script.build_plan(rows, fetch)

    return make_plan


def test_a_live_run_repairs_only_the_wrong_rows_and_only_once(
    script: ModuleType, database: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _times(database)
    run = lambda: script.main(LIVE, api_is_up=lambda: False, make_plan=_planner(script))  # noqa: E731
    assert run() == 0
    after = _times(database)
    assert {key: after[key] for key in SEEDED} == dict.fromkeys(SEEDED, TRUE)
    for untouched in ("yahoo", "market", "alpaca", "edt", "fixed"):
        assert after[untouched] == before[untouched]
    out = capsys.readouterr().out
    assert "22 row(s) to repair: 21 an hour late, 1 four hours early" in out
    assert "1 later one(s) taken as already right" in out

    assert run() == script.EXIT_CONTRADICTED
    assert _times(database) == after


def test_a_dry_run_writes_nothing_even_beside_the_app(script: ModuleType, database: Path) -> None:
    before = _times(database)
    assert script.main([*LIVE, "--dry-run"], api_is_up=lambda: True, make_plan=_planner(script)) == 0
    assert _times(database) == before


def test_the_live_run_refuses_while_the_app_is_up(script: ModuleType, database: Path) -> None:
    before = _times(database)
    code = script.main(LIVE, api_is_up=lambda: True, make_plan=_planner(script))
    assert code == script.EXIT_APP_RUNNING
    assert _times(database) == before


def test_a_missing_database_is_refused_not_created(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "absent.db"
    monkeypatch.setenv(DATABASE_URL_ENV, sqlite_url(missing))
    assert script.main(LIVE, api_is_up=lambda: False, make_plan=_planner(script)) == 2
    assert not missing.exists()


def test_an_app_that_starts_during_the_requests_stops_the_write(
    script: ModuleType, database: Path
) -> None:
    before = _times(database)
    answers = iter([False, True])
    code = script.main(LIVE, api_is_up=lambda: next(answers), make_plan=_planner(script))
    assert code == script.EXIT_APP_RUNNING
    assert _times(database) == before


def test_a_failed_request_writes_nothing(script: ModuleType, database: Path) -> None:
    async def fails(rows: Sequence[Any]) -> Any:
        raise NewsProviderError("429")

    before = _times(database)
    code = script.main(LIVE, api_is_up=lambda: False, make_plan=fails)
    assert code == script.EXIT_VENDOR_FAILED
    assert _times(database) == before


@pytest.mark.parametrize("bad", [[], ["--ingested-before", "2026-12-25T00:00"]])
def test_the_cutoff_is_required_and_carries_an_offset(script: ModuleType, bad: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        script.main(bad, api_is_up=lambda: False, make_plan=_planner(script))
    assert stop.value.code == 2
