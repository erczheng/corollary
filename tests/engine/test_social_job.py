"""The ``social_attention`` job (Phase 3 step 9, U4): the walk, its start-up, its pace.

Spec ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
U4 and its *Testing* list (**U4, the job**), S1, S2, S4, S5 and S13. A fake
StockTwits stream and a wound clock throughout: no test here makes a request.

The fake stream (:class:`World`) answers ``since=X`` with the 30 messages
right after X, as the probe found, and the plain request with the newest 30.
Message ids are time-ordered across every symbol (:func:`mid`), as S4's
anchor argument needs.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ
from corollary.data.news import social_store
from corollary.data.news.social import (
    IncompleteReason,
    Window,
    WindowStatus,
    overnight_window,
    session_window,
    window_coverage,
)
from corollary.data.news.social_walk import (
    SOCIAL_IDLE_INTERVAL,
    SOCIAL_REQUEST_INTERVAL,
    SocialUnknownSymbols,
    SocialWalker,
)
from corollary.data.providers.stocktwits import (
    Refused,
    ShapeError,
    StreamCursor,
    StreamMessage,
    StreamPage,
    TransportFailed,
    UnknownSymbol,
)
from corollary.db.models import Base, SocialBucket, SocialCoverage
from corollary.db.session import create_db_engine, sqlite_url
from corollary.engine import scheduler as scheduler_module
from corollary.engine.scheduler import (
    ContextServices,
    JobSkipped,
    Scheduler,
    SocialCadence,
    context_jobs,
)

PAGE = 30


def et(y: int, mo: int, d: int, h: int, mi: int = 0, s: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, s, tzinfo=NYSE_TZ).astimezone(UTC)


# December 2026 is EST (UTC-5): Mon 14 .. Fri 18 are full sessions, Thu 24 a
# half-day closing 13:00 ET, Fri 25 a holiday.
MON_CLOSE = et(2026, 12, 14, 16)
TUE_OPEN = et(2026, 12, 15, 9, 30)
TUE_CLOSE = et(2026, 12, 15, 16)
WED_OPEN = et(2026, 12, 16, 9, 30)

_SEQ: dict[int, int] = {}


def mid(at: datetime) -> int:
    """A message id that sorts by creation time across every symbol (S4)."""
    second = int(at.timestamp())
    _SEQ[second] = _SEQ.get(second, 0) + 1
    assert _SEQ[second] < 1000
    return second * 1000 + _SEQ[second]


def id_floor(at: datetime) -> int:
    """An id below every message created at or after ``at``."""
    return int(at.timestamp()) * 1000


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, by: timedelta) -> None:
        self.now += by


Script = Callable[[str, int | None], StreamPage]


@dataclass
class World:
    """A fake StockTwits: every symbol's messages, served only once created."""

    clock: Clock
    messages: dict[str, list[StreamMessage]] = field(default_factory=dict)
    scripts: dict[str, Script] = field(default_factory=dict)
    calls: list[tuple[str, int | None, datetime]] = field(default_factory=list)
    block: asyncio.Event | None = None
    blocked: asyncio.Event = field(default_factory=asyncio.Event)

    def post(self, symbol: str, at: datetime) -> StreamMessage:
        message = StreamMessage(id=mid(at), created_at=at, label=None)
        self.messages.setdefault(symbol, []).append(message)
        return message

    def spread(self, symbol: str, start: datetime, end: datetime, count: int) -> list[StreamMessage]:
        step = (end - start) / count
        return [self.post(symbol, start + step * i) for i in range(count)]

    def page(self, symbol: str, since: int | None) -> StreamPage:
        visible = sorted(
            (m for m in self.messages.get(symbol, []) if m.created_at <= self.clock()),
            key=lambda m: m.id,
        )
        if since is None:
            chosen, more = visible[-PAGE:], len(visible) > PAGE
        else:
            after = [m for m in visible if m.id > since]
            chosen, more = after[:PAGE], len(after) > PAGE
        newest = max((m.id for m in chosen), default=None)
        oldest = min((m.id for m in chosen), default=None)
        return StreamPage(
            symbol=symbol,
            messages=tuple(reversed(chosen)),
            cursor=StreamCursor(more=more, since=newest, max=oldest),
            unknown_labels=(),
        )

    async def stream(self, symbol: str, *, since: int | None = None) -> StreamPage:
        self.calls.append((symbol, since, self.clock()))
        if self.block is not None:
            self.blocked.set()
            await self.block.wait()
        script = self.scripts.get(symbol)
        if script is not None:
            return script(symbol, since)
        return self.page(symbol, since)

    def calls_for(self, symbol: str) -> list[tuple[str, int | None, datetime]]:
        return [call for call in self.calls if call[0] == symbol]


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "social_job.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def members_of(*names: str) -> Callable[[], Any]:
    current = list(names)

    async def members() -> list[str]:
        return list(current)

    members.current = current  # type: ignore[attr-defined]
    return members


def walker_for(
    engine: Engine,
    world: World,
    members: Callable[[], Any],
    unknown: SocialUnknownSymbols | None = None,
) -> SocialWalker:
    return SocialWalker(
        session_factory=lambda: Session(engine),
        source=world,
        members=members,
        unknown=unknown if unknown is not None else SocialUnknownSymbols(),
        clock=world.clock,
    )


def seed_walk(engine: Engine, ticker: str, *, front: datetime, cursor: int, more: bool = False) -> None:
    """A stored walk whose coverage is ``[front, front]`` and whose cursor is ``cursor``."""
    with Session(engine) as session, session.begin():
        social_store.open_walk(session, ticker, start_at=front, cursor=cursor, at=front)
        if not more:
            social_store.apply_page(
                session, ticker, [], more=False, since=None, responded_at=front, requested_since=cursor
            )


def seed_anchor(
    engine: Engine, close: datetime, first_id: int, ticker: str = "ZZZ", *, lead: timedelta = timedelta(minutes=30)
) -> None:
    """A bucket row starting ``lead`` before ``close``: S4's anchor is its ``first_id``.

    The default is case 2's bucket, the last half hour; the cursor refresh
    reads the one before it (``REFRESH_ANCHOR_LEAD``).
    """
    with Session(engine) as session, session.begin():
        session.add(
            SocialBucket(
                ticker=ticker,
                bucket_start=close - lead,
                mentions=1,
                bullish=0,
                bearish=0,
                first_id=first_id,
            )
        )


def intervals(engine: Engine, ticker: str) -> list[tuple[datetime, datetime]]:
    with Session(engine) as session:
        return [
            (row.start_at, row.end_at)
            for row in session.scalars(
                select(SocialCoverage)
                .where(SocialCoverage.ticker == ticker)
                .order_by(SocialCoverage.start_at)
            )
        ]


def mentions(engine: Engine, ticker: str) -> int:
    with Session(engine) as session:
        return int(
            session.scalar(
                select(func.coalesce(func.sum(SocialBucket.mentions), 0)).where(
                    SocialBucket.ticker == ticker
                )
            )
        )


def cursor_of(engine: Engine, ticker: str) -> social_store.CursorState:
    with Session(engine) as session:
        state = social_store.read_cursor(session, ticker)
    assert state is not None
    return state


def coverage(engine: Engine, ticker: str, window: Window) -> tuple[WindowStatus, IncompleteReason | None]:
    with Session(engine) as session:
        (counts,) = social_store.load_symbol_counts(session, [ticker], rows_from=window.end)
    found = window_coverage(window, counts.intervals, stalled_since=counts.stalled_since)
    return found.status, found.reason


async def poll(walker: SocialWalker, clock: Clock, times: int, step: timedelta = SOCIAL_REQUEST_INTERVAL) -> list[BaseException]:
    """Run ``times`` slots ``step`` apart, collecting what each raised."""
    raised: list[BaseException] = []
    for _ in range(times):
        try:
            await walker.run()
        except (ShapeError, TransportFailed, Refused) as exc:
            raised.append(exc)
        clock.advance(step)
    return raised


