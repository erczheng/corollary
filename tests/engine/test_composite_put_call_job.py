"""The ``composite_put_call`` context job as ``context_jobs`` ships it (step 8, U6).

``tests/data/macro/test_put_call.py`` is what one run reads, computes and
writes. This file is the scheduler half: the shipped schedule, the body's
outcome as the scheduler records it, the skip without a provider, and the
start-up check -- which logs a gap and never reads the chain (C4: no
catch-up).

**Every job here is the shipped one**, read off ``context_jobs``. The rule 9
isolation tests in ``test_scheduler.py`` run it too, unedited, because they
run whatever ``context_jobs`` returns.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from corollary.data.macro.composite import AS_OF_DELAY
from corollary.data.macro.put_call import FETCH_RULE, GAP_EVENT, GAP_RULE, start_up_gap
from corollary.db.models import Base
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine.scheduler import (
    COMPOSITE_PUT_CALL_JOB,
    AfterClose,
    ContextServices,
    JobSkipped,
    ScheduledJob,
    context_jobs,
    trading_days,
)
from corollary.ratelimit import ALPACA_DATA_HOST
from tests.data.macro.test_put_call import (
    NOV_27,
    NOV_27_SLOT,
    NOV_30,
    NOV_30_SLOT,
    Clock,
    FakeChain,
    _nov_30,
    _records,
    _rows,
    _store,
)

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
    assert job.schedule == AfterClose(AS_OF_DELAY, trading_days)
    assert AS_OF_DELAY == timedelta(minutes=60)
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
    outcome = await job.run()
    assert isinstance(outcome, JobSkipped)
    assert "paper keys" in outcome.reason
    assert "put_call" in outcome.reason
    assert job.catch_up is not None
    assert await job.catch_up() == outcome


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


# --- The start-up check: a gap, never a catch-up --------------------------------------------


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

