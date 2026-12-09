"""The composite's four price components: fetch, map, compute, store (step 8, U5).

Spec: ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``, C1,
C2, C3, C13 and unit U5. One entry point, :func:`run_composite_prices`, which
the ``composite_prices`` context job calls after the close:

1. Read each component's newest stored session (:func:`store.newest_dates`).
2. Decide, per component, which sessions to compute (C1, below).
3. Fetch every bar the computation needs -- SPY ``split``, SPY and TLT
   ``all``, and the seed universe ``split`` in batches of
   :data:`UNIVERSE_BATCH` -- **before anything is written**. A SPY or TLT
   fetch failure is logged with :data:`FETCH_RULE` and raises; earlier rows
   are untouched. A universe fetch failure is logged with :data:`FETCH_RULE`
   too, but momentum and safe_haven -- which read only SPY and TLT -- are
   still computed and written; strength and breadth are skipped for the run,
   and the run then re-raises the failure (owner, 2026-12-08).
4. Map the bars to U1's inputs and compute the four raws.
5. Upsert them in one transaction through :func:`store.upsert_values`.

Which sessions are computed (C1)
--------------------------------

For a component with stored rows: every NYSE session from
:data:`~corollary.data.macro.store.RECHECK_SESSIONS` sessions before its
newest stored row through ``latest_completed`` -- exactly the store's own
recheck floor, so the store never refuses a batch this module builds. For a
component with no rows, the history load: every session from
:func:`~corollary.data.macro.composite.load_start` of ``latest_completed``
through ``latest_completed`` -- ``WINDOW_SESSIONS + 1`` (253) sessions, so
U2's ``previous`` window (C9), which starts one session before today's, is
complete on the first day. U4's ``fred_macro`` loads the same span.
Nothing after ``latest_completed`` is ever computed or written, whatever the
feed returns: the store does not refuse a future-dated session, so this
module is where that bound holds (U3's note to U5).

``latest_completed`` is the caller's: the latest NYSE session whose close +
60 minutes has passed, which is exactly
:func:`corollary.data.macro.composite.expected_as_of` (C14). This module
takes it as a parameter rather than reading a clock, refuses one that is
not an NYSE session, and refuses one later than ``expected_as_of(now)`` --
a session that has not closed + 60 minutes yet -- logged with
:data:`LATEST_NOT_CLOSED_RULE`, before any request. An earlier one is allowed.

Fetch ranges
------------

Each fetch starts :data:`LOOKBACK_MARGIN_SESSIONS` sessions before the
earliest bar its computation could read, and ends at ``latest_completed``'s
calendar close. For the universe that margin is load-bearing (U1's note to
U5): strength reads a name's *first bar given* as its listing date, so a
fetch starting on the earliest window's first session would drop every
long-listed name that happened to have no bar that day.

Rule 8
------

* A historical feed other than :data:`CONSOLIDATED_FEED` refuses strength and
  breadth, logged with :data:`NON_SIP_FEED_RULE`, the configured feed and the
  time. Momentum and safe_haven still write; their ``source`` names the feed.
* No accepted seed skips strength and breadth, logged with
  :data:`NO_SEED_RULE`. The other two still write.
* Every :class:`~corollary.data.macro.components.NoValue` is logged with
  :data:`NO_VALUE_EVENT`, its rule, the component, the session and the time.
  It writes no row.
* Per-name gaps in the universe are logged **once a run**, with
  :data:`GAPS_RULE`: counts, and a sample of at most :data:`GAP_SAMPLE`
  symbols per kind, never a line per name. ``missing_sessions`` is a hole: a
  computed session between a name's first and newest bar with no bar.
  ``stopped_trading`` is a name with no hole whose newest bar is before the
  newest computed session -- a delisting the quarterly seed still lists, such
  as AES and TECH on 2026-12-08 -- and the record maps each sampled one to its
  last bar under ``stopped_last_bars``. A name is never in both. The record is
  WARNING when ``no_bars``, ``missing_sessions`` or ``rejected_bars`` is
  non-zero, or when more than :data:`STOPPED_TRADING_WARN_AT` stopped names
  share one last session, and INFO otherwise: names listed under 252
  sessions are ineligible for strength on every run, and a name or two
  stopping is a delisting, both for an expected reason. A name whose bars U1 refuses as
  corrupt is one of those kinds (``rejected_bars``): it is computed as having
  no bars, and never stops the run for the other names or components.

Every record this module emits for a run carries one ``correlation_id``
(``str(uuid4())``, the hyphenated form the app log keeps; bare hex is a
FRED key's shape and ``corollary.logsetup`` redacts it), the caller's when it passes one;
the report carries it too. The store's own ``composite_recheck_window``
refusal (``store.upsert_values``) does not carry it: it logs its own inputs,
and the run then raises, which the scheduler records with the job's rule.

Rule 9
------

A context job's body. It imports no engine runtime, state or socket, nothing
under ``corollary.api``, no broker and no vendor package (a test parses the
imports). The feed name comes from the source object (``source.feeds``),
never from the environment. Bar mapping and every computation -- ~253,000
bars on a history load -- run in :func:`asyncio.to_thread`, as do the SQLite
reads and the write, so the event loop the watchdog judges keeps running.

Decimal
-------

:class:`~corollary.data.providers.interface.Bar` prices are already
``Decimal`` and volumes ``int``; they are handed to U1's dataclasses as they
are. No float is created anywhere on the path.
"""