async def drain(walker: SocialWalker, clock: Clock, limit: int = 200, step: timedelta = SOCIAL_REQUEST_INTERVAL) -> int:
    """Poll until no walk is behind; the number of slots it took."""
    for slot in range(1, limit + 1):
        await walker.run()
        clock.advance(step)
        if not walker.behind():
            return slot
    raise AssertionError(f"still behind after {limit} slots")


# --------------------------------------------------------------------------
# Resuming and starting (S4)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_walk_62_hours_behind_drains_and_its_coverage_stays_one_interval(engine: Engine) -> None:
    now = et(2026, 12, 14, 7, 0)
    front = now - timedelta(hours=62)
    clock = Clock(now)
    world = World(clock)
    world.post("AAPL", front - timedelta(minutes=5))
    cursor = world.messages["AAPL"][0].id
    seed_walk(engine, "AAPL", front=front, cursor=cursor)
    backlog = world.spread("AAPL", front + timedelta(minutes=1), now - timedelta(minutes=1), 200)

    walker = walker_for(engine, world, members_of("AAPL"))
    slots = await drain(walker, clock)

    assert world.calls[0][1] == cursor
    assert slots == 7  # 200 messages: six full pages, then 20 with more: false
    assert mentions(engine, "AAPL") == 200
    (only,) = intervals(engine, "AAPL")
    assert only[0] == front and only[1] >= backlog[-1].created_at


@pytest.mark.asyncio
@pytest.mark.parametrize("away", [timedelta(minutes=20), timedelta(hours=84.9)])
async def test_hd_quiet_for_five_days_but_covered_recently_resumes_with_no_gap(
    engine: Engine, away: timedelta
) -> None:
    """S4: behind is measured from the coverage end, never the newest message's time."""
    now = et(2026, 12, 17, 7, 0)
    clock = Clock(now)
    world = World(clock)
    newest = world.post("HD", now - timedelta(days=5))
    seed_walk(engine, "HD", front=now - away, cursor=newest.id)

    walker = walker_for(engine, world, members_of("HD"))
    await walker.run()

    assert world.calls == [("HD", newest.id, now)]
    (only,) = intervals(engine, "HD")
    assert only == (now - away, now)
    assert not walker.behind()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["already_in_set", "rejoining"])
async def test_a_walk_97_hours_behind_restarts_at_the_anchor_and_leaves_a_gap(
    engine: Engine, path: str
) -> None:
    start = et(2026, 12, 16, 7, 0)  # Wednesday; the previous close is Tuesday's
    old_front = start - timedelta(hours=97)
    clock = Clock(start)
    world = World(clock)
    old = world.post("AAPL", old_front - timedelta(minutes=1))
    anchor = mid(TUE_CLOSE - timedelta(minutes=25))
    seed_anchor(engine, TUE_CLOSE, anchor)
    world.post("AAPL", TUE_CLOSE + timedelta(hours=2))
    members = members_of("AAPL", "MSFT")
    if path == "already_in_set":
        seed_walk(engine, "AAPL", front=old_front, cursor=old.id)
        walker = walker_for(engine, world, members)
    else:
        # In the set and caught up at the old front, then out of it for 97 hours.
        clock.now = old_front
        seed_walk(engine, "AAPL", front=old_front - timedelta(minutes=1), cursor=old.id)
        walker = walker_for(engine, world, members)
        await walker.run()
        await walker.run()
        members.current.remove("AAPL")  # type: ignore[attr-defined]
        clock.now = start
        await walker.run()
        members.current.append("AAPL")  # type: ignore[attr-defined]
        world.calls.clear()

    await walker.run()  # MSFT has no walk and no messages: AAPL's front is older
    await walker.run()

    aapl = world.calls_for("AAPL")
    assert aapl[0][1] == anchor
    assert [i[0] for i in intervals(engine, "AAPL")][-1] == TUE_CLOSE
    assert len(intervals(engine, "AAPL")) == 2
    assert coverage(engine, "AAPL", session_window(date(2026, 12, 14))) == (
        WindowStatus.INCOMPLETE,
        IncompleteReason.GAP,
    )


@pytest.mark.asyncio
async def test_a_walk_97_hours_behind_with_no_anchor_starts_fresh(engine: Engine) -> None:
    """S4 case 3 after case 1. **Known spec contradiction**, asserted as U2 derives it.

    S4 and U4's *Testing* list say the windows under way after a fresh restart
    are ``started_late``; U2 and S6 derive ``gap`` for them, because the walk
    has an older interval. The owner decides; this pins what ships.
    """
    start = et(2026, 12, 16, 7, 0)
    old_front = start - timedelta(hours=97)
    clock = Clock(start)
    world = World(clock)
    old = world.post("AAPL", old_front - timedelta(minutes=1))
    seed_walk(engine, "AAPL", front=old_front, cursor=old.id)
    newest = world.post("AAPL", start - timedelta(hours=2))

    walker = walker_for(engine, world, members_of("AAPL"))
    await walker.run()

    assert world.calls == [("AAPL", None, start)]
    spans = intervals(engine, "AAPL")
    assert len(spans) == 2 and spans[-1][0] == newest.created_at
    assert cursor_of(engine, "AAPL").last_id == newest.id
    assert coverage(engine, "AAPL", overnight_window(date(2026, 12, 16))) == (
        WindowStatus.INCOMPLETE,
        IncompleteReason.GAP,
    )


@pytest.mark.asyncio
async def test_a_fresh_restart_that_continues_drains_from_the_stored_cursor(engine: Engine) -> None:
    """97 hours behind, no anchor, and the newest message at or before the front.

    U3 (as committed, 70cccf2) answers ``CONTINUED`` and never moves the
    cursor; U4 relies on nothing else: no gap, and the next poll asks from
    the stored cursor.
    """
    start = et(2026, 12, 16, 7, 0)
    old_front = start - timedelta(hours=97)
    clock = Clock(start)
    world = World(clock)
    newest = world.post("HD", old_front - timedelta(days=2))
    seed_walk(engine, "HD", front=old_front, cursor=newest.id)
    walker = walker_for(engine, world, members_of("HD"))

    await walker.run()
    later = world.post("HD", start + timedelta(minutes=10))
    clock.advance(timedelta(minutes=20))
    await walker.run()

    assert [call[1] for call in world.calls] == [None, newest.id]
    assert len(intervals(engine, "HD")) == 1
    assert cursor_of(engine, "HD").last_id == later.id


@pytest.mark.asyncio
async def test_a_joiner_starts_at_the_previous_close_and_its_overnight_and_session_complete(
    engine: Engine,
) -> None:
    clock = Clock(et(2026, 12, 15, 7, 0))
    world = World(clock)
    anchor = mid(MON_CLOSE - timedelta(minutes=20))
    seed_anchor(engine, MON_CLOSE, anchor)
    for at in (MON_CLOSE + timedelta(hours=2), et(2026, 12, 15, 8), et(2026, 12, 15, 12), et(2026, 12, 15, 15, 59)):
        world.post("NEW", at)

    walker = walker_for(engine, world, members_of("NEW"))
    await walker.run()
    assert world.calls[0][1] == anchor
    assert intervals(engine, "NEW")[0][0] == MON_CLOSE
    for _ in range(60):  # every ten minutes to 17:00 ET
        clock.advance(timedelta(minutes=10))
        await walker.run()

    assert len(intervals(engine, "NEW")) == 1
    assert mentions(engine, "NEW") == 4
    assert coverage(engine, "NEW", overnight_window(date(2026, 12, 15)))[0] is WindowStatus.COMPLETE
    assert coverage(engine, "NEW", session_window(date(2026, 12, 15)))[0] is WindowStatus.COMPLETE


