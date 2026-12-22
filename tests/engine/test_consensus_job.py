"""The ``analyst_consensus`` job (Phase 3 step 9, U8 part b): its slot, catch-up and wiring.

Spec ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
S9, S13 and the *Testing* list's **U8, the job**. The body's own rules (what
is due, what is stored, the summary) are ``tests/data/test_consensus_store.py``;
this file drives the **real job** through the **real scheduler** on a fake
clock, so the catch-up, the 08:45 slot and the one ``ConsensusFailures`` they
share are the shipped ones.

December 2026 is EST (UTC-5). Tuesday the 15th is a full session; Saturday
the 19th is the Saturday app's day.
"""

import functools
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ
from corollary.data.consensus_store import (
    CONSENSUS_INPUTS,
    CONSENSUS_RULE,
    PACING_SECONDS,
    ConsensusRefusal,
    ConsensusRunIncomplete,
)
from corollary.data.providers.finnhub import (
    ConsensusAccessDenied,
    ConsensusProviderError,
    Recommendations,
)
from corollary.data.seeds import SpdrSeed
from corollary.db.models import Base
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine import scheduler as scheduler_module
from corollary.engine.scheduler import (
    CONSENSUS_AT,
    CONSENSUS_CATCH_UP_PHASE,
    CONSENSUS_JOB,
    CONSENSUS_SLOT_PHASE,
    AtTime,
    ContextServices,
    JobSkipped,
    Scheduler,
    context_jobs,
    trading_days,
)
from tests.data.test_consensus_store import SEED, SEED_LEADERS, _ok
from tests.engine.test_scheduler import FakeClock, no_secrets, run_until_parked

SUMMARY = "analyst_consensus_run"


def et(y: int, mo: int, d: int, h: int, mi: int = 0, s: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, s, tzinfo=NYSE_TZ).astimezone(UTC)


TUE_0700 = et(2026, 12, 15, 7, 0)
TUE_0845 = et(2026, 12, 15, 8, 45)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "consensus_job.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


class TimedSource:
    """A fake Finnhub ``recommendations``: notes each call's instant, can fail a symbol once.

    ``takes`` seconds of the fake clock per request, so two runs that
    overlapped would be seen holding two requests in flight at once.
    """

    def __init__(self, clock: FakeClock, *, fail_once: set[str] | None = None, takes: float = 0.0) -> None:
        self.clock = clock
        self.fail_once = set(fail_once or ())
        self.takes = takes
        self.calls: list[tuple[str, datetime]] = []
        self.in_flight = 0
        self.most_in_flight = 0

    async def recommendations(self, symbol: str) -> Recommendations:
        self.calls.append((symbol, self.clock()))
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            if self.takes:
                await self.clock.sleep(self.takes)
            if symbol in self.fail_once:
                self.fail_once.discard(symbol)
                raise ConsensusProviderError("GET /stock/recommendation: 502", status=502)
            return _ok(symbol)
        finally:
            self.in_flight -= 1

    def symbols(self) -> list[str]:
        return [symbol for symbol, _ in self.calls]


def _services(engine: Engine, source: object | None, seed: SpdrSeed | None = SEED) -> ContextServices:
    return ContextServices(
        funds=(),
        session_factory=lambda: Session(engine),
        seed_loader=lambda: seed,
        finnhub_recommendations=source,  # type: ignore[arg-type]
    )


def _summaries(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == SUMMARY]


def _job(services: ContextServices, clock: FakeClock) -> scheduler_module.ScheduledJob:
    """The shipped job on the scheduler's fake clock: only for a driven :class:`Scheduler`."""
    jobs = {job.name: job for job in context_jobs(services, clock=clock, sleep=clock.sleep)}
    return jobs[CONSENSUS_JOB]


async def _instant(seconds: float) -> None:
    return None


def _direct_job(services: ContextServices, clock: FakeClock) -> scheduler_module.ScheduledJob:
    """The shipped job called directly: no driver, so the pacing sleep returns at once."""
    jobs = {job.name: job for job in context_jobs(services, clock=clock, sleep=_instant)}
    return jobs[CONSENSUS_JOB]


# --------------------------------------------------------------------------
# The job set, and rule 9
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_the_consensus_job_is_a_shipped_context_job_at_0845_on_trading_days() -> None:
    """In ``context_jobs``, so the rule 9 isolation tests run it (S13)."""
    jobs = {job.name: job for job in context_jobs(ContextServices(funds=(), session_factory=lambda: None))}  # type: ignore[arg-type, return-value]
    job = jobs[CONSENSUS_JOB]
    assert CONSENSUS_JOB == "analyst_consensus"
    assert CONSENSUS_AT == time(8, 45)
    assert job.schedule == AtTime(time(8, 45), trading_days)
    assert job.catch_up is not None
    assert job.rule == CONSENSUS_RULE
    assert dict(job.inputs) == dict(CONSENSUS_INPUTS) == {
        "host": "finnhub.io",
        "endpoint": "/stock/recommendation",
    }
    # Never woken, never a notification gate, never a cancel hook: one task,
    # one entry -- the catch-up, then the slots (see the overlap test).
    assert job.woken is None
    assert job.catch_up_settled is None
    assert job.on_cancel is None
    assert CONSENSUS_CATCH_UP_PHASE == "catch_up"
    assert CONSENSUS_SLOT_PHASE != CONSENSUS_CATCH_UP_PHASE