import asyncio
import logging
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from types import MappingProxyType
from typing import Final, Protocol

from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ, nyse_session_close, nyse_sessions_between
from corollary.data.macro.components import (
    MOMENTUM_CLOSES,
    SAFE_HAVEN_SESSIONS,
    STRENGTH_SESSIONS,
    Adjustment,
    BarSeries,
    ComponentKey,
    DailyBar,
    NoValue,
    RawValue,
    breadth,
    momentum,
    safe_haven,
    strength_over,
)
from corollary.data.macro.composite import ComponentRow, expected_as_of, load_start
from corollary.data.macro.store import RECHECK_SESSIONS, newest_dates, upsert_values
from corollary.data.providers.interface import Bar, BarAdjustment, BarTimeframe
from corollary.data.seeds.nport import load_spdr_seed_from_db

__all__ = [
    "CONSOLIDATED_FEED",
    "FETCH_RULE",
    "GAPS_RULE",
    "GAP_SAMPLE",
    "LATEST_NOT_CLOSED_RULE",
    "LOOKBACK_MARGIN_SESSIONS",
    "NON_SIP_FEED_RULE",
    "NO_SEED_RULE",
    "NO_VALUE_EVENT",
    "PRICE_COMPONENTS",
    "SOURCE_PREFIX",
    "STOPPED_TRADING_WARN_AT",
    "UNIVERSE_BATCH",
    "ComponentOutcome",
    "HistoricalFeeds",
    "NameGaps",
    "PriceBarsSource",
    "PricesRunReport",
    "UniverseSeed",
    "bar_series",
    "needs_catch_up",
    "run_composite_prices",
]

logger = logging.getLogger(__name__)

#: The four components this job writes, in the order the report lists them.
PRICE_COMPONENTS: Final = (
    ComponentKey.MOMENTUM,
    ComponentKey.STRENGTH,
    ComponentKey.BREADTH,
    ComponentKey.SAFE_HAVEN,
)

#: Symbols per universe request. U0 item 7 found 501 in one request works;
#: the owner keeps 200-symbol batches anyway.
UNIVERSE_BATCH: Final = 200

#: Extra sessions fetched before the earliest bar a computation reads. For
#: the universe this is what keeps a long-listed name with a missing bar at
#: the window's start from reading as newly listed (U1's note to U5); for
#: SPY and TLT it absorbs a vendor gap without shorting a window.
#:
#: Known limitation (accepted, finding 4 of the U5 audit): the margin is
#: finite, so a long-listed name with no bar for more than 10 sessions at the
#: fetch's start still reads as newly listed. Because a recheck fetch starts
#: later than the history load's, the recheck can then change a session's
#: strength ``members`` from what the load wrote. Rare for index members.
LOOKBACK_MARGIN_SESSIONS: Final = 10

#: The one historical feed strength and breadth accept (C2). Not a feed this
#: module requests -- it never names a feed in a request -- but the value the
#: *configured* feed is checked against: IEX is ~2.5% of volume, and breadth
#: is a volume ratio (CLAUDE.md's ``min_avg_volume`` warning, word for word).
CONSOLIDATED_FEED: Final = "sip"

#: ``source`` is ``f"{SOURCE_PREFIX}:{feed}"``, e.g. ``alpaca_daily:sip``.
SOURCE_PREFIX: Final = "alpaca_daily"

#: Symbols named per gap kind in the once-a-run gap record.
GAP_SAMPLE: Final = 10

#: More than this many ``stopped_trading`` names whose last bar is the **same
#: session** warns. One or two names stopping is a delisting the quarterly seed
#: has not caught up with (AES and TECH, 2026-12-08), so it is INFO. Many
#: stopping on one session looks like a feed problem rather than delistings.
#: Counted per last session, not in total, so delistings that close on
#: different dates across a quarter never add up to a nightly warning. 5 is ~1%
#: of the universe.
#:
#: One name whose newest bar is merely late reads as ``stopped_trading`` for that
#: run, at INFO. That is accepted: the next run rechecks the session, so a late
#: bar is rewritten, and a name that trades again without it shows the gap as
#: ``missing_sessions`` at WARNING -- one evening late, never silent.
STOPPED_TRADING_WARN_AT: Final = 5

#: Strength and breadth refused: the configured historical feed is not SIP.
NON_SIP_FEED_RULE: Final = "composite_universe_needs_sip"
#: Strength and breadth skipped: no accepted SPDR snapshot to take the universe from.
NO_SEED_RULE: Final = "composite_universe_no_seed"
#: One component had no value for one session (its ``rule`` is U1's ``NoValueRule``).
NO_VALUE_EVENT: Final = "composite_no_value"
#: The once-a-run record of per-name gaps in the universe's bars.
GAPS_RULE: Final = "composite_universe_gaps"
#: A bar request failed. SPY or TLT: the run raised and wrote nothing. The
#: universe: momentum and safe_haven were written, strength and breadth
#: skipped, and the run raised.
FETCH_RULE: Final = "composite_prices_fetch"
#: ``latest_completed`` is after C14's expected session for ``now``: it has not
#: closed (+ 60 minutes) yet. The run raised before any request and wrote nothing.
LATEST_NOT_CLOSED_RULE: Final = "composite_prices_latest_not_closed"

