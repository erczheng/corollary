"""The ``sentiment_audit`` context job (unit 6.4a): its slot, its body, its entry point.

Rule 9's isolation for this job is ``test_scheduler.py``'s
``test_the_shipped_context_jobs_never_move_the_halt_state``, whose window
runs to Saturday 10:00 ET so this job's real body runs there with the rest.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from corollary.api.deps import POSITION_UNDERLYINGS_TTL
from corollary.data.news import audit_runner
from corollary.data.news.audit_runner import ABANDONED_RUN_AFTER
from corollary.data.seeds import SeedError
from corollary.db.models import AuditRun, Base, LabelOutcome
from corollary.db.seed import seed
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine import scheduler
from corollary.engine.scheduler import (
    SENTIMENT_AUDIT_AT,
    SENTIMENT_AUDIT_DAYS,
    SENTIMENT_AUDIT_JOB,
    AtTime,
    ContextServices,
    HeldPositionUnderlyings,
    JobSkipped,
    PositionUnderlyings,
    ScheduledJob,
    SentimentAuditUnavailable,
    context_jobs,
    run_sentiment_audit_now,
)
from corollary.ratelimit import ALPACA_DATA_HOST
from tests.api.news_support import add_audit_run, make_seed
from tests.data.news.test_audit_runner import (
    SATURDAY_10,
    FakeBars,
    TickingClock,
    _five_session_week,
    _the_week,
)

UTC = timezone.utc


@pytest.fixture
def db_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(sqlite_url(tmp_path / "scheduler_audit.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)
        session.commit()
    yield engine
    engine.dispose()


def _services(engine: Engine, bars: object | None, **overrides: object) -> ContextServices:
    fields: dict[str, object] = {
        "funds": (),
        "session_factory": lambda: Session(engine),
        "alpaca": bars,
        "markets": ("AAPL", "MSFT"),
        "seed_loader": make_seed,
    }
    fields.update(overrides)
    return ContextServices(**fields)  # type: ignore[arg-type]


async def _never_sleeps(seconds: float) -> None:
    raise AssertionError(f"the job slept {seconds} s where it must not wait at all")


def _audit_job(
    services: ContextServices,
    clock: Callable[[], datetime] | None = None,
    sleep: Callable[[float], Awaitable[None]] = _never_sleeps,
) -> ScheduledJob:
    jobs = {
        job.name: job
        for job in context_jobs(
            services, clock=clock or TickingClock(SATURDAY_10), sleep=sleep
        )
    }
    return jobs[SENTIMENT_AUDIT_JOB]


def test_the_audit_runs_saturday_at_1000_eastern(db_engine: Engine) -> None:
    job = _audit_job(_services(db_engine, None))
    assert job.schedule == AtTime(SENTIMENT_AUDIT_AT, SENTIMENT_AUDIT_DAYS)
    assert SENTIMENT_AUDIT_AT == time(10, 0)
    assert job.catch_up is not None  # the missed-Saturday catch-up: test_scheduler_audit_catch_up.py
    assert job.inputs["host"] == ALPACA_DATA_HOST
    schedule = job.schedule
    # November (EST): 10:00 ET is 15:00 UTC.
    assert schedule.next_run(datetime(2026, 11, 20, 17, 0, tzinfo=UTC)) == SATURDAY_10
    # At the slot exactly, the next is a week on.
    assert schedule.next_run(SATURDAY_10) == datetime(2026, 11, 28, 15, 0, tzinfo=UTC)
    # July (EDT): 14:00 UTC -- and Friday 3 July 2026 is a market holiday,
    # which moves nothing: the week is the clock.
    assert schedule.next_run(datetime(2026, 7, 2, 12, 0, tzinfo=UTC)) == datetime(
        2026, 7, 4, 14, 0, tzinfo=UTC
    )
    assert schedule.describe().startswith("at 10:00 ET")


def test_the_audit_backfills_verdicts_from_the_daily_refreshs_own_inputs(
    db_engine: Engine,
) -> None:
    """Q24a: the same provider, asset directory and IPO source the refresh reads."""
    alpaca, finnhub = object(), object()
    services = _services(db_engine, alpaca, finnhub=finnhub)
    deps = scheduler.sentiment_audit_deps(services)
    assert deps is not None and deps.backfill is not None
    assert deps.backfill.inputs is alpaca
    assert deps.backfill.ipo_dates is finnhub
    assert services.assets.current() is None
    assert deps.backfill.assets() is None  # nothing fetched yet: the refresh skips, a fault
    also = _audit_job(services).inputs["also"]
    assert "/v2/options/contracts" in also and "/stock/profile2" in also


def test_without_a_market_data_provider_the_audit_skips(db_engine: Engine) -> None:
    services = _services(db_engine, None)
    outcome = asyncio.run(_audit_job(services).run())
    assert isinstance(outcome, JobSkipped) and "SIP minute bars" in outcome.reason
    with pytest.raises(SentimentAuditUnavailable):
        asyncio.run(run_sentiment_audit_now(services, trigger="manual"))
    with Session(db_engine) as session:
        assert session.scalars(select(AuditRun)).all() == []


def test_the_job_runs_scheduled_and_queues_its_notice_on_the_outbox(db_engine: Engine) -> None:
    # Five sessions: one (``_the_week``) is under R3's floor and moves nothing.
    _five_session_week(db_engine)
    services = _services(db_engine, FakeBars())
    clock = TickingClock(SATURDAY_10)
    assert asyncio.run(_audit_job(services, clock).run()) is None

    # The demotion's notice is on the context outbox, for the lifespan to
    # route at emission; the unaudited -> active promotion queued nothing.
    queued = services.notices.drain()
    assert [(n.event, n.severity, n.account) for n in queued] == [
        ("sentiment_demoted", "warning", None)
    ]
    with Session(db_engine) as session:
        runs = [(r.trigger, r.status) for r in session.scalars(select(AuditRun).order_by(AuditRun.id))]
    assert runs == [("scheduled", "succeeded")]

    # The manual entry point (unit 6.4b's POST) records its own trigger.
    result = asyncio.run(run_sentiment_audit_now(services, trigger="manual", clock=clock))
    assert result.transitions == ()
    with Session(db_engine) as session:
        run = session.get(AuditRun, result.run_id)
        assert run is not None and (run.trigger, run.status) == ("manual", "succeeded")


def test_a_run_in_progress_makes_the_scheduled_slot_a_skip(db_engine: Engine) -> None:
    services = _services(db_engine, FakeBars())
    assert audit_runner._RUN_LOCK.acquire(blocking=False)
    try:
        outcome = asyncio.run(_audit_job(services).run())
    finally:
        audit_runner._RUN_LOCK.release()
    assert isinstance(outcome, JobSkipped) and "in progress" in outcome.reason


# --------------------- 2026-11-20: the slot waits out the daily backfill's lock
#
# Owner decision Q25 made the tradeability job's verdict backfill hold the
# audit's run lock. A scheduled run that met it used to skip for the week;
# now it polls, bounded by ``SENTIMENT_AUDIT_LOCK_WAIT``. Another audit run
# holding the lock is still an immediate skip: it grades the same labels.


def _scheduled_runs(engine: Engine) -> list[tuple[str, str]]:
    with Session(engine) as session:
        return [
            (r.trigger, r.status) for r in session.scalars(select(AuditRun).order_by(AuditRun.id))
        ]


def _lock_waits(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if getattr(r, "event", None) == "sentiment_audit_awaiting_run_lock"
    ]


def test_the_lock_wait_constants_fit_inside_the_weekly_audit_scripts_deadline() -> None:
    """``scripts/weekly_audit.py`` waits ``RUN_DEADLINE`` for the run's row: 2 h for
    the run, plus the lock wait, which comes before the run starts.

    Read from the source rather than imported: loading the script runs its
    module-level setup, which its own tests fence with monkeypatching.
    """
    import re
    from pathlib import Path

    assert scheduler.SENTIMENT_AUDIT_LOCK_WAIT == timedelta(minutes=30)
    assert scheduler.SENTIMENT_AUDIT_LOCK_POLL == timedelta(seconds=30)
    script = Path(__file__).resolve().parents[2] / "scripts" / "weekly_audit.py"
    found = re.search(
        r"^RUN_DEADLINE = timedelta\(hours=(\d+)\) \+ SENTIMENT_AUDIT_LOCK_WAIT$",
        script.read_text("utf-8"),
        re.M,
    )
    assert found is not None, "RUN_DEADLINE moved; re-check the lock wait against it"
    # The run keeps its full two hours however long the lock wait ran.
    assert int(found.group(1)) == 2


def test_a_slot_that_meets_the_backfills_lock_waits_and_runs_once_it_frees(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """Held through two polls, freed during the third sleep: the third poll runs."""
    _the_week(db_engine)
    services = _services(db_engine, FakeBars())
    slept: list[float] = []
    held = contextlib.ExitStack()

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 3:
            held.close()  # the backfill finishes its pairs and lets go

    with held:
        assert held.enter_context(audit_runner.try_run_lock("tradeability_cache"))
        with caplog.at_level(logging.INFO, logger="corollary"):
            outcome = asyncio.run(_audit_job(services, sleep=sleep).run())

    assert outcome is None
    assert slept == [30.0, 30.0, 30.0]
    assert _scheduled_runs(db_engine) == [("scheduled", "succeeded")]
    assert len(_lock_waits(caplog)) == 3
    # The first refusal reaches a headless console (uvicorn shows WARNING and
    # up); the polls after it stay at INFO.
    assert [r.levelno for r in _lock_waits(caplog)] == [logging.WARNING, logging.INFO, logging.INFO]
    assert not audit_runner._RUN_LOCK.locked()


def test_a_wait_logs_the_rule_the_holder_the_elapsed_wait_and_the_instant(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 8: every refusal while waiting is a structured line."""
    _the_week(db_engine)
    services = _services(db_engine, FakeBars())
    held = contextlib.ExitStack()
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 2:
            held.close()

    with held:
        assert held.enter_context(audit_runner.try_run_lock("tradeability_cache"))
        with caplog.at_level(logging.INFO, logger="corollary"):
            asyncio.run(_audit_job(services, _frozen, sleep).run())

    first, second = _lock_waits(caplog)
    for record in (first, second):
        assert "Q25" in getattr(record, "rule")
        assert getattr(record, "holder") == "tradeability_cache"
        assert getattr(record, "bound_seconds") == 1800
        assert getattr(record, "poll_seconds") == 30
        assert getattr(record, "at") == SATURDAY_10.isoformat()
    # The first refusal at WARNING so a headless console shows the wait.
    assert first.levelno == logging.WARNING
    assert second.levelno == logging.INFO
    assert getattr(first, "waited_seconds") == 0
    assert getattr(second, "waited_seconds") == 30


