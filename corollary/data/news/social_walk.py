"""The social walk (Phase 3 step 9, U4): what one ``social_attention`` slot does.

Spec ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
U4, S1, S2, S4, S5 and S13. The scheduler owns *when* (``SocialCadence`` in
``corollary.engine.scheduler`` asks :class:`SocialWalker` how behind it is);
this module owns *what*: which symbol, which ``since``, and what the answer
does to the store. Nothing here commits more than one page per transaction
(U3's rule): every store call runs in its own ``session.begin()`` on a worker
thread, so the event loop the watchdog shares is never blocked.

**The write lock is never held across a request.** Each write transaction
begins with ``take_write_lock`` (a second process on the same database waits
rather than counting a page twice), and each opens only once the answer is in
hand: the start-up placement commits before the request, the page's writes
begin after the response. A slow or timed-out StockTwits answer under the lock
would block every writer, the watchdog's halt write among them (rule 9), for
the 5 s busy timeout and then fail it.

One slot, one request
---------------------

:meth:`SocialWalker.run` makes **at most one** StockTwits request. The pace
is the schedule's, so a refusal can pause the job by moving ``next_run``
(U5's contract) rather than by skipping slots one at a time.

Start-up and joining (S4)
-------------------------

There is no separate catch-up body. A symbol is *prepared* the first time a
slot sees it in the set: at the job's first slot (every symbol), or when it
joins later, or when it comes back after leaving. Preparing reads only the
database and decides where the walk starts:

* no walk: the anchor of the previous close (case 2), or a fresh start
  (case 3) when there is none;
* a walk whose front is more than :data:`DRAIN_CAP` behind: the same, as a
  restart (case 1), leaving the gap to the store;
* otherwise the walk resumes, with S4's cursor refresh.

*Why not a ``ScheduledJob.catch_up``:* U5 reads "no request yet" as
``runs + failures + skips == 0``, and a catch-up that placed walks without a
request would have to be recorded as one of the three. The first slot comes
20 seconds after start (the job is behind until every symbol has answered).

A fresh start is a plain request (no ``since``). Its newest message sets the
cursor and the coverage start (U3's :func:`open_walk`); the page itself is not
counted. An empty plain answer leaves the symbol fresh and not behind.

No progress, stalls and rotation (S5)
-------------------------------------

The store counts no-progress polls and declares the stall; this module
decides **which** polls count and **who goes next**:

* an empty ``more: true`` page and a stale page are the store's to record;
* a shape error (U1's :class:`ShapeError`, or a page with an id twice, which
  U2's tally would refuse) is recorded here as one;
* a transport error counts only when some symbol's request was answered
  since this symbol's previous poll (a network-wide outage counts nothing).

A symbol whose last poll made no progress is deferred until every other
eligible symbol has been polled since. A stalled walk is polled at most once
an hour, is never "behind", and is not waited for at the close.

**A fresh walk's stall is held here, in memory** (PR #69's Deep review). Its
plain request sends no ``since``, and the store records no poll that sent
none, so the same three failures are counted on the :class:`_Walk` instead,
toward the same :data:`STALL_AFTER`. The fifth logs ``social_walk_stalled``
with ``held_in: "memory"`` and a null cursor. Any usable plain answer clears
it (an opening one, or an empty one: the store's ``EMPTY`` is progress too)
and logs ``social_walk_resumed``. Nothing survives a restart or the symbol
leaving the set, and neither the panel nor Settings can see it: both read
the database, where a fresh walk has no row.

Refusals and unknown symbols
----------------------------

A :class:`Refused` is logged (``stocktwits_refused``) and **re-raised**, so
the scheduler records it with ``last_error_type == "Refused"`` and logs it
with the job's rule and inputs; :meth:`SocialWalker.resume_at` then answers
the schedule with the resume instant. An :class:`UnknownSymbol` drops the
symbol until restart, publishes it on :class:`SocialUnknownSymbols` and logs
``social_symbol_unknown`` once. Transport and shape errors are re-raised too
(after their bookkeeping), so every failed request is a recorded failure
with the job's rule and inputs (rule 8); the exception names the symbol.

Summaries (S13, rule 8)
-----------------------

One INFO line closes each *period*, with the period's correlation id: the
start-up drain catching up (``social_drain_caught_up``, once per process),
a session that closes while the job runs and every walk has passed
(``social_session_closed``), and a stop while any walk is behind
(``social_stopped_behind``, with the oldest front). Every warning the job
writes inside a period carries the same id.

Rule 9: imports nothing from the engine runtime, ``engine.state``, the
sockets or ``corollary.api``, and opens no socket of its own: the provider is
handed in.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Final, Protocol

from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ
from corollary.data.news.social import (
    BUCKET_LENGTH,
    NYSE_CALENDAR,
    Message,
    SessionCalendar,
    Window,
    overnight_window,
    session_window,
)
from corollary.data.news.social_store import (
    STALL_AFTER,
    NoProgressKind,
    PageResult,
    WalkRefused,
    apply_page,
    close_at_or_before,
    load_symbol_counts,
    open_walk,
    read_anchor,
    read_cursor,
    read_front,
    record_no_progress,
    refresh_cursor,
)
from corollary.data.news.watchlist import MARKET_TICKER, watch_universe
from corollary.db.session import take_write_lock
from corollary.data.providers.stocktwits import (
    Refused,
    ShapeError,
    StreamPage,
    TransportFailed,
    UnknownSymbol,
)
from corollary.ratelimit import STOCKTWITS_HOST

__all__ = [
    "DRAIN_CAP",
    "REFUSAL_PAUSE",
    "REFUSAL_STOP",
    "SOCIAL_IDLE_INTERVAL",
    "SOCIAL_REQUEST_INTERVAL",
    "STALLED_RETRY",
    "STOCKTWITS_ENDPOINT",
    "WalkIdle",
    "SocialStreamSource",
    "SocialUnknownSymbols",
    "SocialWalker",
    "social_members",
]

logger = logging.getLogger(__name__)

#: S5: one request every 20 seconds while behind or inside the stretch.
SOCIAL_REQUEST_INTERVAL: Final = timedelta(seconds=20)
#: S5: one every 60 seconds otherwise. *Planner assumption.*
SOCIAL_IDLE_INTERVAL: Final = timedelta(seconds=60)
#: S4: a walk further behind than this restarts rather than drains.
DRAIN_CAP: Final = timedelta(hours=96)
#: S5: a stalled walk is polled at most this often.
STALLED_RETRY: Final = timedelta(hours=1)
#: S5: a refusal pauses the job this long.
REFUSAL_PAUSE: Final = timedelta(minutes=15)
#: S5: this many refusals within :data:`REFUSAL_WINDOW` stop the job ...
REFUSALS_TO_STOP: Final = 3
REFUSAL_WINDOW: Final = timedelta(hours=1)
#: ... until this long after the first of them: "the rest of that hour plus
#: one", so a 14:05 first refusal resumes at 16:05 (S5's panel example).
REFUSAL_STOP: Final = timedelta(hours=2)

STOCKTWITS_ENDPOINT: Final = "/api/2/streams/symbol/{SYMBOL}.json"

_REFUSED_RULE: Final = (
    "S5: a 429, 403 or HTML answer pauses every symbol 15 minutes; three within "
    "an hour stop the job until two hours after the first"
)
_UNKNOWN_RULE: Final = (
    "S1: a symbol StockTwits answers 404 for is left out of the social set until "
    "the app restarts, logged once"
)
_MISMATCH_RULE: Final = (
    "S2: the cursor is the page's largest message id, never cursor.since; a "
    "disagreement is logged once per symbol per day and the computed id kept"
)
_EMPTY_MORE_RULE: Final = (
    "S2: an empty page saying more: true keeps the cursor and the coverage, "
    "counts as no progress, and is logged once per symbol per day"
)
_FRESH_START_REFUSED_RULE: Final = (
    "S4 case 3 and S5: a fresh walk the store refuses to open (its rows are "
    "inconsistent) goes to the back of the queue and is not behind, so it "
    "cannot take every slot; logged once per symbol per day"
)
_FRESH_STALL_RULE: Final = (
    "S5: five consecutive no-progress polls stall a walk; a fresh walk's plain "
    "requests have no stored walk to count on, so its count and stall are held in "
    "memory and do not survive a restart"
)
_SKIPPED_POSITION_RULE: Final = (
    "S1: a position underlying that cannot be a member is skipped and reported, never raised"
)


class SocialStreamSource(Protocol):
    """The one StockTwits call the job makes (U1's ``StockTwitsProvider.stream``)."""

    async def stream(self, symbol: str, *, since: int | None = None) -> StreamPage: ...


MembersSource = Callable[[], Awaitable[Collection[str]]]


class SocialUnknownSymbols:
    """The symbols StockTwits answered 404 for, published for U5's route.

    Defined outside ``corollary.api`` so the job's rule 9 import scan stays
    clean. The lifespan hangs the same object on
    ``app.state.social_unknown_symbols`` and hands it to the job. In memory
    only: S1 retries an unknown symbol at the next restart.
    """

    def __init__(self) -> None:
        self._symbols: frozenset[str] = frozenset()

    def current(self) -> frozenset[str]:
        return self._symbols

    def add(self, symbol: str) -> bool:
        """Record ``symbol``; ``True`` the first time."""
        if symbol in self._symbols:
            return False
        self._symbols = self._symbols | {symbol}
        return True


async def social_members(
    markets: Iterable[str],
    positions: Callable[[], Awaitable[Iterable[str]]],
    *,
    logged: set[str],
) -> list[str]:
    """S1's set: the Markets symbols plus the paper book's position underlyings.

    Built through ``watch_universe`` exactly as U5's route builds it, so the
    two cannot disagree on normalisation or on which deliverable is skipped.
    A skipped position is logged **once per symbol per process**: ``logged``
    is the caller's set of raw symbols already said, one per job, so a slot
    every 20 seconds does not repeat it (rules audit, tree 9fb3cade).
    """
    universe = watch_universe(markets=markets, leaders=(), positions=await positions(), manual=())
    for skipped in universe.skipped_positions:
        if skipped.raw in logged:
            continue
        logged.add(skipped.raw)
        logger.warning(
            "a position underlying cannot be in the social set and was skipped",
            extra={
                "event": "social_position_skipped",
                "rule": _SKIPPED_POSITION_RULE,
                "symbol": skipped.raw,
                "reason": skipped.reason,
            },
        )
    return sorted(symbol for symbol in universe.members if symbol != MARKET_TICKER)


@dataclass
class _Walk:
    """One symbol's in-process state. The database is the truth; this is the pace's view."""

    ticker: str
    #: No walk yet (or a restart past the cap with no anchor): ask without ``since``.
    fresh: bool = False
    cursor: int | None = None
    front: datetime | None = None
    #: The open coverage interval's start, for "windows completed".
    walk_start: datetime | None = None
    more: bool = True
    stalled_since: datetime | None = None
    #: The stored ``last_polled_at`` -- with :attr:`last_attempt`, the hourly retry's clock.
    last_polled_at: datetime | None = None
    #: A request got an answer since start-up (S5's "not polled since starting up").
    answered: bool = False
    last_attempt: datetime | None = None
    #: Order of the latest poll attempt; ``-1`` before the first.
    poll_seq: int = -1
    no_progress_last: bool = False
    #: The walker's answered-request count right after this symbol's last poll.
    answers_seen: int = 0
    #: A fresh walk's consecutive no-progress plain requests: no row holds them.
    fresh_no_progress: int = 0
    #: A fresh walk's stall, declared here; never written to the store.
    fresh_stalled_since: datetime | None = None

    @property
    def stalled(self) -> bool:
        return self.stalled_since is not None or self.fresh_stalled_since is not None

    @property
    def behind(self) -> bool:
        # S5: a stalled walk is never behind (it is polled hourly, not waited
        # for); a walk no request has answered yet is behind by definition.
        return not self.stalled and (not self.answered or self.more)


@dataclass
class _Period:
    """What one INFO summary reports (S13)."""

    correlation_id: str
    started_at: datetime
    requests: int = 0
    messages: int = 0
    windows_completed: int = 0
    refusals: int = 0


@dataclass(frozen=True)
class _Prepared:
    fresh: bool
    refused: bool


class SocialWalker:
    """The ``social_attention`` job's body and the state its schedule reads.

    One per job set. ``members`` is called on every slot (S1: a position
    opened mid-session joins on the next request); ``source`` is ``None``
    when the app was built without StockTwits, and every slot then skips.
    """

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        source: SocialStreamSource | None,
        members: MembersSource,
        unknown: SocialUnknownSymbols,
        clock: Callable[[], datetime],
        calendar: SessionCalendar = NYSE_CALENDAR,
    ) -> None:
        self._sessions = session_factory
        self._source = source
        self._members = members
        self._unknown = unknown
        self._clock = clock
        self._calendar = calendar
        self._walks: dict[str, _Walk] = {}
        #: Symbols whose walk the store refused to open (logged there); out until restart.
        self._refused_walks: set[str] = set()
        self._ran = False
        self._seq = 0
        self._answers = 0
        self._refusals: list[datetime] = []
        self._resume_at: datetime | None = None
        self._said: set[tuple[str, str, date]] = set()
        self._skip_said = False
        self._drain_open = True
        self._started_at: datetime | None = None
        self._summarized_close: datetime | None = None
        self._period: _Period | None = None

    # -- what SocialCadence reads (synchronous, in memory) ---------------

    def configured(self) -> bool:
        return self._source is not None

    def resume_at(self) -> datetime | None:
        """When counts resume after a refusal, or ``None``: S5, U5's ``refusedUntil``."""
        return self._resume_at

    def behind(self) -> bool:
        """Any walk behind (S5). True until the first slot has seen the set."""
        if not self._ran:
            return True
        return any(walk.behind for walk in self._walks.values())

    def walks_past(self, instant: datetime) -> bool:
        """Every walk's front is at or past ``instant``; stalled and walkless symbols excepted."""
        return all(
            walk.front is not None and walk.front >= instant
            for walk in self._walks.values()
            if not walk.stalled and not walk.fresh
        )

    # -- the slot ----------------------------------------------------------

    async def run(self) -> WalkIdle | None:
        """One slot: at most one request. Returns a skip reason when nothing was asked."""
        if self._source is None:
            quiet, self._skip_said = self._skip_said, True
            return WalkIdle(
                "the app was built without a StockTwits provider; the social walk is idle",
                quiet=quiet,
            )
        now = self._now()
        if self._started_at is None:
            self._started_at = now
        period = self._current_period(now)
        names = [
            name
            for name in await self._members()
            if name not in self._unknown.current() and name not in self._refused_walks
        ]
        for gone in set(self._walks) - set(names):
            # S1: no longer polled or served; the cursor stays for a rejoin.
            del self._walks[gone]
        joining = [name for name in names if name not in self._walks]
        if joining:
            prepared = await asyncio.to_thread(self._prepare_blocking, joining, now)
            for name, walk in prepared.items():
                if walk is None:
                    self._refused_walks.add(name)
                else:
                    self._walks[name] = walk
        self._ran = True
        walk = self._select(now)
        if walk is None:
            return WalkIdle("no social walk is due: every symbol is stalled or out of the set", quiet=True)
        try:
            await self._poll(walk, period)
        finally:
            self._after_poll()
        return None

    def stopped(self) -> None:
        """The job was cancelled. Says so at INFO when any walk was behind (S5, S13). Never raises."""
        try:
            if not self._ran or not self.behind() or self._period is None:
                return
            fronts = [w.front for w in self._walks.values() if w.front is not None]
            self._summary(
                "social_stopped_behind",
                "the social job stopped while behind; the next start drains from each stored cursor",
                self._period,
                oldest_front=min(fronts).isoformat() if fronts else None,
                behind=sorted(w.ticker for w in self._walks.values() if w.behind),
            )
        except Exception:  # pragma: no cover - a cancel path must not raise
            logger.exception("could not summarise the stopped social job")

    # -- choosing ------------------------------------------------------------

    def _eligible(self, walk: _Walk, now: datetime) -> bool:
        if not walk.stalled:
            return True
        polled = [t for t in (walk.last_attempt, walk.last_polled_at) if t is not None]
        return not polled or now - max(polled) >= STALLED_RETRY

    def _select(self, now: datetime) -> _Walk | None:
        eligible = [walk for walk in self._walks.values() if self._eligible(walk, now)]
        if not eligible:
            return None

        def deferred(walk: _Walk) -> bool:
            # S5's rotation: after no progress, back of the queue until every
            # other eligible symbol has been polled since.
            return walk.no_progress_last and any(
                other.poll_seq < walk.poll_seq for other in eligible if other is not walk
            )

        pool = [walk for walk in eligible if not deferred(walk)] or eligible
        behind = [walk for walk in pool if walk.behind]
        if behind:
            # Oldest front first; a walk with no front (fresh) is the oldest.
            return min(
                behind,
                key=lambda w: (w.front is not None, w.front or _EPOCH, w.ticker),
            )
        return min(pool, key=lambda w: (w.poll_seq, w.ticker))

    # -- polling -------------------------------------------------------------

    async def _poll(self, walk: _Walk, period: _Period) -> None:
        assert self._source is not None
        self._seq += 1
        walk.poll_seq = self._seq
        walk.last_attempt = self._now()
        period.requests += 1
        # The exact ``since`` this request carries, read from the database in
        # a short read with no lock (another process may have moved it), and
        # passed to every store call that answers it (U3's ``requested_since``):
        # if the cursor moves again while the request is in flight, the store
        # refuses the answer whole. ``None`` only for a fresh start's plain
        # request, which is not a poll of a walk and never recorded as one:
        # its no-progress answers are counted in memory (``_fresh_no_progress``).
        since = None if walk.fresh else await asyncio.to_thread(self._read_since, walk)
        try:
            page = await self._source.stream(walk.ticker, since=since)
        except Refused as exc:
            self._refused(walk.ticker, exc, period)
            raise
        except UnknownSymbol as exc:
            self._answers += 1
            self._unknown_symbol(walk.ticker, exc, period)
            return
        except TransportFailed:
            # S5: counts as no progress only if some symbol's request was
            # answered since this symbol's previous poll; otherwise the whole
            # network is down and nothing is this symbol's fault.
            counted = self._answers > walk.answers_seen
            walk.answers_seen = self._answers
            walk.no_progress_last = True
            if counted and since is None:
                self._fresh_no_progress(walk, NoProgressKind.TRANSPORT_ERROR, period)
            elif counted and since is not None:
                await self._no_progress(walk, NoProgressKind.TRANSPORT_ERROR, since)
            raise
        except ShapeError:
            self._answered(walk)
            walk.no_progress_last = True
            if since is None:
                self._fresh_no_progress(walk, NoProgressKind.SHAPE_ERROR, period)
            else:
                await self._no_progress(walk, NoProgressKind.SHAPE_ERROR, since)
            raise
        responded_at = self._now()
        self._answered(walk)
        ids = [message.id for message in page.messages]
        if len(set(ids)) != len(ids):
            # U2's tally refuses a page with an id twice; S5 makes it a shape error.
            walk.no_progress_last = True
            if since is None:
                self._fresh_no_progress(walk, NoProgressKind.SHAPE_ERROR, period)
            else:
                await self._no_progress(walk, NoProgressKind.SHAPE_ERROR, since)
            raise ShapeError(
                "a message id appears twice on one page",
                symbol=walk.ticker,
                status=200,
                content_type=None,
            )
        if since is None:
            refused = await asyncio.to_thread(self._start_fresh_blocking, walk, page, responded_at)
            if refused:
                self._fresh_start_refused(walk, responded_at)
            else:
                self._fresh_progress(walk, responded_at, period)
            return
        await self._apply(walk, page, since, responded_at, period)

    def _answered(self, walk: _Walk) -> None:
        self._answers += 1
        walk.answers_seen = self._answers
        walk.answered = True

    def _read_since(self, walk: _Walk) -> int | None:
        """The stored cursor, just before the fetch: a read, no lock, no write."""
        with self._sessions() as session:
            state = read_cursor(session, walk.ticker)
        if state is not None:
            walk.cursor = state.last_id
        return walk.cursor

    async def _no_progress(self, walk: _Walk, kind: NoProgressKind, since: int) -> None:
        """Record a no-progress poll that asked ``since``, and send the symbol to the back.

        Unless the store refuses it as outdated (``PollBookkeeping.outdated``:
        another writer moved the cursor after this fetch). Then nothing was
        counted, the poll moved the walk no nearer a stall, and the symbol is
        not sent to the back: its next poll asks from the cursor re-read here.
        """
        polled_at = self._now()

        def record() -> bool:
            with self._sessions() as session, session.begin():
                take_write_lock(session)
                book = record_no_progress(
                    session, walk.ticker, polled_at=polled_at, kind=kind, requested_since=since
                )
                self._reload(session, walk)
                return book.outdated

        outdated = await asyncio.to_thread(record)
        walk.no_progress_last = not outdated

    def _fresh_no_progress(self, walk: _Walk, kind: NoProgressKind, period: _Period) -> None:
        """A fresh walk's no-progress plain request, counted in memory (S5).

        :func:`record_no_progress` cannot hold it: a request that sent no
        ``since`` is not a poll of a stored walk, and case 3 has no row at
        all. The :data:`STALL_AFTER`-th declares the stall at its own time,
        once, as the store does; later ones keep it. A walk the store already
        holds stalled (case 1 restarting fresh with no anchor) is not stalled a
        second time. Nothing is written: a restart starts the count again.
        """
        at = self._now()
        walk.fresh_no_progress += 1
        if walk.fresh_no_progress < STALL_AFTER or walk.stalled:
            return
        walk.fresh_stalled_since = at
        logger.warning(
            "fresh social walk for %s stalled: %d plain requests running made no progress (%s); "
            "held in memory, not stored",
            walk.ticker,
            walk.fresh_no_progress,
            kind.value,
            extra={
                "event": "social_walk_stalled",
                "rule": _FRESH_STALL_RULE,
                "inputs": _inputs(walk.ticker),
                "ticker": walk.ticker,
                "cursor": None,
                "kind": kind.value,
                "count": walk.fresh_no_progress,
                "stalled_since": at.isoformat(),
                "held_in": "memory",
                "correlation_id": period.correlation_id,
            },
        )

    def _fresh_progress(self, walk: _Walk, at: datetime, period: _Period) -> None:
        """A usable plain answer: it opened the walk, or said there is nothing yet.

        Either clears the in-memory count and stall. An opening answer is
        progress in S5's own words. An empty one is the fresh path's
        counterpart of the store's ``EMPTY`` (a well-formed ``more: false``
        answer), which the store counts as progress, and it takes the walk
        out of "behind" by itself, which is all the stall exists to do.
        """
        stalled_since = walk.fresh_stalled_since
        walk.fresh_no_progress = 0
        walk.fresh_stalled_since = None
        if stalled_since is None:
            return
        cursor = None if walk.fresh else walk.cursor
        logger.info(
            "fresh social walk for %s resumed at cursor %s; its stall was held in memory",
            walk.ticker,
            cursor,
            extra={
                "event": "social_walk_resumed",
                "rule": _FRESH_STALL_RULE,
                "inputs": _inputs(walk.ticker),
                "ticker": walk.ticker,
                "cursor": cursor,
                "stalled_since": stalled_since.isoformat(),
                "reason": "progress",
                "held_in": "memory",
                "at": at.isoformat(),
                "correlation_id": period.correlation_id,
            },
        )

    async def _apply(
        self, walk: _Walk, page: StreamPage, since: int, responded_at: datetime, period: _Period
    ) -> None:
        messages = [
            Message(
                id=m.id,
                created_at=m.created_at,
                sentiment=None if m.label is None else m.label.value,
            )
            for m in page.messages
        ]
        old_front = walk.front

        def write() -> tuple[PageResult, int | None, int]:
            with self._sessions() as session, session.begin():
                take_write_lock(session)
                outcome = apply_page(
                    session,
                    walk.ticker,
                    messages,
                    more=page.cursor.more,
                    since=page.cursor.since,
                    responded_at=responded_at,
                    requested_since=since,
                )
                self._reload(session, walk)
                return outcome.result, outcome.since_mismatch, outcome.cursor

        result, mismatch, cursor = await asyncio.to_thread(write)
        # OUTDATED: another writer moved the cursor after this fetch (U3 logs
        # ``social_since_outdated``). Nothing was written or counted and it is
        # no fault of the symbol's, so it is not sent to the back; ``_reload``
        # above re-read the cursor its next poll asks from. STALE -- the
        # current cursor, overlapped -- is a no-progress poll like the others.
        walk.no_progress_last = result not in (
            PageResult.COUNTED,
            PageResult.EMPTY,
            PageResult.OUTDATED,
        )
        if result is PageResult.COUNTED:
            period.messages += len(messages)
        if mismatch is not None:
            self._once_a_day(
                "stocktwits_cursor_mismatch",
                walk.ticker,
                responded_at,
                logging.WARNING,
                "StockTwits cursor.since disagrees with the page's largest id; the computed id is kept",
                rule=_MISMATCH_RULE,
                since=mismatch,
                computed=cursor,
            )
        if result is PageResult.EMPTY_MORE:
            self._once_a_day(
                "stocktwits_empty_more",
                walk.ticker,
                responded_at,
                logging.WARNING,
                "StockTwits answered an empty page that says more: true; no progress",
                rule=_EMPTY_MORE_RULE,
                cursor=cursor,
            )
        if old_front is not None and walk.front is not None and walk.front > old_front:
            period.windows_completed += self._windows_completed(walk, old_front, walk.front)

    # -- the store, on a worker thread ---------------------------------------

    def _reload(self, session: Session, walk: _Walk) -> None:
        state = read_cursor(session, walk.ticker)
        walk.front = read_front(session, walk.ticker)
        if state is None:
            return
        walk.cursor = state.last_id
        walk.more = state.more
        walk.stalled_since = state.stalled_since
        walk.last_polled_at = state.last_polled_at
        if walk.front is not None:
            (counts,) = load_symbol_counts(session, [walk.ticker], rows_from=walk.front + BUCKET_LENGTH)
            walk.walk_start = max(i.start for i in counts.intervals) if counts.intervals else None

    def _anchor(self, session: Session, now: datetime) -> tuple[datetime, int] | None:
        """S4 case 2: the previous close and its anchor id, or ``None`` (case 3)."""
        close = close_at_or_before(now, self._calendar)
        if close is None or now - close > DRAIN_CAP:
            return None
        anchor = read_anchor(session, close - BUCKET_LENGTH)
        return None if anchor is None else (close, anchor)

    def _prepare_blocking(self, names: list[str], now: datetime) -> dict[str, _Walk | None]:
        """S4 for each joining symbol, one transaction each. ``None``: the store refused it."""
        prepared: dict[str, _Walk | None] = {}
        for name in names:
            walk = _Walk(ticker=name, answers_seen=self._answers)
            try:
                with self._sessions() as session, session.begin():
                    take_write_lock(session)
                    fresh = self._place(session, name, now)
                    walk.fresh = fresh
                    self._reload(session, walk)
            except WalkRefused:
                prepared[name] = None  # logged by the store, with its rule
                continue
            prepared[name] = walk
        return prepared

    def _place(self, session: Session, name: str, now: datetime) -> bool:
        """Where ``name``'s walk starts. Returns whether it needs a plain (fresh) request."""
        cursor = read_cursor(session, name)
        front = read_front(session, name)
        if cursor is not None and front is not None and now - front <= DRAIN_CAP:
            refresh_cursor(session, name, calendar=self._calendar)
            return False
        anchor = self._anchor(session, now)
        if anchor is None:
            return True
        close, first_id = anchor
        open_walk(session, name, start_at=close, cursor=first_id, at=now)
        return False

    def _start_fresh_blocking(self, walk: _Walk, page: StreamPage, responded_at: datetime) -> bool:
        """S4 case 3: the newest message sets the cursor and the coverage start.

        Returns ``True`` when the store refused to open the walk
        (:class:`WalkRefused`, logged there with its rule): nothing was
        written, and :meth:`_fresh_start_refused` keeps the symbol from
        taking every slot.
        """
        if not page.messages:
            walk.more = False  # nothing to walk yet; ask plainly again in rotation
            walk.no_progress_last = True
            return False
        newest = max(page.messages, key=lambda m: m.id)
        try:
            with self._sessions() as session, session.begin():
                take_write_lock(session)
                open_walk(session, walk.ticker, start_at=newest.created_at, cursor=newest.id, at=responded_at)
                self._reload(session, walk)
        except WalkRefused:
            return True
        walk.fresh = False
        walk.no_progress_last = False
        return False

    def _fresh_start_refused(self, walk: _Walk, at: datetime) -> None:
        """A fresh walk the store will not open (rules audit, tree 9fb3cade).

        With no front it would sort first on every slot and starve every
        other symbol. So, as an empty plain answer is: back of the queue, and
        not "behind", so it holds neither the 20-second pace nor the close.
        It is asked again once per cycle, so a repaired row resumes without a
        restart. Logged once per symbol per day, with rule and inputs (rule 8);
        the store logs each refusal itself.
        """
        walk.more = False
        walk.no_progress_last = True
        self._once_a_day(
            "social_fresh_start_refused",
            walk.ticker,
            at,
            logging.WARNING,
            "the social store refused to open a fresh walk; the symbol goes to the back "
            "of the queue and is asked again each cycle",
            rule=_FRESH_START_REFUSED_RULE,
        )

    # -- refusals, unknown symbols, once-a-day logs ---------------------------

    def _refused(self, ticker: str, exc: Refused, period: _Period) -> None:
        at = self._now()
        period.refusals += 1
        self._refusals = [t for t in self._refusals if at - t < REFUSAL_WINDOW] + [at]
        if len(self._refusals) >= REFUSALS_TO_STOP:
            # The list holds only refusals inside the hour, so [-3] is the
            # first of the three that trip the stop; the stop runs from it.
            resume = self._refusals[-REFUSALS_TO_STOP] + REFUSAL_STOP
        else:
            resume = at + REFUSAL_PAUSE
        self._resume_at = resume
        logger.warning(
            "StockTwits refused a request; the social job pauses until %s",
            resume.isoformat(),
            extra={
                "event": "stocktwits_refused",
                "rule": _REFUSED_RULE,
                "inputs": _inputs(ticker),
                "symbol": ticker,
                "status": exc.status,
                "content_type": exc.content_type,
                "refused_at": at.isoformat(),
                "refusals_in_hour": len(self._refusals),
                "resume_at": resume.isoformat(),
                "correlation_id": period.correlation_id,
            },
        )

    def _unknown_symbol(self, ticker: str, exc: UnknownSymbol, period: _Period) -> None:
        self._walks.pop(ticker, None)
        if not self._unknown.add(ticker):
            return
        logger.warning(
            "StockTwits does not know %s; it is left out of the social set until restart",
            ticker,
            extra={
                "event": "social_symbol_unknown",
                "rule": _UNKNOWN_RULE,
                "inputs": _inputs(ticker),
                "symbol": ticker,
                "status": exc.status,
                "content_type": exc.content_type,
                "at": self._now().isoformat(),
                "correlation_id": period.correlation_id,
            },
        )

    def _once_a_day(
        self, event: str, ticker: str, at: datetime, level: int, message: str, **fields: object
    ) -> None:
        key = (event, ticker, at.astimezone(NYSE_TZ).date())
        if key in self._said:
            return
        self._said.add(key)
        period = self._period
        logger.log(
            level,
            message,
            extra={
                "event": event,
                "symbol": ticker,
                "inputs": _inputs(ticker),
                "at": at.isoformat(),
                "correlation_id": None if period is None else period.correlation_id,
                **fields,
            },
        )

    # -- summaries (S13) -----------------------------------------------------

    def _current_period(self, now: datetime) -> _Period:
        if self._period is None:
            self._period = _Period(correlation_id=_new_correlation_id(), started_at=now)
        return self._period

    def _after_poll(self) -> None:
        period = self._period
        if period is None:
            return
        now = self._now()
        if self._drain_open and not self.behind():
            self._drain_open = False
            self._summary(
                "social_drain_caught_up",
                "the social walk caught up with its start-up backlog",
                period,
            )
            self._period = period = _Period(correlation_id=_new_correlation_id(), started_at=now)
        close = close_at_or_before(now, self._calendar)
        if (
            close is not None
            and self._started_at is not None
            and close > self._started_at
            and close != self._summarized_close
            and self.walks_past(close)
        ):
            self._summarized_close = close
            self._summary(
                "social_session_closed",
                "every social walk has passed the session close",
                period,
                session=close.astimezone(NYSE_TZ).date().isoformat(),
                close=close.isoformat(),
            )
            self._period = _Period(correlation_id=_new_correlation_id(), started_at=now)

    def _summary(self, event: str, message: str, period: _Period, **fields: object) -> None:
        logger.info(
            message,
            extra={
                "event": event,
                "correlation_id": period.correlation_id,
                "since": period.started_at.isoformat(),
                "at": self._now().isoformat(),
                "requests": period.requests,
                "messages": period.messages,
                "windows_completed": period.windows_completed,
                "refusals": period.refusals,
                "symbols": len(self._walks),
                **fields,
            },
        )

    def _windows_completed(self, walk: _Walk, old: datetime, new: datetime) -> int:
        """Windows that ended in ``(old, new]`` and lie wholly inside the open interval."""
        if walk.walk_start is None:
            return 0
        # Pad a day either side: an overnight window belongs to the session day
        # it follows and ends on a later date. The filter below keeps only the
        # windows that truly ended in (old, new].
        first = old.astimezone(NYSE_TZ).date() - timedelta(days=1)
        last = new.astimezone(NYSE_TZ).date() + timedelta(days=1)
        windows: list[Window] = []
        for day in self._calendar.sessions_between(first, last):
            windows.append(session_window(day, self._calendar))
            windows.append(overnight_window(day, self._calendar))
        return sum(1 for w in windows if old < w.end <= new and w.start >= walk.walk_start)

    def _now(self) -> datetime:
        moment = self._clock()
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError(f"the social job's clock must be aware, got {moment!r}")
        return moment.astimezone(timezone.utc)


@dataclass(frozen=True)
class WalkIdle:
    """A slot that asked nothing; the scheduler records it as a ``JobSkipped``.

    Not ``JobSkipped`` itself: this module may not import the scheduler.
    """

    reason: str
    quiet: bool = False
    fresh_as_of: datetime | None = None


_EPOCH: Final = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _new_correlation_id() -> str:
    """Hyphenated, never bare hex: the app log redacts 32-hex strings as a key's shape."""
    return str(uuid.uuid4())


def _inputs(ticker: str) -> dict[str, str]:
    return {"host": STOCKTWITS_HOST, "endpoint": STOCKTWITS_ENDPOINT, "symbol": ticker}