_UNIVERSE_COMPONENTS: Final = (ComponentKey.STRENGTH, ComponentKey.BREADTH)
_SPY_TLT_COMPONENTS: Final = (ComponentKey.MOMENTUM, ComponentKey.SAFE_HAVEN)
#: The gap kinds that are a fault in the feed's bars. ``strength_ineligible`` is
#: not, and ``stopped_trading`` is only past :data:`STOPPED_TRADING_WARN_AT` on
#: one session.
_FAULT_GAPS: Final = ("no_bars", "missing_sessions", "rejected_bars")
_STOCK: Final = "SPY"
_BOND: Final = "TLT"


# --- What this module needs from the outside -------------------------------------


class HistoricalFeeds(Protocol):
    """The feed configuration's one field read here. ``AlpacaProvider.feeds`` satisfies it."""

    @property
    def stock_historical(self) -> str: ...


class PriceBarsSource(Protocol):
    """Market data, never a broker: daily stock bars and the feed they come from.

    The production object is the ``AlpacaProvider``; the scheduler's
    ``macro_prices`` protocol is a superset of this one, so it satisfies it.
    """

    @property
    def feeds(self) -> HistoricalFeeds: ...

    async def stock_bars(
        self,
        symbols: Sequence[str],
        *,
        timeframe: BarTimeframe = ...,
        start: datetime | None = ...,
        end: datetime | None = ...,
        limit: int | None = ...,
        adjustment: BarAdjustment = ...,
    ) -> Mapping[str, Sequence[Bar]]: ...


class UniverseSeed(Protocol):
    """What C3 reads from the accepted SPDR snapshot. ``SpdrSeed`` satisfies it."""

    @property
    def as_of(self) -> date: ...

    def symbols(self) -> Collection[str]: ...


SeedLoader = Callable[[Callable[[], Session]], UniverseSeed | None]


# --- The report ------------------------------------------------------------------


@dataclass(frozen=True)
class ComponentOutcome:
    """What one run did for one component.

    ``skipped`` is the reason the component was not computed at all (a
    non-SIP feed, no seed, or nothing to compute), else ``None``.
    ``no_value`` counts sessions computed to a logged ``NoValue``.
    """

    component: ComponentKey
    written: int
    first: date | None
    last: date | None
    no_value: int
    skipped: str | None


@dataclass(frozen=True)
class NameGaps:
    """One kind of per-name universe gap: how many names, and a bounded sorted sample.

    The kinds are listed on :class:`PricesRunReport`. ``stopped_trading``'s
    last-bar sessions are on the gaps record only, not here.
    """

    count: int
    sample: tuple[str, ...]


@dataclass(frozen=True)
class PricesRunReport:
    """One run's result, enough for the job's one summary line.

    ``strength_ineligible`` is how many seed names were not eligible for
    strength on the newest session computed (no bar on it, or a first bar
    after its window's start, C3), or ``None`` when strength was not
    computed. ``gaps`` maps each gap kind -- ``no_bars``,
    ``missing_sessions`` (a hole inside a name's series), ``stopped_trading``
    (no hole, but the name's bars end before the newest computed session),
    ``rejected_bars``, ``strength_ineligible`` -- to its count and sample;
    empty when the universe was not fetched. ``correlation_id`` is the one
    every log record of the run carries. ``fetch_calls`` counts completed
    ``stock_bars`` calls, **not HTTP requests**: the provider pages each
    call at 10,000 bars, so a history-load universe batch is several.
    """

    feed: str
    latest_completed: date
    correlation_id: str
    outcomes: tuple[ComponentOutcome, ...]
    universe_as_of: date | None
    universe_size: int
    strength_ineligible: int | None
    gaps: Mapping[str, NameGaps]
    fetch_calls: int

    def outcome(self, component: ComponentKey) -> ComponentOutcome:
        for outcome in self.outcomes:
            if outcome.component is component:
                return outcome
        raise KeyError(component)


# --- Pure helpers ----------------------------------------------------------------


def needs_catch_up(newest: Mapping[ComponentKey, date], latest_completed: date) -> bool:
    """C13's start-up condition: any of the four components' newest row is older
    than ``latest_completed``. A component with no row at all counts as needing it.
    """
    for component in PRICE_COMPONENTS:
        stored = newest.get(component)
        if stored is None or stored < latest_completed:
            return True
    return False


def _session_date(at: datetime) -> date:
    """A daily bar's session: its opening stamp's date in New York (midnight ET)."""
    return at.astimezone(NYSE_TZ).date()


def bar_series(
    symbol: str, bars: Sequence[Bar], adjustment: Adjustment, *, through: date
) -> BarSeries:
    """``bars`` as U1's :class:`BarSeries`, dropping any bar dated after ``through``.

    Each bar's session is its stamp's date in New York (Alpaca stamps a daily
    bar at midnight ET). Prices pass through as ``Decimal``; ``DailyBar``
    refuses anything else. Out-of-order or duplicate sessions raise
    (``BarSeries``), because computing on them would print a number from
    corrupt data.
    """
    mapped = []
    for bar in bars:
        session = _session_date(bar.at)
        if session > through:
            continue
        mapped.append(
            DailyBar(
                session=session,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=bar.volume,
            )
        )
    return BarSeries(symbol=symbol, adjustment=adjustment, bars=tuple(mapped))