def test_a_backfill_that_holds_past_the_bound_makes_the_slot_a_skip_naming_the_wait(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    _the_week(db_engine)
    services = _services(db_engine, FakeBars())
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    with audit_runner.try_run_lock("tradeability_cache") as taken:
        assert taken
        with caplog.at_level(logging.INFO, logger="corollary"):
            outcome = asyncio.run(_audit_job(services, sleep=sleep).run())

    assert isinstance(outcome, JobSkipped)
    assert "tradeability_cache" in outcome.reason
    assert "30 minutes" in outcome.reason
    assert "grades the same labels" not in outcome.reason
    # Sixty sleeps of thirty seconds is the bound; the sixty-first refusal skips.
    assert slept == [30.0] * 60
    assert len(_lock_waits(caplog)) == 60
    assert _scheduled_runs(db_engine) == []


def test_another_audit_run_holding_the_lock_skips_at_once_without_waiting(
    db_engine: Engine,
) -> None:
    """It grades the same labels, so there is nothing to wait for."""
    _the_week(db_engine)
    services = _services(db_engine, FakeBars())
    with audit_runner.try_run_lock(audit_runner.AUDIT_RUN_HOLDER) as taken:
        assert taken
        # ``_never_sleeps`` fails the test on any wait.
        outcome = asyncio.run(_audit_job(services).run())
    assert isinstance(outcome, JobSkipped) and "grades the same labels" in outcome.reason
    assert "minutes" not in outcome.reason
    assert _scheduled_runs(db_engine) == []


@pytest.mark.serial
def test_a_cancel_during_the_lock_wait_ends_the_job_at_once_and_writes_nothing(
    db_engine: Engine,
) -> None:
    """Q26: shutdown's first cancel ends a waiting run inside the grace, not after it."""
    _the_week(db_engine)
    services = _services(db_engine, FakeBars())
    parked = asyncio.Event()

    async def park(seconds: float) -> None:
        parked.set()
        await asyncio.Event().wait()

    async def cancel_while_waiting() -> float:
        job = _audit_job(services, sleep=park)
        task: asyncio.Task[object] = asyncio.create_task(job.run())
        await asyncio.wait_for(parked.wait(), timeout=5)
        loop = asyncio.get_running_loop()
        began = loop.time()
        task.cancel()
        await scheduler.await_cancelled_audit(task, job=SENTIMENT_AUDIT_JOB, grace=5.0)
        assert task.cancelled()
        return loop.time() - began

    with audit_runner.try_run_lock("tradeability_cache") as taken:
        assert taken
        elapsed = asyncio.run(cancel_while_waiting())
    assert elapsed < 1.0
    assert _scheduled_runs(db_engine) == []
    assert not audit_runner._RUN_LOCK.locked()


# ------------------------------------- fix B: a degraded universe never runs


def _held(refreshed: bool, *, at: datetime = SATURDAY_10) -> HeldPositionUnderlyings:
    holder = PositionUnderlyings()
    if refreshed:
        holder.replace({"TSLA"}, at=at)
    return HeldPositionUnderlyings(holder)


def _bad_seed() -> None:
    raise SeedError("SYNTHETIC malformed seed")


def _no_seed() -> None:
    return None


async def _positions_fail() -> frozenset[str]:
    raise RuntimeError("SYNTHETIC broker read failed")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"position_underlyings": _held(refreshed=False)}, "have not been read since start-up"),
        ({"position_underlyings": _positions_fail}, "position underlyings could not be read"),
        ({"seed_loader": _bad_seed}, "SPDR seed did not parse"),
        ({"seed_loader": _no_seed}, "SPDR seed has never been built"),
    ],
    ids=["positions_never_read", "positions_error", "seed_error", "seed_missing"],
)
def test_a_degraded_watch_universe_skips_and_writes_no_run(
    db_engine: Engine, overrides: dict[str, object], reason: str
) -> None:
    _the_week(db_engine)
    services = _services(db_engine, FakeBars(), **overrides)
    bars = services.alpaca
    assert isinstance(bars, FakeBars)

    outcome = asyncio.run(_audit_job(services).run())
    assert isinstance(outcome, JobSkipped) and reason in outcome.reason
    assert "SYNTHETIC" not in outcome.reason

    with pytest.raises(SentimentAuditUnavailable, match=reason):
        asyncio.run(run_sentiment_audit_now(services, trigger="manual"))
    with Session(db_engine) as session:
        assert session.scalars(select(AuditRun)).all() == []
        assert session.scalars(select(LabelOutcome)).all() == []
    assert bars.calls == []


