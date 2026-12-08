"""The ``composite_prices`` context job as ``context_jobs`` ships it (step 8, U5).

``tests/data/macro/test_prices.py`` is what one prices run computes and writes,
and ``tests/data/macro/test_fred_macro.py`` what one FRED refresh does. This
file is the scheduler half: the shipped schedule, the body's two parts (the
prices run, then ``fred_macro``'s fetch -- the owner's 2026-12-07 Done-when),
each part's failure leaving the other to run, the skips, the start-up
catch-up (the history load), the slot instant, and the one summary line.

**Every job here is the shipped one**, read off ``context_jobs`` -- never a
``ScheduledJob`` built by hand -- so a change to what the job schedules or runs
fails here. The rule 9 isolation tests in ``test_scheduler.py`` run it too,
unedited, because they run whatever ``context_jobs`` returns.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from corollary.calendars import nyse_session_close
from corollary.data.macro.components import ComponentKey
from corollary.data.macro.composite import WINDOW_SESSIONS, load_start
from corollary.data.macro.fred_macro import JUNK_SERIES, VIX_SERIES
from corollary.data.macro.prices import PRICE_COMPONENTS
from corollary.data.macro.store import newest_dates
from corollary.db.models import Base, CompositeComponentValue
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine.scheduler import (
    COMPOSITE_PRICES_JOB,
    AfterClose,
    ContextServices,
    JobSkipped,
    ScheduledJob,
    Scheduler,
    context_jobs,
    trading_days,
)
from corollary.ratelimit import ALPACA_DATA_HOST, FRED_HOST
from tests.data.macro.test_fred_macro import FakeFred
from tests.data.macro.test_prices import (
    CALENDAR,
    INDEX,
    LATEST,
    NAMES,
    SEED_AS_OF,
    FakeSource,
    StubSeed,
)
from tests.engine.test_scheduler import no_secrets

M = ComponentKey.MOMENTUM
ST = ComponentKey.STRENGTH
BR = ComponentKey.BREADTH
SH = ComponentKey.SAFE_HAVEN

#: Friday 2026-12-04, a full session: 16:00 ET close, so the slot is 17:00 ET.
SLOT: Final = datetime(2026, 12, 4, 22, 0, tzinfo=UTC)
#: The day after Thanksgiving, a half-day: 13:00 ET close, slot 14:00 ET.
HALF_DAY: Final = date(2026, 11, 27)
HALF_DAY_SLOT: Final = datetime(2026, 11, 27, 19, 0, tzinfo=UTC)
#: The session before LATEST.
PREVIOUS: Final = CALENDAR[INDEX[LATEST] - 1]
#: An empty component's history load: load_start(L) through L.
HISTORY_LOAD: Final = WINDOW_SESSIONS + 1
#: Text an exception may carry (a URL with a key in it) that must never be logged.
SECRET_TEXT: Final = "https://example.invalid/?api_key=NOT-A-REAL-KEY-7731"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "corollary.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine)


class Clock:
    """A clock a test sets by hand between direct calls to a job's body."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _seed(names: tuple[str, ...] = NAMES) -> Callable[[], Any]:
    """A seed loader over a :class:`StubSeed`.

    ``Any``, not ``StubSeed``: ``ContextServices.seed_loader`` names
    ``SpdrSeed``, while the prices job reads only what
    :class:`~corollary.data.macro.prices.UniverseSeed` declares, which the
    stub satisfies -- the same contract ``_services``' ``seed`` takes.
    """
    seed = StubSeed(SEED_AS_OF, frozenset(names))
    return lambda: seed


def _services(
    factory: sessionmaker[Session],
    *,
    source: object | None,
    fred: object | None,
    seed: Callable[[], Any] | None = None,
    alpaca: object | None = None,
) -> ContextServices:
    return ContextServices(
        funds=(),
        session_factory=factory,
        alpaca=alpaca,  # type: ignore[arg-type]
        macro_prices=source,  # type: ignore[arg-type]
        fred=fred,  # type: ignore[arg-type]
        seed_loader=seed if seed is not None else _seed(),
    )


def _job(services: ContextServices, clock: Callable[[], datetime]) -> ScheduledJob:
    jobs = {job.name: job for job in context_jobs(services, clock=clock)}
    return jobs[COMPOSITE_PRICES_JOB]