def _sessions_back(session: date, count: int) -> tuple[date, ...]:
    """The ``count + 1`` NYSE sessions ending ``session``; ``[0]`` is ``count`` before it."""
    sessions = nyse_sessions_between(session - timedelta(days=2 * count + 14), session)
    return sessions[-(count + 1) :]


def _session_before(session: date, count: int) -> date:
    """The NYSE session ``count`` sessions before ``session`` (0 is itself)."""
    return _sessions_back(session, count)[0]


def _to_compute(newest: date | None, latest_completed: date) -> tuple[date, ...]:
    """C1's sessions for one component: the recheck window, or the history load."""
    if newest is None:
        # The history load: load_start(L) through L, WINDOW_SESSIONS + 1
        # sessions, so C9's ``previous`` window is whole on the first day.
        return nyse_sessions_between(load_start(latest_completed), latest_completed)
    floor = _session_before(newest, RECHECK_SESSIONS)
    if floor > latest_completed:
        return ()
    return nyse_sessions_between(floor, latest_completed)


def _start_of(session: date) -> datetime:
    """Midnight ET on ``session``, in UTC: the stamp of that session's daily bar."""
    return datetime.combine(session, time(0), NYSE_TZ).astimezone(timezone.utc)


def _require_inputs(latest_completed: date, now: datetime, correlation_id: str) -> datetime:
    if type(latest_completed) is not date:
        raise TypeError(
            f"latest_completed must be a date, got {type(latest_completed).__name__} "
            f"{latest_completed!r}"
        )
    close = nyse_session_close(latest_completed)
    if close is None:
        raise ValueError(f"latest_completed {latest_completed} is not an NYSE session")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError(f"now must be an aware datetime, got {now!r}")
    expected = expected_as_of(now)
    if latest_completed > expected:
        logger.error(
            "composite prices refused: latest_completed %s is after the expected "
            "session %s for %s; nothing was requested or written",
            latest_completed,
            expected,
            now.isoformat(),
            extra={
                "event": "composite_prices_refused",
                "rule": LATEST_NOT_CLOSED_RULE,
                "correlation_id": correlation_id,
                "latest_completed": latest_completed.isoformat(),
                "expected": expected.isoformat(),
                "now": now.isoformat(),
                "at": now.isoformat(),
            },
        )
        raise ValueError(
            f"latest_completed {latest_completed} has not closed + 60 minutes by {now}; "
            f"the expected session is {expected} (C14)"
        )
    return close


# --- Fetching --------------------------------------------------------------------


@dataclass(frozen=True)
class _Plan:
    sessions: Mapping[ComponentKey, tuple[date, ...]]
    universe: tuple[str, ...]
    universe_as_of: date | None
    skipped: Mapping[ComponentKey, str]


@dataclass(frozen=True)
class _Fetched:
    spy_split: Sequence[Bar]
    spy_all: Sequence[Bar]
    tlt_all: Sequence[Bar]
    universe: Mapping[str, Sequence[Bar]]
    fetch_calls: int
    #: The universe fetch's failure, already logged; ``None`` when it succeeded.
    universe_error: Exception | None = None


async def _fetch(
    source: PriceBarsSource,
    symbols: Sequence[str],
    *,
    start: date,
    end: datetime,
    adjustment: BarAdjustment,
    now: datetime,
    correlation_id: str,
    universe: bool = False,
) -> Mapping[str, Sequence[Bar]]:
    try:
        return await source.stock_bars(
            symbols,
            timeframe=BarTimeframe.DAY,
            start=_start_of(start),
            end=end,
            limit=None,
            adjustment=adjustment,
        )
    except Exception as exc:
        if universe:
            consequence = (
                "strength and breadth are skipped this run; momentum and safe_haven are "
                "still computed and written"
            )
            written = [c.value for c in _SPY_TLT_COMPONENTS]
            skipped = [c.value for c in _UNIVERSE_COMPONENTS]
        else:
            consequence = "nothing was written"
            written = []
            skipped = [c.value for c in PRICE_COMPONENTS]
        # The exception's type only: its text could carry a request URL.
        logger.error(
            "composite prices: a %s bar request for %d symbol(s) failed (%s); %s",
            adjustment,
            len(symbols),
            type(exc).__name__,
            consequence,
            extra={
                "event": "composite_prices_fetch_failed",
                "rule": FETCH_RULE,
                "correlation_id": correlation_id,
                "adjustment": adjustment,
                "symbols": len(symbols),
                "first_symbol": symbols[0] if symbols else None,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "error": type(exc).__name__,
                # Intent, not outcome: this is logged before the write.
                "will_write_components": written,
                "skipped_components": skipped,
                "at": now.isoformat(),
            },
        )
        raise