def test_a_refreshed_holder_runs(db_engine: Engine) -> None:
    _the_week(db_engine)
    services = _services(db_engine, FakeBars(), position_underlyings=_held(refreshed=True))
    assert asyncio.run(_audit_job(services).run()) is None
    with Session(db_engine) as session:
        runs = [(r.trigger, r.status) for r in session.scalars(select(AuditRun))]
    assert runs == [("scheduled", "succeeded")]


# ------------------------------- follow-up F3: stale positions stop the run too


def _frozen() -> datetime:
    """Every reading the same instant -- the runner bumps ``finished_at`` itself."""
    return SATURDAY_10


def test_the_staleness_bound_is_three_of_the_refreshers_intervals() -> None:
    """The scheduler may not import ``corollary.api`` (the context jobs' import
    scan), so it mirrors the refresher's interval; this pins the mirror."""
    assert scheduler._SENTIMENT_AUDIT_POSITIONS_REFRESH == POSITION_UNDERLYINGS_TTL
    assert scheduler._SENTIMENT_AUDIT_POSITIONS_STALE_AFTER == 3 * POSITION_UNDERLYINGS_TTL


def test_positions_exactly_at_the_staleness_bound_still_run(db_engine: Engine) -> None:
    _the_week(db_engine)
    as_of = SATURDAY_10 - 3 * POSITION_UNDERLYINGS_TTL
    services = _services(db_engine, FakeBars(), position_underlyings=_held(True, at=as_of))
    assert asyncio.run(_audit_job(services, _frozen).run()) is None
    with Session(db_engine) as session:
        runs = [(r.trigger, r.status) for r in session.scalars(select(AuditRun))]
    assert runs == [("scheduled", "succeeded")]