@pytest.mark.asyncio
async def test_a_symbol_that_leaves_and_rejoins_within_96_hours_resumes_its_own_walk(
    engine: Engine,
) -> None:
    clock = Clock(et(2026, 12, 14, 11, 0))
    world = World(clock)
    first = world.post("AAPL", clock.now - timedelta(minutes=5))
    seed_walk(engine, "AAPL", front=clock.now - timedelta(minutes=1), cursor=first.id)
    members = members_of("AAPL", "MSFT")
    walker = walker_for(engine, world, members)
    await walker.run()  # MSFT: no walk, no anchor, a plain request
    await walker.run()  # AAPL: caught up
    members.current.remove("AAPL")  # type: ignore[attr-defined]
    clock.advance(timedelta(hours=50))
    away = world.post("AAPL", clock.now - timedelta(hours=10))
    await poll(walker, clock, 3)
    assert len(world.calls_for("AAPL")) == 1  # not polled while out of the set
    members.current.append("AAPL")  # type: ignore[attr-defined]
    await poll(walker, clock, 3)

    assert world.calls_for("AAPL")[1][1] == first.id
    assert len(intervals(engine, "AAPL")) == 1
    assert cursor_of(engine, "AAPL").last_id == away.id


@pytest.mark.asyncio
async def test_a_first_start_with_no_anchor_is_started_late(engine: Engine) -> None:
    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    newest = world.post("NEW", et(2026, 12, 15, 10, 30))
    walker = walker_for(engine, world, members_of("NEW"))
    await walker.run()

    assert world.calls == [("NEW", None, clock.now)]
    assert intervals(engine, "NEW") == [(newest.created_at, newest.created_at)]
    for window in (overnight_window(date(2026, 12, 15)), session_window(date(2026, 12, 15))):
        assert coverage(engine, "NEW", window) == (
            WindowStatus.INCOMPLETE,
            IncompleteReason.STARTED_LATE,
        )


# --------------------------------------------------------------------------
# No progress cannot starve the others (S5)
# --------------------------------------------------------------------------


def _empty_more(symbol: str, since: int | None) -> StreamPage:
    return StreamPage(symbol, (), StreamCursor(more=True, since=None, max=None), ())


def _shape(symbol: str, since: int | None) -> StreamPage:
    raise ShapeError("no messages array", symbol=symbol, status=200, content_type="application/json")


def _timeout(symbol: str, since: int | None) -> StreamPage:
    raise TransportFailed("transport failure (ReadTimeout)", symbol=symbol, status=None, content_type=None)


def _stale_page(created: datetime) -> Script:
    def answer(symbol: str, since: int | None) -> StreamPage:
        assert since is not None
        stale = StreamMessage(id=since, created_at=created, label=None)
        return StreamPage(symbol, (stale,), StreamCursor(more=False, since=since, max=since), ())

    return answer


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["empty_more", "stale_page", "shape_error", "transport_error"])
async def test_no_progress_on_a_cannot_starve_b_and_a_stalls_after_five(
    engine: Engine, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    start = et(2026, 12, 14, 18, 0)  # Monday evening: outside the 20-second stretch
    clock = Clock(start)
    world = World(clock)
    a_seen = world.post("A", MON_CLOSE + timedelta(minutes=1))
    b_seen = world.post("B", MON_CLOSE + timedelta(minutes=1))
    seed_walk(engine, "A", front=MON_CLOSE + timedelta(minutes=5), cursor=a_seen.id, more=True)
    seed_walk(engine, "B", front=MON_CLOSE + timedelta(minutes=5), cursor=b_seen.id, more=True)
    world.spread("B", MON_CLOSE + timedelta(minutes=10), start - timedelta(minutes=10), 10 * PAGE)
    world.scripts["A"] = {
        "empty_more": _empty_more,
        "stale_page": _stale_page(MON_CLOSE),
        "shape_error": _shape,
        "transport_error": _timeout,
    }[kind]
    walker = walker_for(engine, world, members_of("A", "B"))
    cadence = SocialCadence(walker)

    # A transport error counts only once another symbol has answered since
    # A's previous poll; A is polled first, before B ever has.
    uncounted = 1 if kind == "transport_error" else 0
    caplog.set_level(logging.INFO)
    await poll(walker, clock, 40)

    order = [call[0] for call in world.calls]
    a_times = [call[2] for call in world.calls_for("A")]
    # A goes to the back after every no-progress poll: never twice running
    # while B can be polled, so B is polled on every cycle.
    assert "AA" not in "".join(order[: 2 * (5 + uncounted)])
    # B drained to current, and is complete for Monday's close onwards.
    assert mentions(engine, "B") == 10 * PAGE
    assert cursor_of(engine, "B").more is False
    # A stalled at its fifth no-progress poll, said once.
    state = cursor_of(engine, "A")
    assert state.stalled_since == a_times[4 + uncounted]
    assert state.no_progress >= 5
    stalled = [r for r in caplog.records if getattr(r, "event", None) == "social_walk_stalled"]
    assert len(stalled) == 1
    # Stalled: polled at most hourly, it neither holds the pace nor blocks the close.
    assert len(a_times) == 5 + uncounted
    assert not walker.behind()
    assert walker.walks_past(MON_CLOSE)
    assert cadence.next_run(clock.now) == clock.now + SOCIAL_IDLE_INTERVAL
    await poll(walker, clock, 70, step=SOCIAL_IDLE_INTERVAL)
    a_times = [call[2] for call in world.calls_for("A")]
    assert len(a_times) == 6 + uncounted
    assert a_times[-1] - a_times[-2] >= timedelta(hours=1)
    assert len(intervals(engine, "A")) == 1


@pytest.mark.asyncio
async def test_a_transport_error_does_not_count_when_b_fails_too(engine: Engine) -> None:
    """A network-wide outage: nothing counts toward the five, so nothing stalls."""
    clock = Clock(et(2026, 12, 14, 18, 0))
    world = World(clock)
    for name in ("A", "B"):
        seen = world.post(name, MON_CLOSE)
        seed_walk(engine, name, front=MON_CLOSE + timedelta(minutes=5), cursor=seen.id, more=True)
        world.scripts[name] = _timeout
    walker = walker_for(engine, world, members_of("A", "B"))

    raised = await poll(walker, clock, 20)

    assert len(raised) == 20
    for name in ("A", "B"):
        state = cursor_of(engine, name)
        assert (state.no_progress, state.stalled_since) == (0, None)
    assert walker.behind()


@pytest.mark.asyncio
async def test_a_stalled_walk_resumes_on_progress_and_its_windows_still_complete(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 15, 1, 0))
    world = World(clock)
    seen = world.post("A", MON_CLOSE + timedelta(minutes=1))
    seed_walk(engine, "A", front=MON_CLOSE + timedelta(minutes=5), cursor=seen.id, more=True)
    world.scripts["A"] = _empty_more
    walker = walker_for(engine, world, members_of("A"))
    await poll(walker, clock, 5)
    assert cursor_of(engine, "A").stalled_since is not None

    caplog.set_level(logging.INFO)
    world.post("A", et(2026, 12, 15, 2, 0))
    del world.scripts["A"]
    clock.advance(timedelta(hours=1))
    await walker.run()

    state = cursor_of(engine, "A")
    assert (state.stalled_since, state.no_progress) == (None, 0)
    assert [r for r in caplog.records if getattr(r, "event", None) == "social_walk_resumed"]
    clock.now = WED_OPEN + timedelta(minutes=5)
    await walker.run()
    assert coverage(engine, "A", overnight_window(date(2026, 12, 16)))[0] is WindowStatus.COMPLETE
    assert len(intervals(engine, "A")) == 1