async def _fetch_all(
    source: PriceBarsSource,
    plan: _Plan,
    *,
    close: datetime,
    now: datetime,
    correlation_id: str,
) -> _Fetched:
    """Every bar the plan needs. SPY or TLT failing raises; the universe failing does not.

    A universe batch that raises is already logged by :func:`_fetch`; it is
    returned as ``universe_error`` with no universe bars, so the caller can
    write momentum and safe_haven before re-raising it.
    """
    fetch_calls = 0
    spy_split: Sequence[Bar] = ()
    spy_all: Sequence[Bar] = ()
    tlt_all: Sequence[Bar] = ()
    universe: dict[str, Sequence[Bar]] = {}

    momentum_sessions = plan.sessions[ComponentKey.MOMENTUM]
    if momentum_sessions:
        start = _session_before(
            momentum_sessions[0], MOMENTUM_CLOSES - 1 + LOOKBACK_MARGIN_SESSIONS
        )
        found = await _fetch(
            source,
            [_STOCK],
            start=start,
            end=close,
            adjustment="split",
            now=now,
            correlation_id=correlation_id,
        )
        fetch_calls += 1
        spy_split = found.get(_STOCK, ())

    haven_sessions = plan.sessions[ComponentKey.SAFE_HAVEN]
    if haven_sessions:
        start = _session_before(haven_sessions[0], SAFE_HAVEN_SESSIONS + LOOKBACK_MARGIN_SESSIONS)
        found = await _fetch(
            source,
            [_STOCK, _BOND],
            start=start,
            end=close,
            adjustment="all",
            now=now,
            correlation_id=correlation_id,
        )
        fetch_calls += 1
        spy_all = found.get(_STOCK, ())
        tlt_all = found.get(_BOND, ())

    starts: list[date] = []
    strength_sessions = plan.sessions[ComponentKey.STRENGTH]
    if strength_sessions:
        # The first window starts STRENGTH_SESSIONS - 1 before the first
        # session; the margin puts the fetch strictly before it (C3, U1's note).
        starts.append(
            _session_before(
                strength_sessions[0], STRENGTH_SESSIONS - 1 + LOOKBACK_MARGIN_SESSIONS
            )
        )
    breadth_sessions = plan.sessions[ComponentKey.BREADTH]
    if breadth_sessions:
        starts.append(_session_before(breadth_sessions[0], 1 + LOOKBACK_MARGIN_SESSIONS))
    if starts and plan.universe:
        start = min(starts)
        for i in range(0, len(plan.universe), UNIVERSE_BATCH):
            batch = plan.universe[i : i + UNIVERSE_BATCH]
            try:
                found = await _fetch(
                    source,
                    batch,
                    start=start,
                    end=close,
                    adjustment="split",
                    now=now,
                    correlation_id=correlation_id,
                    universe=True,
                )
            except Exception as exc:
                # Logged by _fetch. Exception only: a cancellation still propagates.
                return _Fetched(spy_split, spy_all, tlt_all, {}, fetch_calls, exc)
            fetch_calls += 1
            wanted = set(batch)
            universe.update((s, bars) for s, bars in found.items() if s in wanted)
    return _Fetched(spy_split, spy_all, tlt_all, universe, fetch_calls)


# --- Computing (runs in a worker thread) ---------------------------------------------


@dataclass(frozen=True)
class _Computed:
    rows: tuple[ComponentRow, ...]
    outcomes: tuple[ComponentOutcome, ...]
    strength_ineligible: int | None
    gaps: Mapping[str, NameGaps]


def _log_no_value(
    component: ComponentKey, session: date, value: NoValue, now: datetime, correlation_id: str
) -> None:
    logger.warning(
        "composite %s has no value for %s: %s (%s)",
        component.value,
        session,
        value.rule.value,
        value.detail,
        extra={
            "event": NO_VALUE_EVENT,
            "rule": value.rule.value,
            "correlation_id": correlation_id,
            "component": component.value,
            "session": session.isoformat(),
            "detail": value.detail,
            "at": now.isoformat(),
        },
    )


def _breadth_over(
    universe: Sequence[BarSeries], sessions: Sequence[date]
) -> dict[date, RawValue | NoValue]:
    """U1's :func:`breadth` per session, each over only the two bars it reads.

    ``breadth`` indexes every bar of every name on each call; over a history
    load that is 252 x ~500 x ~500 bars. Handing it each name's bars on *t*
    and the session before -- the only two it reads -- gives the identical
    value in linear time.
    """
    if not sessions:
        return {}
    calendar = nyse_sessions_between(sessions[0] - timedelta(days=14), sessions[-1])
    previous = {day: calendar[i - 1] for i, day in enumerate(calendar) if i > 0}
    by_name = [(s.symbol, {b.session: b for b in s.bars}) for s in universe]
    result: dict[date, RawValue | NoValue] = {}
    for session in sessions:
        before = previous[session]
        trimmed = []
        for symbol, on in by_name:
            pair = tuple(b for b in (on.get(before), on.get(session)) if b is not None)
            trimmed.append(BarSeries(symbol=symbol, adjustment=Adjustment.SPLIT, bars=pair))
        result[session] = breadth(trimmed, session)
    return result


def _sample(symbols: Collection[str]) -> NameGaps:
    return NameGaps(count=len(symbols), sample=tuple(sorted(symbols)[:GAP_SAMPLE]))