def test_positions_past_the_staleness_bound_skip_and_write_no_run(db_engine: Engine) -> None:
    """A holder whose refresher has failed since Tuesday would classify
    Saturday's labels against Tuesday's positions, permanently."""
    _the_week(db_engine)
    as_of = SATURDAY_10 - 3 * POSITION_UNDERLYINGS_TTL - timedelta(microseconds=1)
    services = _services(db_engine, FakeBars(), position_underlyings=_held(True, at=as_of))
    bars = services.alpaca
    assert isinstance(bars, FakeBars)
    reason = "the paper positions were last read more than"

    outcome = asyncio.run(_audit_job(services, _frozen).run())
    assert isinstance(outcome, JobSkipped) and reason in outcome.reason
    with pytest.raises(SentimentAuditUnavailable, match=reason):
        asyncio.run(run_sentiment_audit_now(services, trigger="manual", clock=_frozen))
    with Session(db_engine) as session:
        assert session.scalars(select(AuditRun)).all() == []
        assert session.scalars(select(LabelOutcome)).all() == []
    assert bars.calls == []


# ------------------------------ unit 6.4b fix: on_opened, and one job name


def test_run_now_threads_on_opened_and_calls_it_with_the_run_id(db_engine: Engine) -> None:
    _the_week(db_engine)
    services = _services(db_engine, FakeBars())
    seen: list[tuple[int, str]] = []

    def on_opened(run_id: int) -> None:
        with Session(db_engine) as session:
            row = session.get(AuditRun, run_id)
            assert row is not None
            seen.append((run_id, row.status))

    result = asyncio.run(
        run_sentiment_audit_now(
            services, trigger="manual", clock=TickingClock(SATURDAY_10), on_opened=on_opened
        )
    )
    assert seen == [(result.run_id, "running")]