def _newest(factory: sessionmaker[Session]) -> dict[ComponentKey, date]:
    with factory() as session:
        return newest_dates(session)


def _count(factory: sessionmaker[Session], component: ComponentKey) -> int:
    with factory() as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(CompositeComponentValue)
                .where(CompositeComponentValue.component == component.value)
            )
            or 0
        )


def _fred_series(fred: FakeFred) -> set[str]:
    return {series_id for series_id, _limit in fred.calls}


def _records(caplog: pytest.LogCaptureFixture, **match: Any) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if all(getattr(r, key, None) == value for key, value in match.items())
    ]


def _leaks(caplog: pytest.LogCaptureFixture, text: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if text in r.getMessage() or text in repr(r.__dict__)]


def _raise_secret(_call: object) -> bool:
    """A ``FakeSource.fail_on`` whose outage carries :data:`SECRET_TEXT`."""
    raise ConnectionError(SECRET_TEXT)


# --- What ships -------------------------------------------------------------------


def test_the_job_ships_an_hour_after_the_close_on_trading_days_with_a_catch_up(
    factory: sessionmaker[Session],
) -> None:
    job = _job(_services(factory, source=None, fred=None), Clock(SLOT))
    assert job.schedule == AfterClose(timedelta(minutes=60), trading_days)
    assert job.catch_up is not None
    assert job.rule.strip()
    assert job.inputs["host"] == ALPACA_DATA_HOST
    assert job.inputs["endpoint"] == "/v2/stocks/bars"
    assert FRED_HOST in job.inputs["also"]
    # A full session's slot is 17:00 ET; the half-day's is 14:00 ET.
    assert job.schedule.next_run(datetime(2026, 12, 4, 17, 0, tzinfo=UTC)) == SLOT
    assert job.schedule.next_run(datetime(2026, 11, 27, 15, 0, tzinfo=UTC)) == HALF_DAY_SLOT


# --- The run: prices, then fred_macro's fetch ----------------------------------------


@pytest.mark.asyncio
async def test_the_after_close_run_writes_the_prices_and_calls_fred_macros_fetch(
    factory: sessionmaker[Session],
) -> None:
    """The owner's Done-when (2026-12-07): the after-close job calls ``fred_macro``'s fetch."""
    source, fred = FakeSource(), FakeFred()
    job = _job(_services(factory, source=source, fred=fred), Clock(SLOT))

    assert await job.run() is None

    newest = _newest(factory)
    for component in PRICE_COMPONENTS:
        assert newest[component] == LATEST, component
    assert _fred_series(fred) == {VIX_SERIES, JUNK_SERIES}
    # fred_macro's own components were written by the same run.
    assert ComponentKey.VOLATILITY in newest and ComponentKey.JUNK_BOND in newest