def _universe_series(
    plan: _Plan, fetched: _Fetched, through: date
) -> tuple[list[BarSeries], dict[str, str]]:
    """Each universe name's :class:`BarSeries`, and the names whose bars were refused.

    One name's corrupt bars -- a non-positive price, or sessions out of order or
    duplicated, which U1 refuses with ``ValueError`` -- must not stop the run for
    the other ~500, nor momentum and safe_haven beside them. A corrupt bar stays
    inside strength's lookback for about a year, so letting it raise would fail
    every run for that long. The refused name is computed as having **no bars**
    (strength counts it ineligible; breadth leaves it out) and is reported under
    ``rejected_bars`` on the run's gaps record, with its reason (rule 8).

    Only ``ValueError`` is caught: a ``TypeError`` from U1 is a wrong type
    reaching it, which is a code fault for every name, not a data fault for one.
    SPY and TLT are not built here and still raise: a single-series component
    has nothing honest to compute around a corrupt series.
    """
    series: list[BarSeries] = []
    rejected: dict[str, str] = {}
    for symbol in plan.universe:
        try:
            built = bar_series(
                symbol, fetched.universe.get(symbol, ()), Adjustment.SPLIT, through=through
            )
        except ValueError as exc:
            rejected[symbol] = str(exc)
            built = BarSeries(symbol=symbol, adjustment=Adjustment.SPLIT, bars=())
        series.append(built)
    return series, rejected


def _universe_gaps(
    universe: Sequence[BarSeries],
    plan: _Plan,
    strength_ineligible: int | None,
    rejected: Collection[str] = (),
) -> tuple[dict[str, NameGaps], dict[str, str], int]:
    """Per-name gaps over the universe's bars, each sampled stopped name's last bar,
    and the most stopped names sharing one last session.

    ``strength_ineligible`` is strength's own count of ineligible names on its
    newest session, or ``None`` when strength was not computed. Only the
    sample naming those names is derived here. ``rejected`` names (see
    :func:`_universe_series`) are reported as ``rejected_bars``, not as
    ``no_bars``: the feed did return bars for them.

    A name with bars is in at most one of two kinds. ``missing_sessions``: a
    computed session between its first and its newest bar that it has no bar
    for, which is a hole in the feed. ``stopped_trading``: no such hole, and its
    newest bar is before the newest computed session. That is a name that
    stopped trading, such as a delisting the seed still lists (AES and TECH on
    2026-12-08). The second mapping returned is ``{symbol: last bar's session,
    ISO}`` for the ``stopped_trading`` sample.
    """
    strength_sessions = plan.sessions[ComponentKey.STRENGTH]
    computed = set(strength_sessions) | set(plan.sessions[ComponentKey.BREADTH])
    newest_computed = max(computed) if computed else None
    no_bars: list[str] = []
    missing: list[str] = []
    stopped: dict[str, date] = {}
    ineligible: list[str] = []
    newest = strength_sessions[-1] if strength_sessions else None
    window_start = (
        _session_before(newest, STRENGTH_SESSIONS - 1) if newest is not None else None
    )
    for series in universe:
        if not series.bars:
            if series.symbol not in rejected:
                no_bars.append(series.symbol)
            if newest is not None:
                ineligible.append(series.symbol)
            continue
        first = series.bars[0].session
        last = series.bars[-1].session
        have = {b.session for b in series.bars}
        if any(first <= day <= last and day not in have for day in computed):
            missing.append(series.symbol)
        elif newest_computed is not None and last < newest_computed:
            stopped[series.symbol] = last
        if newest is not None and window_start is not None:
            # C3's eligibility, restated only to name the sample; the count
            # reported comes from strength's own ``members``.
            if newest not in have or first > window_start:
                ineligible.append(series.symbol)
    stopped_gaps = _sample(stopped)
    gaps = {
        "no_bars": _sample(no_bars),
        "missing_sessions": _sample(missing),
        "stopped_trading": stopped_gaps,
        "rejected_bars": _sample(rejected),
    }
    if strength_ineligible is not None:
        gaps["strength_ineligible"] = NameGaps(
            count=strength_ineligible, sample=_sample(ineligible).sample
        )
    stopped_last_bars = {s: stopped[s].isoformat() for s in stopped_gaps.sample}
    most_on_one_session = max(Counter(stopped.values()).values(), default=0)
    return gaps, stopped_last_bars, most_on_one_session


