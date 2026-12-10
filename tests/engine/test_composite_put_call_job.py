"""The ``composite_put_call`` context job as ``context_jobs`` ships it (step 8, U6).

``tests/data/macro/test_put_call.py`` is what one run reads, computes and
writes. This file is the scheduler half: the shipped schedule, the body's
outcome as the scheduler records it, the skip without a provider, the
same-evening retries, and the start-up check -- which reads the chain only
inside the session's own read window, and otherwise logs a gap (C4: no
pre-open catch-up).

**Every job here is the shipped one**, read off ``context_jobs``. The rule 9
isolation tests in ``test_scheduler.py`` run it too, unedited, because they
run whatever ``context_jobs`` returns.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from corollary.data.macro.composite import AS_OF_DELAY
from corollary.data.macro.components import NoValueRule
from corollary.data.macro.put_call import (
    AFTER_READ_WINDOW_RULE,
    EMPTY_CHAIN_RULE,
    FETCH_RULE,
    GAP_EVENT,
    GAP_RULE,
    NO_VALUE_EVENT,
    read_window_end,
    start_up_gap,
)
from corollary.db.models import Base
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine.scheduler import (
    COMPOSITE_PUT_CALL_JOB,
    COMPOSITE_PUT_CALL_RETRY_EVERY,
    COMPOSITE_PUT_CALL_RULE,
    AfterCloseUntil,
    ContextServices,
    JobSkipped,
    Schedule,
    ScheduledJob,
    Scheduler,
    context_jobs,
    trading_days,
)
from corollary.ratelimit import ALPACA_DATA_HOST
from tests.data.macro.test_put_call import (
    NOV_27,
    NOV_27_SLOT,
    NOV_30,
    NOV_30_SLOT,
    NOV_30_WINDOW_END,
    Clock,
    FakeChain,
    _nov_27,
    _nov_30,
    _records,
    _rows,
    _store,
)
from tests.engine.test_scheduler import FakeClock, run_until_parked

#: Thanksgiving 2026: no session, so no slot; the next is the half-day's 14:00 ET.
THANKSGIVING_MORNING: Final = datetime(2026, 11, 26, 13, 0, tzinfo=UTC)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "corollary.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine)


def _services(
    factory: sessionmaker[Session], *, source: object | None, alpaca: object | None = None
) -> ContextServices:
    return ContextServices(
        funds=(),
        session_factory=factory,
        alpaca=alpaca,  # type: ignore[arg-type]
        macro_prices=source,  # type: ignore[arg-type]
    )


def _job(services: ContextServices, clock: Callable[[], datetime]) -> ScheduledJob:
    jobs = {job.name: job for job in context_jobs(services, clock=clock)}
    return jobs[COMPOSITE_PUT_CALL_JOB]


# --- What ships -------------------------------------------------------------------


def test_the_job_ships_an_hour_after_the_close_on_trading_days_with_a_start_up_check(
    factory: sessionmaker[Session],
) -> None:
    job = _job(_services(factory, source=None), Clock(NOV_30_SLOT))
    assert job.schedule == AfterCloseUntil(
        AS_OF_DELAY, COMPOSITE_PUT_CALL_RETRY_EVERY, read_window_end, trading_days
    )
    assert AS_OF_DELAY == timedelta(minutes=60)
    assert COMPOSITE_PUT_CALL_RETRY_EVERY == timedelta(minutes=15)
    assert job.catch_up is not None
    assert job.rule.strip()
    assert job.inputs["host"] == ALPACA_DATA_HOST
    assert job.inputs["endpoint"] == "/v1beta1/options/snapshots/SPY"
    # 17:00 ET on a full day; 14:00 ET on the half-day; Thanksgiving has none.
    # (AfterClose itself, across DST, is test_after_close.py's.)
    assert job.schedule.next_run(datetime(2026, 11, 30, 15, 0, tzinfo=UTC)) == NOV_30_SLOT
    assert job.schedule.next_run(THANKSGIVING_MORNING) == NOV_27_SLOT


# --- The after-close body -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_slot_writes_the_sessions_row_and_reports_success(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    chain = _nov_30()
    # One non-OCC symbol: excluded from the ratio, but its record is a
    # put_call record on the written path, so the id check below has a record
    # to check (a written run logs nothing else under put_call's logger).
    chain["NOT-OCC"] = next(iter(chain.values()))
    source = FakeChain(chain)
    job = _job(_services(factory, source=source), Clock(NOV_30_SLOT))
    assert await job.run() is None
    assert [row[:4] for row in _rows(factory)] == [
        (NOV_30, "34.9580419580", "alpaca_option_snapshot:indicative", 4)
    ]
    (summary,) = _records(caplog, event="composite_put_call_ran")
    assert summary.outcome == "written"
    assert summary.members == 4
    # One id for the run: the summary's is the one put_call's records carry.
    # There must be at least one put_call record, and every one must carry
    # the summary's id.
    put_call_ids = [
        getattr(r, "correlation_id", None)
        for r in caplog.records
        if r.name == "corollary.data.macro.put_call"
    ]
    assert put_call_ids
    assert set(put_call_ids) == {summary.correlation_id}


@pytest.mark.asyncio
async def test_a_session_already_written_is_a_skip_that_fetches_nothing(
    factory: sessionmaker[Session],
) -> None:
    _store(factory, NOV_30, "1.2669000000", 6139)
    before = _rows(factory)
    source = FakeChain(_nov_30())
    outcome = await _job(_services(factory, source=source), Clock(NOV_30_SLOT)).run()
    assert isinstance(outcome, JobSkipped)
    assert "written once" in outcome.reason
    assert source.calls == []
    assert _rows(factory) == before


@pytest.mark.asyncio
async def test_zero_call_volume_is_a_skip_naming_the_rule(
    factory: sessionmaker[Session],
) -> None:
    chain = _nov_30()
    del chain["SPY261202C00724000"]
    outcome = await _job(_services(factory, source=FakeChain(chain)), Clock(NOV_30_SLOT)).run()
    assert isinstance(outcome, JobSkipped)
    assert "zero_call_volume" in outcome.reason
    assert _rows(factory) == []


@pytest.mark.asyncio
async def test_a_fetch_failure_raises_for_the_scheduler_and_leaves_earlier_rows(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_27, "0.9443888729", 5296)
    before = _rows(factory)
    source = FakeChain(_nov_30(), fail=ConnectionError("down"))
    with pytest.raises(ConnectionError):
        await _job(_services(factory, source=source), Clock(NOV_30_SLOT)).run()
    assert _rows(factory) == before
    assert _records(caplog, rule=FETCH_RULE)


@pytest.mark.asyncio
async def test_no_market_data_provider_is_a_skip_with_the_reason(
    factory: sessionmaker[Session],
) -> None:
    job = _job(_services(factory, source=None), Clock(NOV_30_SLOT))
    assert job.catch_up is not None
    outcome = await job.catch_up()
    assert isinstance(outcome, JobSkipped)
    assert "paper keys" in outcome.reason
    assert "put_call" in outcome.reason
    assert not outcome.quiet
    # The same session again, in the same process: said once, then quiet.
    again = await job.run()
    assert isinstance(again, JobSkipped)
    assert again.quiet
    assert "paper keys" in again.reason


@pytest.mark.asyncio
async def test_a_provider_without_the_chain_is_a_skip_that_does_not_blame_the_paper_keys(
    factory: sessionmaker[Session],
) -> None:
    outcome = await _job(
        _services(factory, source=None, alpaca=object()), Clock(NOV_30_SLOT)
    ).run()
    assert isinstance(outcome, JobSkipped)
    assert "paper keys" not in outcome.reason
    assert "composite_prices_source_unusable" in outcome.reason


@pytest.mark.asyncio
async def test_a_source_without_an_options_feed_name_is_a_skip_that_fetches_nothing(
    factory: sessionmaker[Session],
) -> None:
    # Start-up's composite_prices_source_unusable check never reads
    # feeds.options, so a source lacking it reaches the job: a stated skip,
    # never an AttributeError, and the chain is not read.
    source = FakeChain(_nov_30())
    source.feeds = SimpleNamespace(stock_historical="sip")
    outcome = await _job(_services(factory, source=source), Clock(NOV_30_SLOT)).run()
    assert isinstance(outcome, JobSkipped)
    assert "feeds.options" in outcome.reason
    assert "composite_prices_source_unusable" not in outcome.reason
    assert source.calls == []
    assert _rows(factory) == []


# --- The start-up check: outside the window, a gap and never a read ------------------------


@pytest.mark.asyncio
async def test_a_start_up_the_morning_after_a_missed_evening_logs_the_gap_and_reads_nothing(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_27, "0.9443888729", 5296)
    before = _rows(factory)
    source = FakeChain(_nov_30())
    # 08:00 ET Tuesday Dec 1: Monday Nov 30's 17:00 slot never ran.
    job = _job(_services(factory, source=source), Clock(datetime(2026, 12, 1, 13, 0, tzinfo=UTC)))
    assert job.catch_up is not None
    outcome = await job.catch_up()

    assert isinstance(outcome, JobSkipped)
    assert "gap" in outcome.reason
    assert NOV_30.isoformat() in outcome.reason
    assert source.calls == []
    assert _rows(factory) == before
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.rule == GAP_RULE
    assert record.last_missed == NOV_30.isoformat()


@pytest.mark.asyncio
async def test_a_start_up_when_current_is_a_skip_and_reads_nothing(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_30, "1.2669000000", 6139)
    source = FakeChain(_nov_30())
    job = _job(_services(factory, source=source), Clock(datetime(2026, 12, 1, 13, 0, tzinfo=UTC)))
    assert job.catch_up is not None
    outcome = await job.catch_up()
    assert isinstance(outcome, JobSkipped)
    assert "current through 2026-11-30" in outcome.reason
    assert source.calls == []
    assert _records(caplog, event=GAP_EVENT) == []


def test_the_start_up_check_is_never_given_the_source() -> None:
    # Structural, not disciplinary: start_up_gap has no parameter a chain
    # source could arrive through.
    assert list(inspect.signature(start_up_gap).parameters) == [
        "session_factory",
        "now",
        "correlation_id",
    ]



# --- The same-evening retries (inside U0's read window, never the next morning) --------------

#: 16:30 ET Monday Nov 30: before the slot, so the start-up check finds Nov 27's
#: window long closed and the evening is the slots' alone.
NOV_30_1630_ET: Final = NOV_30_SLOT - timedelta(minutes=30)
#: 08:00 ET Dec 1: past Nov 30's window, before Dec 1's slot.
DEC_1_0800_ET: Final = datetime(2026, 12, 1, 13, 0, tzinfo=UTC)
FIFTEEN: Final = timedelta(minutes=15)


def _slots_between(schedule: Schedule, start: datetime, end: datetime) -> list[datetime]:
    """Every slot strictly after ``start`` and before ``end``, in order."""
    slots: list[datetime] = []
    at = start
    while True:
        upcoming = schedule.next_run(at)
        assert upcoming is not None
        if upcoming >= end:
            return slots
        slots.append(upcoming)
        at = upcoming


def _evening(first: datetime, window_end: datetime) -> list[datetime]:
    """``first``, then every 15 minutes, strictly before ``window_end``."""
    slots = []
    at = first
    while at < window_end:
        slots.append(at)
        at += FIFTEEN
    return slots


def test_a_full_session_has_its_slot_then_one_every_15_minutes_then_one_at_midnight_et(
    factory: sessionmaker[Session],
) -> None:
    schedule = _job(_services(factory, source=None), Clock(NOV_30_SLOT)).schedule
    slots = _slots_between(schedule, NOV_30_SLOT - timedelta(hours=2), DEC_1_0800_ET)
    # 17:00 ET to 23:45 ET: 28 read slots, the last strictly before midnight
    # ET; then the closing slot at midnight ET exactly, which reads nothing
    # and logs the gap if the session has no row.
    assert slots == _evening(NOV_30_SLOT, NOV_30_WINDOW_END) + [NOV_30_WINDOW_END]
    assert len(slots) == 29
    assert slots[-2] == NOV_30_WINDOW_END - FIFTEEN
    # Past the window the next is the next session's slot, never a morning one.
    assert schedule.next_run(slots[-1]) == datetime(2026, 12, 1, 22, 0, tzinfo=UTC)


def test_a_half_day_runs_from_14_00_et_through_the_evening(
    factory: sessionmaker[Session],
) -> None:
    schedule = _job(_services(factory, source=None), Clock(NOV_27_SLOT)).schedule
    window_end = read_window_end(NOV_27)
    assert window_end == datetime(2026, 11, 28, 5, 0, tzinfo=UTC)
    slots = _slots_between(schedule, NOV_27_SLOT - timedelta(hours=2), window_end + FIFTEEN)
    assert slots == _evening(NOV_27_SLOT, window_end) + [window_end]
    assert len(slots) == 41  # 14:00 to 23:45 ET, then midnight ET


def test_a_holiday_has_no_slot(factory: sessionmaker[Session]) -> None:
    schedule = _job(_services(factory, source=None), Clock(NOV_27_SLOT)).schedule
    # Wednesday Nov 25's evening ends 23:45 ET; Thanksgiving has nothing; the
    # next is the half-day's 14:00 ET.
    nov_25_close = read_window_end(date(2026, 11, 25))
    assert schedule.next_run(nov_25_close - timedelta(microseconds=1)) == nov_25_close
    assert schedule.next_run(nov_25_close) == NOV_27_SLOT
    assert schedule.next_run(THANKSGIVING_MORNING) == NOV_27_SLOT


def test_the_evenings_follow_the_zone_across_the_fall_back(
    factory: sessionmaker[Session],
) -> None:
    schedule = _job(_services(factory, source=None), Clock(NOV_30_SLOT)).schedule
    # Friday Oct 30 is EDT: 17:00 ET is 21:00 UTC, midnight ET is 04:00 UTC.
    oct_30 = _slots_between(
        schedule,
        datetime(2026, 10, 30, 19, 0, tzinfo=UTC),
        datetime(2026, 11, 2, 12, 0, tzinfo=UTC),
    )
    oct_30_end = datetime(2026, 10, 31, 4, 0, tzinfo=UTC)
    assert oct_30 == _evening(datetime(2026, 10, 30, 21, 0, tzinfo=UTC), oct_30_end) + [
        oct_30_end
    ]
    assert len(oct_30) == 29
    # Monday Nov 2 is EST: 22:00 UTC to 04:45 UTC, ending before 05:00 UTC.
    assert schedule.next_run(oct_30[-1]) == datetime(2026, 11, 2, 22, 0, tzinfo=UTC)
    nov_2 = _slots_between(
        schedule, oct_30[-1], datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
    )
    nov_2_end = read_window_end(date(2026, 11, 2))
    assert nov_2 == _evening(datetime(2026, 11, 2, 22, 0, tzinfo=UTC), nov_2_end) + [nov_2_end]
    assert nov_2[-1] == datetime(2026, 11, 3, 5, 0, tzinfo=UTC)


def _scheduler(job: ScheduledJob, clock: FakeClock) -> Scheduler:
    return Scheduler([job], secrets=lambda: (), clock=clock, sleep=clock.sleep)


def _fetch_times(source: FakeChain, clock: Callable[[], datetime]) -> list[datetime]:
    """Record the clock at each chain read, through the fake's hook."""
    times: list[datetime] = []
    source.during_fetch = lambda: times.append(clock())
    return times