@pytest.mark.asyncio
async def test_a_prices_failure_still_calls_fred_then_raises_logged_without_its_text(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    source = FakeSource(fail_on=_raise_secret)
    fred = FakeFred()
    job = _job(_services(factory, source=source, fred=fred), Clock(SLOT))

    with pytest.raises(ConnectionError):
        await job.run()

    assert _fred_series(fred) == {VIX_SERIES, JUNK_SERIES}
    newest = _newest(factory)
    assert ComponentKey.VOLATILITY in newest
    assert all(c not in newest for c in PRICE_COMPONENTS)
    failed = _records(caplog, event="composite_prices_part_failed")
    assert len(failed) == 1
    record = failed[0]
    assert record.levelno == logging.ERROR
    assert getattr(record, "part") == "prices"
    assert getattr(record, "rule") == job.rule
    assert getattr(record, "error_type") == "ConnectionError"
    assert getattr(record, "at") == SLOT.isoformat()
    assert getattr(record, "correlation_id")
    assert not hasattr(record, "detail")
    assert _leaks(caplog, SECRET_TEXT) == []


@pytest.mark.asyncio
async def test_a_universe_failure_writes_momentum_and_safe_haven_and_still_fails_the_job(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    # Owner, 2026-12-08: the SPY/TLT components land; the job still fails.
    caplog.set_level(logging.INFO)
    source = FakeSource(fail_on=lambda call: "SPY" not in call.symbols)
    job = _job(_services(factory, source=source, fred=FakeFred()), Clock(SLOT))

    with pytest.raises(ConnectionError):
        await job.run()

    newest = _newest(factory)
    assert newest[M] == LATEST and newest[ComponentKey.SAFE_HAVEN] == LATEST
    assert ComponentKey.STRENGTH not in newest and ComponentKey.BREADTH not in newest
    failed = _records(caplog, event="composite_prices_part_failed")
    assert [getattr(r, "part") for r in failed] == ["prices"]
    [summary] = _records(caplog, event="composite_prices_ran")
    assert summary.levelno == logging.ERROR
    assert getattr(summary, "failed_parts") == ["prices"]


@pytest.mark.asyncio
async def test_a_fred_failure_still_writes_the_prices_then_raises_logged_without_its_text(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    source = FakeSource()
    fred = FakeFred(fail={VIX_SERIES: RuntimeError(SECRET_TEXT)})
    job = _job(_services(factory, source=source, fred=fred), Clock(SLOT))

    with pytest.raises(RuntimeError):
        await job.run()

    newest = _newest(factory)
    for component in PRICE_COMPONENTS:
        assert newest[component] == LATEST, component
    failed = _records(caplog, event="composite_prices_part_failed")
    assert [getattr(r, "part") for r in failed] == ["fred_macro"]
    assert getattr(failed[0], "error_type") == "RuntimeError"
    assert getattr(failed[0], "rule") == job.rule
    assert _leaks(caplog, SECRET_TEXT) == []


@pytest.mark.asyncio
async def test_both_parts_failing_raises_the_prices_failure_and_says_both_failed(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    source = FakeSource(fail_on=lambda _call: True)
    fred = FakeFred(fail={VIX_SERIES: RuntimeError(SECRET_TEXT)})
    job = _job(_services(factory, source=source, fred=fred), Clock(SLOT))

    with pytest.raises(ConnectionError):
        await job.run()

    failed = _records(caplog, event="composite_prices_part_failed")
    assert [getattr(r, "part") for r in failed] == ["prices", "fred_macro"]
    summary = _records(caplog, event="composite_prices_ran")
    assert len(summary) == 1
    assert getattr(summary[0], "failed_parts") == ["prices", "fred_macro"]
    assert summary[0].levelno == logging.ERROR
    ids = {getattr(r, "correlation_id") for r in failed + summary}
    assert len(ids) == 1
    assert _leaks(caplog, SECRET_TEXT) == []


@pytest.mark.asyncio
async def test_no_market_data_provider_skips_the_prices_and_still_calls_fred(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    fred = FakeFred()
    job = _job(_services(factory, source=None, fred=fred), Clock(SLOT))

    assert await job.run() is None

    assert _fred_series(fred) == {VIX_SERIES, JUNK_SERIES}
    newest = _newest(factory)
    assert all(c not in newest for c in PRICE_COMPONENTS)
    summary = _records(caplog, event="composite_prices_ran")
    assert len(summary) == 1
    assert "market-data provider" in getattr(summary[0], "prices_skipped")
    assert getattr(summary[0], "fred") == "refreshed"


@pytest.mark.asyncio
async def test_neither_provider_is_a_skip_naming_both(
    factory: sessionmaker[Session],
) -> None:
    job = _job(_services(factory, source=None, fred=None), Clock(SLOT))
    outcome = await job.run()
    assert isinstance(outcome, JobSkipped)
    assert "market-data provider" in outcome.reason
    assert "FRED" in outcome.reason


@pytest.mark.asyncio
async def test_no_fred_is_not_a_failure_and_the_prices_still_write(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    job = _job(_services(factory, source=FakeSource(), fred=None), Clock(SLOT))

    assert await job.run() is None

    assert _newest(factory)[M] == LATEST
    summary = _records(caplog, event="composite_prices_ran")
    assert getattr(summary[0], "fred").startswith("not refreshed")
    assert getattr(summary[0], "failed_parts") == []


@pytest.mark.asyncio
async def test_the_summary_line_reports_the_ineligible_names_under_one_correlation_id(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # EEE has no bars at all: a gap the prices run logs, and one ineligible name.
    source = FakeSource(empty={"EEE"})
    job = _job(_services(factory, source=source, fred=FakeFred()), Clock(SLOT))

    assert await job.run() is None

    summary = _records(caplog, event="composite_prices_ran")
    assert len(summary) == 1
    record = summary[0]
    assert record.levelno == logging.INFO
    assert getattr(record, "strength_ineligible") == 1
    assert getattr(record, "universe_size") == len(NAMES)
    assert getattr(record, "latest_completed") == LATEST.isoformat()
    assert getattr(record, "written") == {
        "momentum": HISTORY_LOAD,
        "strength": HISTORY_LOAD,
        "breadth": HISTORY_LOAD,
        "safe_haven": HISTORY_LOAD,
    }
    assert getattr(record, "fred") == "refreshed"
    # SPY split, SPY/TLT all, one universe batch: ``_fetch`` calls, not pages.
    assert getattr(record, "fetch_calls") == 3
    assert not hasattr(record, "requests")
    run_id = getattr(record, "correlation_id")
    gaps = _records(caplog, event="composite_universe_gaps")
    assert len(gaps) == 1 and getattr(gaps[0], "correlation_id") == run_id
    # A second run is a second decision: a different id.
    caplog.clear()
    assert await job.run() is None
    again = _records(caplog, event="composite_prices_ran")
    assert getattr(again[0], "correlation_id") != run_id


# --- The slot instant ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_run_at_the_slot_instant_writes_that_slots_own_session(
    factory: sessionmaker[Session],
) -> None:
    clock = Clock(SLOT)
    job = _job(_services(factory, source=FakeSource(), fred=None), clock)
    assert await job.run() is None
    assert _newest(factory)[M] == LATEST


@pytest.mark.asyncio
async def test_one_microsecond_before_the_slot_would_write_the_session_before(
    factory: sessionmaker[Session],
) -> None:
    """Why the slot instant matters: ``expected_as_of`` turns over exactly at close + 60."""
    clock = Clock(SLOT - timedelta(microseconds=1))
    job = _job(_services(factory, source=FakeSource(), fred=None), clock)
    assert await job.run() is None
    assert _newest(factory)[M] == PREVIOUS


@pytest.mark.asyncio
async def test_a_half_days_14_00_slot_writes_the_half_day(
    factory: sessionmaker[Session],
) -> None:
    assert nyse_session_close(HALF_DAY) == datetime(2026, 11, 27, 18, 0, tzinfo=UTC)
    job = _job(_services(factory, source=FakeSource(), fred=None), Clock(HALF_DAY_SLOT))
    assert await job.run() is None
    for component in PRICE_COMPONENTS:
        assert _newest(factory)[component] == HALF_DAY, component


class EarlyWakingClock:
    """A clock whose sleeper wakes **early**: one microsecond short of what was asked.

    A real ``asyncio.sleep`` can return a hair before its deadline (timer
    granularity). The scheduler must still never run a slot before its
    instant, or ``expected_as_of`` would answer the session before. Once the
    clock reaches ``park_at`` the sleeper blocks until cancelled, so the job
    runs its slot once and then waits.
    """

    def __init__(self, now: datetime, *, park_at: datetime) -> None:
        self.now = now
        self.park_at = park_at
        self.sleeps = 0

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)
        if self.now >= self.park_at:
            await asyncio.Event().wait()
        self.sleeps += 1
        step = timedelta(seconds=seconds)
        if step > timedelta(microseconds=2):
            step -= timedelta(microseconds=1)
        self.now += step


@pytest.mark.asyncio
async def test_the_scheduler_runs_the_slot_at_or_after_its_instant_even_when_sleep_wakes_early(
    factory: sessionmaker[Session],
) -> None:
    # Started at 16:30 ET on the slot's session: the catch-up loads history
    # through the session before (expected_as_of at 16:30 ET), then the slot
    # writes the slot's own session.
    start = SLOT - timedelta(minutes=30)
    clock = EarlyWakingClock(start, park_at=SLOT)
    source, fred = FakeSource(), FakeFred()
    services = _services(factory, source=source, fred=fred)
    job = _job(services, clock)
    scheduler = Scheduler([job], secrets=no_secrets, clock=clock, sleep=clock.sleep)
    scheduler.start()
    try:
        await asyncio.wait_for(scheduler.ready(), timeout=30)

        async def slot_ran() -> None:
            while scheduler.status()[COMPOSITE_PRICES_JOB].runs < 2:
                await asyncio.sleep(0.01)

        await asyncio.wait_for(slot_ran(), timeout=60)
    finally:
        await scheduler.aclose()

    status = scheduler.status()[COMPOSITE_PRICES_JOB]
    assert status.failures == 0, status
    assert clock.sleeps > 1, "the sleeper never woke early; this test proved nothing"
    assert status.last_success_started is not None
    assert status.last_success_started >= SLOT
    # The slot's run asked for bars through the slot's session's close.
    assert source.calls[-1].end == nyse_session_close(LATEST)
    for component in PRICE_COMPONENTS:
        assert _newest(factory)[component] == LATEST, component
    # Only the slot called FRED; the catch-up does not.
    assert len(fred.calls) == 2


# --- The catch-up: the history load ------------------------------------------------------


@pytest.mark.asyncio
async def test_the_catch_up_on_an_empty_table_loads_253_sessions_of_each_and_never_calls_fred(
    factory: sessionmaker[Session],
) -> None:
    fred = FakeFred()
    job = _job(_services(factory, source=FakeSource(), fred=fred), Clock(SLOT))
    assert job.catch_up is not None

    assert await job.catch_up() is None

    newest = _newest(factory)
    for component in PRICE_COMPONENTS:
        assert newest[component] == LATEST, component
        assert _count(factory, component) == HISTORY_LOAD, component
    assert HISTORY_LOAD == 253
    assert load_start(LATEST) == CALENDAR[INDEX[LATEST] - (HISTORY_LOAD - 1)]
    assert fred.calls == []


@pytest.mark.asyncio
async def test_the_catch_up_is_a_skip_naming_the_newest_dates_when_current(
    factory: sessionmaker[Session],
) -> None:
    fred = FakeFred()
    clock = Clock(SLOT)
    job = _job(_services(factory, source=FakeSource(), fred=None), clock)
    assert await job.run() is None

    source = FakeSource()
    current = _job(_services(factory, source=source, fred=fred), clock)
    assert current.catch_up is not None
    outcome = await current.catch_up()

    assert isinstance(outcome, JobSkipped)
    assert LATEST.isoformat() in outcome.reason
    assert source.calls == []
    assert fred.calls == []


@pytest.mark.asyncio
async def test_the_catch_up_runs_when_one_component_is_behind(
    factory: sessionmaker[Session],
) -> None:
    # Written through the session before, then the clock moves past LATEST's slot.
    clock = Clock(SLOT - timedelta(microseconds=1))
    job = _job(_services(factory, source=FakeSource(), fred=None), clock)
    assert await job.run() is None
    assert _newest(factory)[M] == PREVIOUS

    clock.now = SLOT
    assert job.catch_up is not None
    assert await job.catch_up() is None
    assert _newest(factory)[M] == LATEST


@pytest.mark.asyncio
async def test_the_catch_up_without_a_provider_is_a_skip(
    factory: sessionmaker[Session],
) -> None:
    fred = FakeFred()
    job = _job(_services(factory, source=None, fred=fred), Clock(SLOT))
    assert job.catch_up is not None
    outcome = await job.catch_up()
    assert isinstance(outcome, JobSkipped)
    assert "market-data provider" in outcome.reason
    assert fred.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["run", "catch_up"])
async def test_a_provider_without_bars_is_a_skip_that_does_not_blame_the_paper_keys(
    factory: sessionmaker[Session], phase: str
) -> None:
    """Audit finding 5: a provider is configured, so the keys are not the cause.

    ``macro_prices`` is ``None`` while ``alpaca`` is set -- what the lifespan
    builds from a provider lacking bars or a feed name. The skip says so,
    and points at the start-up warning rather than at ``.env``.
    """
    job = _job(_services(factory, source=None, fred=None, alpaca=object()), Clock(SLOT))
    assert job.catch_up is not None
    outcome = await (job.run() if phase == "run" else job.catch_up())
    assert isinstance(outcome, JobSkipped)
    assert "paper keys" not in outcome.reason
    assert "composite_prices_source_unusable" in outcome.reason

    # The control: with no provider at all, the keys are what it names.
    bare = _job(_services(factory, source=None, fred=None), Clock(SLOT))
    assert bare.catch_up is not None
    outcome = await (bare.run() if phase == "run" else bare.catch_up())
    assert isinstance(outcome, JobSkipped)
    assert "paper keys" in outcome.reason