def _compute(
    plan: _Plan,
    fetched: _Fetched,
    *,
    latest_completed: date,
    now: datetime,
    source_label: str,
    correlation_id: str,
) -> _Computed:
    through = latest_completed
    values: dict[ComponentKey, dict[date, RawValue | NoValue]] = {}

    m_sessions = plan.sessions[ComponentKey.MOMENTUM]
    if m_sessions:
        spy = bar_series(_STOCK, fetched.spy_split, Adjustment.SPLIT, through=through)
        values[ComponentKey.MOMENTUM] = {s: momentum(spy, s) for s in m_sessions}

    h_sessions = plan.sessions[ComponentKey.SAFE_HAVEN]
    if h_sessions:
        stock = bar_series(_STOCK, fetched.spy_all, Adjustment.ALL, through=through)
        bond = bar_series(_BOND, fetched.tlt_all, Adjustment.ALL, through=through)
        values[ComponentKey.SAFE_HAVEN] = {s: safe_haven(stock, bond, s) for s in h_sessions}

    gaps: dict[str, NameGaps] = {}
    ineligible: int | None = None
    st_sessions = plan.sessions[ComponentKey.STRENGTH]
    br_sessions = plan.sessions[ComponentKey.BREADTH]
    if plan.universe and (st_sessions or br_sessions):
        universe, rejected = _universe_series(plan, fetched, through)
        if st_sessions:
            values[ComponentKey.STRENGTH] = strength_over(universe, st_sessions)
            newest_value = values[ComponentKey.STRENGTH][st_sessions[-1]]
            eligible = 0
            if isinstance(newest_value, RawValue) and newest_value.members is not None:
                eligible = newest_value.members
            ineligible = len(universe) - eligible
        if br_sessions:
            values[ComponentKey.BREADTH] = _breadth_over(universe, br_sessions)
        gaps, stopped_last_bars, stopped_together = _universe_gaps(
            universe, plan, ineligible, rejected
        )
        rejected_sample = gaps["rejected_bars"].sample
        if any(g.count for g in gaps.values()):
            # Only a fault in the bars warns: strength_ineligible is non-zero on
            # every run (names listed under 252 sessions), for an expected
            # reason, and a name or two stopping trading is a delisting. Many
            # stopping on one session is not, so past the threshold that warns.
            faulty = any(gaps[kind].count for kind in _FAULT_GAPS) or (
                stopped_together > STOPPED_TRADING_WARN_AT
            )
            logger.log(
                logging.WARNING if faulty else logging.INFO,
                "composite universe gaps over %d names: %s",
                len(universe),
                ", ".join(f"{kind}={g.count}" for kind, g in gaps.items()),
                extra={
                    "event": "composite_universe_gaps",
                    "rule": GAPS_RULE,
                    "correlation_id": correlation_id,
                    "universe": len(universe),
                    "universe_as_of": (
                        plan.universe_as_of.isoformat() if plan.universe_as_of else None
                    ),
                    "counts": {kind: g.count for kind, g in gaps.items()},
                    "samples": {kind: list(g.sample) for kind, g in gaps.items()},
                    # Why each sampled name's bars were refused: U1's message,
                    # which names a price and a session, never a credential.
                    "rejected_reasons": {s: rejected[s] for s in rejected_sample},
                    # Each sampled stopped name's newest bar, so the record
                    # says when it stopped without a second query.
                    "stopped_last_bars": stopped_last_bars,
                    "sample_cap": GAP_SAMPLE,
                    "at": now.isoformat(),
                },
            )

    rows: list[ComponentRow] = []
    outcomes: list[ComponentOutcome] = []
    for component in PRICE_COMPONENTS:
        written: list[date] = []
        no_value = 0
        for session, value in sorted(values.get(component, {}).items()):
            if session > latest_completed:  # never: _to_compute bounds it. Defensive.
                continue
            if isinstance(value, NoValue):
                no_value += 1
                _log_no_value(component, session, value, now, correlation_id)
                continue
            rows.append(
                ComponentRow(
                    component=component,
                    session=session,
                    raw_value=value.value,
                    source=source_label,
                    members=value.members,
                    universe_as_of=(
                        plan.universe_as_of if component in _UNIVERSE_COMPONENTS else None
                    ),
                    computed_at=now,
                )
            )
            written.append(session)
        skipped = plan.skipped.get(component)
        if skipped is None and not plan.sessions[component]:
            skipped = "nothing to compute: the newest stored row is after latest_completed"
        outcomes.append(
            ComponentOutcome(
                component=component,
                written=len(written),
                first=written[0] if written else None,
                last=written[-1] if written else None,
                no_value=no_value,
                skipped=skipped,
            )
        )
    return _Computed(tuple(rows), tuple(outcomes), ineligible, MappingProxyType(gaps))


# --- Database (runs in a worker thread) -------------------------------------------------


def _read_newest(session_factory: Callable[[], Session]) -> dict[ComponentKey, date]:
    with session_factory() as session:
        return newest_dates(session)


def _write(
    session_factory: Callable[[], Session],
    rows: Sequence[ComponentRow],
    newest: Mapping[ComponentKey, date],
) -> int:
    if not rows:
        return 0
    with session_factory() as session:
        written = upsert_values(session, rows, newest_stored=newest)
        session.commit()
        return written


# --- The entry point --------------------------------------------------------------------