def test_run_now_never_calls_on_opened_for_a_run_that_never_opened(db_engine: Engine) -> None:
    seen: list[int] = []
    # No provider: refused before the runner.
    with pytest.raises(SentimentAuditUnavailable):
        asyncio.run(
            run_sentiment_audit_now(
                _services(db_engine, None), trigger="manual", on_opened=seen.append
            )
        )
    # A degraded universe: refused before any row.
    degraded = _services(db_engine, FakeBars(), seed_loader=_no_seed)
    with pytest.raises(SentimentAuditUnavailable):
        asyncio.run(run_sentiment_audit_now(degraded, trigger="manual", on_opened=seen.append))
    assert seen == []


def test_the_sentiment_audit_job_name_is_one_shipped_constant(db_engine: Engine) -> None:
    """The route serves this job's next slot by name; a rename here must reach it."""
    from corollary.api.routes import sentiment as sentiment_routes

    names = [job.name for job in context_jobs(_services(db_engine, None))]
    assert names.count(SENTIMENT_AUDIT_JOB) == 1
    assert sentiment_routes.SENTIMENT_AUDIT_JOB is SENTIMENT_AUDIT_JOB
    # ``is`` alone proves little -- CPython interns identifier-like literals --
    # so the route must hold no copy of the name of its own.
    import inspect
    import re

    source = inspect.getsource(sentiment_routes)
    assert not re.search(rf"[\"']{SENTIMENT_AUDIT_JOB}[\"']", source)


