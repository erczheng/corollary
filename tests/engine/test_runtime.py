"""The dead-man's switch: it halts, it records, and it never resumes itself.

CLAUDE.md rule 9 is the one item in Phase 2 that cannot be retrofitted, so
this file is written the way the risk suite is: every condition proves it
fires, **and** proves it stays quiet at the boundary below it.

Nothing here sleeps and nothing here opens a socket. The clock is injected and
the connection state is recorded by hand, because a test that waits ninety
seconds is a test that gets marked slow and then gets skipped.
"""

# --------------------------------------------------------------------------
# Why some of these carry ``@pytest.mark.risk`` and some do not
# --------------------------------------------------------------------------
#
# ``uv run python -m pytest -m risk`` is the gate CLAUDE.md makes mandatory
# before any engine change, so what it selects has to mean something. The
# marker means **this test protects a money-safety rule**.
#
# A test here is tagged when its failure would mean the engine did something
# unsafe with money at stake: it did not halt when rule 9 says halt, it
# halted when nothing was wrong (the boundary below the timeout -- a false
# halt stops the book trading, which is a cost of its own), it resumed
# itself, it lost the record of the halt, or the human never heard about
# one. That last clause is why the storm cases are tagged: a critical alert
# repeated every five seconds until somebody pulls the plug informs nobody.
#
# A test here is left bare when the engine's *behaviour* is the same either
# way and only its reporting differs:
#
#   * the three ``_log_ongoing`` level tests -- DEBUG or WARNING, the engine
#     is halted and stays halted in both, and the halt's own record is
#     pinned by a tagged test;
#   * ``test_a_halt_does_not_route_to_a_channel_that_is_switched_off`` --
#     the failure direction is one alert too many on a channel the human
#     muted, and *that* a halt notifies at all is tagged;
#   * the whole stream-budget section, plan parsing included -- dropping a
#     symbol silently is a real defect, but the cap is a plan limit rather
#     than a hard rule, and a section that has to be right is not the same
#     set as a section that has to be right *before touching the engine*.
#     ``tests/engine/test_stream.py`` is bare for the same reason;
#   * ``test_closing_a_runtime_that_never_supervised_is_fine`` -- lifecycle
#     hygiene; it asserts nothing about halting.
#
# Adding a test to this file: tag it if breaking it could cost money, leave
# it bare if breaking it could only cost clarity. A marker applied by vibe
# stops meaning anything.

import asyncio
import logging
import re
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from corollary.db.models import (
    ENGINE_STATE_ID,
    NOTIFICATION_CHANNELS,
    Base,
    EngineState,
    NotificationRoute,
)
from corollary.db.seed import seed
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine.runtime import (
    HALT_EVENT,
    MAX_MARKETS_VISIBLE_SYMBOLS,
    PAID_OPTION_STREAM_QUOTE_CAP,
    REPAIR_MAX_ATTEMPTS,
    UNLIMITED_STREAM_SYMBOL_CAP,
    WATCHDOG_INTERVAL_SECONDS,
    WATCHDOG_TIMEOUT_SECONDS,
    EngineRuntime,
    HaltDecision,
    HaltRule,
    LoggingNotifier,
    MarketsVisibleStatus,
    Notification,
    StreamBudget,
    StreamPlans,
    Watchdog,
    data_plan,
    stream_budget_for_plan,
)
from corollary.engine.stream import (
    EQUITY_STREAM_SYMBOL_CAP,
    OPTION_STREAM_QUOTE_CAP,
    SubscriptionPriority,
    contract_unit,
    underlying_unit,
)

T0 = datetime(2026, 9, 13, 13, 30, 0, tzinfo=timezone.utc)


# --------------------------------------------------------------------------
# Doubles
# --------------------------------------------------------------------------


class Clock:
    """A hand-wound UTC clock. The only clock any test in this file reads."""

    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> datetime:
        self.now = self.now + timedelta(seconds=seconds)
        return self.now


class SpyNotifier:
    def __init__(self) -> None:
        self.sent: list[Notification] = []

    def emit(self, notification: Notification) -> None:
        self.sent.append(notification)


class ReadOnlySession(Session):
    """Reads fine and refuses every write -- a read-only disk, or a full one."""

    def commit(self) -> None:
        raise OperationalError(
            "UPDATE engine_state SET halted=?",
            None,
            Exception("attempt to write a readonly database"),
        )