def test_each_job_set_holds_its_own_failure_memory(engine: Engine) -> None:
    """One ``ConsensusFailures`` per job instance: two job sets never share one."""
    services = _services(engine, None)
    first = context_jobs(services)
    second = context_jobs(services)

    def failures_of(job: scheduler_module.ScheduledJob) -> object:
        run, catch_up = job.run, job.catch_up
        assert isinstance(run, functools.partial)
        assert isinstance(catch_up, functools.partial)
        assert run.keywords["failures"] is catch_up.keywords["failures"]
        return run.keywords["failures"]

    a = failures_of(next(j for j in first if j.name == CONSENSUS_JOB))
    b = failures_of(next(j for j in second if j.name == CONSENSUS_JOB))
    assert a is not b


# --------------------------------------------------------------------------
# Skips
# --------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["provider", "seed"])
async def test_without_a_provider_or_a_seed_both_entries_skip_with_a_reason(
    engine: Engine, missing: str
) -> None:
    clock = FakeClock(TUE_0700, stop_at=TUE_0700)
    source = TimedSource(clock)
    services = (
        _services(engine, None) if missing == "provider" else _services(engine, source, seed=None)
    )
    job = _direct_job(services, clock)
    assert job.catch_up is not None
    for body in (job.catch_up, job.run):
        outcome = await body()
        assert isinstance(outcome, JobSkipped)
        assert outcome.reason.strip()
        assert not outcome.quiet  # a missing input is said at INFO (rule 8)
    assert source.calls == []


@pytest.mark.asyncio
async def test_a_run_with_nothing_due_is_a_quiet_skip_not_a_success(engine: Engine) -> None:
    clock = FakeClock(TUE_0700, stop_at=TUE_0700)
    source = TimedSource(clock)
    job = _direct_job(_services(engine, source), clock)
    assert job.catch_up is not None
    assert await job.catch_up() is None  # fetched every leader: work done
    outcome = await job.run()
    assert isinstance(outcome, JobSkipped)
    # The body's own INFO summary already said so; the skip record is DEBUG.
    assert outcome.quiet
    assert source.symbols() == list(SEED_LEADERS)