# ----- 2026-12-09: a run that already covers the slot makes the slot a skip ----
#
# ``Scheduler._run_job`` asks for the first slot from the instant *before* the
# start-up catch-up, so a catch-up audit still running at Saturday 10:00 ET is
# followed by the slot. Without the guard that slot ran a second full audit.
# "Covers the slot" is ``audit_run_covers_slot``, the one definition the
# catch-up, the slot and ``scripts/weekly_audit.py`` share.


class _OverrunningBars(FakeBars):
    """Bars whose first request moves the clock to ``until``: a run that overruns."""

    def __init__(self, clock: TickingClock, until: datetime) -> None:
        super().__init__()
        self.clock = clock
        self.until = until

    async def stock_bars(self, symbols, **kwargs):  # type: ignore[no-untyped-def, override]
        if self.clock.now < self.until:
            self.clock.now = self.until
        return await super().stock_bars(symbols, **kwargs)


def _covered_skips(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records if getattr(r, "event", None) == "sentiment_audit_slot_covered"
    ]


def test_a_catch_up_audit_overrunning_the_slot_means_one_audit_and_a_stated_skip(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="corollary.engine.scheduler")
    _the_week(db_engine)
    # Started 09:00 ET: the 10:00 slot is an hour off, so the catch-up runs
    # last week's audit, and that run is still going at 10:05 ET.
    clock = TickingClock(SATURDAY_10 - timedelta(hours=1))
    bars = _OverrunningBars(clock, SATURDAY_10 + timedelta(minutes=5))
    job = _audit_job(_services(db_engine, bars), clock)
    assert job.catch_up is not None
    assert asyncio.run(job.catch_up()) is None
    assert _scheduled_runs(db_engine) == [("scheduled", "succeeded")]
    calls = len(bars.calls)

    # The slot, run straight after (as _run_job's first_ask makes it).
    outcome = asyncio.run(job.run())
    assert isinstance(outcome, JobSkipped)
    assert "covers" in outcome.reason
    assert SATURDAY_10.isoformat() in outcome.reason
    assert _scheduled_runs(db_engine) == [("scheduled", "succeeded")]
    assert len(bars.calls) == calls
    (record,) = _covered_skips(caplog)
    assert record.slot == SATURDAY_10.isoformat()  # type: ignore[attr-defined]
    assert record.reason == outcome.reason  # type: ignore[attr-defined]
    assert record.rule  # type: ignore[attr-defined]
    assert record.at  # type: ignore[attr-defined]


def test_a_run_still_going_at_the_slot_makes_the_slot_a_skip(db_engine: Engine) -> None:
    add_audit_run(
        db_engine,
        started_at=SATURDAY_10 - timedelta(minutes=20),
        finished_at=None,
        status="running",
    )
    outcome = asyncio.run(_audit_job(_services(db_engine, FakeBars())).run())
    assert isinstance(outcome, JobSkipped) and "covers" in outcome.reason
    assert len(_scheduled_runs(db_engine)) == 1