async def run_composite_prices(
    source: PriceBarsSource,
    session_factory: Callable[[], Session],
    *,
    latest_completed: date,
    now: datetime,
    load_seed: SeedLoader = load_spdr_seed_from_db,
    correlation_id: str | None = None,
) -> PricesRunReport:
    """Compute and store momentum, strength, breadth and safe_haven (module docstring).

    ``latest_completed`` bounds every write and must be an NYSE session
    (``ValueError``; ``TypeError`` for a non-``date``). ``now`` is aware and
    stamps ``computed_at`` and every log record; ``latest_completed`` after
    ``expected_as_of(now)`` raises ``ValueError``, logged with
    :data:`LATEST_NOT_CLOSED_RULE`. ``load_seed`` is
    :func:`~corollary.data.seeds.nport.load_spdr_seed_from_db` in production.
    ``correlation_id`` goes on every log record and the report; ``None``
    generates one (``str(uuid4())``).

    Raises, with nothing written, on a SPY or TLT fetch failure (logged with
    :data:`FETCH_RULE`) and on corrupt SPY or TLT bars. On a universe fetch
    failure (also logged with :data:`FETCH_RULE`) momentum and safe_haven
    are computed and written first, strength and breadth are skipped, and
    then the failure is re-raised, so the job still records the run as
    failed (owner, 2026-12-08). Returns a
    :class:`PricesRunReport`; a skipped component is in the report, not an
    exception.
    """
    run_id = str(uuid.uuid4()) if correlation_id is None else correlation_id
    close = _require_inputs(latest_completed, now, run_id)
    feed = source.feeds.stock_historical
    source_label = f"{SOURCE_PREFIX}:{feed}"

    newest = await asyncio.to_thread(_read_newest, session_factory)
    sessions = {c: _to_compute(newest.get(c), latest_completed) for c in PRICE_COMPONENTS}

    skip_reason: str | None = None
    universe: tuple[str, ...] = ()
    universe_as_of: date | None = None
    if feed != CONSOLIDATED_FEED:
        skip_reason = (
            f"the historical stock feed is {feed!r}, not {CONSOLIDATED_FEED!r}: breadth "
            f"and strength over a partial-volume feed mean nothing (C2)"
        )
        logger.warning(
            "composite strength and breadth refused: %s",
            skip_reason,
            extra={
                "event": "composite_universe_refused",
                "rule": NON_SIP_FEED_RULE,
                "correlation_id": run_id,
                "feed": feed,
                "required_feed": CONSOLIDATED_FEED,
                "components": [c.value for c in _UNIVERSE_COMPONENTS],
                "at": now.isoformat(),
            },
        )
    else:
        seed = await asyncio.to_thread(load_seed, session_factory)
        if seed is None:
            skip_reason = "no accepted SPDR holdings snapshot, so no universe (C3)"
            logger.warning(
                "composite strength and breadth skipped: %s",
                skip_reason,
                extra={
                    "event": "composite_universe_skipped",
                    "rule": NO_SEED_RULE,
                    "correlation_id": run_id,
                    "components": [c.value for c in _UNIVERSE_COMPONENTS],
                    "at": now.isoformat(),
                },
            )
        else:
            universe = tuple(sorted(seed.symbols()))
            universe_as_of = seed.as_of
            if not universe:
                skip_reason = f"the accepted SPDR snapshot of {seed.as_of} holds no symbols (C3)"
                logger.warning(
                    "composite strength and breadth skipped: %s",
                    skip_reason,
                    extra={
                        "event": "composite_universe_skipped",
                        "rule": NO_SEED_RULE,
                        "correlation_id": run_id,
                        "universe_as_of": seed.as_of.isoformat(),
                        "components": [c.value for c in _UNIVERSE_COMPONENTS],
                        "at": now.isoformat(),
                    },
                )
    skipped: dict[ComponentKey, str] = {}
    if skip_reason is not None:
        for component in _UNIVERSE_COMPONENTS:
            skipped[component] = skip_reason
            sessions[component] = ()

    plan = _Plan(
        sessions=MappingProxyType(sessions),
        universe=universe,
        universe_as_of=universe_as_of,
        skipped=MappingProxyType(skipped),
    )
    fetched = await _fetch_all(source, plan, close=close, now=now, correlation_id=run_id)
    if fetched.universe_error is not None:
        reason = (
            f"a universe bar request failed ({type(fetched.universe_error).__name__}); "
            f"skipped this run, logged with {FETCH_RULE}"
        )
        plan = _Plan(
            sessions=MappingProxyType(
                {c: () if c in _UNIVERSE_COMPONENTS else s for c, s in plan.sessions.items()}
            ),
            universe=plan.universe,
            universe_as_of=plan.universe_as_of,
            skipped=MappingProxyType(
                {**plan.skipped, **{c: reason for c in _UNIVERSE_COMPONENTS}}
            ),
        )
    try:
        computed = await asyncio.to_thread(
            _compute,
            plan,
            fetched,
            latest_completed=latest_completed,
            now=now,
            source_label=source_label,
            correlation_id=run_id,
        )
        await asyncio.to_thread(_write, session_factory, computed.rows, newest)
    except Exception as exc:
        if fetched.universe_error is None:
            raise
        # Keep the universe failure on the record: momentum and safe_haven
        # did not land either, and the chain says why the run began failing.
        raise exc from fetched.universe_error
    if fetched.universe_error is not None:
        # Momentum and safe_haven are stored; the run still failed.
        raise fetched.universe_error
    return PricesRunReport(
        feed=feed,
        latest_completed=latest_completed,
        correlation_id=run_id,
        outcomes=computed.outcomes,
        universe_as_of=universe_as_of,
        universe_size=len(universe),
        strength_ineligible=computed.strength_ineligible,
        gaps=computed.gaps,
        fetch_calls=fetched.fetch_calls,
    )