@pytest.mark.asyncio
async def test_a_repeated_duplicate_id_page_is_a_shape_error_not_a_crash(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #66: U1 accepts an id twice and U2's tally raises a plain ValueError on it.

    The job checks before any transaction, so the page never reaches
    ``apply_page`` and no page transaction is rolled back under the record:
    each poll's no-progress record is its own transaction, the fifth stalls
    the walk, and the panel reads ``stalled``, never ``counting``.
    """
    from corollary.data.news import social_walk

    def no_page_transaction(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a page with an id twice reached apply_page")

    monkeypatch.setattr(social_walk, "apply_page", no_page_transaction)
    clock = Clock(et(2026, 12, 14, 18, 0))
    world = World(clock)
    seen = world.post("A", MON_CLOSE)
    seed_walk(engine, "A", front=MON_CLOSE + timedelta(minutes=5), cursor=seen.id, more=True)
    twin = StreamMessage(id=seen.id + 5, created_at=MON_CLOSE + timedelta(minutes=6), label=None)
    world.scripts["A"] = lambda s, since: StreamPage(s, (twin, twin), StreamCursor(None, None, None), ())
    walker = walker_for(engine, world, members_of("A"))

    raised = await poll(walker, clock, 5)

    assert [type(exc) for exc in raised] == [ShapeError] * 5
    state = cursor_of(engine, "A")
    assert (state.stalled_since, state.no_progress) == (world.calls[4][2], 5)
    assert mentions(engine, "A") == 0
    assert coverage(engine, "A", session_window(date(2026, 12, 15))) == (
        WindowStatus.INCOMPLETE,
        IncompleteReason.STALLED,
    )


# --------------------------------------------------------------------------
# A fresh walk that keeps failing stalls too, in memory (S5)
# --------------------------------------------------------------------------
#
# PR #69's Deep review (tree 9fb3cade): a fresh walk asks with no ``since``
# (S4 case 3, or a restart past 96 h with no anchor), and the store records no
# poll that sent none. So these tests run the fresh path, not a seeded walk:
# the walker itself has to count the failures toward S5's five-poll stall.


def _twin_page(symbol: str, since: int | None) -> StreamPage:
    twin = StreamMessage(id=id_floor(MON_CLOSE) + 7, created_at=MON_CLOSE, label=None)
    return StreamPage(symbol, (twin, twin), StreamCursor(None, None, None), ())


def _events(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == event]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["shape_error", "duplicate_id", "transport_error"])
async def test_a_fresh_walk_that_keeps_failing_stalls_in_memory_at_the_fifth(
    engine: Engine, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    """A has no walk and no anchor; B has a ten-page backlog and answers.

    Before the fix A stayed "behind" forever: the 20-second pace held, and
    every stop logged ``social_stopped_behind``.
    """
    start = et(2026, 12, 14, 18, 0)  # Monday evening: outside the 20-second stretch
    clock = Clock(start)
    world = World(clock)
    b_seen = world.post("B", MON_CLOSE + timedelta(minutes=1))
    seed_walk(engine, "B", front=MON_CLOSE + timedelta(minutes=5), cursor=b_seen.id, more=True)
    world.spread("B", MON_CLOSE + timedelta(minutes=10), start - timedelta(minutes=10), 10 * PAGE)
    world.scripts["A"] = {
        "shape_error": _shape,
        "duplicate_id": _twin_page,
        "transport_error": _timeout,
    }[kind]
    walker = walker_for(engine, world, members_of("A", "B"))
    cadence = SocialCadence(walker)
    # A fresh walk sorts first (no front), so A's first transport error comes
    # before B has ever answered: the whole network might be down, uncounted.
    uncounted = 1 if kind == "transport_error" else 0
    caplog.set_level(logging.INFO)

    await poll(walker, clock, 40)

    a_calls = world.calls_for("A")
    assert a_calls and all(call[1] is None for call in a_calls)  # every one a plain request
    a_times = [call[2] for call in a_calls]
    # Rotation: a failed fresh poll never takes the next slot while B is eligible.
    order = "".join(call[0] for call in world.calls)
    assert "AA" not in order[: 2 * (5 + uncounted)]
    assert mentions(engine, "B") == 10 * PAGE
    # Stalled at the fifth counted failure, said once, and held in memory.
    stalled = _events(caplog, "social_walk_stalled")
    assert len(stalled) == 1
    line = stalled[0]
    assert line.levelno == logging.WARNING
    assert getattr(line, "ticker") == "A"
    assert getattr(line, "cursor") is None
    assert getattr(line, "kind") == ("transport_error" if kind == "transport_error" else "shape_error")
    assert getattr(line, "count") == 5
    assert getattr(line, "stalled_since") == a_times[4 + uncounted].isoformat()
    assert getattr(line, "held_in") == "memory"
    assert getattr(line, "rule")
    assert getattr(line, "inputs")["symbol"] == "A"
    assert getattr(line, "correlation_id")
    assert len(a_times) == 5 + uncounted
    with Session(engine) as session:
        assert social_store.read_cursor(session, "A") is None  # nothing to write it to
    # It left "behind": the pace and the close condition release, the drain
    # says it caught up, and a stop now is not a stop while behind.
    assert not walker.behind()
    assert walker.walks_past(MON_CLOSE)
    assert cadence.next_run(clock.now) == clock.now + SOCIAL_IDLE_INTERVAL
    assert len(_events(caplog, "social_drain_caught_up")) == 1
    walker.stopped()
    assert _events(caplog, "social_stopped_behind") == []
    # And it is polled at most hourly, without a second stall line.
    await poll(walker, clock, 70, step=SOCIAL_IDLE_INTERVAL)
    a_times = [call[2] for call in world.calls_for("A")]
    assert len(a_times) == 6 + uncounted
    assert a_times[-1] - a_times[-2] >= timedelta(hours=1)
    assert len(_events(caplog, "social_walk_stalled")) == 1


@pytest.mark.asyncio
async def test_a_network_wide_outage_on_fresh_walks_counts_nothing_and_stalls_nothing(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 14, 18, 0))
    world = World(clock)
    for name in ("A", "B"):
        world.scripts[name] = _timeout
    walker = walker_for(engine, world, members_of("A", "B"))
    caplog.set_level(logging.INFO)

    raised = await poll(walker, clock, 20)

    assert len(raised) == 20
    assert all(call[1] is None for call in world.calls)
    assert len(world.calls_for("A")) == len(world.calls_for("B")) == 10
    assert _events(caplog, "social_walk_stalled") == []
    assert walker.behind()


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["opened", "empty"])
async def test_a_fresh_walk_stalled_in_memory_resumes_on_the_first_usable_plain_answer(
    engine: Engine, caplog: pytest.LogCaptureFixture, answer: str
) -> None:
    """``opened``: the answer opens the walk. ``empty``: a well-formed empty
    plain answer, the fresh path's counterpart of the store's ``EMPTY``, which
    the store counts as progress; the walk stays fresh and is not behind."""
    caplog.set_level(logging.INFO)
    clock = Clock(et(2026, 12, 15, 1, 0))
    world = World(clock)
    world.scripts["A"] = _shape
    walker = walker_for(engine, world, members_of("A"))
    await poll(walker, clock, 5)
    stalled_at = world.calls[4][2]
    assert len(_events(caplog, "social_walk_stalled")) == 1
    assert not walker.behind()

    del world.scripts["A"]
    newest = world.post("A", et(2026, 12, 15, 1, 30)) if answer == "opened" else None
    await walker.run()  # not an hour since the fifth: nothing is asked
    assert len(world.calls) == 5
    clock.now = stalled_at + timedelta(hours=1)
    await walker.run()

    assert len(world.calls) == 6
    resumed = _events(caplog, "social_walk_resumed")
    assert len(resumed) == 1
    line = resumed[0]
    assert getattr(line, "ticker") == "A"
    assert getattr(line, "stalled_since") == stalled_at.isoformat()
    assert getattr(line, "reason") == "progress"
    assert getattr(line, "held_in") == "memory"
    assert getattr(line, "rule")
    assert getattr(line, "inputs")["symbol"] == "A"
    if newest is not None:
        assert getattr(line, "cursor") == newest.id
        state = cursor_of(engine, "A")
        assert (state.last_id, state.stalled_since, state.no_progress) == (newest.id, None, 0)
        assert intervals(engine, "A") == [(newest.created_at, newest.created_at)]
    else:
        assert getattr(line, "cursor") is None
        assert not walker.behind()

    # Cleared, counter and all: polled every slot again, and four more
    # failures do not stall it a second time.
    world.scripts["A"] = _shape
    await poll(walker, clock, 4)
    assert len(world.calls) == 10
    assert len(_events(caplog, "social_walk_stalled")) == 1


# --------------------------------------------------------------------------
# The cursor refresh (S4)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_caught_up_walk_sends_the_anchor_and_counts_what_the_cursor_would(engine: Engine) -> None:
    clock = Clock(et(2026, 12, 15, 7, 0))
    world = World(clock)
    last = world.post("HD", et(2026, 12, 14, 10, 0))
    anchor = mid(MON_CLOSE - timedelta(minutes=55))
    seed_anchor(engine, MON_CLOSE, anchor, lead=social_store.REFRESH_ANCHOR_LEAD)
    seed_walk(engine, "HD", front=et(2026, 12, 14, 18, 5), cursor=last.id)
    world.post("HD", et(2026, 12, 15, 6, 0))
    expected = len(world.page("HD", last.id).messages)

    walker = walker_for(engine, world, members_of("HD"))
    await walker.run()

    assert world.calls[0][1] == anchor
    assert mentions(engine, "HD") == expected == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stopped", "close"),
    [(et(2026, 12, 15, 12, 0), MON_CLOSE), (et(2026, 12, 15, 18, 5), TUE_CLOSE)],
)
async def test_hd_stopped_tuesday_sends_the_anchor_of_the_close_before_its_front(
    engine: Engine, stopped: datetime, close: datetime
) -> None:
    """Monday 10:00's message, the app stopped Tuesday: Wednesday never sends Monday 10:00's id."""
    clock = Clock(et(2026, 12, 16, 7, 0))
    world = World(clock)
    last = world.post("HD", et(2026, 12, 14, 10, 0))
    anchors = {MON_CLOSE: mid(MON_CLOSE - timedelta(minutes=55)), TUE_CLOSE: mid(TUE_CLOSE - timedelta(minutes=55))}
    for at, first_id in anchors.items():
        seed_anchor(engine, at, first_id, lead=social_store.REFRESH_ANCHOR_LEAD)
    seed_walk(engine, "HD", front=stopped, cursor=last.id)

    walker = walker_for(engine, world, members_of("HD"))
    await walker.run()

    assert world.calls[0][1] == anchors[close] != last.id


@pytest.mark.asyncio
async def test_with_no_anchor_the_cursor_is_kept(engine: Engine) -> None:
    clock = Clock(et(2026, 12, 15, 7, 0))
    world = World(clock)
    last = world.post("HD", et(2026, 12, 14, 10, 0))
    seed_walk(engine, "HD", front=et(2026, 12, 14, 18, 5), cursor=last.id)
    walker = walker_for(engine, world, members_of("HD"))
    await walker.run()
    assert world.calls[0][1] == last.id


# --------------------------------------------------------------------------
# Stopped mid-drain (S5, S13)
# --------------------------------------------------------------------------


def _summaries(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == event]


@pytest.mark.asyncio
async def test_stopped_between_two_pages_keeps_every_page_and_says_so(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    from tests.engine.test_scheduler import FakeClock, no_secrets, run_until_parked

    start = et(2026, 12, 19, 9, 45)  # the Saturday app
    clock = FakeClock(start, stop_at=start + timedelta(seconds=70), wait_for_threads=True)
    world = World(Clock(start))
    world.clock = clock  # type: ignore[assignment]
    seen = world.post("AAPL", et(2026, 12, 18, 18, 0))
    seed_walk(engine, "AAPL", front=et(2026, 12, 18, 18, 5), cursor=seen.id, more=True)
    world.spread("AAPL", et(2026, 12, 18, 18, 10), start - timedelta(minutes=5), 10 * PAGE)
    services = _services(engine, world, markets=("AAPL",))
    job = scheduler_module._social_job(services, clock)

    caplog.set_level(logging.INFO)
    await run_until_parked(Scheduler([job], secrets=no_secrets, clock=clock, sleep=clock.sleep), clock)

    assert len(world.calls) == 3  # 09:45:20, :40, 09:46:00
    assert mentions(engine, "AAPL") == 3 * PAGE
    (said,) = _summaries(caplog, "social_stopped_behind")
    assert said.levelno == logging.INFO
    assert getattr(said, "requests") == 3
    assert getattr(said, "messages") == 3 * PAGE
    assert getattr(said, "oldest_front") is not None
    assert getattr(said, "correlation_id")
    stored = cursor_of(engine, "AAPL").last_id

    later = Clock(et(2026, 12, 21, 7, 0))
    world.clock = later
    world.calls.clear()
    await walker_for(engine, world, members_of("AAPL")).run()
    assert world.calls[0][1] == stored
    assert len(intervals(engine, "AAPL")) == 1


@pytest.mark.asyncio
async def test_stopped_during_a_request_writes_nothing_for_it(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 19, 9, 45))
    world = World(clock)
    seen = world.post("AAPL", et(2026, 12, 18, 18, 0))
    seed_walk(engine, "AAPL", front=et(2026, 12, 18, 18, 5), cursor=seen.id, more=True)
    world.spread("AAPL", et(2026, 12, 18, 18, 10), clock.now - timedelta(minutes=5), 3 * PAGE)
    walker = walker_for(engine, world, members_of("AAPL"))
    await walker.run()
    after_one = cursor_of(engine, "AAPL").last_id

    world.block = asyncio.Event()
    task = asyncio.create_task(walker.run())
    await asyncio.wait_for(world.blocked.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    caplog.set_level(logging.INFO)
    walker.stopped()

    assert cursor_of(engine, "AAPL").last_id == after_one
    assert mentions(engine, "AAPL") == PAGE
    (said,) = _summaries(caplog, "social_stopped_behind")
    assert getattr(said, "requests") == 2
    world.block = None
    world.calls.clear()
    await walker_for(engine, world, members_of("AAPL")).run()
    assert world.calls[0][1] == after_one
    assert len(intervals(engine, "AAPL")) == 1


@pytest.mark.asyncio
async def test_a_drain_that_catches_up_logs_one_summary_and_a_caught_up_stop_logs_none(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 15, 7, 0))
    world = World(clock)
    seen = world.post("AAPL", MON_CLOSE)
    seed_walk(engine, "AAPL", front=MON_CLOSE + timedelta(minutes=5), cursor=seen.id, more=True)
    world.spread("AAPL", MON_CLOSE + timedelta(minutes=10), clock.now - timedelta(minutes=5), 45)
    walker = walker_for(engine, world, members_of("AAPL"))
    caplog.set_level(logging.INFO)

    await drain(walker, clock)
    await poll(walker, clock, 3)
    walker.stopped()

    (said,) = _summaries(caplog, "social_drain_caught_up")
    assert (getattr(said, "requests"), getattr(said, "messages")) == (2, 45)
    # Hyphenated: a bare 32-hex id is redacted from logs/app.log as a key's shape.
    assert str(uuid.UUID(getattr(said, "correlation_id"))) == getattr(said, "correlation_id")
    assert not _summaries(caplog, "social_stopped_behind")


@pytest.mark.asyncio
async def test_a_session_that_closes_while_the_job_runs_logs_one_summary(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 15, 15, 50))
    world = World(clock)
    seen = world.post("AAPL", et(2026, 12, 15, 15, 0))
    seed_walk(engine, "AAPL", front=TUE_OPEN - timedelta(minutes=1), cursor=seen.id, more=True)
    seed_walk(engine, "MSFT", front=TUE_OPEN - timedelta(minutes=1), cursor=seen.id + 1, more=True)
    world.post("AAPL", et(2026, 12, 15, 15, 55))
    walker = walker_for(engine, world, members_of("AAPL", "MSFT"))
    caplog.set_level(logging.INFO)

    await poll(walker, clock, 60)  # to 16:10 ET

    (said,) = _summaries(caplog, "social_session_closed")
    assert getattr(said, "session") == "2026-12-15"
    # Each walk's session window completed once inside this period.
    assert getattr(said, "windows_completed") == 2
    assert getattr(said, "correlation_id")


# --------------------------------------------------------------------------
# Priority (S5)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_oldest_front_goes_first_so_the_overnight_completes_before_the_session(
    engine: Engine,
) -> None:
    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    for name, front in (("A", MON_CLOSE - timedelta(hours=1)), ("B", MON_CLOSE)):
        seen = world.post(name, front - timedelta(minutes=1))
        seed_walk(engine, name, front=front, cursor=seen.id, more=True)
        world.spread(name, front + timedelta(minutes=1), clock.now - timedelta(minutes=1), 4 * PAGE)
    walker = walker_for(engine, world, members_of("A", "B"))

    chosen_fronts: list[tuple[str, datetime, datetime]] = []
    for _ in range(12):
        with Session(engine) as session:
            fronts = {n: social_store.read_front(session, n) for n in ("A", "B")}
        before = len(world.calls)
        await walker.run()
        clock.advance(SOCIAL_REQUEST_INTERVAL)
        (name, _, _), = world.calls[before:]
        other = "B" if name == "A" else "A"
        chosen_fronts.append((name, fronts[name], fronts[other]))  # type: ignore[arg-type]

    assert chosen_fronts[0][0] == "A"
    for name, mine, theirs in chosen_fronts:
        if not cursor_of(engine, "A").more and not cursor_of(engine, "B").more:
            break
        assert mine <= theirs, (name, mine, theirs)
    for name in ("A", "B"):
        assert coverage(engine, name, overnight_window(date(2026, 12, 15)))[0] is WindowStatus.COMPLETE


# --------------------------------------------------------------------------
# Pace (S5) and SocialCadence (S13)
# --------------------------------------------------------------------------


@dataclass
class Pace:
    """A stand-in for the walker's state, as :class:`SocialCadence` reads it."""

    is_behind: bool = False
    past: bool = True
    resume: datetime | None = None
    asked: list[datetime] = field(default_factory=list)

    def configured(self) -> bool:
        return True

    def resume_at(self) -> datetime | None:
        return self.resume

    def behind(self) -> bool:
        return self.is_behind

    def walks_past(self, instant: datetime) -> bool:
        self.asked.append(instant)
        return self.past


def test_pace_07_44_is_60_seconds_and_07_45_is_20() -> None:
    cadence = SocialCadence(Pace())
    assert cadence.next_run(et(2026, 12, 15, 7, 44)) == et(2026, 12, 15, 7, 45)
    assert cadence.next_run(et(2026, 12, 15, 7, 44, 30)) == et(2026, 12, 15, 7, 45)  # clamped to the stretch
    assert cadence.next_run(et(2026, 12, 15, 7, 45)) == et(2026, 12, 15, 7, 45, 20)
    assert cadence.next_run(et(2026, 12, 15, 12, 0)) == et(2026, 12, 15, 12, 0, 20)


def test_pace_holds_20_seconds_past_the_close_until_every_walk_has_passed_it() -> None:
    pace = Pace(past=False)
    cadence = SocialCadence(pace)
    assert cadence.next_run(et(2026, 12, 15, 16, 3)) == et(2026, 12, 15, 16, 3, 20)
    assert pace.asked[-1] == TUE_CLOSE
    pace.past = True
    assert cadence.next_run(et(2026, 12, 15, 16, 3)) == et(2026, 12, 15, 16, 4)


@pytest.mark.parametrize(
    "at",
    [et(2026, 12, 15, 20, 0), et(2026, 12, 19, 12, 0), et(2026, 12, 15, 6, 0)],
    ids=["evening_tail", "caught_up_weekend", "before_07_45"],
)
def test_pace_is_60_seconds_caught_up_outside_the_stretch_and_20_while_behind(at: datetime) -> None:
    assert SocialCadence(Pace()).next_run(at) == at + SOCIAL_IDLE_INTERVAL
    assert SocialCadence(Pace(is_behind=True)).next_run(at) == at + SOCIAL_REQUEST_INTERVAL


def test_social_cadence_across_a_half_day_and_the_holiday_after_it() -> None:
    pace = Pace(past=False)
    cadence = SocialCadence(pace)
    half_close = et(2026, 12, 24, 13, 0)
    assert cadence.next_run(et(2026, 12, 24, 12, 0)) == et(2026, 12, 24, 12, 0, 20)
    assert cadence.next_run(et(2026, 12, 24, 13, 3)) == et(2026, 12, 24, 13, 3, 20)
    assert pace.asked[-1] == half_close  # the calendar's 13:00, never 16:00
    pace.past = True
    assert cadence.next_run(et(2026, 12, 24, 13, 3)) == et(2026, 12, 24, 13, 4)
    assert cadence.next_run(et(2026, 12, 25, 12, 0)) == et(2026, 12, 25, 12, 1)  # the holiday
    # Thu 13:00 ET to Mon 09:30 ET is 92.5 hours; 90% of it is Mon 00:15 ET.
    stretch = et(2026, 12, 28, 0, 15)
    assert cadence.next_run(stretch - timedelta(seconds=30)) == stretch
    assert cadence.next_run(stretch) == stretch + SOCIAL_REQUEST_INTERVAL


def test_social_cadence_across_a_weekend() -> None:
    cadence = SocialCadence(Pace())
    # Fri 16:00 ET to Mon 09:30 ET is 65.5 hours; 90% of it is Mon 02:57 ET.
    stretch = et(2026, 12, 21, 2, 57)
    assert cadence.next_run(et(2026, 12, 20, 12, 0)) == et(2026, 12, 20, 12, 1)
    assert cadence.next_run(stretch - timedelta(seconds=30)) == stretch
    assert cadence.next_run(stretch) == stretch + SOCIAL_REQUEST_INTERVAL


def test_social_cadence_across_the_clock_change() -> None:
    cadence = SocialCadence(Pace())
    # Fri 30 Oct 16:00 EDT (20:00Z) to Mon 2 Nov 09:30 EST (14:30Z): 66.5 real
    # hours, so 90% is 07:51Z -- 02:51 EST, not the 02:57 a wall-clock sum gives.
    stretch = datetime(2026, 11, 2, 7, 51, tzinfo=UTC)
    assert cadence.next_run(stretch - timedelta(seconds=30)) == stretch
    assert cadence.next_run(stretch) == stretch + SOCIAL_REQUEST_INTERVAL
    # 07:45 ET is 11:45Z before the change and 12:45Z after it.
    for at in (datetime(2026, 10, 28, 11, 45, tzinfo=UTC), datetime(2026, 11, 3, 12, 45, tzinfo=UTC)):
        assert cadence.next_run(at - timedelta(minutes=1)) == at
        assert cadence.next_run(at) == at + SOCIAL_REQUEST_INTERVAL


def test_a_refusal_s_resume_time_is_the_next_run() -> None:
    resume = et(2026, 12, 15, 14, 20)
    cadence = SocialCadence(Pace(is_behind=True, resume=resume))
    assert cadence.next_run(et(2026, 12, 15, 14, 5)) == resume
    assert cadence.next_run(resume) == resume + SOCIAL_REQUEST_INTERVAL


# --------------------------------------------------------------------------
# Refusals (S5) through the scheduler: what U5's route reads
# --------------------------------------------------------------------------


def _services(engine: Engine, world: Any, *, markets: Sequence[str], **extra: Any) -> ContextServices:
    async def no_positions() -> frozenset[str]:
        return frozenset()

    return ContextServices(
        session_factory=lambda: Session(engine),
        funds=(),
        markets=tuple(markets),
        position_underlyings=no_positions,
        stocktwits=world,
        **extra,
    )


@pytest.mark.asyncio
async def test_a_refusal_pauses_15_minutes_and_three_in_an_hour_stop_until_two_hours_on(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    from tests.engine.test_scheduler import FakeClock, no_secrets, run_until_parked

    start = et(2026, 12, 15, 14, 5)
    first = start + SOCIAL_REQUEST_INTERVAL
    clock = FakeClock(start, stop_at=first + timedelta(minutes=31), wait_for_threads=True)
    world = World(Clock(start))
    world.clock = clock  # type: ignore[assignment]

    def refuse(symbol: str, since: int | None) -> StreamPage:
        raise Refused("rate limited", symbol=symbol, status=429, content_type="application/json")

    world.scripts["AAPL"] = refuse
    job = scheduler_module._social_job(_services(engine, world, markets=("AAPL",)), clock)
    scheduler = Scheduler([job], secrets=no_secrets, clock=clock, sleep=clock.sleep)
    caplog.set_level(logging.INFO)
    await run_until_parked(scheduler, clock)

    assert [call[2] for call in world.calls] == [first, first + timedelta(minutes=15), first + timedelta(minutes=30)]
    status = scheduler.status()["social_attention"]
    assert status.last_error_type == "Refused"
    assert status.failing
    # The record is read after aclose, which clears nothing: the last answer stands.
    assert status.next_run == first + timedelta(hours=2)
    refused = _summaries(caplog, "stocktwits_refused")
    assert len(refused) == 3 and all(r.levelno == logging.WARNING for r in refused)
    assert (getattr(refused[0], "status"), getattr(refused[0], "content_type")) == (429, "application/json")
    failed = _summaries(caplog, "context_job_failed")
    assert failed and getattr(failed[0], "rule") and getattr(failed[0], "inputs")["host"] == "api.stocktwits.com"


# --------------------------------------------------------------------------
# Unknown and leaving symbols (S1)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_404_symbol_is_dropped_published_and_logged_once(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)

    def unknown(symbol: str, since: int | None) -> StreamPage:
        raise UnknownSymbol("Symbol not found", symbol=symbol, status=404, content_type="application/json")

    world.scripts["ZZZQ"] = unknown
    world.post("AAPL", clock.now - timedelta(minutes=5))
    holder = SocialUnknownSymbols()
    walker = walker_for(engine, world, members_of("ZZZQ", "AAPL"), unknown=holder)
    caplog.set_level(logging.INFO)

    await poll(walker, clock, 10)

    assert len(world.calls_for("ZZZQ")) == 1
    assert holder.current() == frozenset({"ZZZQ"})
    (said,) = _summaries(caplog, "social_symbol_unknown")
    assert getattr(said, "rule") and getattr(said, "symbol") == "ZZZQ"


# --------------------------------------------------------------------------
# The job set, and rule 9
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_the_social_job_is_a_shipped_context_job_on_its_cadence() -> None:
    jobs = {job.name: job for job in context_jobs(ContextServices(funds=(), session_factory=lambda: None))}  # type: ignore[arg-type, return-value]
    job = jobs["social_attention"]
    assert isinstance(job.schedule, SocialCadence)
    assert job.inputs["host"] == "api.stocktwits.com"
    assert job.rule.strip()
    assert job.on_cancel is not None


@pytest.mark.asyncio
async def test_with_no_provider_the_job_skips_and_asks_again_in_an_hour(engine: Engine) -> None:
    clock = Clock(et(2026, 12, 15, 11, 0))
    job = scheduler_module._social_job(_services(engine, None, markets=("AAPL",)), clock)
    outcome = await job.run()
    assert isinstance(outcome, JobSkipped) and outcome.reason.strip()
    assert job.schedule.next_run(clock.now) == clock.now + timedelta(hours=1)


@pytest.mark.risk
@pytest.mark.asyncio
@pytest.mark.parametrize("halted", [True, False])
@pytest.mark.parametrize("failure", ["refused", "transport", "fault"])
async def test_a_raising_social_job_leaves_the_halt_state_as_it_was(
    tmp_path: Path, halted: bool, failure: str
) -> None:
    from corollary.db.seed import seed
    from corollary.engine.runtime import EngineRuntime
    from tests.engine.test_runtime import read_state, resume_engine
    from tests.engine.test_scheduler import SpyNotifier

    db = create_db_engine(sqlite_url(tmp_path / "rule9.db"))
    Base.metadata.create_all(db)
    with Session(db) as session:
        seed(session)
        session.commit()
    EngineRuntime(session_factory=lambda: Session(db), notifier=SpyNotifier()).start()
    if not halted:
        resume_engine(db)
    before = read_state(db)

    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)

    def fail(symbol: str, since: int | None) -> StreamPage:
        if failure == "refused":
            raise Refused("challenge", symbol=symbol, status=403, content_type="text/html")
        if failure == "transport":
            raise TransportFailed("timeout", symbol=symbol, status=None, content_type=None)
        raise RuntimeError("boom")

    world.scripts["AAPL"] = fail
    job = scheduler_module._social_job(_services(db, world, markets=("AAPL",)), clock)
    with pytest.raises(Exception):
        await job.run()

    after = read_state(db)
    assert (after.halted, after.halted_reason, after.halted_at) == (
        before.halted,
        before.halted_reason,
        before.halted_at,
    )
    db.dispose()


# --------------------------------------------------------------------------
# The write lock (PR #66 review): a second process on the same database
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_two_processes_applying_the_same_page_count_it_once(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two walkers on one file-backed database -- a ``dev_app`` beside the launcher.

    Both ask for the same page from the same stored cursor. ``apply_page``
    reads the cursor, tallies, then writes; the barrier holds each writer
    between its reads and its writes until the other arrives. Without the
    write lock both read the old cursor and both add the page: 60 counted.
    With it, the second waits at ``BEGIN IMMEDIATE``, the first times out at
    the barrier and commits, and the second then sees the new cursor and
    refuses the page as stale: 30 counted, once.
    """
    import threading

    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    seen = world.post("AAPL", et(2026, 12, 15, 10, 0))
    seed_walk(engine, "AAPL", front=et(2026, 12, 15, 10, 1), cursor=seen.id, more=True)
    world.spread("AAPL", et(2026, 12, 15, 10, 2), et(2026, 12, 15, 10, 50), PAGE)

    barrier = threading.Barrier(2)
    real_tally = social_store.tally_messages

    def held_tally(page: Any) -> Any:
        try:
            barrier.wait(timeout=1.5)
        except threading.BrokenBarrierError:
            pass
        return real_tally(page)

    monkeypatch.setattr(social_store, "tally_messages", held_tally)
    first = walker_for(engine, world, members_of("AAPL"))
    second = walker_for(engine, world, members_of("AAPL"))

    # Both ask before either applies: the same since, the same page.
    world.block = asyncio.Event()
    both = asyncio.gather(first.run(), second.run())
    for _ in range(500):
        if len(world.calls) == 2:
            break
        await asyncio.sleep(0.01)
    world.block.set()
    await both

    assert [call[1] for call in world.calls] == [seen.id, seen.id]
    assert mentions(engine, "AAPL") == PAGE
    assert cursor_of(engine, "AAPL").last_id == max(m.id for m in world.messages["AAPL"])
    assert len(intervals(engine, "AAPL")) == 1


@pytest.mark.asyncio
async def test_no_write_lock_is_held_while_a_request_is_in_flight(engine: Engine) -> None:
    """U3's rules audit: fetch first, then lock. A slow answer must block no writer.

    During every request the fake takes the write lock itself, from a second
    connection, with no busy wait: a lock the job held across the request
    makes that fail at once with ``database is locked``. Covered: a joiner
    placed at the anchor, a walk's pages, and a no-progress page through to
    the stall's record. A fresh start's plain request is fetched on the same
    line of ``_poll``, before it branches.
    """
    from corollary.db.session import take_write_lock

    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    seed_anchor(engine, MON_CLOSE, mid(MON_CLOSE - timedelta(minutes=20)))
    world.spread("JOIN", MON_CLOSE + timedelta(hours=1), clock.now - timedelta(minutes=1), 2 * PAGE)
    seen = world.post("A", MON_CLOSE + timedelta(minutes=1))
    seed_walk(engine, "A", front=MON_CLOSE + timedelta(minutes=5), cursor=seen.id, more=True)
    world.scripts["A"] = _empty_more
    probes: list[str] = []

    class Probing:
        async def stream(self, symbol: str, *, since: int | None = None) -> StreamPage:
            with Session(engine) as probe:
                probe.connection().exec_driver_sql("PRAGMA busy_timeout=0")
                take_write_lock(probe)  # raises at once if the job holds the lock
                probe.rollback()
            probes.append(symbol)
            return await world.stream(symbol, since=since)

    walker = SocialWalker(
        session_factory=lambda: Session(engine),
        source=Probing(),
        members=members_of("A", "JOIN"),
        unknown=SocialUnknownSymbols(),
        clock=clock,
    )
    await poll(walker, clock, 12)

    assert probes.count("A") >= 5 and probes.count("JOIN") >= 3
    assert cursor_of(engine, "A").stalled_since is not None
    assert mentions(engine, "JOIN") == 2 * PAGE


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["page", "empty_more_false", "shape_error"])
async def test_an_answer_fetched_against_a_cursor_another_writer_moved_changes_nothing(
    engine: Engine, caplog: pytest.LogCaptureFixture, answer: str
) -> None:
    """U3's second fix round: ``requested_since``. Walker A fetches against cursor C;
    walker B, another process on the same file, advances the cursor while A's
    request is in flight; A's answer is then refused and writes nothing --
    not its counts, not ``last_polled_at``, not ``no_progress`` -- and an
    empty ``more: false`` answer does not mark the symbol caught up. The
    store answers ``PageResult.OUTDATED`` for a page, and
    ``PollBookkeeping.outdated`` for a shape error's no-progress record;
    either way the symbol is not sent to the back -- Z, a newer walk in A's
    set, does not take the next slot -- and nothing moves it toward a stall.
    """
    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    seen = world.post("AAPL", et(2026, 12, 15, 9, 0))
    seed_walk(engine, "AAPL", front=et(2026, 12, 15, 9, 1), cursor=seen.id, more=True)
    world.spread("AAPL", et(2026, 12, 15, 9, 2), et(2026, 12, 15, 10, 50), 2 * PAGE)
    zed = world.post("ZED", clock.now - timedelta(minutes=2))
    seed_walk(engine, "ZED", front=clock.now - timedelta(minutes=1), cursor=zed.id, more=True)
    b = walker_for(engine, world, members_of("AAPL"))

    asked: list[int | None] = []

    class Interposed:
        """A's vendor: B polls and commits while A's request is in flight, once."""

        async def stream(self, symbol: str, *, since: int | None = None) -> StreamPage:
            if symbol == "ZED":
                return world.page(symbol, since)
            asked.append(since)
            if len(asked) > 1:
                return world.page(symbol, since)  # A's next poll: nothing in between
            assert since == seen.id
            if answer == "page":
                late = world.page(symbol, since)
            else:
                late = StreamPage(symbol, (), StreamCursor(more=False, since=None, max=None), ())
            await b.run()
            clock.advance(timedelta(seconds=5))
            if answer == "shape_error":
                raise ShapeError("no messages array", symbol=symbol, status=200, content_type=None)
            return late

    a = SocialWalker(
        session_factory=lambda: Session(engine),
        source=Interposed(),
        members=members_of("AAPL", "ZED"),
        unknown=SocialUnknownSymbols(),
        clock=clock,
    )
    caplog.set_level(logging.INFO)
    if answer == "shape_error":
        with pytest.raises(ShapeError):
            await a.run()
    else:
        await a.run()

    with Session(engine) as session:
        state = social_store.read_cursor(session, "AAPL")
        front = social_store.read_front(session, "AAPL")
    assert state is not None
    b_time = et(2026, 12, 15, 11, 0)
    assert mentions(engine, "AAPL") == PAGE  # B's page, once
    assert state.last_id == sorted(m.id for m in world.messages["AAPL"])[PAGE]
    assert (state.more, state.no_progress, state.last_polled_at) == (True, 0, b_time)
    assert front is not None and front < b_time  # never A's response time
    assert a.behind()
    assert [r for r in caplog.records if getattr(r, "rule", None) == "social_since_outdated"]

    # Not a no-progress poll: A re-reads the cursor B left and polls again,
    # and nothing moves the walk toward a stall.
    clock.advance(SOCIAL_REQUEST_INTERVAL)
    await a.run()
    assert asked == [seen.id, state.last_id]
    after = cursor_of(engine, "AAPL")
    assert (after.no_progress, after.stalled_since) == (0, None)
    assert mentions(engine, "AAPL") == 2 * PAGE


# --------------------------------------------------------------------------
# Rules audit, tree 9fb3cade
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_fresh_walk_the_store_refuses_does_not_monopolise_selection(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """A cursor row with no coverage row breaks the store's invariant, so
    ``open_walk`` refuses the fresh start. The symbol, having no front, would
    otherwise sort first on every slot; it goes to the back instead, is not
    held "behind", and the other walk drains to current."""
    from corollary.db.models import SocialCursor

    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    bad = world.post("BAD", clock.now - timedelta(minutes=30))
    with Session(engine) as session, session.begin():
        session.add(
            SocialCursor(
                ticker="BAD", last_id=bad.id, more=True, last_polled_at=clock.now,
                no_progress=0, stalled_since=None,
            )
        )
    seen = world.post("GOOD", et(2026, 12, 15, 9, 0))
    seed_walk(engine, "GOOD", front=et(2026, 12, 15, 9, 1), cursor=seen.id, more=True)
    world.spread("GOOD", et(2026, 12, 15, 9, 2), et(2026, 12, 15, 10, 50), 3 * PAGE)
    walker = walker_for(engine, world, members_of("BAD", "GOOD"))
    caplog.set_level(logging.INFO)

    await poll(walker, clock, 10)

    order = "".join(call[0][0] for call in world.calls)
    assert "BB" not in order
    assert mentions(engine, "GOOD") == 3 * PAGE
    assert not walker.behind()
    said = [r for r in caplog.records if getattr(r, "event", None) == "social_fresh_start_refused"]
    assert len(said) == 1
    assert getattr(said[0], "rule") and getattr(said[0], "inputs")["symbol"] == "BAD"


@pytest.mark.asyncio
async def test_a_skipped_position_is_logged_once_not_on_every_slot(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(et(2026, 12, 15, 11, 0))
    world = World(clock)
    world.post("AAPL", clock.now - timedelta(minutes=5))

    async def positions() -> frozenset[str]:
        return frozenset({"GME.WS"})  # a warrant deliverable: never a member

    services = ContextServices(
        session_factory=lambda: Session(engine),
        funds=(),
        markets=("AAPL",),
        position_underlyings=positions,
        stocktwits=world,
    )
    job = scheduler_module._social_job(services, clock)
    caplog.set_level(logging.INFO)
    for _ in range(5):
        await job.run()
        clock.advance(SOCIAL_REQUEST_INTERVAL)

    said = [r for r in caplog.records if getattr(r, "event", None) == "social_position_skipped"]
    assert [getattr(r, "symbol") for r in said] == ["GME.WS"]