def test_a_normal_saturday_after_last_weeks_run_still_runs(db_engine: Engine) -> None:
    _the_week(db_engine)
    last_week = SATURDAY_10 - timedelta(days=7)
    add_audit_run(
        db_engine,
        started_at=last_week,
        finished_at=last_week + timedelta(minutes=4),
        status="succeeded",
    )
    assert asyncio.run(_audit_job(_services(db_engine, FakeBars())).run()) is None
    assert _scheduled_runs(db_engine) == [("scheduled", "succeeded"), ("scheduled", "succeeded")]


def test_a_voided_run_that_would_cover_the_slot_does_not_count(db_engine: Engine) -> None:
    _the_week(db_engine)
    add_audit_run(
        db_engine,
        started_at=SATURDAY_10 - timedelta(minutes=20),
        finished_at=SATURDAY_10 + timedelta(minutes=5),
        status="succeeded",
        voided_at=SATURDAY_10 + timedelta(minutes=30),
        void_reason="synthetic void",
    )
    clock = TickingClock(SATURDAY_10 + timedelta(hours=1))
    assert asyncio.run(_audit_job(_services(db_engine, FakeBars()), clock).run()) is None
    assert len(_scheduled_runs(db_engine)) == 2


_COVER_SLOT = SATURDAY_10
_COVER_NOW = SATURDAY_10 + timedelta(minutes=30)


@pytest.mark.parametrize(
    ("status", "started", "finished", "now", "covers"),
    [
        # Started at the slot exactly, or after it: the slot's.
        ("succeeded", _COVER_SLOT, _COVER_SLOT + timedelta(minutes=3), _COVER_NOW, True),
        ("failed", _COVER_SLOT + timedelta(minutes=1), _COVER_SLOT + timedelta(minutes=2),
         _COVER_NOW, True),
        # Running at the slot: started before it, finished at it exactly...
        ("succeeded", _COVER_SLOT - timedelta(minutes=20), _COVER_SLOT, _COVER_NOW, True),
        # ...but not one that finished a microsecond before it.
        ("succeeded", _COVER_SLOT - timedelta(minutes=20),
         _COVER_SLOT - timedelta(microseconds=1), _COVER_NOW, False),
        # Still running, live on the runner's terms, at the bound exactly.
        ("running", _COVER_NOW - ABANDONED_RUN_AFTER, None, _COVER_NOW, True),
        ("running", _COVER_NOW - ABANDONED_RUN_AFTER - timedelta(microseconds=1), None,
         _COVER_NOW, False),
        # A live run before the slot has not covered a slot still ahead.
        ("running", _COVER_SLOT - timedelta(minutes=20), None,
         _COVER_SLOT - timedelta(minutes=5), False),
        # A row that was already a dead process's at the slot, closed later
        # by the runner as ``failed`` with a later ``finished_at``: not a run.
        ("failed", _COVER_SLOT - ABANDONED_RUN_AFTER - timedelta(seconds=1),
         _COVER_SLOT + timedelta(minutes=1), _COVER_NOW, False),
        # A pre-slot run covers the slot only if it succeeded (owner decision,
        # 2026-12-09). One that died at 09:05 and was closed ``failed`` by an
        # 11:05 run (``detail.abandoned``, ``finished_at`` its closer's start)
        # never ran at the slot.
        ("failed", _COVER_SLOT - timedelta(minutes=55),
         _COVER_SLOT + timedelta(minutes=65), _COVER_NOW, False),
        # Within the bound, and closed late: still a failure, so not covering.
        ("failed", _COVER_SLOT - ABANDONED_RUN_AFTER, _COVER_SLOT + timedelta(minutes=1),
         _COVER_NOW, False),
        # A catch-up audit that ran past 10:00 and failed at 10:03: the slot
        # runs its own audit.
        ("failed", _COVER_SLOT - timedelta(hours=1), _COVER_SLOT + timedelta(minutes=3),
         _COVER_NOW, False),
        # The same overrun, succeeded: covering.
        ("succeeded", _COVER_SLOT - timedelta(hours=1), _COVER_SLOT + timedelta(minutes=3),
         _COVER_NOW, True),
        # Started after the slot and still marked running past the bound: a
        # dead process's, as before the change.
        ("running", _COVER_SLOT + timedelta(minutes=1), None,
         _COVER_SLOT + timedelta(minutes=1) + ABANDONED_RUN_AFTER + timedelta(seconds=1),
         False),
        # Last week's.
        ("succeeded", _COVER_SLOT - timedelta(days=7),
         _COVER_SLOT - timedelta(days=7) + timedelta(minutes=4), _COVER_NOW, False),
    ],
    ids=[
        "at_the_slot", "after_it", "finished_at_the_slot", "finished_just_before",
        "running_at_the_bound", "running_abandoned", "running_slot_ahead",
        "dead_at_the_slot", "abandoned_closed_late", "failed_at_the_slot_bound",
        "failed_overran", "succeeded_overran", "after_it_running_abandoned", "last_week",
    ],
)
def test_the_one_definition_of_a_run_that_covers_the_slot(
    status: str, started: datetime, finished: datetime | None, now: datetime, covers: bool
) -> None:
    assert (
        scheduler.audit_run_covers_slot(
            status=status, started_at=started, finished_at=finished, slot=_COVER_SLOT, now=now
        )
        is covers
    )