# --------------------------------------------------------------------------
# Through the scheduler: the catch-up, then the 08:45 slot
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_0700_catch_up_fetches_every_leader_and_the_0845_slot_none(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = FakeClock(TUE_0700, stop_at=et(2026, 12, 15, 9, 0), wait_for_threads=True)
    source = TimedSource(clock)
    scheduler = Scheduler([_job(_services(engine, source), clock)], secrets=no_secrets, clock=clock, sleep=clock.sleep)
    caplog.set_level(logging.INFO)

    await run_until_parked(scheduler, clock)

    assert source.symbols() == list(SEED_LEADERS)
    spacing = timedelta(seconds=PACING_SECONDS)
    assert [at for _, at in source.calls] == [TUE_0700 + i * spacing for i in range(len(SEED_LEADERS))]
    catch_up, slot = _summaries(caplog)
    assert getattr(catch_up, "phase") == CONSENSUS_CATCH_UP_PHASE
    assert getattr(catch_up, "fetched") == len(SEED_LEADERS)
    assert getattr(slot, "phase") == CONSENSUS_SLOT_PHASE
    assert getattr(slot, "at") == TUE_0845.isoformat()
    assert (getattr(slot, "due"), getattr(slot, "fetched")) == (0, 0)
    status = scheduler.status()[CONSENSUS_JOB]
    assert (status.runs, status.skips, status.failures) == (1, 1, 0)
    assert status.next_run == et(2026, 12, 16, 8, 45)


@pytest.mark.asyncio
async def test_a_leader_the_catch_up_failed_on_is_fetched_at_0845_labelled_retry(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """The catch-up and the slot share the job's one ``ConsensusFailures`` (S9)."""
    clock = FakeClock(TUE_0700, stop_at=et(2026, 12, 15, 9, 0), wait_for_threads=True)
    source = TimedSource(clock, fail_once={"MSFT"})
    scheduler = Scheduler([_job(_services(engine, source), clock)], secrets=no_secrets, clock=clock, sleep=clock.sleep)
    caplog.set_level(logging.INFO)

    await run_until_parked(scheduler, clock)

    assert source.symbols() == [*SEED_LEADERS, "MSFT"]
    assert source.calls[-1][1] == TUE_0845
    catch_up, slot = _summaries(caplog)
    assert getattr(catch_up, "failed_symbols") == ["MSFT"]
    assert getattr(slot, "phase") == CONSENSUS_SLOT_PHASE
    assert getattr(slot, "retried") == ["MSFT"]
    assert getattr(slot, "never_fetched") == []
    assert getattr(slot, "ok") == 1

    # Rule 8: the scheduler states the catch-up's failure once, with the
    # job's rule and inputs -- host and endpoint, never a body.
    (failed,) = [r for r in caplog.records if getattr(r, "event", None) == "context_job_failed"]
    assert getattr(failed, "job") == CONSENSUS_JOB
    assert getattr(failed, "phase") == "catch_up"
    assert getattr(failed, "rule") == CONSENSUS_RULE
    assert getattr(failed, "inputs") == dict(CONSENSUS_INPUTS)
    assert getattr(failed, "error_type") == "ConsensusRunIncomplete"
    status = scheduler.status()[CONSENSUS_JOB]
    assert (status.failures, status.runs) == (1, 1)


@pytest.mark.asyncio
async def test_the_saturday_apps_catch_up_runs_the_body_at_start(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """Never a no-op and never deferred to 08:45 (S9, clarified after PR #61's review)."""
    start = et(2026, 12, 19, 9, 45)
    clock = FakeClock(start, stop_at=et(2026, 12, 20, 23, 0), wait_for_threads=True)
    source = TimedSource(clock)
    scheduler = Scheduler([_job(_services(engine, source), clock)], secrets=no_secrets, clock=clock, sleep=clock.sleep)
    caplog.set_level(logging.INFO)

    await run_until_parked(scheduler, clock)

    assert source.symbols() == list(SEED_LEADERS)
    assert source.calls[0][1] == start
    (only,) = _summaries(caplog)  # no slot on a weekend
    assert getattr(only, "phase") == CONSENSUS_CATCH_UP_PHASE
    assert scheduler.status()[CONSENSUS_JOB].next_run == et(2026, 12, 21, 8, 45)


@pytest.mark.asyncio
async def test_a_catch_up_overrunning_the_slot_never_runs_beside_it(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """No overlapping runs (pr-reviewer, part a): the scheduler serialises them.

    Started at 08:44:30, the catch-up's requests run past 08:45. The job has
    one task: ``Scheduler._run_job_loop`` awaits ``_run_catch_up`` before it
    asks the schedule for the first slot, and awaits each ``job.run()``
    before it asks for the next; ``woken`` is ``None``, so nothing else
    enters the body. The slot due during the catch-up runs straight after
    it, finds every leader fresh, and asks for none -- so no leader is
    requested twice, and never two requests in flight.
    """
    start = et(2026, 12, 15, 8, 44, 30)
    clock = FakeClock(start, stop_at=et(2026, 12, 15, 9, 0), wait_for_threads=True)
    source = TimedSource(clock, takes=1.0)
    scheduler = Scheduler([_job(_services(engine, source), clock)], secrets=no_secrets, clock=clock, sleep=clock.sleep)
    caplog.set_level(logging.INFO)

    await run_until_parked(scheduler, clock)

    last_catch_up_request = source.calls[-1][1]
    assert last_catch_up_request > TUE_0845  # the catch-up really did overrun the slot
    assert source.most_in_flight == 1
    assert source.symbols() == list(SEED_LEADERS)  # each leader once
    catch_up, slot = _summaries(caplog)
    assert getattr(catch_up, "phase") == CONSENSUS_CATCH_UP_PHASE
    assert getattr(slot, "phase") == CONSENSUS_SLOT_PHASE
    assert datetime.fromisoformat(getattr(slot, "at")) > last_catch_up_request
    assert getattr(slot, "due") == 0


@pytest.mark.asyncio
async def test_a_refusal_is_recorded_with_its_status_and_cleared_by_a_later_success(
    engine: Engine,
) -> None:
    """U9: the consensus job publishes 401/403 refusals on ``services.consensus_refusal``."""

    class RefusingOnce:
        def __init__(self) -> None:
            self.refuse = True

        async def recommendations(self, symbol: str) -> Recommendations:
            if self.refuse:
                raise ConsensusAccessDenied("GET /stock/recommendation: 403", status=403)
            return _ok(symbol)

    clock = FakeClock(TUE_0700, stop_at=TUE_0700)
    source = RefusingOnce()
    refusal = ConsensusRefusal()
    services = ContextServices(
        funds=(),
        session_factory=lambda: Session(engine),
        seed_loader=lambda: SEED,
        finnhub_recommendations=source,  # type: ignore[arg-type]
        consensus_refusal=refusal,
    )
    job = _direct_job(services, clock)
    assert job.catch_up is not None

    with pytest.raises(ConsensusRunIncomplete) as exc_info:
        await job.catch_up()
    assert exc_info.value.summary.refused is True
    assert refusal.current() == (403, TUE_0700)

    source.refuse = False
    assert await job.run() is None
    assert refusal.current() is None