class FlakyWrites:
    """A session factory whose commits fail until the database is mended.

    :class:`ReadOnlySession` models a database that never recovers. This one
    models the ordinary case on this stack: a write refused *once*, for
    example ``database is locked`` past the busy timeout set in
    ``db/session.py``.

    Flipping :attr:`writable` is the database coming back, and what happens
    after it is what
    ``test_a_persist_that_failed_then_recovered_re_arms_the_switch`` is about.
    """

    def __init__(self, engine: Engine, *, writable: bool = False) -> None:
        self._engine = engine
        self.writable = writable

    def __call__(self) -> Session:
        if self.writable:
            return Session(self._engine)
        return ReadOnlySession(self._engine)


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def db_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(sqlite_url(tmp_path / "runtime.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)
        session.commit()
    yield engine
    engine.dispose()


@pytest.fixture
def unmigrated_engine(tmp_path: Path) -> Iterator[Engine]:
    """A database file with no tables -- ``alembic upgrade head`` unrun."""
    engine = create_db_engine(sqlite_url(tmp_path / "unmigrated.db"))
    yield engine
    engine.dispose()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def notifier() -> SpyNotifier:
    return SpyNotifier()


@pytest.fixture
def runtime(db_engine: Engine, clock: Clock, notifier: SpyNotifier) -> EngineRuntime:
    return EngineRuntime(
        session_factory=lambda: Session(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )


def read_state(engine: Engine) -> EngineState:
    with Session(engine) as session:
        state = session.get(EngineState, ENGINE_STATE_ID)
        assert state is not None
        session.expunge(state)
        return state


def resume_engine(engine: Engine) -> None:
    """End the halt the way a human does -- through the route that does it.

    Deliberately not a hand-written UPDATE. What these tests exercise is the
    runtime's view of a halt that *somebody else's* code path ended, so it has
    to be that code path: ``api/routes/engine.py:_clear_halt``, reached the
    only way anything reaches it.
    """
    from fastapi import BackgroundTasks

    from corollary.api.routes.engine import resume

    with Session(engine) as session:
        resume(session, _route_request(), BackgroundTasks())


def _route_request() -> Any:
    """A request whose app has no runtime: the route's notice is never sent.

    The route schedules its bell/Discord notice as a background task, and a
    bare ``BackgroundTasks()`` is never run -- which is right here, because
    these tests are about the runtime's view of the row, not the notice.
    """
    from types import SimpleNamespace

    from starlette.requests import Request

    app = SimpleNamespace(state=SimpleNamespace(engine_runtime=None))
    return Request({"type": "http", "app": app})


def halt_engine(engine: Engine, reason: str) -> None:
    """Halt the way a *human* does, through the route a human reaches.

    The reason is free prose, not a :class:`HaltRule`.
    """
    from fastapi import BackgroundTasks

    from corollary.api.routes.engine import halt
    from corollary.api.schemas import HaltRequest

    with Session(engine) as session:
        halt(HaltRequest(reason=reason), session, _route_request(), BackgroundTasks())


# --------------------------------------------------------------------------
# The watchdog, in isolation: the timeout and its boundary
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_a_watchdog_with_no_connection_yet_does_not_halt() -> None:
    """Unarmed until something connects. A cold start is already halted."""
    watchdog = Watchdog(started_at=T0)
    assert watchdog.evaluate(T0 + timedelta(seconds=600)) is None


@pytest.mark.risk
def test_eighty_nine_seconds_without_a_message_does_not_halt() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    assert watchdog.evaluate(T0 + timedelta(seconds=89)) is None


@pytest.mark.risk
def test_ninety_seconds_without_a_message_halts() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    decision = watchdog.evaluate(T0 + timedelta(seconds=90))
    assert decision is not None
    assert decision.rule is HaltRule.CONNECTION_STALE
    assert decision.at == T0 + timedelta(seconds=90)


@pytest.mark.risk
def test_ninety_seconds_without_a_successful_poll_halts() -> None:
    """A poll is liveness too -- the spec says *message or successful poll*."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_poll(T0)
    assert watchdog.evaluate(T0 + timedelta(seconds=89)) is None
    decision = watchdog.evaluate(T0 + timedelta(seconds=90))
    assert decision is not None
    assert decision.rule is HaltRule.CONNECTION_STALE


@pytest.mark.risk
def test_a_stream_close_halts_immediately() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    watchdog.record_stream_closed(T0 + timedelta(seconds=1), detail="1006 abnormal")
    decision = watchdog.evaluate(T0 + timedelta(seconds=1))
    assert decision is not None
    assert decision.rule is HaltRule.STREAM_CLOSED
    assert "1006 abnormal" in decision.reason


@pytest.mark.risk
def test_the_watchdog_keeps_reporting_an_ongoing_fault() -> None:
    """Suppression belongs to the runtime, which reads ``engine_state.halted``."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    for seconds in (90, 91, 300):
        decision = watchdog.evaluate(T0 + timedelta(seconds=seconds))
        assert decision is not None, seconds
        assert decision.rule is HaltRule.CONNECTION_STALE


@pytest.mark.risk
def test_activity_ends_the_connection_fault() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    assert watchdog.evaluate(T0 + timedelta(seconds=90)) is not None
    watchdog.record_message(T0 + timedelta(seconds=100))
    assert watchdog.evaluate(T0 + timedelta(seconds=150)) is None
    assert watchdog.evaluate(T0 + timedelta(seconds=190)) is not None


@pytest.mark.risk
def test_a_poll_does_not_end_a_stream_close() -> None:
    """The socket is still shut. Only reopening it says otherwise."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    watchdog.record_stream_closed(T0, detail="1006")
    decision = watchdog.evaluate(T0)
    assert decision is not None
    watchdog.record_announced(decision)

    watchdog.record_poll(T0 + timedelta(seconds=5))
    still_shut = watchdog.evaluate(T0 + timedelta(seconds=5))
    assert still_shut is not None
    assert still_shut.rule is HaltRule.STREAM_CLOSED

    watchdog.record_stream_open(T0 + timedelta(seconds=10))
    assert watchdog.evaluate(T0 + timedelta(seconds=10)) is None
    watchdog.record_stream_closed(T0 + timedelta(seconds=20), detail="1006 again")
    assert watchdog.evaluate(T0 + timedelta(seconds=20)) is not None


@pytest.mark.risk
def test_a_close_nobody_was_told_of_survives_the_reopen() -> None:
    """The close-to-reopen window is shorter than the supervisor period.

    A reconnect takes about 1s and the tick is 5s, so a close stays pending
    until somebody is told.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    watchdog.record_stream_closed(T0 + timedelta(seconds=1), detail="1006 abnormal")
    watchdog.record_stream_open(T0 + timedelta(seconds=2))

    decision = watchdog.evaluate(T0 + timedelta(seconds=5))
    assert decision is not None
    assert decision.rule is HaltRule.STREAM_CLOSED
    assert "1006 abnormal" in decision.reason
    assert decision.inputs["reconnected"] is True


@pytest.mark.risk
def test_a_close_that_was_told_and_has_reopened_is_not_reported_again() -> None:
    """One close, one halt. Seeing it is not enough: a halt may be hiding it."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    watchdog.record_stream_closed(T0 + timedelta(seconds=1), detail="1006")
    watchdog.record_stream_open(T0 + timedelta(seconds=2))
    assert watchdog.evaluate(T0 + timedelta(seconds=5)) is not None
    decision = watchdog.evaluate(T0 + timedelta(seconds=10))
    assert decision is not None

    watchdog.record_announced(decision)
    assert watchdog.evaluate(T0 + timedelta(seconds=15)) is None


@pytest.mark.risk
def test_a_second_close_between_two_ticks_is_the_one_reported() -> None:
    """A flapping feed can close, reopen and close again inside one tick.

    The latest close is the condition that matters.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    watchdog.record_stream_closed(T0 + timedelta(seconds=1), detail="1006 first")
    watchdog.record_stream_open(T0 + timedelta(seconds=2))
    watchdog.record_stream_closed(T0 + timedelta(seconds=3), detail="1006 second")

    decision = watchdog.evaluate(T0 + timedelta(seconds=5))
    assert decision is not None
    assert "1006 second" in decision.reason
    assert decision.inputs["reconnected"] is False
    # Still shut, so it keeps being reported -- there is no latch here.
    assert watchdog.evaluate(T0 + timedelta(seconds=10)) is not None


@pytest.mark.risk
def test_a_naive_datetime_is_refused() -> None:
    watchdog = Watchdog(started_at=T0)
    with pytest.raises(ValueError, match="timezone-aware"):
        watchdog.record_message(datetime(2026, 9, 13, 13, 30, 0))


# --------------------------------------------------------------------------
# The second condition, which is inert because it has no producer
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_the_heartbeat_condition_is_inert_by_default() -> None:
    """No producer until ``RiskManager`` grows a body, so it is not armed.

    Armed by default it would halt every engine ninety seconds after boot for
    a heartbeat nothing in the codebase sends.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0 + timedelta(seconds=300))
    assert watchdog.evaluate(T0 + timedelta(seconds=300)) is None


@pytest.mark.risk
def test_the_heartbeat_condition_halts_when_it_is_armed() -> None:
    watchdog = Watchdog(started_at=T0, heartbeat_armed=True)
    watchdog.record_message(T0 + timedelta(seconds=89))
    decision = watchdog.evaluate(T0 + timedelta(seconds=90))
    assert decision is not None
    assert decision.rule is HaltRule.HEARTBEAT_STALE


@pytest.mark.risk
def test_an_armed_heartbeat_does_not_halt_at_eighty_nine_seconds() -> None:
    watchdog = Watchdog(started_at=T0, heartbeat_armed=True)
    watchdog.record_message(T0 + timedelta(seconds=89))
    assert watchdog.evaluate(T0 + timedelta(seconds=89)) is None


@pytest.mark.risk
def test_a_heartbeat_refreshes_its_own_clock() -> None:
    watchdog = Watchdog(started_at=T0, heartbeat_armed=True)
    watchdog.record_heartbeat(T0 + timedelta(seconds=60))
    watchdog.record_message(T0 + timedelta(seconds=140))
    assert watchdog.evaluate(T0 + timedelta(seconds=140)) is None
    assert watchdog.evaluate(T0 + timedelta(seconds=151)) is not None


# --------------------------------------------------------------------------
# Cold start, t0, and the halt that outlives a restart
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_cold_start_comes_up_halted(runtime: EngineRuntime, db_engine: Engine) -> None:
    runtime.start()
    assert read_state(db_engine).halted is True


@pytest.mark.risk
def test_t0_is_written_on_the_first_start(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock
) -> None:
    runtime.start()
    assert read_state(db_engine).t0 == clock.now


@pytest.mark.risk
def test_t0_is_not_overwritten_on_a_second_start(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock
) -> None:
    runtime.start()
    first = read_state(db_engine).t0
    clock.advance(3600)
    runtime.start()
    assert read_state(db_engine).t0 == first


@pytest.mark.risk
def test_starting_never_clears_a_halt(
    runtime: EngineRuntime, db_engine: Engine
) -> None:
    """A restart is not a resume -- ``uvicorn --reload`` must not un-halt."""
    runtime.start()
    runtime.record_message()
    runtime.record_stream_closed(detail="1006")
    runtime.check_watchdog()
    assert read_state(db_engine).halted is True

    runtime.start()
    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_reason is not None


@pytest.mark.risk
def test_the_opening_snapshot_does_not_clear_the_halt(
    runtime: EngineRuntime, db_engine: Engine
) -> None:
    """Rule 9: only ``POST /api/engine/resume`` ends a halt."""
    runtime.start()
    runtime.record_opening_snapshot()
    assert read_state(db_engine).halted is True
    assert runtime.opening_snapshot_ok is True


@pytest.mark.risk
def test_reconnecting_leaves_the_engine_halted(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier
) -> None:
    """**The test that cannot be retrofitted.**

    Reconnecting into an unverified position state is how a bot doubles a
    position it already holds, so the socket comes back and the halt does not.
    """
    runtime.start()
    runtime.record_message()
    runtime.record_stream_closed(detail="1006 abnormal closure")
    assert runtime.check_watchdog() is not None
    assert read_state(db_engine).halted is True

    runtime.record_stream_open()
    runtime.record_message()
    runtime.record_poll()
    runtime.record_opening_snapshot()

    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_reason is not None
    assert len(notifier.sent) == 1


@pytest.mark.risk
def test_resuming_while_the_stream_is_still_closed_re_halts(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """A resume into an ongoing fault is re-halted on the next tick.

    The fault outlived the resume: the socket never reopened.
    """
    runtime.start()
    runtime.record_message()
    runtime.record_stream_closed(detail="1006 abnormal closure")
    assert runtime.check_watchdog() is not None
    assert read_state(db_engine).halted is True
    assert len(notifier.sent) == 1

    resume_engine(db_engine)
    assert read_state(db_engine).halted is False

    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    again = runtime.check_watchdog()
    assert again is not None
    assert again.rule is HaltRule.STREAM_CLOSED

    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_at == clock.now
    assert len(notifier.sent) == 2


def end_session(runtime: EngineRuntime, socket: str) -> None:
    """What ``SocketSupervisor._stop`` tells the runtime at the bell."""
    runtime.stop_expecting_feed(socket=socket)
    runtime.release_socket(socket=socket)
    runtime.stop_expecting_feed()


@pytest.mark.risk
def test_a_close_hidden_by_a_manual_halt_still_halts_once_after_the_bell(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """The order stream drops while the owner's own halt is in force.

    That halt says nothing about the stream, so nobody has been told of it.
    The bell must not discard it: the resume is what finally halts for it, and
    that halt is the last.
    """
    runtime.start()
    halt_engine(db_engine, "adjusting limits")
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    assert runtime.check_watchdog() is None
    assert notifier.sent == []

    end_session(runtime, "trade_updates")
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    halted = runtime.check_watchdog()
    assert halted is not None
    assert halted.rule is HaltRule.STREAM_CLOSED
    assert halted.inputs["socket"] == "trade_updates"
    assert len(notifier.sent) == 1

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False


@pytest.mark.risk
def test_a_failed_reconnect_before_the_bell_is_not_a_second_lost_connection(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """Every failed attempt records a close, and the engine halted for the first."""
    runtime.start()
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    assert runtime.check_watchdog() is not None
    clock.advance(1)
    runtime.record_stream_closed(socket="trade_updates", detail="connect refused")

    end_session(runtime, "trade_updates")
    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)

    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False
    assert len(notifier.sent) == 1


@pytest.mark.risk
def test_a_drop_after_a_reconnect_is_a_new_lost_connection(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """Halted for the first drop, back up, then down again as the bell goes."""
    runtime.start()
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    assert runtime.check_watchdog() is not None
    clock.advance(1)
    runtime.record_stream_closed(socket="trade_updates", detail="connect refused")
    runtime.record_stream_open(socket="trade_updates")
    clock.advance(1)
    runtime.record_stream_closed(socket="trade_updates", detail="1006 again")

    end_session(runtime, "trade_updates")
    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)

    halted = runtime.check_watchdog()
    assert halted is not None
    assert "1006 again" in halted.reason
    assert len(notifier.sent) == 2


@pytest.mark.risk
def test_a_drop_that_reconnected_behind_a_manual_halt_halts_the_resume(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """Fills may have been missed, and the owner's own halt says nothing of it.

    So the resume is what the owner is told on, once, however many ticks saw
    the drop meanwhile.
    """
    runtime.start()
    halt_engine(db_engine, "adjusting limits")
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    assert runtime.check_watchdog() is None
    clock.advance(1)
    runtime.record_stream_open(socket="trade_updates")
    for _ in range(3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    assert notifier.sent == []

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    halted = runtime.check_watchdog()
    assert halted is not None
    assert halted.inputs["socket"] == "trade_updates"
    assert "has since reconnected" in halted.reason
    assert len(notifier.sent) == 1

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False


@pytest.mark.risk
@pytest.mark.parametrize("comes_back", [True, False])
def test_another_stream_closing_under_this_engines_own_halt_is_told_at_once(
    runtime: EngineRuntime,
    db_engine: Engine,
    notifier: SpyNotifier,
    clock: Clock,
    comes_back: bool,
) -> None:
    """The halt names the quotes. The fills stream dropped too, and that matters more.

    It is told while the halt stands, so the resume answers for both.
    """
    runtime.start()
    runtime.record_stream_closed(socket="option_quotes", detail="a long reason " * 30)
    assert runtime.check_watchdog() is not None
    runtime.record_stream_closed(socket="trade_updates", detail="1006 fills")
    if comes_back:
        runtime.record_stream_open(socket="trade_updates")

    for _ in range(3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    assert [n.title for n in notifier.sent] == ["Engine halted", "Another stream closed"]
    assert "trade_updates" in notifier.sent[1].body
    assert ("halts again" in notifier.sent[1].body) is not comes_back
    reason = read_state(db_engine).halted_reason or ""
    assert "option_quotes" in reason
    assert "trade_updates" in reason

    for socket in ("option_quotes", "trade_updates"):
        runtime.record_stream_open(socket=socket)
    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False


@pytest.mark.risk
def test_a_flapping_stream_is_told_once_per_halt(
    runtime: EngineRuntime, notifier: SpyNotifier, clock: Clock
) -> None:
    runtime.start()
    runtime.record_stream_closed(socket="option_quotes", detail="1006")
    assert runtime.check_watchdog() is not None

    for _ in range(6):
        for socket in ("option_quotes", "trade_updates"):
            runtime.record_stream_open(socket=socket)
            runtime.record_stream_closed(socket=socket, detail="1006 again")
            clock.advance(WATCHDOG_INTERVAL_SECONDS)
            assert runtime.check_watchdog() is None

    assert [n.title for n in notifier.sent] == ["Engine halted", "Another stream closed"]


@pytest.mark.risk
def test_an_outage_behind_a_manual_halt_costs_one_more_resume_not_one_per_stream(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    sockets = ("equity_quotes", "option_quotes", "trade_updates")
    runtime.start()
    halt_engine(db_engine, "adjusting limits")
    for socket in sockets:
        runtime.record_stream_closed(socket=socket, detail="1006")
    assert runtime.check_watchdog() is None
    for socket in sockets:
        end_session(runtime, socket)

    resume_engine(db_engine)
    assert runtime.check_watchdog() is not None
    for _ in range(4):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    told = " ".join(n.body for n in notifier.sent)
    assert len(notifier.sent) == 3
    assert all(socket in told for socket in sockets)

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False


@pytest.mark.risk
def test_a_resume_that_beats_the_record_of_another_close_is_halted_again(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The owner resumed before the halt could say that the fills stream dropped."""
    opened: list[None] = []
    resume_before: int | None = None

    def sessions() -> Session:
        opened.append(None)
        if len(opened) == resume_before:
            resume_engine(db_engine)
        return Session(db_engine)

    runtime = EngineRuntime(
        session_factory=sessions, now=clock, notifier=notifier, env={}
    )
    runtime.start()
    runtime.record_stream_closed(socket="option_quotes", detail="1006")
    assert runtime.check_watchdog() is not None
    for socket in ("option_quotes", "trade_updates"):
        runtime.record_stream_closed(socket=socket, detail="1006")
        runtime.record_stream_open(socket=socket)

    # The tick's first session reads the halt, and its second adds to it.
    resume_before = len(opened) + 2
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False
    assert len(notifier.sent) == 1

    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    halted = runtime.check_watchdog()
    assert halted is not None
    assert halted.inputs["socket"] == "trade_updates"
    assert read_state(db_engine).halted is True


@pytest.mark.risk
def test_another_close_the_database_refuses_is_kept_until_it_is_recorded(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """A notice can be lost with the write, so only the record counts as told."""
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions, now=clock, notifier=notifier, env={}
    )
    runtime.start()
    runtime.record_stream_closed(socket="option_quotes", detail="1006")
    assert runtime.check_watchdog() is not None
    runtime.record_stream_open(socket="option_quotes")
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    end_session(runtime, "trade_updates")

    sessions.writable = False
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert "trade_updates" not in (read_state(db_engine).halted_reason or "")

    sessions.writable = True
    for _ in range(3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    assert "trade_updates" in (read_state(db_engine).halted_reason or "")
    assert [n.title for n in notifier.sent] == ["Engine halted", "Another stream closed"]


@pytest.mark.risk
def test_a_refused_halt_is_still_recorded_when_a_second_stream_was_down_at_the_bell(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions, now=clock, notifier=notifier, env={}
    )
    runtime.start()
    resume_engine(db_engine)
    sessions.writable = False
    for socket in ("option_quotes", "trade_updates"):
        runtime.record_stream_closed(socket=socket, detail="1006")
    assert runtime.check_watchdog() is not None
    for socket in ("option_quotes", "trade_updates"):
        end_session(runtime, socket)

    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False

    sessions.writable = True
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    state = read_state(db_engine)
    assert state.halted is True
    assert (state.halted_reason or "").startswith(
        "The trade_updates stream closed too. Recorded late at "
    )
    assert "option_quotes" in (state.halted_reason or "")
    assert [n.title for n in notifier.sent] == [
        "Engine halted",
        "Engine halted (recorded late)",
        "Another stream closed",
    ]

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None


def refusing_runtime(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> tuple[EngineRuntime, FlakyWrites]:
    """A running engine whose database takes reads and refuses writes."""
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions, now=clock, notifier=notifier, env={}
    )
    runtime.start()
    resume_engine(db_engine)
    sessions.writable = False
    return runtime, sessions


@pytest.mark.risk
@pytest.mark.parametrize("healthy_ticks", [0, 1])
def test_a_drop_whose_halt_was_refused_is_named_by_the_next_halt(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier, healthy_ticks: int
) -> None:
    """Its alert can be lost with the write, and the stream is soon back."""
    runtime, sessions = refusing_runtime(db_engine, clock, notifier)
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    assert runtime.check_watchdog() is not None
    runtime.record_stream_open(socket="trade_updates")
    for _ in range(healthy_ticks):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    runtime.record_stream_closed(socket="option_quotes", detail="1006")

    sessions.writable = True
    for _ in range(3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        runtime.check_watchdog()
    state = read_state(db_engine)
    assert state.halted is True
    assert "trade_updates" in (state.halted_reason or "")
    assert "option_quotes" in (state.halted_reason or "")
    assert notifier.sent[-1].title == "Another stream closed"


@pytest.mark.risk
def test_a_drop_while_the_database_is_away_is_told_after_the_resume(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The halt in force is this engine's, but it can no longer tell."""
    away = False

    def sessions() -> Session:
        if away:
            raise OperationalError("SELECT 1", {}, Exception("database is locked"))
        return Session(db_engine)

    runtime = EngineRuntime(
        session_factory=sessions, now=clock, notifier=notifier, env={}
    )
    runtime.start()
    resume_engine(db_engine)
    runtime.record_stream_closed(socket="option_quotes", detail="1006")
    assert runtime.check_watchdog() is not None
    runtime.record_stream_open(socket="option_quotes")

    away = True
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    runtime.check_watchdog()
    runtime.record_stream_open(socket="trade_updates")
    away = False
    for _ in range(3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    halted = runtime.check_watchdog()
    assert halted is not None
    assert halted.inputs["socket"] == "trade_updates"
    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None


@pytest.mark.risk
def test_the_owner_hears_that_a_halt_was_never_recorded_once_the_stream_is_back(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """``engine_state`` says running, and only this alert says otherwise."""
    runtime, _ = refusing_runtime(db_engine, clock, notifier)
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    runtime.check_watchdog()
    runtime.record_stream_open(socket="trade_updates")
    for _ in range(REPAIR_MAX_ATTEMPTS * 3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        runtime.record_message(socket="trade_updates")
        runtime.check_watchdog()

    assert [n.title for n in notifier.sent] == [
        "Engine halted",
        "Engine halt could not be recorded",
    ]


@pytest.mark.risk
@pytest.mark.parametrize("ticks_between", [0, 1])
def test_a_halt_that_could_not_be_recorded_is_given_up_with_every_stream_named(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier, ticks_between: int
) -> None:
    """One alert for them all, or each give-up would start on the next one."""
    runtime, sessions = refusing_runtime(db_engine, clock, notifier)
    for socket in ("option_quotes", "trade_updates"):
        runtime.record_stream_closed(socket=socket, detail="1006")
        for _ in range(ticks_between):
            runtime.check_watchdog()
            runtime.record_stream_open(socket=socket)
            clock.advance(WATCHDOG_INTERVAL_SECONDS)
            runtime.check_watchdog()
    runtime.check_watchdog()
    for socket in ("option_quotes", "trade_updates"):
        runtime.record_stream_open(socket=socket)
    for _ in range(REPAIR_MAX_ATTEMPTS * 4):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        for socket in ("option_quotes", "trade_updates"):
            runtime.record_message(socket=socket)
        runtime.check_watchdog()

    given_up = "Engine halt could not be recorded"
    assert [n.title for n in notifier.sent] == (
        ["Engine halted"] * (1 + ticks_between) + [given_up]
    )
    assert "option_quotes" in notifier.sent[-1].body
    assert "trade_updates" in notifier.sent[-1].body

    sessions.writable = True
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None


@pytest.mark.risk
def test_a_stream_still_down_after_a_resume_is_named_in_the_next_halt(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The halt it was named in is over, and the new one is about another stream."""
    runtime.start()
    runtime.record_stream_closed(socket="trade_updates", detail="1006")
    assert runtime.check_watchdog() is not None
    runtime.record_stream_closed(socket="option_quotes", detail="1006")
    runtime.record_stream_open(socket="option_quotes")
    resume_engine(db_engine)

    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    halted = runtime.check_watchdog()
    assert halted is not None
    assert halted.inputs["socket"] == "option_quotes"
    for _ in range(3):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    assert "trade_updates" in (read_state(db_engine).halted_reason or "")
    assert [n.title for n in notifier.sent] == ["Engine halted"] * 2 + ["Another stream closed"]
    assert "trade_updates" in notifier.sent[-1].body


@pytest.mark.risk
@pytest.mark.parametrize(
    ("fault", "socket"),
    [
        ("closed", "trade_updates"),
        ("silent", "equity_quotes"),
        ("closed and back", "option_quotes"),
    ],
)
def test_a_refused_halt_does_not_hide_a_later_fault(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier, fault: str, socket: str
) -> None:
    runtime, _ = refusing_runtime(db_engine, clock, notifier)
    runtime.record_stream_closed(socket="option_quotes", detail="1006")
    runtime.check_watchdog()
    runtime.record_stream_open(socket="option_quotes")
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None

    if fault == "silent":
        runtime.expect_feed(socket=socket)
        clock.advance(WATCHDOG_TIMEOUT_SECONDS)
        runtime.record_message(socket="option_quotes")
    else:
        runtime.record_stream_closed(socket=socket, detail="1006")
    if fault == "closed and back":
        runtime.record_stream_open(socket=socket)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    halted = runtime.check_watchdog()
    assert halted is not None
    assert halted.inputs["socket"] == socket
    assert [n.title for n in notifier.sent] == ["Engine halted"] * 2


@pytest.mark.risk
def test_every_drop_is_logged_once_with_its_own_time(
    runtime: EngineRuntime,
    db_engine: Engine,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The halt after a manual one names only the latest drop of a stream."""
    runtime.start()
    halt_engine(db_engine, "adjusting limits")
    with caplog.at_level("INFO", logger="corollary.engine.runtime"):
        for _ in range(3):
            runtime.record_stream_closed(socket="option_quotes", detail="1006")
            clock.advance(WATCHDOG_INTERVAL_SECONDS)
            runtime.check_watchdog()
        runtime.record_stream_closed(socket="trade_updates", detail="1006")

    dropped = [r for r in caplog.records if getattr(r, "event", "") == "engine_stream_closed"]
    assert [(r.levelname, r.socket) for r in dropped] == [
        ("WARNING", "option_quotes"),
        ("WARNING", "trade_updates"),
    ]
    assert dropped[1].at == clock().isoformat()


@pytest.mark.risk
def test_a_drop_hidden_for_hours_is_logged_once(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    """The first line says when it happened. A failed reconnect is not news."""
    runtime.start()
    halt_engine(db_engine, "adjusting limits")

    with caplog.at_level("DEBUG", logger="corollary.engine.runtime"):
        for _ in range(4):
            runtime.record_stream_closed(socket="trade_updates", detail="1006")
            runtime.check_watchdog()
            clock.advance(WATCHDOG_INTERVAL_SECONDS)
        runtime.record_stream_open(socket="trade_updates")
        runtime.record_stream_closed(socket="trade_updates", detail="1006 again")
        runtime.check_watchdog()

    ongoing = [r for r in caplog.records if getattr(r, "event", "") == "engine_halt_ongoing"]
    assert [r.levelname for r in ongoing] == ["WARNING", "DEBUG", "DEBUG", "DEBUG", "WARNING"]
    assert "trade_updates" in ongoing[0].reason


@pytest.mark.risk
def test_resuming_while_the_feed_is_still_silent_re_halts(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """The same for staleness: the resume does not end it, so the switch halts again."""
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None
    assert len(notifier.sent) == 1

    resume_engine(db_engine)
    assert read_state(db_engine).halted is False

    clock.advance(600)
    again = runtime.check_watchdog()
    assert again is not None
    assert again.rule is HaltRule.CONNECTION_STALE
    assert read_state(db_engine).halted is True
    assert len(notifier.sent) == 2


@pytest.mark.risk
def test_an_ongoing_fault_is_not_announced_on_every_tick(
    runtime: EngineRuntime, db_engine: Engine, notifier: SpyNotifier, clock: Clock
) -> None:
    """The other half of the same gate: no alert storm while nobody resumes.

    Reading ``engine_state`` per tick has to be as quiet as the latch it
    replaced. One fault, one notification, until a human does something about
    it.
    """
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    for _ in range(12):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    assert len(notifier.sent) == 1
    assert read_state(db_engine).halted is True


@pytest.mark.risk
def test_a_database_that_cannot_be_written_does_not_storm_the_alert_channel(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """Readable row, refused write, ongoing fault: **one** critical alert.

    The third row of the gate's table, and the one the other three depend on
    being right. When the row can be read but not written, ``_persist`` never
    sets ``halted``, so every tick reads back the same cold-start row --
    ``halted`` true with no reason -- and the row alone would announce the
    same fault forever.
    """
    runtime = EngineRuntime(
        session_factory=lambda: ReadOnlySession(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)

    first = runtime.check_watchdog()
    assert first is not None
    assert first.rule is HaltRule.CONNECTION_STALE

    for _ in range(5):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    assert len(notifier.sent) == 1
    assert notifier.sent[0].severity == "critical"

    # The write really was refused, which is what makes the run above the
    # storm case rather than the ordinary one: the row still carries the
    # cold-start halt with no reason, exactly as the gate read it on every
    # tick, so nothing in the database suppressed anything.
    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_reason is None


@pytest.mark.risk
def test_a_persist_that_failed_then_recovered_re_arms_the_switch(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The join: refused write, mended database, human resume, fault still on.

    The suppressed tick retries the write so the row catches up.
    """
    sessions = FlakyWrites(db_engine)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)

    first = runtime.check_watchdog()
    assert first is not None
    assert first.rule is HaltRule.CONNECTION_STALE
    assert len(notifier.sent) == 1
    # The commit really was refused: the row still carries the cold-start
    # halt, with no reason, so nothing in the database knows this happened.
    assert read_state(db_engine).halted_reason is None

    # The database is mended -- the lock cleared, the backup finished, the
    # disk was emptied. The fault has not ended, so nothing announces; what
    # has to happen on this tick is the record catching up.
    sessions.writable = True
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert len(notifier.sent) == 1
    caught_up = read_state(db_engine)
    assert caught_up.halted is True
    assert caught_up.halted_reason is not None
    assert caught_up.halted_at is not None

    # A human reads the alert, resumes, and the feed is still dead.
    resume_engine(db_engine)
    assert read_state(db_engine).halted is False

    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    again = runtime.check_watchdog()
    assert again is not None
    assert again.rule is HaltRule.CONNECTION_STALE
    assert read_state(db_engine).halted is True
    # And the operator hears about it, rather than believing the resume took.
    assert len(notifier.sent) == 2


@pytest.mark.risk
def test_a_resume_the_gate_could_not_observe_ends_with_the_engine_halted(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The same join in the other order: the resume lands *before* the retry.

    Resumed and never-landed read the same, so the tick writes and stays quiet.
    """
    sessions = FlakyWrites(db_engine)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None
    assert len(notifier.sent) == 1

    sessions.writable = True
    resume_engine(db_engine)
    assert read_state(db_engine).halted is False

    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    recovered = read_state(db_engine)
    assert recovered.halted is True
    assert recovered.halted_reason is not None
    assert len(notifier.sent) == 1

    # From here the row is the record again, so the next resume is visible and
    # behaves like every other resume into a live fault.
    resume_engine(db_engine)
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    again = runtime.check_watchdog()
    assert again is not None
    assert read_state(db_engine).halted is True
    assert len(notifier.sent) == 2


@pytest.mark.risk
def test_a_fault_that_ends_clears_an_announcement_the_row_never_took(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The other bound on the latch: an announcement belongs to one episode."""
    runtime = EngineRuntime(
        session_factory=lambda: ReadOnlySession(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)

    first = runtime.check_watchdog()
    assert first is not None
    assert len(notifier.sent) == 1

    # The feed comes back. Nothing to announce, and the episode the
    # announcement belonged to is over.
    runtime.record_message()
    assert runtime.check_watchdog() is None
    assert len(notifier.sent) == 1

    # It dies again. The database is still refusing writes, so memory is the
    # only thing that could suppress this -- and it must not.
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    second = runtime.check_watchdog()
    assert second is not None
    assert second.rule is HaltRule.CONNECTION_STALE
    assert len(notifier.sent) == 2
    assert notifier.sent[1].severity == "critical"


# --------------------------------------------------------------------------
# The repair: a halt that was announced, refused, and outlived by its fault
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_the_repaired_record_says_what_broke_and_when(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The cost the repair is designed against: it lands after all looks well."""
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    resume_engine(db_engine)
    runtime.record_message()

    sessions.writable = False
    fault_at = clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    sessions.writable = True
    runtime.record_message()
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None

    repaired = read_state(db_engine)
    assert repaired.halted is True
    # The moment of the fault, not of the write that recorded it.
    assert repaired.halted_at == fault_at
    reason = repaired.halted_reason
    assert reason is not None
    assert len(reason) <= 256
    # T0 is 13:30:00Z and the fault is ninety seconds later.
    assert "2026-09-13T13:31:30Z" in reason
    assert HaltRule.CONNECTION_STALE.value in reason
    assert "late" in reason.lower()

    # And the human hears it, with the same three things in the body.
    assert len(notifier.sent) == 2
    late = notifier.sent[1]
    assert late.severity == "critical"
    assert late.event == HALT_EVENT
    assert "2026-09-13T13:31:30Z" in late.body
    assert HaltRule.CONNECTION_STALE.value in late.body
    # Joined to the alert the operator actually received, not to a new id.
    assert late.correlation_id == notifier.sent[0].correlation_id


@pytest.mark.risk
def test_a_repaired_halt_stops_the_suppression_and_re_arms_the_switch(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The repair hands the halt back to the row, and the row polices it.

    Two things have to be true afterwards or the repair has traded one latch
    for another: the engine must stay halted until a human resumes, and the
    *next* fault after that resume must announce. The second is what the
    healthy branch's clearing of ``_announced`` bought in the first place, and
    a repair that kept its own memory alive would take it straight back.
    """
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    resume_engine(db_engine)
    runtime.record_message()

    sessions.writable = False
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    sessions.writable = True
    runtime.record_message()
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is True
    assert len(notifier.sent) == 2

    # Healthy ticks after the repair write nothing and say nothing. The halt
    # stands; only a human ends it.
    for _ in range(3):
        runtime.record_message()
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is True
    assert len(notifier.sent) == 2

    # The human reads it, resumes, and the feed dies again. That is a new
    # episode and it announces the ordinary way.
    resume_engine(db_engine)
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    again = runtime.check_watchdog()
    assert again is not None
    assert read_state(db_engine).halted is True
    assert len(notifier.sent) == 3


@pytest.mark.risk
def test_the_repair_never_resurrects_a_halt_a_human_knowingly_cleared(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """Which wins when a repair and a resume race: the human, by construction."""
    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    resume_engine(db_engine)
    runtime.record_message()

    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None
    assert read_state(db_engine).halted is True

    # The human reads the alert and resumes, knowing exactly what they are
    # clearing: the row carried it.
    resume_engine(db_engine)
    assert read_state(db_engine).halted is False

    # The feed comes back. Nothing to repair, and nothing to undo.
    runtime.record_message()
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None
    assert read_state(db_engine).halted is False
    assert len(notifier.sent) == 1


def test_a_repair_does_not_overwrite_a_halt_somebody_else_explained(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """A manual halt in force supersedes the repair: the row keeps their words.

    Bare rather than tagged, by this file's own rule: the engine is halted and
    stays halted whichever reason the row ends up carrying, so breaking this
    costs clarity in the record and not money. That the engine is halted at
    all is tagged above.
    """
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    resume_engine(db_engine)
    runtime.record_message()

    sessions.writable = False
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    sessions.writable = True
    halt_engine(db_engine, "adjusting limits")

    runtime.record_message()
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None

    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_reason == "adjusting limits"
    assert len(notifier.sent) == 1


@pytest.mark.risk
def test_a_superseded_repair_never_undoes_the_resume_that_follows(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """Rule 9: the row carries a halt a human knew about, so their resume ends it.

    The older halt the database refused was dropped when theirs was seen. If it
    were still held, the next healthy tick would write it over the resume.
    """
    sessions = FlakyWrites(db_engine, writable=True)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    resume_engine(db_engine)
    runtime.record_message()

    sessions.writable = False
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    sessions.writable = True
    halt_engine(db_engine, "adjusting limits")
    runtime.record_message()
    clock.advance(WATCHDOG_INTERVAL_SECONDS)
    assert runtime.check_watchdog() is None

    resume_engine(db_engine)
    for _ in range(2):
        runtime.record_message()
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    assert read_state(db_engine).halted is False
    assert len(notifier.sent) == 1


@pytest.mark.risk
def test_a_repair_the_database_keeps_refusing_gives_up_loudly(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The retry is bounded, and the end of it is an alert rather than silence."""
    runtime = EngineRuntime(
        session_factory=lambda: ReadOnlySession(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None
    assert len(notifier.sent) == 1

    for _ in range(REPAIR_MAX_ATTEMPTS):
        runtime.record_message()
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    assert len(notifier.sent) == 2
    abandoned = notifier.sent[1]
    assert abandoned.severity == "critical"
    assert HaltRule.CONNECTION_STALE.value in abandoned.body
    assert "2026-09-13T13:31:30Z" in abandoned.body

    # And it stops trying: no second alert, however long the engine runs on.
    for _ in range(REPAIR_MAX_ATTEMPTS * 2):
        runtime.record_message()
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None
    assert len(notifier.sent) == 2


@pytest.mark.risk
def test_a_healthy_engine_that_never_announced_repairs_nothing(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The boundary under the repair: with nothing announced it does nothing.

    The permit side of the fix. A healthy tick on an engine with no
    unrecorded halt must leave the row exactly as it found it -- a repair that
    halts a running engine on an ordinary tick is a false halt, which stops
    the book trading and costs money in its own direction.
    """
    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: "test-correlation-id",
    )
    runtime.start()
    resume_engine(db_engine)

    for _ in range(10):
        runtime.record_message()
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    state = read_state(db_engine)
    assert state.halted is False
    assert state.halted_reason is None
    assert notifier.sent == []


def test_the_record_of_a_late_halt_names_the_alert_it_belongs_to(
    db_engine: Engine,
    clock: Clock,
    notifier: SpyNotifier,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``engine_halt_persisted_late`` carries the announcing halt's id, not a new one.

    Left un-tagged deliberately: the engine is halted, recorded and quiet
    either way, and what changes is only whether a human can trace it
    afterwards.
    """
    ids = iter(["halt-announced", "halt-second", "halt-third"])
    sessions = FlakyWrites(db_engine)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: next(ids),
    )
    runtime.start()
    runtime.record_message()
    announced_at = clock.advance(WATCHDOG_TIMEOUT_SECONDS)

    with caplog.at_level("DEBUG", logger="corollary.engine.runtime"):
        assert runtime.check_watchdog() is not None
        # The outage runs for half an hour before the database takes a write.
        sessions.writable = True
        landed_at = clock.advance(1805)
        assert runtime.check_watchdog() is None

    announced = [
        r for r in caplog.records if getattr(r, "event", "") == "engine_halted"
    ]
    late = [
        r
        for r in caplog.records
        if getattr(r, "event", "") == "engine_halt_persisted_late"
    ]
    assert len(announced) == 1
    assert len(late) == 1

    # The join key: one decision, one id, on every artifact describing it.
    assert announced[0].correlation_id == "halt-announced"
    assert notifier.sent[0].correlation_id == "halt-announced"
    assert late[0].correlation_id == "halt-announced"

    # And both ends of the gap, stated rather than inferred.
    assert late[0].announced_at == announced_at.isoformat()
    assert late[0].at == landed_at.isoformat()

    # The row is written at the moment the write landed, with the reason
    # measured at that same moment. Changing either means changing both.
    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_at == landed_at
    assert state.halted_reason is not None
    assert "1895s" in state.halted_reason


def test_a_late_record_names_its_own_episode_rather_than_an_earlier_one(
    db_engine: Engine,
    clock: Clock,
    notifier: SpyNotifier,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two episodes, and the id travels with the announcement that is still open.

    The provenance of an announcement is cleared everywhere ``_announced`` is,
    which is what stops the second episode's late record being filed under the
    first episode's alert. Captured because an id remembered once at the first
    refused write would pass the test above and be wrong here -- and wrong in
    the direction that points an incident reader at the wrong alert, which is
    worse than pointing them at none.
    """
    ids = iter(["halt-first-episode", "halt-second-episode", "halt-third"])
    sessions = FlakyWrites(db_engine)
    runtime = EngineRuntime(
        session_factory=sessions,
        now=clock,
        notifier=notifier,
        env={},
        correlation_ids=lambda: next(ids),
    )
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    # The feed comes back: the episode the first announcement belonged to is
    # over, and its id goes with it.
    runtime.record_message()
    assert runtime.check_watchdog() is None

    # It dies again. A second announcement, refused by the same database.
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    with caplog.at_level("DEBUG", logger="corollary.engine.runtime"):
        assert runtime.check_watchdog() is not None
        sessions.writable = True
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    late = [
        r
        for r in caplog.records
        if getattr(r, "event", "") == "engine_halt_persisted_late"
    ]
    assert len(late) == 1
    assert late[0].correlation_id == "halt-second-episode"
    assert notifier.sent[1].correlation_id == "halt-second-episode"


def test_an_ongoing_fault_the_record_already_describes_logs_at_debug(
    runtime: EngineRuntime, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    """The quiet half of ``_log_ongoing``: steady state stays at DEBUG."""
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    with caplog.at_level("DEBUG", logger="corollary.engine.runtime"):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    ongoing = [
        r for r in caplog.records if getattr(r, "event", "") == "engine_halt_ongoing"
    ]
    assert len(ongoing) == 1
    assert ongoing[0].levelname == "DEBUG"
    assert ongoing[0].masked is False
    assert ongoing[0].recorded_rule == HaltRule.CONNECTION_STALE.value


def test_a_manual_halt_masking_a_dead_feed_logs_at_warning(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock,
    notifier: SpyNotifier, caplog: pytest.LogCaptureFixture,
) -> None:
    """The loud half: a halt in force whose reason is not this fault."""
    runtime.start()
    runtime.record_message()
    halt_engine(db_engine, "adjusting limits")
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)

    with caplog.at_level("DEBUG", logger="corollary.engine.runtime"):
        assert runtime.check_watchdog() is None

    ongoing = [
        r for r in caplog.records if getattr(r, "event", "") == "engine_halt_ongoing"
    ]
    assert len(ongoing) == 1
    assert ongoing[0].levelname == "WARNING"
    assert ongoing[0].masked is True
    assert ongoing[0].rule == HaltRule.CONNECTION_STALE.value
    # Nobody wrote a rule this process could compare against, so it says so
    # rather than guessing one from the prose.
    assert ongoing[0].recorded_rule is None
    # Still not news to the alert channel: the engine is halted either way,
    # and rule 9 keeps it that way until a human resumes.
    assert notifier.sent == []


def test_a_manual_halt_replacing_this_engines_reason_stops_reading_as_recorded(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The row moved out from under the halt this process wrote."""
    runtime.start()
    runtime.record_message()
    clock.advance(WATCHDOG_TIMEOUT_SECONDS)
    assert runtime.check_watchdog() is not None

    halt_engine(db_engine, "adjusting limits")

    with caplog.at_level("DEBUG", logger="corollary.engine.runtime"):
        clock.advance(WATCHDOG_INTERVAL_SECONDS)
        assert runtime.check_watchdog() is None

    ongoing = [
        r for r in caplog.records if getattr(r, "event", "") == "engine_halt_ongoing"
    ]
    assert len(ongoing) == 1
    assert ongoing[0].levelname == "WARNING"
    assert ongoing[0].masked is True
    assert ongoing[0].recorded_rule is None


@pytest.mark.risk
def test_the_runtime_has_no_code_that_clears_a_halt() -> None:
    """Structural, the way ``test_no_order_path`` is structural.

    ``api/routes/engine.py:_clear_halt`` is the only thing in this codebase
    that ends a halt. A grep is what keeps that true through a
    plausible-looking diff.

    ``tests/api/test_engine_routes.py`` already greps every file under
    ``corollary/`` for an assignment of ``False`` to ``halted``; this one
    covers what that regex cannot see. Every pattern below is a way to clear a
    halt without ever writing that literal.
    """
    source = (
        Path(__file__).resolve().parents[2] / "corollary" / "engine" / "runtime.py"
    ).read_text(encoding="utf-8")

    # The helper itself, and the plain assignment in either spacing. The local
    # in ``start`` is named ``is_halted`` precisely so these cannot
    # false-positive on it: a guard that cries wolf is a guard somebody
    # deletes.
    assert "_clear_halt" not in source
    assert "halted = False" not in source
    assert "halted=False" not in source

    # Every assignment to the attribute, with its right-hand side: the only
    # one allowed is ``True``.
    assignments = re.findall(r"\.halted[ \t]*=[ \t]*(\S+)", source)
    assert assignments == ["True"], assignments

    # Writing the attribute without naming it, or without an ORM attribute at
    # all -- ``update()``/``values()`` and raw SQL both bypass every grep
    # above.
    assert "setattr(" not in source
    assert ".values(" not in source
    assert "update(EngineState)" not in source
    assert not re.search(r"(?i)update\s+engine_state", source)
    assert not re.search(r"\btext\(", source)

    # Calling the resume route.
    assert not re.search(r"import[^\n]*\bresume\b", source)
    assert "resume(" not in source


# --------------------------------------------------------------------------
# What a halt records, and who hears about it
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_a_halt_persists_the_reason_and_a_utc_timestamp(
    runtime: EngineRuntime, db_engine: Engine, clock: Clock
) -> None:
    runtime.start()
    runtime.record_message()
    clock.advance(90)
    decision = runtime.check_watchdog()
    assert decision is not None

    state = read_state(db_engine)
    assert state.halted is True
    assert state.halted_at == clock.now
    assert state.halted_at is not None and state.halted_at.tzinfo is not None
    assert state.halted_reason == decision.reason
    assert state.halted_reason is not None and len(state.halted_reason) <= 256


@pytest.mark.risk
def test_a_halt_emits_one_critical_notification(
    runtime: EngineRuntime, notifier: SpyNotifier, clock: Clock
) -> None:
    runtime.start()
    runtime.record_poll()
    clock.advance(90)
    runtime.check_watchdog()

    assert len(notifier.sent) == 1
    sent = notifier.sent[0]
    assert sent.severity == "critical"
    assert sent.event == HALT_EVENT
    assert sent.correlation_id == "test-correlation-id"
    assert sent.at == clock.now
    assert "discord" in sent.channels
    assert "bell" in sent.channels


def _notification_records(
    caplog: pytest.LogCaptureFixture,
) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records if getattr(r, "event", "") == "engine_notification"
    ]


def _notice(severity: str) -> Notification:
    return Notification(
        event="operator_resume",
        severity=severity,
        title="Engine resumed",
        body="Resumed from the Settings page.",
        at=T0,
        correlation_id="test-correlation-id",
        channels=("bell",),
    )


def test_an_info_operator_notice_logs_at_info(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Decision 20: none of the operator events is a critical event.

    Logged at CRITICAL, every Settings save would fire any alert keyed on
    level >= CRITICAL, and train the owner to ignore the level rule 9 uses.
    """
    with caplog.at_level(logging.DEBUG, logger="corollary.engine.runtime"):
        LoggingNotifier().emit(_notice("info"))

    records = _notification_records(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    # The fields are unchanged by the level mapping.
    assert records[0].severity == "info"
    assert records[0].notification_event == "operator_resume"
    assert records[0].correlation_id == "test-correlation-id"
    assert records[0].channels == ["bell"]


@pytest.mark.risk
@pytest.mark.parametrize(
    ("severity", "level"),
    [
        ("critical", logging.CRITICAL),
        ("error", logging.ERROR),
        ("warning", logging.WARNING),
        ("info", logging.INFO),
        # Unrecognised must never become quieter by accident.
        ("page-me-maybe", logging.CRITICAL),
        ("", logging.CRITICAL),
    ],
)
def test_the_log_level_follows_the_severity(
    severity: str, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="corollary.engine.runtime"):
        LoggingNotifier().emit(_notice(severity))

    records = _notification_records(caplog)
    assert len(records) == 1
    assert records[0].levelno == level


def test_a_halt_does_not_route_to_a_channel_that_is_switched_off(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    with Session(db_engine) as session:
        route = session.get(NotificationRoute, (HALT_EVENT, "discord"))
        assert route is not None
        route.enabled = False
        session.commit()

    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine),
        now=clock,
        notifier=notifier,
        env={},
    )
    runtime.start()
    runtime.record_poll()
    clock.advance(90)
    runtime.check_watchdog()

    assert notifier.sent[0].channels == ("bell",)


@pytest.mark.risk
def test_a_halt_still_notifies_when_the_database_is_unavailable(
    unmigrated_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The switch's alert must not be swallowed by the thing it alerts on."""
    runtime = EngineRuntime(
        session_factory=lambda: Session(unmigrated_engine),
        now=clock,
        notifier=notifier,
        env={},
    )
    runtime.start()
    runtime.record_poll()
    clock.advance(90)
    decision = runtime.check_watchdog()

    assert decision is not None
    assert len(notifier.sent) == 1
    assert notifier.sent[0].severity == "critical"


@pytest.mark.risk
def test_a_halt_notifies_even_when_the_persist_step_raises_something_else(
    clock: Clock, notifier: SpyNotifier
) -> None:
    """Not only ``SQLAlchemyError``. Anything the persist step raises."""

    def broken_session() -> Session:
        raise ImportError("cannot import name 'engine_state'")

    runtime = EngineRuntime(
        session_factory=broken_session, now=clock, notifier=notifier, env={}
    )
    runtime.halt(
        HaltDecision(
            rule=HaltRule.STREAM_CLOSED,
            reason="the market data stream closed (1006).",
            inputs={"detail": "1006"},
            at=clock.now,
        )
    )

    assert len(notifier.sent) == 1
    assert notifier.sent[0].severity == "critical"
    # Routing was unreadable for the same reason; it falls back to every
    # channel rather than to none.
    assert set(notifier.sent[0].channels) == set(NOTIFICATION_CHANNELS)


@pytest.mark.risk
def test_the_rule_the_inputs_and_the_timestamp_are_logged(
    runtime: EngineRuntime, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 8's standard, applied to a halt rather than to a rejection."""
    runtime.start()
    runtime.record_message()
    clock.advance(90)
    with caplog.at_level("WARNING", logger="corollary.engine.runtime"):
        runtime.check_watchdog()

    records = [r for r in caplog.records if getattr(r, "event", "") == "engine_halted"]
    assert len(records) == 1
    record = records[0]
    assert record.rule == HaltRule.CONNECTION_STALE.value
    assert record.at == clock.now.isoformat()
    assert record.correlation_id == "test-correlation-id"
    assert record.inputs["elapsed_seconds"] == 90.0
    assert record.inputs["timeout_seconds"] == WATCHDOG_TIMEOUT_SECONDS


# --------------------------------------------------------------------------
# The stream budgets: two caps, both derived from the plan of record
# --------------------------------------------------------------------------


def test_the_basic_plan_carries_both_caps_separately() -> None:
    budget = stream_budget_for_plan("basic")

    assert budget.equity == EQUITY_STREAM_SYMBOL_CAP == 30
    assert budget.option == OPTION_STREAM_QUOTE_CAP == 200


def test_the_paid_plan_lifts_the_equity_cap_and_raises_the_option_one() -> None:
    """Unlimited is equities-only. The option stream gets a bigger ceiling."""
    budget = stream_budget_for_plan("algo_trader_plus")

    assert budget.equity == UNLIMITED_STREAM_SYMBOL_CAP
    assert budget.equity > EQUITY_STREAM_SYMBOL_CAP
    assert budget.option == PAID_OPTION_STREAM_QUOTE_CAP == 1000
    assert budget.option > OPTION_STREAM_QUOTE_CAP


def test_every_plan_the_settings_page_offers_has_a_budget_written_for_it() -> None:
    """A third tier is caught here, rather than on the day it is bought."""
    from corollary.api.routes import settings as settings_route
    from corollary.engine import runtime as runtime_module

    assert set(runtime_module._PLAN_BUDGETS) == set(settings_route._PLAN_LABELS)


def test_an_unbudgeted_plan_would_be_caught_rather_than_capped_at_basic() -> None:
    """The test above, shown failing on the case it exists for.

    A label Settings offers with no budget written for it is exactly what the
    old walk could not see: it falls through, returns Basic's two caps, and
    satisfies every invariant asserted of it.
    """
    from corollary.engine import runtime as runtime_module

    offered = {*runtime_module._PLAN_BUDGETS, "options_pro"}

    assert set(runtime_module._PLAN_BUDGETS) != offered
    # And the fall-through is why it needed catching: it answers, quietly.
    fell_through = stream_budget_for_plan("options_pro")
    assert fell_through == stream_budget_for_plan(runtime_module.BASIC_PLAN)


def test_a_budget_refuses_an_option_cap_above_the_ceiling_at_construction() -> None:
    """Not documented -- refused. The wrong budget cannot be built at all.

    The equity field takes the sentinel, because for equities it is true.
    """
    permitted = StreamBudget(
        equity=UNLIMITED_STREAM_SYMBOL_CAP, option=PAID_OPTION_STREAM_QUOTE_CAP
    )
    assert permitted.equity == UNLIMITED_STREAM_SYMBOL_CAP

    with pytest.raises(ValueError, match="option stream"):
        StreamBudget(
            equity=UNLIMITED_STREAM_SYMBOL_CAP, option=UNLIMITED_STREAM_SYMBOL_CAP
        )
    with pytest.raises(ValueError, match="option stream"):
        StreamBudget(
            equity=EQUITY_STREAM_SYMBOL_CAP, option=PAID_OPTION_STREAM_QUOTE_CAP + 1
        )


def test_a_budget_refuses_a_negative_cap() -> None:
    with pytest.raises(ValueError, match="cannot be negative"):
        StreamBudget(equity=-1, option=OPTION_STREAM_QUOTE_CAP)
    with pytest.raises(ValueError, match="cannot be negative"):
        StreamBudget(equity=EQUITY_STREAM_SYMBOL_CAP, option=-1)


def test_no_unqualified_cap_name_survives_in_the_runtime_either() -> None:
    """One name for two budgets is the habitat the original bug lived in.

    ``stream_symbol_cap_for_plan`` returned a single ``int`` for a two-budget
    world, and every call site had to pick which budget it meant. Re-adding
    either name -- as an alias, or as a convenience for "the" cap -- would
    compile and pass everything else here.
    """
    from corollary.engine import runtime as runtime_module

    assert not hasattr(runtime_module, "stream_symbol_cap_for_plan")
    assert not hasattr(runtime_module, "STREAM_SYMBOL_CAP")
    assert not hasattr(EngineRuntime, "stream_symbol_cap")
    assert "stream_symbol_cap_for_plan" not in runtime_module.__all__


def test_an_unknown_plan_reads_as_basic() -> None:
    """The restrictive direction: a typo must not unlock a feed nobody bought."""
    assert data_plan({"ALPACA_DATA_PLAN": "platinum"}) == "basic"
    assert data_plan({}) == "basic"
    assert data_plan({"ALPACA_DATA_PLAN": "  Algo_Trader_Plus "}) == "algo_trader_plus"


def test_the_plan_names_match_the_plan_of_record() -> None:
    """Pinned against ``api/routes/settings.py``, which owns the variable.

    The engine deliberately does not import the API layer, so this assertion
    is what stops the two spellings drifting apart.
    """
    from corollary.api.routes import settings as settings_route
    from corollary.engine import runtime as runtime_module

    assert runtime_module.BASIC_PLAN == settings_route.BASIC_PLAN
    assert runtime_module.PAID_PLAN == settings_route.PAID_PLAN
    assert runtime_module.ALPACA_DATA_PLAN_ENV == settings_route.ALPACA_DATA_PLAN_ENV


def test_the_plan_parsing_matches_the_plan_of_record() -> None:
    """The names are pinned above; this pins what the parser does with them.

    ``data_plan`` is a **re-implementation** of
    ``api/routes/settings.py:_plan``, not a copy of it: the engine
    deliberately does not import the API layer, and the two genuinely differ
    -- membership is tested against a mapping of labels there and a tuple of
    names here, the warning they log carries a different event name, and the
    prose around both is different. Only the *answers* have to agree, so
    answers are what this compares.

    **The plan of record is walked, not listed.** The drift that costs money
    is a third plan added to ``settings.py:_PLAN_LABELS`` and not to
    ``data_plan``'s ``(BASIC_PLAN, PAID_PLAN)``: Settings would report the
    new plan, the engine would read ``basic``, and the stream would cut at
    thirty symbols on an account that paid for more -- silently, because a
    symbol dropped for budget looks exactly like a symbol nobody subscribed.
    A fixed list of environments cannot see that. Iterating the mapping can,
    and fails here the moment it happens.
    """
    from corollary.api.routes import settings as settings_route

    cases: list[dict[str, str]] = [
        # Every plan Settings knows, spelled the way it knows it, plus the two
        # ways a hand-edited ``.env`` mangles one.
        *(
            {settings_route.ALPACA_DATA_PLAN_ENV: spelling}
            for plan in settings_route._PLAN_LABELS
            for spelling in (plan, plan.upper(), f"  {plan.title()}  ")
        ),
        {},
        {"ALPACA_DATA_PLAN": ""},
        {"ALPACA_DATA_PLAN": "   "},
        {"ALPACA_DATA_PLAN": "basic"},
        {"ALPACA_DATA_PLAN": "BASIC"},
        {"ALPACA_DATA_PLAN": "algo_trader_plus"},
        {"ALPACA_DATA_PLAN": "  Algo_Trader_Plus  "},
        {"ALPACA_DATA_PLAN": "platinum"},
        {"ALPACA_DATA_PLAN": "opra"},
        {"ALPACA_DATA_PLAN": "algo trader plus"},
        {"ALPACA_DATA_PLAN": "0"},
    ]
    for env in cases:
        assert data_plan(env) == settings_route._plan(env), env

    # Agreeing is not enough on its own: two parsers that both fell back to
    # basic would agree on every line of the loop above and be wrong
    # together. Each plan of record has to come back as *itself*.
    for plan in settings_route._PLAN_LABELS:
        assert data_plan({settings_route.ALPACA_DATA_PLAN_ENV: plan}) == plan


def occ(underlying: str, strike: int) -> str:
    """A plausible OCC symbol, so the option units really are option units."""
    return f"{underlying}261218C{strike * 1000:08d}"


def test_the_runtime_plans_each_stream_against_its_own_budget(
    runtime: EngineRuntime,
) -> None:
    """Thirty-one contracts fit. Thirty-one underlyings do not. One call, two caps."""
    contracts = [contract_unit(f"p{i}", [occ("AAA", 100 + i)]) for i in range(31)]
    underlyings = [underlying_unit(f"SYM{i}") for i in range(31)]

    plans = runtime.plan_stream_subscriptions(
        option_units=contracts, equity_units=underlyings
    )

    assert plans.option.cap == OPTION_STREAM_QUOTE_CAP == 200
    assert len(plans.option.subscribed) == 31
    assert plans.option.dropped == ()

    assert plans.equity.cap == EQUITY_STREAM_SYMBOL_CAP == 30
    assert len(plans.equity.subscribed) == 30
    assert plans.equity.not_streamed == 1


def test_an_upgraded_account_stops_dropping_equity_symbols_at_thirty(
    db_engine: Engine, clock: Clock
) -> None:
    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine),
        now=clock,
        env={"ALPACA_DATA_PLAN": "algo_trader_plus"},
    )
    units = [underlying_unit(f"SYM{i}") for i in range(31)]

    plans = runtime.plan_stream_subscriptions(option_units=[], equity_units=units)

    assert plans.equity.cap == UNLIMITED_STREAM_SYMBOL_CAP
    assert plans.equity.not_streamed == 0
    # And the other socket did not inherit the sentinel.
    assert plans.option.cap == PAID_OPTION_STREAM_QUOTE_CAP


def test_the_two_plans_report_one_not_streamed_figure(
    runtime: EngineRuntime,
) -> None:
    """One banner, not two: the reader asks whether anything held is unmarked.

    Which socket ran out is a detail for the log record, which already carries
    ``cap`` on every drop.
    """
    contracts = [
        contract_unit(f"p{i}", [occ("AAA", 100 + i)])
        for i in range(OPTION_STREAM_QUOTE_CAP + 2)
    ]
    underlyings = [
        underlying_unit(f"SYM{i}") for i in range(EQUITY_STREAM_SYMBOL_CAP + 3)
    ]

    plans = runtime.plan_stream_subscriptions(
        option_units=contracts, equity_units=underlyings
    )

    assert plans.option.not_streamed == 2
    assert plans.equity.not_streamed == 3
    assert plans.not_streamed == 5
    assert plans.message == "5 symbols not streamed"


def test_both_plans_of_one_call_carry_the_runtime_clock_and_one_correlation_id(
    runtime: EngineRuntime, clock: Clock
) -> None:
    """Two sockets, one decision. Two ids would make it read as two."""
    plans = runtime.plan_stream_subscriptions(
        option_units=[contract_unit("p0", [occ("AAPL", 150)])],
        equity_units=[underlying_unit("AAPL")],
    )

    assert plans.option.at == plans.equity.at == clock.now
    assert plans.option.correlation_id == plans.equity.correlation_id
    assert plans.option.correlation_id == "test-correlation-id"


def test_an_empty_book_is_two_empty_lists_rather_than_two_omissions(
    runtime: EngineRuntime,
) -> None:
    """A book with no positions is an ordinary state, and it is spelled out."""
    plans = runtime.plan_stream_subscriptions(option_units=[], equity_units=[])

    assert plans.option.subscribed == ()
    assert plans.equity.subscribed == ()
    assert plans.not_streamed == 0
    assert plans.message is None


def test_neither_unit_list_may_be_omitted(runtime: EngineRuntime) -> None:
    """The silent-choice failure ``cap`` was fixed for, one level up.

    An omitted list would be planned by nothing and counted by nothing.
    """
    contracts = [contract_unit("p0", [occ("AAPL", 150)])]
    underlyings = [underlying_unit("AAPL")]

    with pytest.raises(TypeError):
        runtime.plan_stream_subscriptions(option_units=contracts)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        runtime.plan_stream_subscriptions(equity_units=underlyings)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        runtime.plan_stream_subscriptions()  # type: ignore[call-arg]


def test_a_unit_list_handed_to_the_wrong_socket_is_refused(
    runtime: EngineRuntime,
) -> None:
    """Each unit list is checked against the socket it is handed to."""
    spreads = [
        contract_unit(f"p{index}", [occ("AAA", 100 + index), occ("AAA", 200 + index)])
        for index in range(5)
    ]
    underlyings = [underlying_unit(f"SYM{index}") for index in range(8)]

    with pytest.raises(ValueError, match="equity stream"):
        runtime.plan_stream_subscriptions(option_units=[], equity_units=spreads)


# --------------------------------------------------------------------------
# The Markets viewport hint -- step 15, decision 18
# --------------------------------------------------------------------------
#
# Rule 4 in one sentence: the UI displays limits, the engine enforces them,
# and a value that arrived from the client is never trusted. Applied to a
# stream budget rather than to a risk limit, because a client that could
# evict a held contract from the stream could make a position mark stale by
# scrolling. Every test below is that sentence from one angle.


def markets_visible_symbols(plans: StreamPlans) -> tuple[str, ...]:
    """Which symbols of a plan were admitted for the lowest tier alone."""
    return tuple(
        symbol
        for unit in plans.equity.admitted
        if unit.priority is SubscriptionPriority.MARKETS_VISIBLE
        for symbol in unit.symbols
    )


def hint_refusals(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The rule 8 records a refused viewport hint writes, in order."""
    return [
        record
        for record in caplog.records
        if record.__dict__.get("event") == "markets_visible_refused"
    ]


def test_a_viewport_hint_becomes_equity_units_at_the_lowest_tier(
    runtime: EngineRuntime,
) -> None:
    """The producer this step adds: a client's set, at ``MARKETS_VISIBLE``."""
    assert runtime.set_markets_visible(["NVDA", "TSLA"]).changed is True

    plans = runtime.plan_stream_subscriptions(option_units=[], equity_units=[])

    assert markets_visible_symbols(plans) == ("NVDA", "TSLA")
    assert plans.equity.subscribed == ("NVDA", "TSLA")
    # Every unit it produced is at the lowest tier and nowhere else.
    assert {unit.priority for unit in runtime.markets_visible_units()} == {
        SubscriptionPriority.MARKETS_VISIBLE
    }


def test_a_hint_naming_a_position_underlying_neither_promotes_nor_duplicates_it(
    runtime: EngineRuntime,
) -> None:
    """The position's own unit is what streams it, and it is still first."""
    runtime.set_markets_visible(["AAPL", "NVDA"])

    plans = runtime.plan_stream_subscriptions(
        option_units=[], equity_units=[underlying_unit("AAPL")]
    )

    # Subscribed once, not twice, and the position's own unit is what put it
    # there: ``subscribed`` is in order of first admission, and the position
    # underlying is ahead of every hint unit.
    assert plans.equity.subscribed == ("AAPL", "NVDA")
    assert plans.equity.admitted[0].priority is SubscriptionPriority.POSITION_UNDERLYING
    assert plans.equity.admitted[0].symbols == ("AAPL",)
    # The hint's own AAPL unit is admitted for free -- dedup, not promotion.
    # It spent no slot, so three units cost two, and dropping the hint would
    # not take AAPL off the socket.
    assert markets_visible_symbols(plans) == ("AAPL", "NVDA")
    assert len(plans.equity.admitted) == 3
    assert len(plans.equity.subscribed) == 2
    assert plans.equity.not_streamed == 0


def test_a_hint_filling_the_whole_budget_still_evicts_nothing_above_it(
    runtime: EngineRuntime,
) -> None:
    """The prefix cut runs in priority order and this tier is last."""
    runtime.set_markets_visible(
        [f"VIS{index}" for index in range(MAX_MARKETS_VISIBLE_SYMBOLS)]
    )
    underlyings = [underlying_unit(f"SYM{index}") for index in range(8)]

    plans = runtime.plan_stream_subscriptions(
        option_units=[], equity_units=underlyings
    )

    assert plans.equity.subscribed[:8] == tuple(f"SYM{index}" for index in range(8))
    assert len(plans.equity.subscribed) == EQUITY_STREAM_SYMBOL_CAP
    assert {drop.priority for drop in plans.equity.dropped} == {
        SubscriptionPriority.MARKETS_VISIBLE
    }
    # The banner stays silent; what the viewport lost is counted separately.
    assert plans.equity.not_streamed == 0
    assert plans.not_streamed == 0
    assert plans.message is None
    assert plans.equity.client_not_streamed == MAX_MARKETS_VISIBLE_SYMBOLS - (
        EQUITY_STREAM_SYMBOL_CAP - 8
    )
    assert plans.client_not_streamed == plans.equity.client_not_streamed


def test_an_oversized_hint_is_refused_whole_and_the_previous_one_stands(
    runtime: EngineRuntime, caplog: pytest.LogCaptureFixture
) -> None:
    """An unbounded client list is an unbounded allocation. Rule 8 on refusal."""
    caplog.set_level(logging.WARNING)
    runtime.set_markets_visible(["NVDA"])
    asked = [f"VIS{index}" for index in range(MAX_MARKETS_VISIBLE_SYMBOLS + 1)]

    assert runtime.set_markets_visible(asked).status is MarketsVisibleStatus.REFUSED
    assert runtime.markets_visible == ("NVDA",)

    records = hint_refusals(caplog)
    assert len(records) == 1
    assert records[0].__dict__["rule"]
    assert records[0].__dict__["at"]
    assert records[0].__dict__["correlation_id"]
    assert records[0].__dict__["asked"] == len(asked)
    assert records[0].__dict__["bound"] == MAX_MARKETS_VISIBLE_SYMBOLS


def test_an_occ_symbol_on_the_hint_is_refused_whole(
    runtime: EngineRuntime, caplog: pytest.LogCaptureFixture
) -> None:
    """A contract on the viewport hint is a caller bug, not a chain subscription."""
    caplog.set_level(logging.WARNING)

    assert (
        runtime.set_markets_visible(["NVDA", occ("AAPL", 150)]).status
        is MarketsVisibleStatus.REFUSED
    )
    assert runtime.markets_visible == ()

    records = hint_refusals(caplog)
    assert len(records) == 1
    assert records[0].__dict__["rule"]
    assert records[0].__dict__["at"]
    # Counts, never the client's strings: the log record is the durable
    # surface and nothing client-derived is spread into it unscrubbed.
    assert records[0].__dict__["asked"] == 2
    assert records[0].__dict__["refused"] == 1


def test_a_malformed_hint_symbol_is_refused_whole(
    runtime: EngineRuntime, caplog: pytest.LogCaptureFixture
) -> None:
    """The engine validates its own input even behind a validating transport."""
    caplog.set_level(logging.WARNING)

    for asked in (["NVDA", ""], ["NVDA", "nvda"], ["NVDA", "N V D A"], ["NVDA\n"]):
        assert runtime.set_markets_visible(asked).status is MarketsVisibleStatus.REFUSED
        assert runtime.markets_visible == ()

    assert len(hint_refusals(caplog)) == 4


def test_an_unchanged_hint_reports_no_change(runtime: EngineRuntime) -> None:
    """The client sends only on a changed set; the engine answers the same way.

    A re-plan costs a resubscribe, and a resubscribe is a gap in the marks.
    """
    assert runtime.set_markets_visible(["NVDA", "TSLA"]).changed is True
    assert runtime.set_markets_visible(["NVDA", "TSLA"]).changed is False
    # Order is the client's ranking, so a reordering *is* a change: it is
    # which rows keep their slots when the tail is cut.
    assert runtime.set_markets_visible(["TSLA", "NVDA"]).changed is True


def test_a_hint_dedupes_and_keeps_the_clients_order(runtime: EngineRuntime) -> None:
    """Order is the tie-break for the tail, so it is preserved, not sorted."""
    runtime.set_markets_visible(["TSLA", "NVDA", "TSLA"])

    assert runtime.markets_visible == ("TSLA", "NVDA")


def test_an_empty_hint_clears_the_tier(runtime: EngineRuntime) -> None:
    """Scrolling away, or leaving Markets, gives the slots back."""
    runtime.set_markets_visible(["NVDA"])

    assert runtime.set_markets_visible([]).changed is True
    assert runtime.markets_visible == ()
    assert runtime.markets_visible_units() == ()


def test_a_hint_is_dropped_by_the_owner_that_set_it(runtime: EngineRuntime) -> None:
    """A closed connection takes its own hint and nobody else's."""
    runtime.set_markets_visible(["NVDA"], owner="ws-1")

    # Somebody else's connection ending changes nothing.
    assert runtime.clear_markets_visible(owner="ws-2") is False
    assert runtime.markets_visible == ("NVDA",)

    assert runtime.clear_markets_visible(owner="ws-1") is True
    assert runtime.markets_visible == ()
    # Idempotent: the same connection ending twice is not a second change.
    assert runtime.clear_markets_visible(owner="ws-1") is False


def test_an_unchanged_hint_still_moves_its_ownership(runtime: EngineRuntime) -> None:
    """Two tabs showing the same rows: the hint follows the one that spoke last."""
    runtime.set_markets_visible(["NVDA"], owner="ws-1")
    assert runtime.set_markets_visible(["NVDA"], owner="ws-2").changed is False

    assert runtime.clear_markets_visible(owner="ws-1") is False
    assert runtime.markets_visible == ("NVDA",)
    assert runtime.clear_markets_visible(owner="ws-2") is True


def test_a_refused_hint_is_distinguishable_from_an_unchanged_one(
    runtime: EngineRuntime,
) -> None:
    """Three outcomes: applied, unchanged and refused (with a rule)."""
    applied = runtime.set_markets_visible(["NVDA"])
    assert applied.status is MarketsVisibleStatus.APPLIED
    assert applied.changed is True
    assert applied.rule is None

    unchanged = runtime.set_markets_visible(["NVDA"])
    assert unchanged.status is MarketsVisibleStatus.UNCHANGED
    assert unchanged.changed is False
    assert unchanged.rule is None

    refused = runtime.set_markets_visible(["NVDA", "nvda"])
    assert refused.status is MarketsVisibleStatus.REFUSED
    assert refused.changed is False
    assert refused.rule
    # Refused whole, and the previous hint stands.
    assert runtime.markets_visible == ("NVDA",)


def test_the_outcome_refuses_to_be_read_as_a_bare_bool(
    runtime: EngineRuntime,
) -> None:
    """Calling ``bool(outcome)`` raises ``TypeError``."""
    outcome = runtime.set_markets_visible(["NVDA"])

    with pytest.raises(TypeError, match="changed"):
        bool(outcome)


def test_a_hint_the_transport_admits_and_the_engine_does_not_is_refused(
    runtime: EngineRuntime, caplog: pytest.LogCaptureFixture
) -> None:
    """Seventeen characters passes the transport and is refused here."""
    caplog.set_level(logging.WARNING)
    gap_band = "ABCDEFGHIJKLMNOPQ"
    assert len(gap_band) == 17

    outcome = runtime.set_markets_visible(["NVDA", gap_band])

    assert outcome.status is MarketsVisibleStatus.REFUSED
    assert runtime.markets_visible == ()
    records = hint_refusals(caplog)
    assert len(records) == 1
    assert records[0].__dict__["asked"] == 2
    assert records[0].__dict__["refused"] == 1


@pytest.mark.risk
def test_a_viewport_hint_neither_halts_nor_resumes(
    runtime: EngineRuntime, db_engine: Engine
) -> None:
    """Rule 9: a re-plan is not a resume, and nothing here touches the switch."""
    runtime.start()
    runtime.halt(
        HaltDecision(
            rule=HaltRule.STREAM_CLOSED,
            reason="the market data stream closed (1006).",
            inputs={"detail": "1006"},
            at=T0,
        )
    )
    assert read_state(db_engine).halted is True

    runtime.set_markets_visible(["NVDA"])
    runtime.plan_stream_subscriptions(option_units=[], equity_units=[])

    assert read_state(db_engine).halted is True


# --------------------------------------------------------------------------
# The asyncio supervisor, and the lifespan
# --------------------------------------------------------------------------


@pytest.mark.risk
@pytest.mark.asyncio
async def test_the_supervisor_halts_without_anyone_ticking_it(
    db_engine: Engine, clock: Clock, notifier: SpyNotifier
) -> None:
    """The watchdog runs itself once the runtime is supervising."""
    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine),
        now=clock,
        notifier=notifier,
        env={},
        watchdog_interval_seconds=0.01,
    )
    runtime.start()
    runtime.record_message()
    clock.advance(120)
    runtime.supervise()
    for _ in range(100):
        await asyncio.sleep(0.01)
        if notifier.sent:
            break
    await runtime.aclose()

    assert len(notifier.sent) == 1
    assert read_state(db_engine).halted is True


@pytest.mark.asyncio
async def test_closing_a_runtime_that_never_supervised_is_fine(
    db_engine: Engine, clock: Clock
) -> None:
    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine), now=clock, env={}
    )
    runtime.start()
    await runtime.aclose()