@pytest.mark.parametrize(
    ("status", "started", "finished", "covers"),
    [
        ("succeeded", _COVER_SLOT - timedelta(hours=1), _COVER_SLOT + timedelta(minutes=3), True),
        ("failed", _COVER_SLOT - timedelta(hours=1), _COVER_SLOT + timedelta(minutes=3), False),
        ("failed", _COVER_SLOT - timedelta(minutes=55), _COVER_SLOT + timedelta(minutes=65),
         False),
        ("failed", _COVER_SLOT + timedelta(minutes=1), _COVER_SLOT + timedelta(minutes=2), True),
    ],
    ids=["succeeded_overran", "failed_overran", "abandoned_closed_late", "failed_after_it"],
)
@pytest.mark.parametrize("voided", [False, True], ids=["standing", "voided"])
def test_the_slots_reader_applies_the_definition_and_never_counts_a_voided_run(
    db_engine: Engine,
    status: str,
    started: datetime,
    finished: datetime,
    covers: bool,
    voided: bool,
) -> None:
    """The boundary table, read from rows: what the catch-up and the slot see.
    A voided run is not covering, whatever it would otherwise be (R4)."""
    add_audit_run(
        db_engine,
        started_at=started,
        finished_at=finished,
        status=status,
        voided_at=finished + timedelta(minutes=1) if voided else None,
        void_reason="synthetic void" if voided else None,
    )
    runs = scheduler._audit_runs_since_blocking(
        lambda: Session(db_engine), _COVER_SLOT, _COVER_NOW
    )
    assert runs.ran is (covers and not voided)


def test_a_catch_up_audit_that_overran_the_slot_and_failed_lets_the_slot_run(
    db_engine: Engine,
) -> None:
    """Started 09:00, failed at 10:03: the slot runs its own audit (R4)."""
    _the_week(db_engine)
    add_audit_run(
        db_engine,
        started_at=SATURDAY_10 - timedelta(hours=1),
        finished_at=SATURDAY_10 + timedelta(minutes=3),
        status="failed",
    )
    clock = TickingClock(SATURDAY_10 + timedelta(minutes=4))
    assert asyncio.run(_audit_job(_services(db_engine, FakeBars()), clock).run()) is None
    assert _scheduled_runs(db_engine) == [("scheduled", "failed"), ("scheduled", "succeeded")]


def test_a_covered_slot_says_its_skip_once_at_info(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """The body's rule-tagged record is the INFO one; the scheduler's own skip
    record is quiet, so the skip is not said twice."""
    add_audit_run(
        db_engine,
        started_at=SATURDAY_10 - timedelta(minutes=20),
        finished_at=None,
        status="running",
    )
    outcome = asyncio.run(_audit_job(_services(db_engine, FakeBars())).run())
    assert isinstance(outcome, JobSkipped)
    assert outcome.quiet is True