@pytest.mark.asyncio
async def test_a_failure_at_the_slot_is_retried_15_minutes_later_and_writes_once(
    factory: sessionmaker[Session],
) -> None:
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    source = FakeChain(_nov_30(), fail=ConnectionError("a 503 on page 3"))
    times: list[datetime] = []

    def during_fetch() -> None:
        times.append(clock())
        if len(times) == 2:
            source.fail = None  # transient: the second read succeeds

    source.during_fetch = during_fetch
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    assert times == [NOV_30_SLOT, NOV_30_SLOT + FIFTEEN]
    assert [row[:4] for row in _rows(factory)] == [
        (NOV_30, "34.9580419580", "alpaca_option_snapshot:indicative", 4)
    ]
    status = scheduler.status()[COMPOSITE_PUT_CALL_JOB]
    assert status.failures == 1
    assert status.runs == 1


@pytest.mark.asyncio
async def test_failures_until_the_window_ends_leave_a_gap_logged_once_at_its_close(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    source = FakeChain(_nov_30(), fail=ConnectionError("down all evening"))
    times = _fetch_times(source, clock)
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    assert times == _evening(NOV_30_SLOT, NOV_30_WINDOW_END)
    assert all(t < NOV_30_WINDOW_END for t in times)
    assert _rows(factory) == []
    status = scheduler.status()[COMPOSITE_PUT_CALL_JOB]
    assert status.failures == len(times) == 28
    assert status.runs == 0
    # The closing slot at midnight ET reads nothing and logs the session a
    # gap, once: start_up_gap would never name it after a later session
    # writes, since it counts only sessions after the newest row.
    (gap,) = _records(caplog, event=GAP_EVENT)
    assert gap.rule == GAP_RULE
    assert gap.session == NOV_30.isoformat()
    assert gap.at == NOV_30_WINDOW_END.isoformat()
    assert gap.levelno == logging.WARNING


@pytest.mark.asyncio
async def test_once_the_row_exists_the_later_slots_fetch_nothing_and_log_nothing_at_info(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _store(factory, NOV_30, "1.2669000000", 6139)
    before = _rows(factory)
    # Started at 17:20 ET with the row already written: the start-up read and
    # every slot to 23:45 find it and stop.
    clock = FakeClock(
        NOV_30_SLOT + timedelta(minutes=20), stop_at=DEC_1_0800_ET, wait_for_threads=True
    )
    source = FakeChain(_nov_30())
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    assert source.calls == []
    assert _rows(factory) == before
    status = scheduler.status()[COMPOSITE_PUT_CALL_JOB]
    assert status.skips == 1 + 27  # the start-up read, then 17:30 to 23:45, then midnight
    assert status.failures == 0
    loud = [
        r
        for r in caplog.records
        if r.levelno >= logging.INFO
        and (
            r.name == "corollary.data.macro.put_call"
            or getattr(r, "job", None) == COMPOSITE_PUT_CALL_JOB
        )
    ]
    assert loud == []


@pytest.mark.asyncio
async def test_a_start_up_inside_the_window_with_no_row_reads_and_writes(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # Nov 27 is the session before Nov 30, so nothing was missed: no gap.
    _store(factory, NOV_27, "0.9443888729", 5296)
    source = FakeChain(_nov_30())
    job = _job(_services(factory, source=source), Clock(NOV_30_SLOT + timedelta(minutes=3)))
    assert job.catch_up is not None
    assert await job.catch_up() is None
    assert len(source.calls) == 1
    assert [row[:2] for row in _rows(factory)] == [
        (NOV_27, "0.9443888729"),
        (NOV_30, "34.9580419580"),
    ]
    assert _records(caplog, event=GAP_EVENT) == []


@pytest.mark.asyncio
async def test_a_start_up_inside_the_window_logs_an_earlier_gap_then_reads_tonight(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    nov_25 = date(2026, 11, 25)
    _store(factory, nov_25, "0.9000000000", 5000)
    source = FakeChain(_nov_30())
    job = _job(_services(factory, source=source), Clock(NOV_30_SLOT + timedelta(minutes=3)))
    assert job.catch_up is not None
    assert await job.catch_up() is None
    # Nov 27 was missed for good; Nov 30, still readable, is not a gap.
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.first_missed == record.last_missed == NOV_27.isoformat()
    assert [row[0] for row in _rows(factory)] == [nov_25, NOV_30]


@pytest.mark.asyncio
async def test_a_start_up_at_midnight_et_is_past_the_window_and_reads_nothing(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_27, "0.9443888729", 5296)
    source = FakeChain(_nov_30())
    job = _job(_services(factory, source=source), Clock(NOV_30_WINDOW_END))
    assert job.catch_up is not None
    outcome = await job.catch_up()
    assert isinstance(outcome, JobSkipped)
    assert "gap" in outcome.reason
    assert source.calls == []
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.last_missed == NOV_30.isoformat()


# --- Only a transient failure retries; a data-shaped outcome is final (U6 review) ----------


def _loud(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Every INFO-or-above record this job, or put_call, emitted."""
    return [
        r
        for r in caplog.records
        if r.levelno >= logging.INFO
        and (
            r.name == "corollary.data.macro.put_call"
            or getattr(r, "job", None) == COMPOSITE_PUT_CALL_JOB
        )
    ]


def test_the_rule_says_what_retries_and_claims_no_try_count() -> None:
    rule = COMPOSITE_PUT_CALL_RULE
    # "about five tries" was true only of a full day's 17:00 to 18:05 ET.
    assert "five tries" not in rule
    assert "18:05 ET" in rule
    assert "exception" in rule
    assert "final for the session" in rule
    assert "half-day" in rule
    # No contract dated on the session can be "not yet" at 17:00: it retries.
    assert "no contract dated on the session" in rule
    # The gap is logged at midnight only when the process is up then; under
    # the unattended weekday session it is the next start's gap check.
    assert "next start" in rule


def _zero_call_volume() -> dict[str, object]:
    chain: dict[str, object] = dict(_nov_30())
    del chain["SPY261202C00724000"]
    return chain


@pytest.mark.parametrize(
    ("chain", "rule_or_event"),
    [
        (_zero_call_volume, ("event", NO_VALUE_EVENT)),
        (dict, ("rule", EMPTY_CHAIN_RULE)),
    ],
    ids=["zero_call_volume", "empty_chain"],
)
@pytest.mark.asyncio
async def test_a_data_shaped_outcome_is_read_once_logged_once_and_the_evening_is_quiet(
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
    chain: Callable[[], dict[str, object]],
    rule_or_event: tuple[str, str],
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    source = FakeChain(chain())  # type: ignore[arg-type]
    times = _fetch_times(source, clock)
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    # One chain read, at the slot; none of the 27 retries nor the closing slot.
    assert times == [NOV_30_SLOT]
    assert _rows(factory) == []
    key, value = rule_or_event
    (logged,) = _records(caplog, **{key: value})
    assert logged.levelno == logging.WARNING
    assert logged.session == NOV_30.isoformat()
    # Final, so the closing slot does not log it a second time as a gap.
    assert _records(caplog, event=GAP_EVENT) == []
    status = scheduler.status()[COMPOSITE_PUT_CALL_JOB]
    assert status.failures == 0
    assert status.skips == 1 + 29  # the start-up check, then every slot
    # Loud: the start-up check's skip, and the 17:00 outcome (put_call's
    # record, the summary, the skip). Every later slot is DEBUG.
    loud_skips = [r for r in _loud(caplog) if r.event == "context_job_skipped"]  # type: ignore[attr-defined]
    assert [r.phase for r in loud_skips] == ["catch_up", "scheduled"]  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_without_a_provider_each_session_says_so_once_and_the_slots_are_quiet(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    scheduler = _scheduler(_job(_services(factory, source=None), clock), clock)
    await run_until_parked(scheduler, clock)

    status = scheduler.status()[COMPOSITE_PUT_CALL_JOB]
    assert status.skips == 1 + 29
    loud = _loud(caplog)
    # Once for Nov 27 (the start-up, whose latest session it is at 16:30 ET)
    # and once for Nov 30 (its 17:00 slot); the other 28 slots at DEBUG.
    assert [r.phase for r in loud] == ["catch_up", "scheduled"]  # type: ignore[attr-defined]
    assert all("paper keys" in r.reason for r in loud)  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_a_snapshot_back_after_midnight_is_one_gap_and_the_closing_slot_is_quiet(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock(NOV_30_WINDOW_END - timedelta(seconds=5))
    source = FakeChain(_nov_30())

    def slow() -> None:
        clock.now = NOV_30_WINDOW_END + timedelta(seconds=1)

    source.during_fetch = slow
    job = _job(_services(factory, source=source), clock)
    assert job.catch_up is not None
    first = await job.catch_up()  # inside the window: reads, and it returns late
    assert isinstance(first, JobSkipped) and not first.quiet
    # The closing slot, for the same session: settled, so it repeats nothing.
    closing = await job.run()
    assert isinstance(closing, JobSkipped) and closing.quiet
    assert len(source.calls) == 1
    assert [r.rule for r in _records(caplog, event=GAP_EVENT)] == [  # type: ignore[attr-defined]
        AFTER_READ_WINDOW_RULE
    ]
    assert _rows(factory) == []


@pytest.mark.asyncio
async def test_a_transient_failure_settles_nothing_so_the_next_slot_reads_again(
    factory: sessionmaker[Session],
) -> None:
    source = FakeChain(_nov_30(), fail=ConnectionError("a 429"))
    job = _job(_services(factory, source=source), Clock(NOV_30_SLOT))
    with pytest.raises(ConnectionError):
        await job.run()
    source.fail = None
    assert await job.run() is None
    assert len(source.calls) == 2
    assert [row[0] for row in _rows(factory)] == [NOV_30]


# --- No contract dated on the session retries; a late failure is a gap (U6 round 3) ------


def _no_contracts_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r
        for r in _records(caplog, event=NO_VALUE_EVENT)
        if r.rule == NoValueRule.NO_CONTRACTS_ON_SESSION.value  # type: ignore[attr-defined]
        and r.levelno >= logging.WARNING
    ]


@pytest.mark.asyncio
async def test_no_contracts_at_17_00_then_a_dated_chain_at_17_15_writes_the_row(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """The feed may not have re-dated the session's dailyBars by the slot
    (U0 item 1): no contract dated on the session is "not yet", so the next
    slot reads again. Said once at WARNING with its rule."""
    caplog.set_level(logging.DEBUG)
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    source = FakeChain(_nov_27())  # nothing in it is dated Nov 30
    times: list[datetime] = []

    def during_fetch() -> None:
        times.append(clock())
        if len(times) == 2:  # the hook runs before the fake returns
            source.snapshots = dict(_nov_30())  # re-dated by the 17:15 read

    source.during_fetch = during_fetch
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    assert times == [NOV_30_SLOT, NOV_30_SLOT + FIFTEEN]
    assert [row[:2] for row in _rows(factory)] == [(NOV_30, "34.9580419580")]
    (warning,) = _no_contracts_warnings(caplog)
    assert warning.levelno == logging.WARNING
    assert warning.session == NOV_30.isoformat()  # type: ignore[attr-defined]
    assert _records(caplog, event=GAP_EVENT) == []


@pytest.mark.asyncio
async def test_no_contracts_all_evening_is_one_warning_and_one_gap_at_the_close(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    source = FakeChain(_nov_27())
    times = _fetch_times(source, clock)
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    # Read at every slot to 23:45 ET: none of them settled the session.
    assert times == _evening(NOV_30_SLOT, NOV_30_WINDOW_END)
    assert _rows(factory) == []
    (warning,) = _no_contracts_warnings(caplog)
    assert warning.at == NOV_30_SLOT.isoformat()  # type: ignore[attr-defined]
    # The repeats are DEBUG, under the same rule.
    repeats = [r for r in _records(caplog, event=NO_VALUE_EVENT) if r.levelno == logging.DEBUG]
    assert len(repeats) == len(times) - 1
    # The closing slot logs the gap, once.
    (gap,) = _records(caplog, event=GAP_EVENT)
    assert gap.rule == GAP_RULE  # type: ignore[attr-defined]
    assert gap.session == NOV_30.isoformat()  # type: ignore[attr-defined]
    assert gap.at == NOV_30_WINDOW_END.isoformat()  # type: ignore[attr-defined]
    # Loud skips: the start-up check, the 17:00 outcome, the closing gap.
    loud_skips = [r for r in _loud(caplog) if r.event == "context_job_skipped"]  # type: ignore[attr-defined]
    assert len(loud_skips) == 3
    assert scheduler.status()[COMPOSITE_PUT_CALL_JOB].failures == 0


@pytest.mark.asyncio
async def test_a_late_read_that_raises_after_midnight_logs_the_gap_once(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """The 23:45 read still running at midnight: the scheduler then skips the
    closing slot as past, so the failure itself must log the session's gap --
    the start-up check cannot, once a later session's row is written."""
    caplog.set_level(logging.DEBUG)
    clock = Clock(NOV_30_WINDOW_END - FIFTEEN)
    source = FakeChain(_nov_30(), fail=ConnectionError("a 503 after midnight"))

    def slow() -> None:
        clock.now = NOV_30_WINDOW_END + timedelta(seconds=2)

    source.during_fetch = slow
    job = _job(_services(factory, source=source), clock)
    with pytest.raises(ConnectionError):
        await job.run()
    (gap,) = _records(caplog, event=GAP_EVENT)
    assert gap.levelno == logging.WARNING
    assert gap.rule == GAP_RULE  # type: ignore[attr-defined]
    assert gap.session == NOV_30.isoformat()  # type: ignore[attr-defined]
    assert gap.read_window_end == NOV_30_WINDOW_END.isoformat()  # type: ignore[attr-defined]
    assert gap.at == (NOV_30_WINDOW_END + timedelta(seconds=2)).isoformat()  # type: ignore[attr-defined]
    # Whether or not the closing slot runs, it adds nothing: settled, quiet.
    closing = await job.run()
    assert isinstance(closing, JobSkipped) and closing.quiet
    assert len(source.calls) == 1
    assert len(_records(caplog, event=GAP_EVENT)) == 1
    assert _rows(factory) == []


@pytest.mark.asyncio
async def test_a_read_that_raises_inside_the_window_logs_no_gap(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    source = FakeChain(_nov_30(), fail=ConnectionError("a 429"))
    job = _job(_services(factory, source=source), Clock(NOV_30_WINDOW_END - FIFTEEN))
    with pytest.raises(ConnectionError):
        await job.run()
    assert _records(caplog, event=GAP_EVENT) == []


@pytest.mark.asyncio
async def test_a_closing_slot_whose_newest_row_read_raises_on_a_written_session_logs_no_gap(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """The closing slot runs every evening, after a 17:00 write too. Its
    first step is the written-once read; when that read raises (``database
    is locked``) nothing has said the session has no row, so no gap may be
    logged -- the failure is the scheduler's to record, and is."""
    caplog.set_level(logging.DEBUG)
    _store(factory, NOV_30, "1.2669000000", 6139)
    clock = FakeClock(
        NOV_30_WINDOW_END - timedelta(minutes=10), stop_at=DEC_1_0800_ET, wait_for_threads=True
    )

    def locked_from_midnight() -> Session:
        if clock() >= NOV_30_WINDOW_END:
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return factory()

    source = FakeChain(_nov_30())
    services = ContextServices(
        funds=(),
        session_factory=locked_from_midnight,
        alpaca=None,
        macro_prices=source,  # type: ignore[arg-type]
    )
    scheduler = _scheduler(_job(services, clock), clock)
    await run_until_parked(scheduler, clock)

    assert source.calls == []
    assert _records(caplog, event=GAP_EVENT) == []
    status = scheduler.status()[COMPOSITE_PUT_CALL_JOB]
    assert status.failures == 1
    assert status.last_error_type == "OperationalError"
    (failed,) = _records(caplog, event="context_job_failed")
    assert failed.job == COMPOSITE_PUT_CALL_JOB  # type: ignore[attr-defined]
    assert failed.error_type == "OperationalError"  # type: ignore[attr-defined]
    assert failed.failed_at == NOV_30_WINDOW_END.isoformat()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_no_contracts_at_17_00_then_zero_call_volume_at_17_15_warns_for_each_and_settles(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Only the retrying outcome's repeat is demoted: a final outcome that
    follows it is said at WARNING with its own rule, counts and time."""
    caplog.set_level(logging.DEBUG)
    clock = FakeClock(NOV_30_1630_ET, stop_at=DEC_1_0800_ET, wait_for_threads=True)
    source = FakeChain(_nov_27())  # nothing in it is dated Nov 30
    zero_calls = _nov_30()
    del zero_calls["SPY261202C00724000"]
    times: list[datetime] = []

    def during_fetch() -> None:
        times.append(clock())
        if len(times) == 2:  # the hook runs before the fake returns
            source.snapshots = dict(zero_calls)

    source.during_fetch = during_fetch
    scheduler = _scheduler(_job(_services(factory, source=source), clock), clock)
    await run_until_parked(scheduler, clock)

    # Settled by the 17:15 outcome: no slot after it reads the chain.
    assert times == [NOV_30_SLOT, NOV_30_SLOT + FIFTEEN]
    assert _rows(factory) == []
    no_values = _records(caplog, event=NO_VALUE_EVENT)
    assert [(r.rule, r.levelno, r.at) for r in no_values] == [  # type: ignore[attr-defined]
        (NoValueRule.NO_CONTRACTS_ON_SESSION.value, logging.WARNING, NOV_30_SLOT.isoformat()),
        (
            NoValueRule.ZERO_CALL_VOLUME.value,
            logging.WARNING,
            (NOV_30_SLOT + FIFTEEN).isoformat(),
        ),
    ]
    summaries = _records(caplog, event="composite_put_call_ran")
    assert [r.levelno for r in summaries[:2]] == [logging.INFO, logging.INFO]
    # A session settled by a final outcome is no gap at its close.
    assert _records(caplog, event=GAP_EVENT) == []
