"""The engine's scheduler: every job that runs on a clock rather than a request.

Phase 3 decision 1 made this real. It is an asyncio task set, started in the
FastAPI lifespan beside the sockets and the watchdog, that runs each context
job -- news, calendar, FRED, the composite, the audit -- on a **market-calendar
clock**. Schedules resolve through :mod:`corollary.calendars`, never a
hardcoded 09:30-16:00: the day after Thanksgiving closes at 13:00 ET, and an
in-session job that ran until 16:00 would poll three hours of closed market.

Rule 9: a context job is never a watchdog producer
--------------------------------------------------

**No context job calls ``EngineRuntime.record_message`` or any watchdog input,
and no context failure halts the engine.** A news vendor being down is not an
Alpaca connection loss, and a halt log full of *"Finnhub 502"* is the log
nobody reads the morning it matters. That holds even for the Alpaca news and
corporate-actions calls, which reach the same vendor: the watchdog's producers
are the three vendor sockets and nothing else.

It is structural here rather than disciplinary. This module does not import
``corollary.engine.runtime``; :class:`Scheduler` is not handed the runtime,
and :class:`ContextServices` -- the one bundle the job factory receives -- has
no field that carries it. A job that wanted to feed the watchdog would first
have to widen one of those types, and
``tests/engine/test_scheduler.py::test_the_scheduler_cannot_reach_the_runtime_by_construction``
fails when anyone does.

Not being *handed* the runtime is not the whole of it, because
``ContextServices.session_factory`` gives every job a **writable** session --
the same type ``api/routes/engine.py``'s ``resume`` takes -- and a module can
import what it was not given. So two more things hold, and are tested:

* **No module that contributes a context job imports** the runtime,
  ``corollary.engine.state``, the sockets, or anything under
  ``corollary.api`` (``routes.engine.resume``; ``app.state.engine_runtime``)
  -- directly, inside a function, or through another ``corollary`` module.
  The set of contributing modules is derived from :func:`context_jobs`'s own
  output, so a job module a later step adds is scanned without anyone
  remembering to list it.
* **Running the shipped job set never moves the halt.** The shipped jobs run
  against a real database in both halt states, as shipped and with each one
  forced to fail, and ``halted``/``halted_reason``/``halted_at`` must come out
  as they went in. A job that resumed the engine through its session fails
  that test even though it never raised.

A failure is stated, never silent
---------------------------------

A job that raises is caught, logged at ERROR with its rule, its inputs, the
instant it was due, the instant it failed (both UTC) and the exception class,
with the message redacted through :func:`corollary.wire.vendor_detail` --
httpx errors carry the request URL, and Finnhub's key travels in the query
string. The scheduler then carries on: other jobs are separate tasks and never
wait on it, and its own next slot comes round as usual. Each job's last
success and last failure are kept in memory and read through
:meth:`Scheduler.status`, which is what a later step's routes turn into
*stale since HH:MM ET* on the page the job feeds.

In memory only, on purpose, for now: the durable answer to "how fresh is this
feed" is the newest row the feed wrote, which survives a restart where a
status dict does not.

Clocks
------

Every instant here is an aware UTC ``datetime``. Times of day are *specified*
in ``America/New_York`` (:class:`AtTime`) because that is how the market and
the spec state them -- a job pinned to 11:00 UTC would run at 06:00 ET for four
months of the year -- and converted on the day they apply, so the DST change
moves the UTC instant and not the ET one.

A job's first run is its first slot **after** the scheduler starts, never an
immediate run at startup. That is what keeps ``dev_app``'s ``--reload`` loop
from re-firing every job on every save; a job that must catch up after a
restart decides so itself, from the rows it finds. That decision is a job's
optional :attr:`ScheduledJob.catch_up`, run once as the scheduler starts and
before the first slot, under the same failure handling as a scheduled run --
and it must be a no-op when the rows say nothing is missing, or it is the
re-fire-on-every-save this rule exists to prevent. The first slot is asked
from the instant the catch-up *began*, so a slot that came due while it ran
runs once as soon as it ends rather than being lost. FRED's ``DGS3MO`` job
fetches at start only while no observation has ever been stored, or the newest
one is more than two sessions old (a long downtime). The Saturday sentiment
audit runs a missed slot once, when ``audit_run`` holds no run since it, and
defers to the calendar's close if the start is in session
(``_sentiment_audit_catch_up``). Until that catch-up has settled, the
tradeability job's verdict backfill does not try the audit's run lock
(:attr:`ScheduledJob.catch_up_settled`, owner decision Q25): its first grid
slot can fall seconds after start, or on the close the catch-up deferred
to, and holding the lock then would refuse the missed week's run. The slots themselves are
**anchored to the session open** (``open + k * interval``), not to the instant
the process started: anchored to the start, every save would push the first
run a full interval out, and a developer saving more often than the interval
would starve the job for the whole session.

A job asleep toward its next slot can be told its schedule changed
(:attr:`ScheduledJob.replan`). It asks the schedule again and moves only to
an **earlier** slot, never a later one, and runs nothing at that moment: a
planned slot is never delayed or skipped. Only ``econ_first_prints`` has one
-- the dates refresh adding a release to its plan (handoff item D).

A run that fetched nothing is *skipped*, not a success
------------------------------------------------------

A body returns ``None`` when it did its work, raises when it failed, and
returns :class:`JobSkipped` with a reason when it completed without fault but
had nothing to do -- no key configured, or a catch-up that found the rows
current. A skip moves ``last_skipped`` and ``skips``, never ``last_success``
or ``runs``: ``last_success`` is what a *stale since* display reads as the
last time the feed's data was known good, and a slot that fetched nothing
does not make it so. A skip is not a fault either -- ``failing`` is
unaffected -- and like every outcome here it never reaches rule 9.

Jobs share the event loop with rule 9's producers
------------------------------------------------

The scheduler runs on the same event loop as the three vendor sockets and the
watchdog. A job that blocks the loop -- a long SQLite write, a CPU-bound parse,
a synchronous HTTP call -- stalls every socket read for as long as it blocks,
and a stalled read is exactly what the watchdog is built to judge as a dead
connection. **Blocking synchronous work in a job belongs in
``asyncio.to_thread``.** The scheduler follows its own rule: the market
calendar's first build (``exchange_calendars`` and pandas, about half a
second) runs once on a worker thread from :meth:`Scheduler.start`, and no job
asks its schedule anything until that has finished.

Phase 4's work, still to come
-----------------------------

See PRD.md §6.5 for the schedule. **Two things belong here and are
deliberately not elsewhere.**

*Re-planning the stream subscription when the book changes.*
``engine/sockets.py`` plans once at the session open and says so: nothing in
Phase 2 places an order, so the book cannot change under it, and re-asking
the broker on a five-second socket tick would spend the 200/min budget on a
question whose answer cannot have moved. The refresh that *would* notice a
change is this module's, beside the position poll -- and the re-subscribe it
implies (unsubscribe, replace the plan, reconcile the acknowledgement
against ``reconcile_acknowledgement``) is one decision, not two.

*The opening snapshot.* ``EngineRuntime.record_opening_snapshot`` has no
caller yet. It is readiness rather than permission -- it does not clear the
cold-start halt -- and the pre-market build is what will take it. **It is
also a watchdog input**, which is why it cannot simply become a job in the
set below: the pre-market build is an engine job, not a context job, and it
arrives with its own, explicit handle on the runtime when Phase 4 lands.
"""

import asyncio
import collections
import functools
import logging
import threading
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Final, Protocol

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from corollary.calendars import (
    NYSE_TZ,
    nyse_session_close,
    nyse_next_open,
    nyse_session_containing,
    nyse_session_open,
)
from corollary.data.calendar import (
    WindowReplace,
    count_live_in_window,
    import_central_bank_year,
    replace_window,
    upsert_events,
)
from corollary.data.calendar_dividends import (
    DIVIDEND_EX_DATE_HORIZON,
    CashDividendSource,
    DividendOutcome,
    fetch_dividends,
)
from corollary.data.calendar_event import CalendarEventInput, CalendarKind, CalendarSource
from corollary.data.calendar_finnhub import (
    EARNINGS_POSSIBLY_TRUNCATED_AT,
    EARNINGS_WINDOW,
    FINNHUB_EARNINGS_ROW_CAP,
    IPO_WINDOW,
    EarningsRead,
    earnings_events,
    ipo_events,
    possibly_truncated,
    read_earnings_by_day,
)
from corollary.data.consensus_store import (
    CONSENSUS_INPUTS,
    CONSENSUS_RULE,
    ConsensusFailures,
    ConsensusNotRun,
    ConsensusRefusal,
    RecommendationSource,
    run_consensus,
)
from corollary.data.econ_first_prints import (
    ATTEMPT_DELAY as ECON_ATTEMPT_DELAY,
    ATTEMPT_EVERY as ECON_ATTEMPT_EVERY,
    CATCH_UP_AT as ECON_CATCH_UP_AT,
    RELEASE_DAY_UNTIL as ECON_RELEASE_DAY_UNTIL,
    FirstPrintsRun,
    VintageSource,
    catch_up_day,
    fill_first_prints,
    next_release_day_slot,
)
from corollary.data.calendar_releases import (
    FRED_RELEASES_HORIZON_DAYS,
    ReleaseDatesSource,
    ReleasesNotFetched,
    fetch_release_events,
)
from corollary.data.macro.components import ComponentKey, NoValueRule
from corollary.data.macro.composite import AS_OF_DELAY, expected_as_of
from corollary.data.macro.fred_macro import (
    FRED_MACRO_SERIES,
    FredMacroRefreshed,
    catch_up_fred_macro,
    refresh_fred_macro,
)
from corollary.data.macro.prices import (
    PRICE_COMPONENTS,
    HistoricalFeeds,
    PriceBarsSource,
    PricesRunReport,
    SeedLoader,
    UniverseSeed,
    needs_catch_up,
    run_composite_prices,
)
from corollary.data.macro.put_call import (
    GAP_EVENT as PUT_CALL_GAP_EVENT,
    GAP_RULE as PUT_CALL_GAP_RULE,
    PUT_CALL_UNDERLYING,
    OptionChainSource,
    OptionFeeds,
    PutCallOutcome,
    PutCallRunReport,
    read_window_end,
    readable_session,
    run_composite_put_call,
    start_up_gap,
)
from corollary.data.macro.risk_free import (
    NotRefreshed,
    ObservationSource,
    catch_up_dgs3mo,
    refresh_dgs3mo,
)
from corollary.data.news.assets import AssetDirectoryHolder, AssetSource
from corollary.data.news.audit import TransitionNotice
from corollary.data.news.audit_runner import (
    ABANDONED_RUN_AFTER,
    AuditAlreadyRunning,
    AuditRunResult,
    AuditTrigger,
    MinuteBarSource,
    NoticeSink,
    OnOpened,
    SentimentAuditDeps,
    VerdictBackfill,
    WatchUniverseUnavailable,
    backfill_verdicts,
    load_verdicts_needed,
    run_sentiment_audit,
    shutdown_cancel_message,
    try_run_lock,
)
from corollary.data.news.pollers import (
    AlpacaNewsPoller,
    AlpacaNewsSource,
    BuiltUniverse,
    CompanyNewsSource,
    FinnhubMarketNewsPoller,
    MarketNewsSource,
    MassiveNewsPoller,
    MassiveNewsSource,
    NewsStore,
    PollSkipped,
    UniverseSource,
    WatchTierPoller,
    build_watch_universe,
    news_name_books,
    prune_news,
    refresh_assets,
    refresh_tradeability_cache,
    watch_interval,
)
from corollary.data.news.tradeability import (
    MAX_IPO_LOOKUPS_PER_RUN,
    MAX_TICKERS_PER_RUN,
    IpoDateSource,
    RefreshResult,
    TradeabilityInputs,
)
from corollary.data.news.social import NYSE_CALENDAR as SOCIAL_CALENDAR
from corollary.data.news.social import (
    SessionCalendar,
    in_provisional_stretch,
    overnight_in_progress,
    overnight_window,
    session_in_progress,
)
from corollary.data.news.social_store import close_at_or_before
from corollary.data.news.social_walk import (
    SOCIAL_IDLE_INTERVAL,
    SOCIAL_REQUEST_INTERVAL,
    STOCKTWITS_ENDPOINT,
    SocialStreamSource,
    SocialUnknownSymbols,
    SocialWalker,
    WalkIdle,
    social_members,
)
from corollary.data.news.watchlist import watch_universe as watch_universe_of
from corollary.data.providers.finnhub import CalendarAccessDenied
from corollary.data.providers.fred import FRED_API_KEY_ENV
from corollary.data.macro.store import newest_dates
from corollary.data.providers.interface import AssetDirectory, OptionSnapshot
from corollary.data.seeds import SpdrSeed
from corollary.data.seeds.calendar_seeds import load_econ_release_seeds, load_econ_release_times
from corollary.data.seeds.isin import IsinMappingSource, OpenFigiIsinResolver
from corollary.data.seeds.nport import (
    CusipResolver,
    IsinResolver,
    NportSource,
    SnapshotRule,
    UnavailableIsinResolver,
    build_spdr_snapshot,
    latest_snapshot_attempt,
    load_spdr_seed_from_db,
    stored_snapshot_amendments,
)
from corollary.engine.cash_session import CashSession, CashSessionReader
from corollary.instruments import OptionType
from corollary.pricing.rates import DGS3MO_SERIES, RiskFreeRateSource
from corollary.ratelimit import (
    ALPACA_DATA_HOST,
    ALPACA_PAPER_TRADING_HOST,
    FINNHUB_HOST,
    FRED_HOST,
    MASSIVE_HOST,
    SEC_DATA_HOST,
    SEC_WWW_HOST,
    STOCKTWITS_HOST,
)
from corollary.db.models import AuditRun, CalendarEvent
from corollary.wire import vendor_detail

__all__ = [
    "ALPACA_NEWS_IN_SESSION",
    "ALPACA_NEWS_OTHERWISE",
    "ASSET_DIRECTORY_AT",
    "CALENDAR_CENTRAL_BANKS_AT",
    "CALENDAR_DIVIDENDS_AT",
    "CALENDAR_EARNINGS_AT",
    "CALENDAR_IPO_AT",
    "CALENDAR_RELEASES_AT",
    "ECON_FIRST_PRINTS_JOB",
    "EconFirstPrintCadence",
    "EconFirstPrintsFailed",
    "ReleaseAttemptPlan",
    "DividendsNotFetched",
    "FinnhubCalendarSource",
    "FINNHUB_MARKET_NEWS_EVERY",
    "MASSIVE_NEWS_EVERY",
    "NEWS_PRUNE_AT",
    "SPDR_HOLDINGS_AT",
    "SPDR_HOLDINGS_CATCH_UP_AFTER",
    "SPDR_HOLDINGS_DAYS",
    "SENTIMENT_AUDIT_AT",
    "SENTIMENT_AUDIT_CATCH_UP_IMMINENT",
    "SENTIMENT_AUDIT_CATCH_UP_POSITIONS_WAIT",
    "SENTIMENT_AUDIT_DAYS",
    "SENTIMENT_AUDIT_JOB",
    "SentimentAuditUnavailable",
    "TRADEABILITY_BACKFILL_BOUND",
    "TRADEABILITY_EVERY",
    "AfterClose",
    "AlpacaContextSource",
    "AtTime",
    "COMPOSITE_PRICES_AFTER_CLOSE",
    "COMPOSITE_PRICES_JOB",
    "COMPOSITE_PRICES_RULE",
    "COMPOSITE_PUT_CALL_AFTER_CLOSE",
    "COMPOSITE_PUT_CALL_JOB",
    "COMPOSITE_PUT_CALL_RULE",
    "CatchUpGate",
    "AUDIT_SHUTDOWN_GRACE",
    "CONTEXT_SESSIONS_DRAIN_TIMEOUT",
    "ContextServices",
    "MacroFeeds",
    "MacroPricesSource",
    "ContextSessions",
    "DayRule",
    "EveryInterval",
    "EveryWhileOpen",
    "FinnhubNewsSource",
    "JobSkipped",
    "JobStatus",
    "JobWake",
    "WOKEN_RUN_MIN_INTERVAL",
    "CASH_SESSION_WAKE_JOBS",
    "CashPositionUnderlyings",
    "CashUnderlyingsRead",
    "HELD_POSITIONS_STALE_AFTER",
    "HeldCashUnderlyings",
    "HeldPositionUnderlyings",
    "PositionUnderlyings",
    "PositionUnderlyingsSource",
    "Schedule",
    "ScheduledJob",
    "Scheduler",
    "SchedulerFactory",
    "SpdrSnapshotAborted",
    "TwoRate",
    "WatchTierCadence",
    "SocialCadence",
    "SocialPace",
    "audit_run_covers_slot",
    "await_cancelled_audit",
    "build_context_scheduler",
    "context_jobs",
    "every_day",
    "latest_sentiment_audit_slot",
    "no_scheduler",
    "on_weekdays",
    "run_sentiment_audit_now",
    "sentiment_audit_deps",
    "trading_days",
]

logger = logging.getLogger(__name__)

UtcClock = Callable[[], datetime]
Sleeper = Callable[[float], Awaitable[None]]

#: How many days ahead a schedule looks for its next slot. The longest run of
#: consecutive non-session days NYSE has published is four weekdays plus a
#: weekend (September 2001); fifteen covers that with room, and a weekly job
#: needs seven. Past it -- which in practice means past the end of the
#: published calendar -- a schedule answers ``None`` rather than guessing.
_HORIZON_DAYS = 15

#: The longest single sleep. A laptop that hibernates for an hour wakes with
#: ``asyncio.sleep`` still owing the balance on the *monotonic* clock, while
#: the wall clock -- which the calendar speaks -- has moved on. Re-reading the
#: clock at least this often bounds how late a job can be after a resume.
_MAX_SLEEP_SECONDS = 300.0

#: A job that overran its slot skips to the next slot after it finished,
#: walking the grid forward. Bounded so a schedule that somehow never
#: advances cannot spin; past it the scheduler asks from "now" instead.
_MAX_SLOTS_SKIPPED = 10_000

#: The least time between two **woken** runs of one job (cash-session unit 2b;
#: :meth:`Scheduler.waker`). A woken run is request load outside the job's
#: slot -- the earnings sweep is about 22 requests on Finnhub's 60/min
#: ``finnhub.io`` bucket -- so however often Cash is confirmed, ended and
#: confirmed again, a job runs woken at most once an hour. A wake inside it is
#: refused and logged (``context_job_wake_capped``); the next scheduled slot
#: still covers whatever the refused wake would have. Measured from the last
#: woken run that succeeded or failed, never from a skip
#: (:attr:`JobStatus.last_woken`): that relies on every woken body returning
#: its :class:`JobSkipped` **before** its first request, which both calendar
#: bodies do. A woken body that could skip after asking must raise or succeed
#: instead, or it escapes the cap.
WOKEN_RUN_MIN_INTERVAL: Final = timedelta(hours=1)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _require_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"expected an aware datetime, got naive {moment!r}")
    return moment.astimezone(timezone.utc)


def _warm_calendar_blocking(moment: datetime) -> None:
    """Build the market calendar by asking it one question. **Blocks** ~0.5s.

    Only ever called through ``asyncio.to_thread`` -- see
    :meth:`Scheduler._warm_calendar`.
    """
    nyse_session_open(_require_utc(moment).astimezone(NYSE_TZ).date())


def _describe_exception(exc: BaseException, secrets: Sequence[str]) -> str:
    """The exception's message, redacted -- and never an exception itself.

    ``str(exc)`` runs arbitrary code, and a failure *here* would kill the
    job's task inside the very handler meant to state its failure. Should
    redaction itself fail, the message is withheld rather than logged raw.
    """
    try:
        text = str(exc)
    except Exception:
        return f"<{type(exc).__name__}: its message could not be rendered>"
    try:
        return vendor_detail(text, secrets=secrets)
    except Exception:
        return f"<{type(exc).__name__}: message withheld, redaction failed>"


# --------------------------------------------------------------------------
# Schedules
# --------------------------------------------------------------------------


class Schedule(Protocol):
    """When a job is next due.

    ``next_run(after)`` is the first instant **strictly after** ``after`` at
    which the job should run, as an aware UTC datetime -- or ``None`` when the
    calendar cannot say (a date past the published schedule).
    """

    def next_run(self, after: datetime) -> datetime | None: ...

    def describe(self) -> str: ...


#: Which dates a schedule accepts. :class:`AtTime` asks it about the ET date
#: the job runs on; :class:`AfterClose` asks it about the *session's* date,
#: which is not the run date when the offset crosses midnight ET.
DayRule = Callable[[date], bool]


def trading_days(day: date) -> bool:
    """NYSE holds a session on ``day``, per the calendar. Half-days count."""
    return nyse_session_open(day) is not None


def every_day(day: date) -> bool:
    """Every calendar day, whatever the market does -- weekends and holidays included.

    For jobs whose clock is the day rather than the session: the retention
    prune, and the asset directory (whose 26-hour staleness bound would lapse
    over every weekend if it refreshed on trading days only).
    """
    return True


def on_weekdays(*weekdays: int) -> DayRule:
    """Run on these weekdays (Monday is 0, Saturday 5), whatever the market does.

    For jobs whose clock is the week rather than the session -- the Saturday
    audit runs on a Saturday whether or not Friday was a holiday.
    """
    chosen = frozenset(weekdays)
    if not chosen or not chosen <= frozenset(range(7)):
        raise ValueError(f"weekdays must be a non-empty subset of 0-6, got {weekdays!r}")

    def rule(day: date) -> bool:
        return day.weekday() in chosen

    return rule


@dataclass(frozen=True, slots=True)
class EveryWhileOpen:
    """Every ``interval`` while the regular NYSE session is open.

    The session is ``[open, close)`` as the calendar publishes it, so a
    half-day's last run falls before 13:00 ET and a holiday has none. The
    slots are ``open + k * interval`` for ``k = 0, 1, 2, ...`` -- a grid
    anchored at the open, so the answer does not depend on when the question
    was asked, and a restarted process lands back on the same grid.
    """

    interval: timedelta

    def __post_init__(self) -> None:
        if self.interval <= timedelta(0):
            raise ValueError(f"interval must be positive, got {self.interval!r}")

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        first_day = moment.astimezone(NYSE_TZ).date()
        for offset in range(_HORIZON_DAYS):
            day = first_day + timedelta(days=offset)
            opens = nyse_session_open(day)
            closes = nyse_session_close(day)
            if opens is None or closes is None:
                continue
            if moment < opens:
                return opens
            steps = (moment - opens) // self.interval + 1
            candidate = opens + self.interval * steps
            if candidate < closes:
                return candidate
        return None

    def describe(self) -> str:
        return f"every {self.interval} while the NYSE session is open"


@dataclass(frozen=True, slots=True)
class AtTime:
    """At ``at`` (a wall-clock time in ``America/New_York``) on the days ``days`` allows.

    ``at`` is naive on purpose: it names an Eastern time of day, and the UTC
    instant it becomes is worked out per day, so it follows the DST change.
    Avoid 02:00-03:00 ET, which happens twice or not at all on the two change
    days.
    """

    at: time
    days: DayRule

    def __post_init__(self) -> None:
        if self.at.tzinfo is not None:
            raise ValueError(
                "AtTime takes a naive time of day, read as America/New_York; "
                f"got {self.at!r}"
            )

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        first_day = moment.astimezone(NYSE_TZ).date()
        for offset in range(_HORIZON_DAYS):
            day = first_day + timedelta(days=offset)
            if not self.days(day):
                continue
            candidate = datetime.combine(day, self.at, tzinfo=NYSE_TZ).astimezone(
                timezone.utc
            )
            if candidate > moment:
                return candidate
        return None

    def last_run(self, at_or_before: datetime) -> datetime | None:
        """The latest slot **at or before** ``at_or_before``, as an aware UTC datetime.

        ``None`` when no day ``days`` allows falls within the horizon back
        from it (a date past the published calendar, for a session rule).
        The calendar catch-up reads it: a row written since this instant was
        written by the slot's own run or later (:func:`_calendar_catch_up`).
        """
        moment = _require_utc(at_or_before)
        last_day = moment.astimezone(NYSE_TZ).date()
        for offset in range(_HORIZON_DAYS):
            day = last_day - timedelta(days=offset)
            if not self.days(day):
                continue
            candidate = datetime.combine(day, self.at, tzinfo=NYSE_TZ).astimezone(
                timezone.utc
            )
            if candidate <= moment:
                return candidate
        return None

    def describe(self) -> str:
        name = getattr(self.days, "__name__", "selected days")
        return f"at {self.at.isoformat(timespec='minutes')} ET on {name}"


#: The exclusive ceiling on :class:`AfterClose`'s offset. The slots stay in
#: session order whatever the offset, because closes increase with the date
#: and the offset is fixed. The ceiling is what bounds where the search
#: starts: a close is on its own ET date, so under a day after it the slot
#: is over by the end of the next ET date, and only yesterday's session can
#: still be pending. (It does *not* keep a slot before the next session's
#: close: a 23h offset puts 23 Dec 2026's slot at 20:00 UTC on 24 Dec, after
#: that half-day's 18:00 UTC close. Nothing here relies on that.)
_AFTER_CLOSE_MAX_OFFSET = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class AfterClose:
    """``offset`` after the close of each session ``days`` accepts (step 8, C13).

    The close is the one :func:`corollary.calendars.nyse_session_close`
    publishes for that date, so a half-day's 13:00 ET close with a 60-minute
    offset runs at 14:00 ET, not 17:00. Only sessions have slots: a day with
    no session -- a holiday, or a weekend under :func:`every_day` -- has
    none, and ``days`` is never asked about it. Unlike :class:`AtTime`, the
    offset is added to a UTC instant, so the slot follows the DST change
    with the close and never meets the doubled or missing 02:00 ET hour.

    ``days`` is read against the **session's** date, not the date the slot
    lands on: "the close of a Friday session". With an offset that crosses
    midnight ET, a Fridays-only job therefore runs early on Saturday ET.
    The 60-minute offset never crosses midnight, so the two readings agree
    for it.

    ``offset`` must be in ``[0, 1 day)``. A slot may fall on the next ET date
    (a late offset after a 16:00 close), so the search starts one day before
    the asking instant's ET date. It then walks forward session by session
    with no fixed horizon, so a sparse rule (Fridays only, across two Friday
    holidays) still finds its next session; ``None`` means only that the
    published calendar ran out first.
    """

    offset: timedelta
    days: DayRule

    def __post_init__(self) -> None:
        if self.offset < timedelta(0):
            raise ValueError(
                f"AfterClose offset must not be negative, got {self.offset!r}"
            )
        if self.offset >= _AFTER_CLOSE_MAX_OFFSET:
            raise ValueError(
                f"AfterClose offset must be under {_AFTER_CLOSE_MAX_OFFSET!r}, "
                f"got {self.offset!r}"
            )

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        first_day = moment.astimezone(NYSE_TZ).date() - timedelta(days=1)
        # Midnight ET at the start of a date: every session on or after that
        # date opens at or after it.
        cursor = datetime.combine(first_day, time(0), tzinfo=NYSE_TZ)
        # Build (or read the cached) calendar *outside* the try below, so a
        # build failure -- exchange_calendars and pandas raise ValueError
        # subclasses of their own -- propagates and the runner retries,
        # instead of being read as "the calendar has ended" and stopping the
        # job for good.
        nyse_session_close(first_day)
        while True:
            try:
                opens = nyse_next_open(cursor)
            except ValueError:
                # nyse_next_open's one ValueError for an aware instant: no
                # open within its search window, i.e. the published calendar
                # has ended. This is the only way this loop answers None.
                return None
            day = opens.astimezone(NYSE_TZ).date()
            closes = nyse_session_close(day)
            if closes is not None and self.days(day):
                candidate = closes + self.offset
                if candidate > moment:
                    return candidate
            # Strictly forward by at least a day, so the loop ends at the
            # calendar's last session.
            next_day = day + timedelta(days=1)
            cursor = datetime.combine(next_day, time(0), tzinfo=NYSE_TZ)

    def describe(self) -> str:
        name = getattr(self.days, "__name__", "selected days")
        return f"{self.offset} after the NYSE close on {name}"


@dataclass(frozen=True, slots=True)
class AfterCloseUntil:
    """:class:`AfterClose`'s slot, then every ``every`` after it before ``until``, then ``until``.

    For each session ``days`` accepts, the slots are ``close + offset + k *
    every`` for ``k = 0, 1, 2, ...``, each strictly before ``until(session)``
    -- a grid anchored at the session's own first slot, so a restart lands
    back on it -- and then one **closing slot at ``until(session)``
    exactly**, whether or not it falls on the grid. The put/call job's
    retries (C4, U6): 17:00 ET then every 15 minutes to 23:45 ET, then
    midnight ET, the read window's end; a half-day from 14:00 ET. The
    closing slot is the instant the window shuts: the put/call body reads
    nothing there and logs the session a gap if it has no row.
    A session whose ``until`` is not after its first slot has none.

    ``until`` is clamped to a day after the close, which keeps every slot of
    a session by the end of the next ET date -- the bound :class:`AfterClose`'s
    search start relies on, and the same one-day-before start is used here.
    ``offset`` is held to :class:`AfterClose`'s ``[0, 1 day)``.
    """

    offset: timedelta
    every: timedelta
    until: Callable[[date], datetime]
    days: DayRule

    def __post_init__(self) -> None:
        if not timedelta(0) <= self.offset < _AFTER_CLOSE_MAX_OFFSET:
            raise ValueError(
                f"AfterCloseUntil offset must be in [0, {_AFTER_CLOSE_MAX_OFFSET!r}), "
                f"got {self.offset!r}"
            )
        if self.every <= timedelta(0):
            raise ValueError(f"every must be positive, got {self.every!r}")

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        first_day = moment.astimezone(NYSE_TZ).date() - timedelta(days=1)
        cursor = datetime.combine(first_day, time(0), tzinfo=NYSE_TZ)
        # Outside the try, as in AfterClose: a calendar build failure raises.
        nyse_session_close(first_day)
        while True:
            try:
                opens = nyse_next_open(cursor)
            except ValueError:
                return None  # the published calendar has ended
            day = opens.astimezone(NYSE_TZ).date()
            closes = nyse_session_close(day)
            if closes is not None and self.days(day):
                first = closes + self.offset
                end = min(
                    _require_utc(self.until(day)), closes + _AFTER_CLOSE_MAX_OFFSET
                )
                if moment < first:
                    candidate = first
                else:
                    candidate = first + self.every * ((moment - first) // self.every + 1)
                # The grid stops strictly before ``end``; ``end`` itself is
                # the closing slot.
                if first < end and moment < end:
                    return min(candidate, end)
            next_day = day + timedelta(days=1)
            cursor = datetime.combine(next_day, time(0), tzinfo=NYSE_TZ)

    def describe(self) -> str:
        name = getattr(self.days, "__name__", "selected days")
        until = getattr(self.until, "__name__", "the bound")
        return (
            f"{self.offset} after the NYSE close on {name}, then every {self.every} "
            f"before {until}, then at {until}"
        )


#: Where :class:`EveryInterval`'s grid is anchored. Any fixed UTC instant on a
#: whole hour would do; what matters is that it never moves, so a restarted
#: process lands on the same slots. On a whole hour, a five- or fifteen-minute
#: grid is on the five- or fifteen-minute marks in ET as well as UTC.
_GRID_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)


def _in_regular_session(moment: datetime) -> bool:
    """``moment`` is inside the calendar's ``[open, close)`` for its ET date.

    A session never spans midnight ET, so the ET date names the only session
    ``moment`` could be in. A day the calendar has no session for -- weekend,
    holiday, or past the published schedule -- is never in session.
    """
    day = moment.astimezone(NYSE_TZ).date()
    opens = nyse_session_open(day)
    closes = nyse_session_close(day)
    return opens is not None and closes is not None and opens <= moment < closes


@dataclass(frozen=True, slots=True)
class EveryInterval:
    """Every ``interval``, day and night, whatever the calendar says.

    For a feed whose news does not stop when the market does (Finnhub market
    news, Massive). The slots are ``epoch + k * interval`` on a fixed UTC grid,
    so -- like :class:`EveryWhileOpen` -- the answer does not depend on when the
    question was asked, and a restart lands back on the same grid.
    """

    interval: timedelta

    def __post_init__(self) -> None:
        if self.interval <= timedelta(0):
            raise ValueError(f"interval must be positive, got {self.interval!r}")

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        steps = (moment - _GRID_EPOCH) // self.interval + 1
        return _GRID_EPOCH + self.interval * steps

    def at_or_after(self, moment: datetime) -> datetime:
        """The first slot at or after ``moment`` (``next_run`` is strictly after)."""
        moment = _require_utc(moment)
        # ceil(x) = -floor(-x), in whole intervals: no float anywhere.
        steps = -((_GRID_EPOCH - moment) // self.interval)
        return _GRID_EPOCH + self.interval * steps

    def describe(self) -> str:
        return f"every {self.interval}, day and night"


@dataclass(frozen=True, slots=True)
class TwoRate:
    """Every ``in_session`` while the NYSE session is open, every ``otherwise`` outside it.

    The job's slots are the union of two grids: :class:`EveryWhileOpen`'s
    ``in_session`` grid (anchored at each open, inside ``[open, close)``), and
    :class:`EveryInterval`'s ``otherwise`` grid with every slot that falls
    inside a session removed. So a half-day goes slow at its 13:00 close, not
    at a hardcoded 16:00, and a holiday is slow all day. Past the published
    calendar there is no session to be in, and the slow grid carries on.
    """

    in_session: timedelta
    otherwise: timedelta

    def __post_init__(self) -> None:
        for name, value in (("in_session", self.in_session), ("otherwise", self.otherwise)):
            if value <= timedelta(0):
                raise ValueError(f"{name} must be positive, got {value!r}")

    def _next_out_of_session(self, moment: datetime) -> datetime | None:
        grid = EveryInterval(self.otherwise)
        candidate = grid.next_run(moment)
        # Each pass either answers or jumps past one session's close, and the
        # next slow slot after a close is outside that session; bounded anyway.
        for _ in range(_HORIZON_DAYS * 2):
            if candidate is None or not _in_regular_session(candidate):
                return candidate
            day = candidate.astimezone(NYSE_TZ).date()
            closes = nyse_session_close(day)
            if closes is None:  # pragma: no cover - _in_regular_session saw one
                return candidate
            candidate = grid.at_or_after(closes)
        return None

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        fast = EveryWhileOpen(self.in_session).next_run(moment)
        slow = self._next_out_of_session(moment)
        candidates = [slot for slot in (fast, slow) if slot is not None]
        return min(candidates) if candidates else None

    def describe(self) -> str:
        return (
            f"every {self.in_session} while the NYSE session is open, "
            f"every {self.otherwise} otherwise"
        )


@dataclass(frozen=True, slots=True, eq=False)
class WatchTierCadence:
    """Decision 21's watch tier: one request every ``watch_interval(W, after)``.

    ``universe_size`` is read on every question, because W changes whenever
    the universe does -- a manual add, a position opened. It is the size the
    poller saw on its latest call; ``0`` (nothing polled yet, or an empty
    universe) is taken as 1, so the job is asked again after a whole cycle
    rather than never. The window and its two rates are
    :func:`~corollary.data.news.pollers.watch_interval`'s, which reads the
    calendar's close -- never hardcoded hours.

    Not a grid: each slot is the previous one plus the interval at that
    instant, so a cycle's pace follows W as it changes.
    """

    universe_size: Callable[[], int]

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        size = max(self.universe_size(), 1)
        return moment + watch_interval(size, moment)

    def describe(self) -> str:
        return (
            "one watch-tier symbol every 15 min / W in the watch window "
            "(06:00 ET to the calendar's close + 1h), every 1 h / W otherwise"
        )


#: How often an unconfigured social job (no StockTwits provider) wakes to
#: say so. Not in the spec: the shipped lifespan always has a provider, and
#: an app built without one has no walk to pace.
SOCIAL_UNCONFIGURED_INTERVAL: Final = timedelta(hours=1)


class SocialPace(Protocol):
    """What :class:`SocialCadence` asks the job's state; a :class:`SocialWalker` in production."""

    def configured(self) -> bool: ...

    def resume_at(self) -> datetime | None: ...

    def behind(self) -> bool: ...

    def walks_past(self, instant: datetime) -> bool: ...


def _social_stretch_start(moment: datetime, calendar: SessionCalendar) -> datetime | None:
    """The 90% instant of the overnight ``moment`` is in, or ``None`` in a session (S5)."""
    day = overnight_in_progress(moment, calendar)
    if day is None:
        return None
    window = overnight_window(day, calendar)
    span = window.end - window.start
    # ceil(span * 90 / 100) in whole microseconds: in_provisional_stretch is inclusive.
    return window.start - (-(span * 90) // 100)


@dataclass(frozen=True, slots=True, eq=False)
class SocialCadence:
    """S5's two paces for ``social_attention``, plus S5's refusal pause, as one schedule.

    Like :class:`WatchTierCadence`, not a grid: each answer asks the job's
    state (:class:`SocialPace`) and the calendar.

    * A refusal's resume instant, while it is in the future (U5 serves it as
      ``refusedUntil``): the job is not woken slot by slot to skip.
    * ``after + 20 s`` while any walk is behind, inside a session, from 90% of
      the overnight window (07:45 ET after a weekday), and after a close until
      every walk has passed it -- that close is the calendar's (13:00 ET on a
      half-day), never a literal.
    * ``after + 60 s`` otherwise, but never past the next 90% instant, so the
      stretch starts on time (07:44 asks again at 07:45, not 07:45:44).
    * Hourly with no provider: there is nothing to pace.
    """

    state: SocialPace
    calendar: SessionCalendar = SOCIAL_CALENDAR

    def _fast(self, moment: datetime) -> bool:
        if session_in_progress(moment, self.calendar) is not None:
            return True
        day = overnight_in_progress(moment, self.calendar)
        if day is not None and in_provisional_stretch(overnight_window(day, self.calendar), moment):
            return True
        close = close_at_or_before(moment, self.calendar)
        return close is not None and not self.state.walks_past(close)

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        resume = self.state.resume_at()
        if resume is not None and resume > moment:
            return resume
        if not self.state.configured():
            return moment + SOCIAL_UNCONFIGURED_INTERVAL
        if self.state.behind() or self._fast(moment):
            return moment + SOCIAL_REQUEST_INTERVAL
        slow = moment + SOCIAL_IDLE_INTERVAL
        stretch = _social_stretch_start(moment, self.calendar)
        if stretch is not None and moment < stretch < slow:
            return stretch
        return slow

    def describe(self) -> str:
        return (
            f"every {SOCIAL_REQUEST_INTERVAL} while a social walk is behind or from 90% of "
            "the overnight window until every walk has passed the calendar's close, every "
            f"{SOCIAL_IDLE_INTERVAL} otherwise; a StockTwits refusal pauses to its resume time"
        )


class ReleaseAttemptPlan:
    """The release instants :class:`EconFirstPrintCadence` wakes for. Mutable, loop-only.

    Replaced by the ``econ_first_prints`` body after every run with
    :attr:`~corollary.data.econ_first_prints.FirstPrintsRun.pending` -- the
    unfilled stored releases whose release day still has a slot -- and read
    by the schedule on the same event loop. The body's start-up catch-up runs
    before the schedule is first asked, so the plan is populated by then.

    **Added to by the dates refresh, which says so** (handoff item D, closing
    U6e audit L2). ``calendar_releases`` shares the plan and passes the
    release instants it stores to :meth:`add`; a new one sets :attr:`changed`, which
    the job's own task races against its sleep (``ScheduledJob.replan``) and
    answers by re-asking the schedule. So a row stored after the job's last
    run is woken for on its own release-day grid, not at the next 10:00
    catch-up. :meth:`replace` -- the job's own run -- does not set it: the
    loop asks the schedule afresh after every run anyway.

    **An addition during a run survives that run's** :meth:`replace`. The
    body calls :meth:`begin` before it reads the table, and ``replace`` keeps
    every instant :meth:`add` brought since. Both jobs fire at 10:00 ET, so
    the refresh storing a release while the first-prints run is between its
    read and its ``replace`` is the ordinary case, not a corner: without
    this the run's snapshot, taken before the store, would erase the
    addition, and the loop would clear the flag and plan without it.

    An instant added for a release that is already filled, or withdrawn by
    the refresh, costs at most one wake that makes no request: the body
    decides per release, from the stored rows, and its next run replaces
    the plan without it.
    """

    def __init__(self) -> None:
        self._pending: tuple[datetime, ...] = ()
        #: Set by :meth:`add` when the plan gains an instant. Cleared by the
        #: job's task each time it asks the schedule.
        self.changed = asyncio.Event()
        #: What :meth:`add` brought since :meth:`begin`; ``None`` outside a run.
        self._added_in_run: set[datetime] | None = None

    @property
    def pending(self) -> tuple[datetime, ...]:
        return self._pending

    def begin(self) -> None:
        """A run is about to read the table: its :meth:`replace` keeps what :meth:`add` brings."""
        self._added_in_run = set()

    def replace(self, pending: Iterable[datetime]) -> None:
        """The run's own answer, plus every instant :meth:`add` brought since :meth:`begin`."""
        kept = self._added_in_run or set()
        self._added_in_run = None
        self._pending = tuple(sorted({*(_require_utc(moment) for moment in pending), *kept}))

    def add(self, instants: Iterable[datetime]) -> None:
        """Merge ``instants`` in; set :attr:`changed` if any was not already planned."""
        incoming = {_require_utc(moment) for moment in instants}
        if self._added_in_run is not None:
            self._added_in_run |= incoming
        planned = frozenset(self._pending)
        merged = planned | incoming
        if merged != planned:
            self._pending = tuple(sorted(merged))
            self.changed.set()


@dataclass(frozen=True, slots=True, eq=False)
class EconFirstPrintCadence:
    """R8's two clocks for ``econ_first_prints``, as one schedule.

    The next slot is the earliest of:

    * the daily catch-up, :data:`~corollary.data.econ_first_prints.CATCH_UP_AT`
      (10:00 ET) on the days
      :func:`~corollary.data.econ_first_prints.catch_up_day` allows -- NYSE
      trading days, half-days included, from the calendar;
    * each pending release's next release-day slot: its release time + 10
      minutes, then every 30 minutes until 18:00 ET (``next_release_day_slot``),
      so a 09:15 release is first tried at 09:25, not on another release's grid.

    Like :class:`WatchTierCadence`, not a fixed grid: the pending releases are
    read from :attr:`plan` on every question. A slot only wakes the body; the
    body decides per release, from the stored attempts, whether that release
    is due (``econ_first_prints.is_due``), so a wake for another release's
    slot costs no request.
    """

    plan: ReleaseAttemptPlan

    def next_run(self, after: datetime) -> datetime | None:
        moment = _require_utc(after)
        candidates = [AtTime(ECON_CATCH_UP_AT, catch_up_day).next_run(moment)]
        candidates.extend(next_release_day_slot(at, moment) for at in self.plan.pending)
        found = [slot for slot in candidates if slot is not None]
        return min(found) if found else None

    def describe(self) -> str:
        return (
            f"each release at its ET time + {ECON_ATTEMPT_DELAY}, then every "
            f"{ECON_ATTEMPT_EVERY} until {ECON_RELEASE_DAY_UNTIL.isoformat(timespec='minutes')} "
            f"ET; and at {ECON_CATCH_UP_AT.isoformat(timespec='minutes')} ET on trading days"
        )


# --------------------------------------------------------------------------
# Jobs and their status
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class JobSkipped:
    """What a body returns when it completed without fault and fetched nothing.

    Recorded as a skip with ``reason`` -- never as a success. See the module
    docstring's *A run that fetched nothing is skipped*.

    ``fresh_as_of`` is set only by a calendar catch-up that did not fetch
    because the stored rows were already fresh: the newest row's write
    instant, UTC. That is a different state from a skip for want of a key,
    and a reader says "up to date as of" from it rather than quoting
    ``reason`` (whose instant is UTC text, for the log).
    """

    reason: str
    fresh_as_of: datetime | None = None
    #: A routine no-op the job's own schedule is built to repeat -- put/call's
    #: retry slots after the session's row is written, ~28 an evening, or
    #: after an outcome already logged for that session, or a skip the body
    #: has itself logged at INFO with its rule. Still recorded as a
    #: skip; logged at DEBUG rather than INFO, so the evening does not fill
    #: ``logs/app.log``. **Never** for a rule 8 outcome's first record: a skip
    #: that is a rejection, a gap or a missing input is said at INFO or above
    #: at least once; only its repeats may be quiet.
    quiet: bool = False


#: A job body: ``None`` for work done, :class:`JobSkipped` for nothing to do,
#: an exception for a failure.
JobBody = Callable[[], Awaitable[JobSkipped | None]]


class CatchUpGate:
    """Whether a start-up catch-up another job waits on has settled (owner decision Q25).

    An :class:`asyncio.Event` behind corollary code, with the event's own
    ``set`` / ``clear`` / ``is_set``: :class:`ContextServices` may hold only
    objects from ``corollary`` (or builtins), because the rule-9 isolation
    scan import-checks every field's module, and a stdlib object is code that
    scan cannot see into. **Created set** -- "nothing is pending" -- until a
    started scheduler clears it (:attr:`ScheduledJob.catch_up_settled`).
    Nothing awaits it: readers ask :meth:`is_set`, so it never parks a job.
    """

    def __init__(self) -> None:
        self._settled = asyncio.Event()
        self._settled.set()

    def is_set(self) -> bool:
        """Whether the catch-up has settled, or none is wired."""
        return self._settled.is_set()

    def set(self) -> None:
        """The catch-up has settled: ran, skipped, deferred and ran, failed or was cancelled."""
        self._settled.set()

    def clear(self) -> None:
        """A started scheduler holds the catch-up and has not run it yet."""
        self._settled.clear()


@dataclass(frozen=True, slots=True)
class ScheduledJob:
    """One job: a name, when it runs, what it runs, and why it matters.

    ``rule`` is the sentence a failure log leads with -- what this job feeds
    and what goes stale when it fails -- and ``inputs`` the static facts that
    identify its call (host, endpoint, series). Neither may carry a secret:
    both are logged verbatim.
    """

    name: str
    schedule: Schedule
    run: JobBody
    rule: str
    inputs: Mapping[str, str] = field(default_factory=dict)
    #: Run once when the scheduler starts, before the first slot, with the
    #: same failure handling as :attr:`run`. It must decide from the rows it
    #: finds whether anything is missing, and do nothing when not -- see the
    #: module docstring's *Clocks*. The one exception is the watch tier's,
    #: which always makes one request: its cadence cannot be known until it
    #: has (see ``_news_watch_tier_catch_up``).
    catch_up: JobBody | None = None
    #: What the job's **own task** runs when woken early through a
    #: :class:`JobWake`, between slots. ``None`` -- every job but the two
    #: ticker-scoped calendar jobs -- means the job cannot be woken. A woken
    #: body must ask about no more than the wake is for (the calendar's asks
    #: about the Cash-only tickers), because it runs outside the slot its full
    #: body is budgeted for. See :meth:`Scheduler.waker`.
    woken: JobBody | None = None
    #: An event another job waits on until this job's :attr:`catch_up` has
    #: settled -- the sentiment audit's, which the tradeability job's verdict
    #: backfill waits on (owner decision Q25, re-audit finding 1). The
    #: scheduler **clears** it in :meth:`Scheduler.start`, before any job's
    #: task exists, and the catch-up body sets it when it returns, raises or
    #: is cancelled. So it reads "pending" only while a started scheduler
    #: holds this job: a job set built but never started, or a scheduler
    #: without this job, leaves it as created -- set -- and blocks nobody.
    #: ``None`` for every other job.
    catch_up_settled: CatchUpGate | None = None
    #: Seconds :meth:`Scheduler.aclose` waits for this job's task after its
    #: first cancel before cancelling it again (:func:`await_cancelled_audit`).
    #: Only the ``sentiment_audit`` job sets it, to :data:`AUDIT_SHUTDOWN_GRACE`
    #: -- owner decision Q26, option (iii). ``None`` -- every other job --
    #: is cancelled once and awaited with no bound, as before Q26.
    shutdown_grace: float | None = None
    #: Set when :attr:`schedule`'s answer may have moved **earlier** while
    #: the job sleeps -- ``econ_first_prints``'s plan gaining a release the
    #: dates refresh stored (handoff item D). The job's own task races it
    #: against its sleep, as it races a wake, and answers by asking the
    #: schedule again: an earlier slot replaces the one it was sleeping
    #: toward, a later or equal one changes nothing, and nothing runs early.
    #: The task clears it each time it asks the schedule. ``None`` for every
    #: other job.
    replan: asyncio.Event | None = None
    #: Called once, on the job's own task, when the scheduler cancels it --
    #: asleep between slots or inside a run alike -- before the cancellation
    #: propagates. Synchronous and quick; whatever it raises is logged and
    #: swallowed, so it cannot keep the cancellation from finishing. Only
    #: ``social_attention`` sets it: its stopped-while-behind summary (step
    #: 9, S13). ``None`` for every other job.
    on_cancel: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class JobStatus:
    """A snapshot of one job's record. All instants UTC; ``None`` is "never"."""

    name: str
    rule: str
    schedule: str
    #: The job definition's own schedule -- what a reader measures "how many
    #: runs should have happened since" against, never a re-typed interval.
    cadence: Schedule
    #: ``None`` before the job's loop first asks its schedule, and for good
    #: once :attr:`stopped`.
    next_run: datetime | None
    last_started: datetime | None
    last_success: datetime | None
    last_failure: datetime | None
    last_error_type: str | None
    #: Runs that did their work. A skip is not counted here.
    runs: int
    failures: int
    #: Runs (and catch-ups) that completed without fault and fetched nothing.
    skips: int = 0
    last_skipped: datetime | None = None
    last_skip_reason: str | None = None
    #: :attr:`JobSkipped.fresh_as_of` of the newest skip; ``None`` for a
    #: skip that was not "already fresh at start".
    last_skip_fresh_as_of: datetime | None = None
    #: When the run that set :attr:`last_success` *started*, recorded at the
    #: moment it succeeded. Not :attr:`last_started`, which every later run
    #: overwrites as it begins: a calendar fetch takes "today" at its start,
    #: so this -- and only this -- dates what that success asked about.
    last_success_started: datetime | None = None
    #: The job's task has ended and the job will not run again in this
    #: process: it died (``context_job_task_died``) or its calendar ran out
    #: (``context_job_unscheduled``). ``next_run`` is then ``None``.
    stopped: bool = False
    #: Woken runs started (:meth:`Scheduler.waker`), whatever their outcome --
    #: skips included; a wake refused by the cap is not a run and is not
    #: counted.
    #: A woken run's **success or skip** sets none of the fields above: it
    #: asked about a subset of what the scheduled run does, so it must not
    #: date the job's coverage (``last_success_started``, which the calendar
    #: panel's ``fetched_on`` reads) or replace its last outcome. Its
    #: **failure** is a failure, recorded above and logged ``phase="woken"``.
    woken_runs: int = 0
    #: When the latest woken run **that did not skip** started, UTC -- the
    #: clock :data:`WOKEN_RUN_MIN_INTERVAL` is measured from. A success or a
    #: failure sets it; a :class:`JobSkipped` does not, because every woken
    #: body skips before its first request, and charging the cap for no
    #: request would refuse the next legitimate wake for an hour (unit 2b
    #: audit). ``None`` while every woken run so far has skipped.
    last_woken: datetime | None = None
    #: The phase of the run behind :attr:`last_failure`: ``"scheduled"``,
    #: ``"catch_up"`` or ``"woken"``; ``None`` before any failure. A woken
    #: failure is a failure -- :attr:`failing` reads it like any other -- and
    #: this is what lets a reader say *which* run failed rather than blame
    #: the sweep for an early Cash run's fault (unit 2b audit).
    last_failure_phase: str | None = None
    #: The newest failure of a **full** run -- scheduled or catch-up, never
    #: woken. A woken failure overwrites :attr:`last_failure` and leaves this
    #: alone, so "the last sweep succeeded and only the early run failed"
    #: (``last_success`` later than this) stays distinguishable from "both
    #: failed".
    last_full_failure: datetime | None = None

    @property
    def failing(self) -> bool:
        """The most recent completed run failed.

        What a page reads to say *stale since* -- against
        :attr:`last_success`, the last time its data was known good.
        """
        if self.last_failure is None:
            return False
        return self.last_success is None or self.last_failure > self.last_success


@dataclass(slots=True)
class _JobRecord:
    """The mutable record behind :class:`JobStatus`. Private to the scheduler."""

    next_run: datetime | None = None
    last_started: datetime | None = None
    last_success: datetime | None = None
    last_failure: datetime | None = None
    last_error_type: str | None = None
    runs: int = 0
    failures: int = 0
    skips: int = 0
    last_skipped: datetime | None = None
    last_skip_reason: str | None = None
    last_skip_fresh_as_of: datetime | None = None
    last_success_started: datetime | None = None
    stopped: bool = False
    woken_runs: int = 0
    last_woken: datetime | None = None
    last_failure_phase: str | None = None
    last_full_failure: datetime | None = None


@dataclass(frozen=True, slots=True, eq=False)
class JobWake:
    """A capability to wake a fixed set of jobs early -- and nothing else.

    Built by :meth:`Scheduler.waker` and handed to the one caller that needs
    it (the lifespan's Cash positions refresher), it holds each named job's
    wake event and **not** the :class:`Scheduler`: whatever holds one can ask
    those jobs to run their ``woken`` body once, on their own task, and can
    neither start a second run, nor stop, reschedule or read a job, nor wake
    a job it was not bound to.

    Calling it only sets events: no await, no I/O, never raises. Coalescing
    and the hourly cap are the job task's, so a caller that wakes too often
    costs a log line, never a request.
    """

    _events: tuple[tuple[str, asyncio.Event], ...]

    @property
    def jobs(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self._events)

    def __call__(self) -> tuple[str, ...]:
        """Wake every bound job. Returns the names woken."""
        for _, event in self._events:
            event.set()
        return self.jobs


# --------------------------------------------------------------------------
# Shutdown's bound on the sentiment audit (owner decision Q26)
# --------------------------------------------------------------------------

#: How long shutdown waits for a cancelled sentiment audit -- the
#: ``sentiment_audit`` job's task, or a manual run's -- before it cancels it a
#: second time (owner decision Q26, option iii). On the first cancel the
#: runner waits for its worker thread to finish the step in flight and then
#: records the run ``failed``. Every such step is one SQLite transaction
#: (vendor requests are awaited on the loop and stop at once), and a
#: contended lock fails after ``SQLITE_BUSY_TIMEOUT_MS`` (5 s), so a step
#: plus its failure write takes about 10 s at the worst that is not a fault.
#: 20 s is twice that. It also fits the unattended runners: they kill the
#: server ``STOP_GRACE`` (60 s) after asking it to stop, and the rest of the
#: lifespan's shutdown after this wait is bounded at about 15 s -- the
#: context-session drain (:data:`CONTEXT_SESSIONS_DRAIN_TIMEOUT`, 10 s) and
#: the Discord sink's grace (``DISCORD_SHUTDOWN_GRACE_SECONDS``, 5 s) -- which
#: leaves about 25 s of margin. At most one audit holds the run lock, so
#: shutdown spends this wait once, not once for the job and again for a
#: manual run.
AUDIT_SHUTDOWN_GRACE: Final = 20.0


async def await_cancelled_audit(
    task: "asyncio.Task[object]", *, job: str, grace: float | None = None
) -> None:
    """Wait for a sentiment audit task its caller has cancelled once (Q26).

    Waits up to ``grace`` (default :data:`AUDIT_SHUTDOWN_GRACE`). If the
    task is still running then -- its worker thread is still inside a step
    -- this logs the rule, the job, how long it waited and the timestamp
    with a correlation id, and cancels the task a second time with that id
    as the message. The runner's ``_on_worker`` honours a second cancel at
    once: it stops waiting for the thread and writes nothing more, so the
    run's row stays ``running`` until a later run closes it past
    ``ABANDONED_RUN_AFTER`` -- or, if the abandoned step was the close and
    still commits, ends ``succeeded`` (the runner's ``_log_abandoned``). The
    thread itself runs on until its step ends.

    Then waits for the task to end, with no further bound. Usually that is
    one task step. **But** if the held step ended just before the grace ran
    out, the run is already recording its failure, and the second cancel
    lands in that write's wait (the runner's ``_record_failure``), which
    treats it as a first and waits for its thread. Then the row is closed
    ``failed`` by the runner's own write, and this waits for that one write:
    a single UPDATE, bounded in practice by the SQLite busy timeout
    (``SQLITE_BUSY_TIMEOUT_MS``, 5 s), not by the grace. No third cancel is
    sent -- the owner's ruling on the Q26 audit (L1). Never raises the
    task's own outcome. A cancellation of this coroutine cancels the task
    too, as ``asyncio.gather`` would, and propagates.

    Used for the ``sentiment_audit`` job (:meth:`Scheduler.aclose`, through
    :attr:`ScheduledJob.shutdown_grace`) and for the lifespan's manual run.
    It is **not** for any other job: the owner chose (iii), bounding only
    these two, over (ii), bounding every job.
    """
    bound = AUDIT_SHUTDOWN_GRACE if grace is None else grace
    loop = asyncio.get_running_loop()
    began = loop.time()
    try:
        await asyncio.wait({task}, timeout=bound)
    except asyncio.CancelledError:
        task.cancel()
        raise
    if not task.done():
        correlation_id = str(uuid.uuid4())
        waited = loop.time() - began
        logger.error(
            "a sentiment audit was still running %.1f s after shutdown cancelled it; "
            "cancelling it again, so it stops waiting for its worker thread -- unless "
            "it is already recording its failure, which is then waited for",
            waited,
            extra={
                "event": "sentiment_audit_shutdown_grace_expired",
                "rule": (
                    "owner decision Q26: shutdown waits at most AUDIT_SHUTDOWN_GRACE "
                    "for a cancelled sentiment audit, then cancels it again. If that "
                    "lands in a step's wait, the run is abandoned and its row is left "
                    "as the step leaves it, running until a later run closes it past "
                    "ABANDONED_RUN_AFTER (sentiment_audit_run_abandoned). If it lands "
                    "in the run's own failure write, the row is closed failed by that "
                    "write and shutdown waits for it, bounded in practice by the SQLite "
                    "busy timeout"
                ),
                "job": job,
                "grace_seconds": bound,
                "waited_seconds": round(waited, 3),
                "at": _utc_now().isoformat(),
                "correlation_id": correlation_id,
            },
        )
        task.cancel(shutdown_cancel_message(correlation_id))
    await asyncio.gather(task, return_exceptions=True)


# --------------------------------------------------------------------------
# The scheduler
# --------------------------------------------------------------------------


class Scheduler:
    """Runs each :class:`ScheduledJob` on its own asyncio task.

    One task per job, so a slow or hung job delays nobody else. Not handed
    the engine runtime -- see the module docstring -- and nothing it does can
    halt, resume or feed rule 9's switch.

    ``secrets`` is called on every failure for the values to redact from the
    logged exception text; the app passes the same callable its error
    envelope uses, so a key added to a reloaded process is redacted at once.
    ``clock`` and ``sleep`` are injected so tests run a week of calendar in
    milliseconds.
    """

    def __init__(
        self,
        jobs: Iterable[ScheduledJob],
        *,
        secrets: Callable[[], Sequence[str]],
        clock: UtcClock = _utc_now,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        self._jobs: tuple[ScheduledJob, ...] = tuple(jobs)
        names = [job.name for job in self._jobs]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"two jobs cannot share a name: {duplicates}")
        self._secrets = secrets
        self._clock = clock
        self._sleep = sleep
        self._records: dict[str, _JobRecord] = {job.name: _JobRecord() for job in self._jobs}
        self._tasks: list[asyncio.Task[None]] = []
        self._warm_task: asyncio.Task[None] | None = None
        self._calendar_ready = asyncio.Event()
        #: One wake event per wakeable job, set through a :class:`JobWake`
        #: and waited on only by that job's own task.
        self._wakes: dict[str, asyncio.Event] = {
            job.name: asyncio.Event() for job in self._jobs if job.woken is not None
        }

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        """Put every job on its own task. Idempotent; needs a running loop.

        Also starts the one calendar build, on a worker thread. Every job
        task waits for it before asking its schedule anything, so the build
        runs once and never on the loop -- see the module docstring.
        """
        if self._warm_task is not None:
            return
        loop = asyncio.get_running_loop()
        # Before any task exists, so no job can read a gate as settled
        # ahead of the catch-up it stands for (see ScheduledJob.catch_up_settled).
        for job in self._jobs:
            if job.catch_up is not None and job.catch_up_settled is not None:
                job.catch_up_settled.clear()
        self._warm_task = loop.create_task(
            self._warm_calendar(), name="context-scheduler:calendar"
        )
        self._tasks = [
            loop.create_task(self._run_job(job), name=f"context-job:{job.name}")
            for job in self._jobs
        ]
        for task in self._tasks:
            task.add_done_callback(self._task_ended)
        logger.info(
            "context scheduler started",
            extra={
                "event": "context_scheduler_started",
                "jobs": [job.name for job in self._jobs],
                "at": self._now().isoformat(),
            },
        )

    async def ready(self) -> None:
        """Wait until the calendar build :meth:`start` began has finished.

        Finished, not succeeded: a failed build is logged, and the failure
        resurfaces per job on its first schedule lookup. Call after
        :meth:`start`; before it, this waits for a build nobody began.
        """
        await self._calendar_ready.wait()

    async def aclose(self) -> None:
        """Cancel every task and wait for it. Safe to call more than once. Never raises.

        The lifespan calls this **first** in its shutdown, ahead of the socket
        supervisor, the runtime and the Discord sink. An exception out of
        here would skip all of those, and queued rule 9 alerts would get no
        grace period and no ``dropped`` row -- so a task that died with an
        exception is suppressed here. It is not silent: :meth:`_task_ended`
        logged it at the moment it died. A cancellation of ``aclose`` itself
        still propagates.

        Every task is cancelled once and awaited with no bound, **except** a
        job with a :attr:`ScheduledJob.shutdown_grace` -- only the
        ``sentiment_audit`` job (owner decision Q26, option iii). Its task
        is cancelled a second time if it is still running that long after
        the first (:func:`await_cancelled_audit`), so its worker thread's
        step cannot hold the rest of shutdown.
        """
        # start() made one task per job, in job order.
        jobs = dict(zip(self._tasks, self._jobs))
        tasks = list(self._tasks)
        if self._warm_task is not None:
            tasks.append(self._warm_task)
        self._tasks, self._warm_task = [], None
        for task in tasks:
            task.cancel()
        waits: list[Awaitable[object]] = []
        for task in tasks:
            job = jobs.get(task)
            if job is not None and job.shutdown_grace is not None:
                waits.append(
                    await_cancelled_audit(task, job=job.name, grace=job.shutdown_grace)
                )
            else:
                waits.append(task)
        # return_exceptions: every outcome -- cancelled, died, returned --
        # comes back as a value rather than being raised here.
        await asyncio.gather(*waits, return_exceptions=True)

    def _task_ended(self, task: "asyncio.Task[None]") -> None:
        """Say so, at once, when a job's task ends in anything but a cancellation.

        ``_run_job`` catches every job failure, so this is the scheduler's
        own machinery failing (a broken clock or sleeper). The job will not
        run again in this process, and a page reading *stale* with nothing in
        the log to say why is the silence rule 8 forbids.
        """
        try:
            if task.cancelled():
                return
            exc = task.exception()
            if exc is None:
                return  # ran out of calendar; context_job_unscheduled said so
            # A page reading this job's status must see that it will not run
            # again, not the slot it was sleeping toward when it died.
            record = self._records.get(task.get_name().removeprefix("context-job:"))
            if record is not None:
                record.next_run = None
                record.stopped = True
            logger.error(
                "a context job's task died; that job will not run again until "
                "the process restarts. The engine is not halted",
                extra={
                    "event": "context_job_task_died",
                    "job": task.get_name().removeprefix("context-job:"),
                    "error_type": type(exc).__name__,
                    "detail": _describe_exception(exc, self._safe_secrets()),
                    "at": _utc_now().isoformat(),
                },
            )
        except Exception:  # pragma: no cover - a done callback must not raise
            logger.exception(
                "could not record a context job task's death",
                extra={"event": "context_job_task_died"},
            )

    def waker(self, names: Iterable[str]) -> JobWake:
        """A :class:`JobWake` bound to those of ``names`` that can be woken.

        A name that is not a job here, or names a job with no ``woken`` body,
        is left out and said at WARNING (``context_job_wake_unbound``): a
        test's scheduler may run neither calendar job, and a lifespan that
        refused to start for want of one would be worse than a wake that does
        nothing. Callable before :meth:`start`; a wake set early is served
        once the job's task reaches its first sleep.
        """
        wanted = list(dict.fromkeys(names))
        bound = tuple((name, self._wakes[name]) for name in wanted if name in self._wakes)
        unbound = [name for name in wanted if name not in self._wakes]
        if unbound:
            logger.warning(
                "some jobs asked to be woken cannot be; a wake leaves them to "
                "their next slot",
                extra={"event": "context_job_wake_unbound", "jobs": unbound},
            )
        return JobWake(bound)

    # -- what a route reads ------------------------------------------------

    def status(self) -> dict[str, JobStatus]:
        """Every job's record, as frozen snapshots keyed by job name."""
        return {
            job.name: JobStatus(
                name=job.name,
                rule=job.rule,
                schedule=job.schedule.describe(),
                cadence=job.schedule,
                next_run=record.next_run,
                last_started=record.last_started,
                last_success=record.last_success,
                last_failure=record.last_failure,
                last_error_type=record.last_error_type,
                runs=record.runs,
                failures=record.failures,
                skips=record.skips,
                last_skipped=record.last_skipped,
                last_skip_reason=record.last_skip_reason,
                last_skip_fresh_as_of=record.last_skip_fresh_as_of,
                last_success_started=record.last_success_started,
                stopped=record.stopped,
                woken_runs=record.woken_runs,
                last_woken=record.last_woken,
                last_failure_phase=record.last_failure_phase,
                last_full_failure=record.last_full_failure,
            )
            for job in self._jobs
            for record in (self._records[job.name],)
        }

    # -- the loop ----------------------------------------------------------

    def _now(self) -> datetime:
        return _require_utc(self._clock())

    def _following(self, job: ScheduledJob, due: datetime) -> datetime | None:
        """The first slot after ``due`` that is still in the future.

        Walks the schedule's own grid forward past any slot a long run
        overran, so the job neither bursts to catch up nor drifts off its
        grid by the length of the run.
        """
        now = self._now()
        following = job.schedule.next_run(due)
        for _ in range(_MAX_SLOTS_SKIPPED):
            if following is None or following > now:
                return following
            following = job.schedule.next_run(following)
        return job.schedule.next_run(now)

    async def _sleep_until(self, due: datetime) -> None:
        while True:
            remaining = (due - self._now()).total_seconds()
            if remaining <= 0:
                return
            await self._sleep(min(remaining, _MAX_SLEEP_SECONDS))

    async def _sleep_until_due_or_signalled(
        self, due: datetime, signals: Sequence[asyncio.Event]
    ) -> asyncio.Event | None:
        """Sleep until ``due`` or a signal: the first signal found set, ``None`` for due.

        The signals are a job's wake and its replan, in that order.
        **Due wins a tie**: a slot that has arrived runs as scheduled even if
        a signal is also pending, and that run clears the wake. Each step
        races one injected sleep against the events and cancels the losers,
        so the job stays on its one task and a signal can only shorten a
        sleep. A sleeper that raises still ends the task, as
        :meth:`_sleep_until`'s would.
        """
        while True:
            remaining = (due - self._now()).total_seconds()
            if remaining <= 0:
                return None
            for signal in signals:
                if signal.is_set():
                    return signal
            sleeper = asyncio.ensure_future(self._sleep(min(remaining, _MAX_SLEEP_SECONDS)))
            waiters = [asyncio.ensure_future(signal.wait()) for signal in signals]
            try:
                await asyncio.wait({sleeper, *waiters}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for pending in (sleeper, *waiters):
                    if not pending.done():
                        pending.cancel()
                await asyncio.gather(sleeper, *waiters, return_exceptions=True)
            if not sleeper.cancelled():
                sleeper.result()  # re-raise a broken sleeper's exception

    def _replanned(self, job: ScheduledJob, upcoming: datetime) -> datetime:
        """``upcoming``, or the schedule's fresh answer if that is **earlier**.

        Asked on the job's own task when its :attr:`ScheduledJob.replan` is
        set. Never later: the slot already planned stays a slot, so a
        re-plan can only bring a run forward, never skip or delay one. A
        schedule that cannot answer keeps ``upcoming`` and says so -- the
        next scheduled run asks it again in the ordinary way.
        """
        now = self._now()
        try:
            fresh = job.schedule.next_run(now)
        except Exception as exc:
            logger.warning(
                "a context job's schedule could not be re-asked after a change; "
                "it keeps the slot it had",
                extra={
                    "event": "context_job_replan_failed",
                    "job": job.name,
                    "kept": upcoming.isoformat(),
                    "error_type": type(exc).__name__,
                    "detail": _describe_exception(exc, self._safe_secrets()),
                    "at": now.isoformat(),
                },
            )
            return upcoming
        if fresh is None or fresh >= upcoming:
            return upcoming
        logger.info(
            "a context job's schedule changed while it slept; it wakes earlier",
            extra={
                "event": "context_job_replanned",
                "job": job.name,
                "was": upcoming.isoformat(),
                "now_due": fresh.isoformat(),
                "at": now.isoformat(),
            },
        )
        return fresh

    async def _run_woken(self, job: ScheduledJob, record: _JobRecord, wake: asyncio.Event) -> None:
        """One woken run on the job's own task, or a logged refusal under the cap.

        Same failure handling as a scheduled run (:meth:`_record_failure`,
        ``phase="woken"``); a success or a skip is logged and counted in
        :attr:`JobStatus.woken_runs` only -- see there for why. The cap's
        clock, :attr:`JobStatus.last_woken`, is charged by a success or a
        failure and **not** by a skip, which made no request.
        """
        wake.clear()
        body = job.woken
        if body is None:  # pragma: no cover - only wakeable jobs have an event
            return
        started = self._now()
        last = record.last_woken
        if last is not None and started - last < WOKEN_RUN_MIN_INTERVAL:
            logger.info(
                "a context job was woken again within the hour; nothing runs, "
                "and its next slot covers it",
                extra={
                    "event": "context_job_wake_capped",
                    "job": job.name,
                    "last_woken": last.isoformat(),
                    "min_interval_seconds": int(WOKEN_RUN_MIN_INTERVAL.total_seconds()),
                    "at": started.isoformat(),
                },
            )
            return
        record.woken_runs += 1
        try:
            outcome = await body()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # A failure may have spent requests before it raised, so it
            # charges the cap: a failing vendor is not asked again inside
            # the hour.
            record.last_woken = started
            self._record_failure(job, record, exc, scheduled_for=None, phase="woken")
            return
        if isinstance(outcome, JobSkipped):
            # Not charged (unit 2b audit): every woken body skips before its
            # first request, so a skip -- nothing Cash-only, or a session
            # that ended -- must not refuse the next, legitimate wake.
            logger.info(
                "a woken context job had nothing to fetch",
                extra={
                    "event": "context_job_woken_skipped",
                    "job": job.name,
                    "reason": str(outcome.reason),
                    "at": started.isoformat(),
                },
            )
            return
        record.last_woken = started
        logger.info(
            "a woken context job ran; its next slot is unchanged",
            extra={
                "event": "context_job_woken_ran",
                "job": job.name,
                "started_at": started.isoformat(),
                "next_run": None if record.next_run is None else record.next_run.isoformat(),
            },
        )

    async def _warm_calendar(self) -> None:
        """Build the market calendar on a worker thread, once, before any job runs.

        The same move ``engine/sockets.py`` makes, for the same reason: on
        the loop, the build is half a second in which no socket frame is
        read. One build per scheduler however many jobs it has -- each job
        task waits on :attr:`_calendar_ready` rather than triggering its own.
        A failure is logged and otherwise ignored: this is a cache warm, and
        each job's own schedule lookup is where a broken calendar surfaces,
        with the job's name on it.
        """
        try:
            await asyncio.to_thread(_warm_calendar_blocking, self._now())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "the market calendar could not be built ahead of the context "
                "jobs; each job will report it on its own schedule lookup",
                extra={
                    "event": "context_calendar_warm_failed",
                    "error_type": type(exc).__name__,
                    "detail": _describe_exception(exc, self._safe_secrets()),
                },
            )
        finally:
            self._calendar_ready.set()

    def _safe_secrets(self) -> Sequence[str]:
        try:
            return tuple(self._secrets())
        except Exception:
            return ()

    async def _run_job(self, job: ScheduledJob) -> None:
        try:
            await self._run_job_loop(job)
        except asyncio.CancelledError:
            if job.on_cancel is not None:
                try:
                    job.on_cancel()
                except Exception as exc:
                    logger.error(
                        "a context job's cancel hook raised; the job stops regardless",
                        extra={
                            "event": "context_job_cancel_hook_failed",
                            "job": job.name,
                            "error_type": type(exc).__name__,
                        },
                    )
            raise

    async def _run_job_loop(self, job: ScheduledJob) -> None:
        record = self._records[job.name]
        due: datetime | None = None
        await self._calendar_ready.wait()
        # The first slot is asked from the instant *before* the catch-up, so
        # a slot that came due while it ran is run as soon as it ends (once:
        # ``_following`` walks past any further overrun slots) rather than
        # lost without a word. Read only when there is a catch-up, so a job
        # without one asks exactly as before. Every shipped job's body decides
        # from stored rows, so the slot run straight after it is harmless:
        # ``sentiment_audit``'s slot skips only when the catch-up's audit
        # overran it *and* succeeded, or is still live; an overrunning audit
        # that failed covers nothing, so the slot runs its own
        # (``audit_run_covers_slot``, 2026-12-09).
        first_ask: datetime | None = None
        if job.catch_up is not None:
            first_ask = self._now()
            await self._run_catch_up(job, job.catch_up, record)
        while True:
            # Cleared *before* the schedule is asked, never after: a change
            # landing between the two is then either in this answer or still
            # set for the sleep below -- never lost.
            if job.replan is not None:
                job.replan.clear()
            try:
                if due is not None:
                    upcoming = self._following(job, due)
                elif first_ask is not None:
                    upcoming = job.schedule.next_run(first_ask)
                else:
                    upcoming = job.schedule.next_run(self._now())
            except Exception as exc:
                # A schedule that cannot answer (a calendar build that
                # failed, say) is stated and retried, never a dead task.
                self._record_failure(job, record, exc, scheduled_for=None)
                await self._sleep(_MAX_SLEEP_SECONDS)
                due = None
                first_ask = None
                continue
            first_ask = None
            record.next_run = upcoming
            if upcoming is None:
                record.stopped = True
                logger.error(
                    "a context job has no next run; the calendar has nothing "
                    "to say past its published range",
                    extra={
                        "event": "context_job_unscheduled",
                        "job": job.name,
                        "rule": job.rule,
                        "schedule": job.schedule.describe(),
                        "at": self._now().isoformat(),
                    },
                )
                return
            wake = self._wakes.get(job.name)
            signals = tuple(signal for signal in (wake, job.replan) if signal is not None)
            if not signals:
                await self._sleep_until(upcoming)
            else:
                # A woken run happens between slots and never moves the slot:
                # after one, the job sleeps toward the same ``upcoming`` again
                # -- and runs it at once if the woken run overran it. A replan
                # runs nothing: it re-asks the schedule, and may only bring
                # ``upcoming`` forward (``_replanned``).
                while (
                    fired := await self._sleep_until_due_or_signalled(upcoming, signals)
                ) is not None:
                    if wake is not None and fired is wake:
                        await self._run_woken(job, record, wake)
                    else:
                        fired.clear()
                        upcoming = self._replanned(job, upcoming)
                        record.next_run = upcoming
                if wake is not None:
                    # The scheduled run reads the same Cash view a woken run
                    # would, so it serves any wake still pending.
                    wake.clear()
            due = upcoming
            started = self._now()
            record.last_started = started
            try:
                outcome = await job.run()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._record_failure(job, record, exc, scheduled_for=due)
            else:
                if isinstance(outcome, JobSkipped):
                    self._record_skip(job, record, outcome, phase="scheduled")
                    continue
                record.runs += 1
                record.last_success = self._now()
                record.last_success_started = started
                logger.debug(
                    "context job ran",
                    extra={
                        "event": "context_job_ran",
                        "job": job.name,
                        "scheduled_for": due.isoformat(),
                        "finished_at": record.last_success.isoformat(),
                    },
                )

    async def _run_catch_up(
        self,
        job: ScheduledJob,
        catch_up: JobBody,
        record: _JobRecord,
    ) -> None:
        """The job's start-up catch-up, once. A failure is stated, never fatal."""
        started = self._now()
        record.last_started = started
        try:
            outcome = await catch_up()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._record_failure(
                job, record, exc, scheduled_for=None, phase="catch_up"
            )
        else:
            if isinstance(outcome, JobSkipped):
                self._record_skip(job, record, outcome, phase="catch_up")
                return
            record.runs += 1
            record.last_success = self._now()
            record.last_success_started = started
            logger.debug(
                "context job caught up at start",
                extra={
                    "event": "context_job_caught_up",
                    "job": job.name,
                    "finished_at": record.last_success.isoformat(),
                },
            )

    def _record_skip(
        self,
        job: ScheduledJob,
        record: _JobRecord,
        skipped: JobSkipped,
        *,
        phase: str,
    ) -> None:
        """State one skip. **Never raises**, for :meth:`_record_failure`'s reason.

        ``last_success`` and ``runs`` are left alone: nothing was fetched.
        """
        try:
            skipped_at = self._now()
        except Exception:
            skipped_at = _utc_now()
        record.skips += 1
        record.last_skipped = skipped_at
        try:
            reason = str(skipped.reason)
        except Exception:
            reason = "(the skip reason could not be rendered)"
        record.last_skip_reason = reason
        fresh_as_of = getattr(skipped, "fresh_as_of", None)
        record.last_skip_fresh_as_of = fresh_as_of if isinstance(fresh_as_of, datetime) else None
        try:
            log = logger.debug if getattr(skipped, "quiet", False) is True else logger.info
            log(
                "a context job had nothing to fetch; recorded as skipped, not "
                "as a success",
                extra={
                    "event": "context_job_skipped",
                    "job": job.name,
                    "phase": phase,
                    "rule": job.rule,
                    "reason": reason,
                    "skipped_at": skipped_at.isoformat(),
                },
            )
        except Exception:
            pass

    def _record_failure(
        self,
        job: ScheduledJob,
        record: _JobRecord,
        exc: Exception,
        *,
        scheduled_for: datetime | None,
        phase: str = "scheduled",
    ) -> None:
        """State one failure. **Never raises.**

        It runs inside the job's task, and an exception here would end that
        task -- stopping the job for the rest of the process, from inside the
        handler meant to say it failed.
        """
        error_type = type(exc).__name__
        try:
            failed_at = self._now()
        except Exception:
            failed_at = _utc_now()
        record.failures += 1
        record.last_failure = failed_at
        record.last_error_type = error_type
        record.last_failure_phase = phase
        if phase != "woken":
            record.last_full_failure = failed_at
        try:
            logger.error(
                "a context job failed; the engine is not halted and the job runs "
                "again at its next slot",
                extra={
                    "event": "context_job_failed",
                    "job": job.name,
                    "phase": phase,
                    "rule": job.rule,
                    "inputs": dict(job.inputs),
                    "schedule": job.schedule.describe(),
                    "scheduled_for": (
                        None if scheduled_for is None else scheduled_for.isoformat()
                    ),
                    "failed_at": failed_at.isoformat(),
                    "error_type": error_type,
                    "detail": _describe_exception(exc, self._safe_secrets()),
                },
            )
        except Exception:
            # Something in the job's own description (its schedule's
            # ``describe``, its inputs) broke. The fact of the failure is
            # still stated, with nothing in it that could break again.
            logger.error(
                "a context job failed, and its failure could not be fully described",
                extra={
                    "event": "context_job_failed",
                    "job": job.name,
                    "failed_at": failed_at.isoformat(),
                    "error_type": error_type,
                },
            )


# --------------------------------------------------------------------------
# The job set the lifespan runs
# --------------------------------------------------------------------------


class AlpacaContextSource(
    AlpacaNewsSource, AssetSource, TradeabilityInputs, MinuteBarSource, Protocol
):
    """Alpaca as the context jobs use it. ``AlpacaProvider`` satisfies it.

    Benzinga news (``data.``), the day's optionable asset list (``paper-api.``),
    the tradeability inputs (daily bars, the standard-root lookup) and the
    sentiment audit's historical minute bars (``stock_bars``). Market and
    reference data only -- **not** the broker: nothing here reads an account,
    and nothing here can place an order.
    """


class MacroFeeds(HistoricalFeeds, OptionFeeds, Protocol):
    """The two feed names the composite's jobs read. ``AlpacaProvider.feeds`` satisfies it.

    ``stock_historical`` for the price components' bars, ``options`` for
    put/call's chain -- both read off the provider, never the environment.
    """


class MacroPricesSource(PriceBarsSource, OptionChainSource, Protocol):
    """Market data for the composite's price and options components (step 8). ``AlpacaProvider`` satisfies it.

    Daily stock bars and the historical feed they come from
    (:class:`~corollary.data.macro.prices.PriceBarsSource`, which the
    ``composite_prices`` job reads), and the raw option chain snapshots and
    the options feed's name
    (:class:`~corollary.data.macro.put_call.OptionChainSource`, which
    ``composite_put_call`` reads). The market-data provider -- **never the
    broker**: nothing here reads an account or can place an order.
    """

    @property
    def feeds(self) -> MacroFeeds: ...

    async def option_snapshots(
        self,
        underlying: str,
        *,
        expiration_lte: date | None = ...,
        expiration_gte: date | None = ...,
        strike_gte: Decimal | None = ...,
        strike_lte: Decimal | None = ...,
        option_type: OptionType | None = ...,
    ) -> Mapping[str, OptionSnapshot]: ...


class FinnhubNewsSource(CompanyNewsSource, MarketNewsSource, IpoDateSource, Protocol):
    """Finnhub as the context jobs use it. ``FinnhubProvider`` satisfies it.

    Company news (the watch tier), market news (discovery) and ``ipo_date``
    (owner decision Q12, for a partial ADV window) -- one instance, the same
    one the market-cap column reads, so Finnhub's 60/min is counted once.
    """


class FinnhubCalendarSource(Protocol):
    """Finnhub's two calendar reads, as the calendar jobs use them.

    ``FinnhubProvider`` satisfies it -- the same instance as
    :class:`FinnhubNewsSource`, so both draw on the one ``finnhub.io`` bucket.
    A structural type rather than the provider class, because
    ``calendar_finnhub.fetch_ipos`` is annotated with the concrete provider:
    the jobs read over this protocol -- one request per day for earnings
    (``read_earnings_by_day``), one for the IPO window -- then map with
    :func:`earnings_events` / :func:`ipo_events`, so a test passes a fake.
    """

    async def earnings_calendar(self, start: date, end: date) -> Sequence[object]: ...

    async def ipo_calendar(self, start: date, end: date) -> Sequence[object]: ...


#: The open-position underlyings, as the watch universe's position members.
#: A narrow async callable rather than a broker: the API builds it over the
#: paper account's read-only positions and hands only the callable here. A
#: raise is logged by the universe build and leaves positions out of one cycle.
PositionUnderlyingsSource = Callable[[], Awaitable[Iterable[str]]]


async def _no_position_underlyings() -> frozenset[str]:
    """No positions: what :class:`ContextServices` built without a source reads."""
    return frozenset()


class PositionUnderlyings:
    """The last-known open-position underlyings, for the watch universe.

    **In memory, and nothing else.** The holder has a frozen set and the
    instant it was last replaced; it holds no broker, no registry, no
    callable. It lives here rather than in ``corollary.api`` so that the
    object the context jobs are handed a view of is one whose module the
    jobs' import scan may walk (unit 4B2 audit: the jobs used to hold a
    callable that closed over the whole service registry).

    Two readers, one writer. ``GET /api/news/watch`` reads it; the jobs read
    it through :class:`HeldPositionUnderlyings`; the lifespan's
    ``PaperPositionsRefresher`` (``corollary.api.deps``) is the one thing that
    calls :meth:`replace`, from the **paper** account's positions. Empty, with
    :attr:`as_of` ``None``, until the first replace -- stated by the route as
    "never read", not "none held".

    The symbols are kept exactly as they arrived: ``watch_universe`` is the
    one place that normalises them and skips a non-equity deliverable
    (``GME.WS``) with its reason. Single event loop, one assignment per
    replace, so a reader sees the old set or the new one, never half of each.
    """

    def __init__(self) -> None:
        self._symbols: frozenset[str] = frozenset()
        self._as_of: datetime | None = None

    def current(self) -> frozenset[str]:
        return self._symbols

    @property
    def as_of(self) -> datetime | None:
        """When :meth:`replace` last ran (UTC), or ``None`` if it never has."""
        return self._as_of

    def replace(self, symbols: Iterable[str], *, at: datetime) -> None:
        self._symbols = frozenset(symbols)
        self._as_of = _require_utc(at)


@dataclass(frozen=True, slots=True, eq=False)
class HeldPositionUnderlyings:
    """What :attr:`ContextServices.position_underlyings` is in production.

    An async read of a :class:`PositionUnderlyings` holder and **nothing
    more**: it never fetches, so it can never be the thing that reaches an
    account. The broker read that fills the holder is the lifespan's, outside
    everything a context job is built from -- ``tests/engine/test_scheduler.py``
    walks the object graph of the services the real lifespan builds and
    fails if a broker, the registry or the runtime is reachable from it.
    """

    holder: PositionUnderlyings

    async def __call__(self) -> frozenset[str]:
        return self.holder.current()


class CashPositionUnderlyings:
    """The last-known **Cash** position underlyings, and the session they were read under.

    The Cash twin of :class:`PositionUnderlyings`, with one addition that is
    rule 5: every replace is tagged with the
    :class:`~corollary.engine.cash_session.CashSession` it was read under, so a
    read taken under one confirmation can never be served under a later one,
    nor after the session ended. In memory only, like the session itself --
    nothing restores it, and a cold start begins empty.

    One writer, the lifespan's ``CashPositionsRefresher``
    (``corollary.api.deps``), which reads the Cash book only while a session
    is confirmed and calls :meth:`clear` whenever it is not. One reader,
    :class:`HeldCashUnderlyings`. Holds no broker, no registry, no callable.
    """

    def __init__(self) -> None:
        self._symbols: frozenset[str] = frozenset()
        self._as_of: datetime | None = None
        self._session: CashSession | None = None

    def current(self) -> frozenset[str]:
        return self._symbols

    @property
    def as_of(self) -> datetime | None:
        """When :meth:`replace` last ran (UTC), or ``None`` if never, or since a clear."""
        return self._as_of

    @property
    def session(self) -> CashSession | None:
        """The session the current symbols were read under, or ``None``."""
        return self._session

    def replace(
        self, symbols: Iterable[str], *, at: datetime, session: CashSession
    ) -> None:
        frozen = frozenset(symbols)
        as_of = _require_utc(at)
        # One assignment per field, all three together: single event loop, so
        # a reader sees the old read or the new one, never half of each.
        self._symbols, self._as_of, self._session = frozen, as_of, session

    def clear(self) -> None:
        """Forget the last read: no session, or the session it was read under ended."""
        self._symbols, self._as_of, self._session = frozenset(), None, None


@dataclass(frozen=True, slots=True)
class CashUnderlyingsRead:
    """What the calendar may scope to from the Cash book, this run.

    ``symbols`` is empty whenever ``unavailable`` is set. ``unavailable`` is
    ``None`` both when the read is usable and when there is simply no Cash
    session -- "no confirmation" is the ordinary state, not a degradation,
    and is not warned about.
    """

    symbols: frozenset[str]
    unavailable: str | None = None


@dataclass(frozen=True, slots=True, eq=False)
class HeldCashUnderlyings:
    """What :attr:`ContextServices.cash_underlyings` is in production.

    A read of a :class:`CashPositionUnderlyings` holder and the
    :class:`~corollary.engine.cash_session.CashSessionReader`, and **nothing
    more**: it never fetches, so it can never be the thing that reaches the
    Cash account. The broker read that fills the holder is the lifespan's.

    **The session is checked on every read**, so an ended session yields
    nothing at once -- before the refresher's next tick clears the holder.
    A read is served only if it was taken under *the* session now active
    (identity, not equality) and is no older than
    :data:`HELD_POSITIONS_STALE_AFTER`, the bound the paper read is held to.
    """

    holder: CashPositionUnderlyings
    session: CashSessionReader

    def read(self, now: datetime) -> CashUnderlyingsRead:
        current = self.session.current()
        if current is None:
            return CashUnderlyingsRead(symbols=frozenset())
        as_of = self.holder.as_of
        if as_of is None or self.holder.session is not current:
            return CashUnderlyingsRead(
                symbols=frozenset(),
                unavailable=(
                    "the Cash positions have not been read since this Cash "
                    "session was confirmed"
                ),
            )
        age = _require_utc(now) - as_of
        if age > HELD_POSITIONS_STALE_AFTER:
            return CashUnderlyingsRead(
                symbols=frozenset(),
                unavailable=(
                    f"the Cash positions were last read at {as_of.isoformat()}, "
                    f"{age} ago, past the {HELD_POSITIONS_STALE_AFTER} bound"
                ),
            )
        return CashUnderlyingsRead(symbols=self.holder.current())


#: How long shutdown waits for a context job's in-flight database work. A job
#: task cancelled while awaiting ``asyncio.to_thread`` stops waiting; the
#: thread does not stop, and its commit would otherwise land after the
#: lifespan returned.
CONTEXT_SESSIONS_DRAIN_TIMEOUT: Final = 10.0


class _CountedSession(Session):
    """A :class:`Session` that tells its factory when it closes -- once."""

    def __init__(self, bind: Engine, *, on_close: Callable[[], None]) -> None:
        super().__init__(bind)
        self._corollary_on_close: Callable[[], None] | None = on_close

    def close(self) -> None:
        try:
            super().close()
        finally:
            on_close, self._corollary_on_close = self._corollary_on_close, None
            if on_close is not None:
                on_close()


class ContextSessions:
    """The context jobs' session factory, which shutdown can drain.

    ``aclose`` on the scheduler cancels job *tasks*; a task awaiting
    ``asyncio.to_thread`` is cancelled while the worker thread runs on and
    commits. So every session this factory opens is counted until it closes,
    and :meth:`drain` -- called by the lifespan straight after the
    scheduler's ``aclose`` -- first refuses any new session (a thread that
    had not yet opened one fails rather than writing after shutdown) and then
    waits, bounded, for the open ones to close. Every job opens its session
    with ``with``, so closing is not optional.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._condition = threading.Condition()
        self._open = 0
        self._closed = False

    def __call__(self) -> Session:
        with self._condition:
            if self._closed:
                raise RuntimeError(
                    "the context scheduler has shut down; no new database session"
                )
            self._open += 1
        return _CountedSession(self._engine, on_close=self._closed_one)

    def _closed_one(self) -> None:
        with self._condition:
            self._open -= 1
            self._condition.notify_all()

    @property
    def open_sessions(self) -> int:
        with self._condition:
            return self._open

    def _wait_closed(self, timeout: float) -> bool:
        with self._condition:
            self._closed = True
            return self._condition.wait_for(lambda: self._open == 0, timeout=timeout)

    async def drain(self, timeout: float = CONTEXT_SESSIONS_DRAIN_TIMEOUT) -> bool:
        """Refuse new sessions, then wait up to ``timeout`` s for open ones. Never raises.

        ``True`` when every session closed in time. ``False`` is logged --
        the count only, since a session carries no secret but its work
        might -- and shutdown continues: a stuck write is not a reason to
        leave the rule 9 alerts behind it undelivered.
        """
        drained = await asyncio.to_thread(self._wait_closed, timeout)
        if not drained:
            logger.error(
                "context job database work was still running at shutdown",
                extra={
                    "event": "context_sessions_not_drained",
                    "open_sessions": self.open_sessions,
                    "timeout_seconds": timeout,
                },
            )
        return drained



#: The event an adopted NPORT-P/A raises (owner decision 2026-09-30). Routed by
#: ``notification_route`` (migration 0011), which a human may change.
SPDR_SEED_AMENDED: Final = "spdr_seed_amended"

#: How many undelivered notices :class:`ContextNotices` holds before it drops
#: (and logs) the oldest. The only producer today is a weekly job; the bound
#: exists so an app whose deliverer never started cannot grow without limit.
CONTEXT_NOTICE_BACKLOG: Final = 64


@dataclass(frozen=True)
class ContextNotice:
    """One notification a context job asks for: words only.

    No channels (``notification_route`` decides those at emission, never the
    caller) and no sink -- the job hands this to :class:`ContextNotices` and
    is done. ``account`` is ``None``: a context feed belongs to no book.
    """

    event: str
    severity: str
    title: str
    body: str
    at: datetime
    correlation_id: str
    account: str | None = None


class ContextNotices:
    """The context jobs' outbox -- how a job notifies **without** holding the runtime.

    Decision 1 keeps the engine runtime out of :class:`ContextServices`, and
    the one notification path (decision 14) is the runtime's
    ``notify_operator_action``. So a job never calls a notifier: it ``put``s
    a :class:`ContextNotice` here, and the lifespan -- which owns the runtime
    and is not reachable from any job -- drains this and hands each notice
    to that path (``corollary.api.app``). This object holds a deque and a
    lock and nothing else, so the isolation walk finds no broker, registry,
    runtime or supervisor behind it.

    Decision 20: ``put`` **never raises and never blocks** on delivery, so a
    notice can neither delay nor fail the job that asked for it. Thread-safe,
    since a job body may run work in a worker thread.
    """

    def __init__(self, *, limit: int = CONTEXT_NOTICE_BACKLOG) -> None:
        self._limit = limit
        self._pending: collections.deque[ContextNotice] = collections.deque()
        self._lock = threading.Lock()

    def put(self, notice: ContextNotice) -> None:
        dropped: ContextNotice | None = None
        with self._lock:
            if len(self._pending) >= self._limit:
                dropped = self._pending.popleft()
            self._pending.append(notice)
        if dropped is not None:
            logger.error(
                "the context notice outbox is full; the oldest undelivered notice was dropped",
                extra={
                    "event": "context_notice_dropped",
                    "notification_event": dropped.event,
                    "title": dropped.title,
                    "at": dropped.at.isoformat(),
                    "correlation_id": dropped.correlation_id,
                    "limit": self._limit,
                },
            )

    def drain(self) -> list[ContextNotice]:
        """Every pending notice, oldest first, removed from the outbox."""
        with self._lock:
            pending = list(self._pending)
            self._pending.clear()
        return pending

    def __len__(self) -> int:
        with self._lock:
            return len(self._pending)


def spdr_amended_notice(
    session_factory: Callable[[], Session],
    snapshot_id: int,
    adopted: Mapping[str, str],
    at: datetime,
) -> ContextNotice | None:
    """The ``spdr_seed_amended`` notice for an accepted snapshot, from its **stored** rows.

    Decision 20: every value quoted is read back from what was written.
    ``adopted`` (the build's ``etf -> accession``) only selects which funds to
    name, and must agree with the stored rows -- ``None`` if the snapshot is
    missing, not accepted, or any adopted fund's stored accession differs,
    so the notice and the table cannot disagree.
    Names the report date, the filed date, and each amended fund with its
    accession -- public SEC identifiers; nothing here reads the environment,
    so no key or URL can reach the words (rule 6).
    """
    if not adopted:
        return None
    stored = stored_snapshot_amendments(session_factory, snapshot_id, adopted)
    if stored is None or dict(stored.accessions) != dict(adopted):
        return None
    funds = ", ".join(f"{etf} {accession}" for etf, accession in sorted(stored.accessions.items()))
    return ContextNotice(
        event=SPDR_SEED_AMENDED,
        severity="info",
        title="SPDR seed amended",
        body=(
            f"Adopted NPORT-P/A for the {stored.report_date.isoformat()} report date "
            f"(filed through {stored.filed_date.isoformat()}): {funds}. The sector "
            "seed now serves the amended holdings."
        ),
        at=at,
        correlation_id=str(uuid.uuid4()),
    )


@dataclass(frozen=True, slots=True)
class ContextServices:
    """Everything a context job may be built from -- and, by omission, what it may not.

    **No engine runtime, no watchdog, no socket supervisor, no broker.** Rule
    9's switch is fed by the three vendor sockets and nothing else, and a job
    cannot call what it was never given. Adding the runtime here is the change
    the isolation test exists to refuse. The positions the watch universe
    needs arrive as :data:`PositionUnderlyingsSource` -- in production a
    :class:`HeldPositionUnderlyings`, an in-memory read of a holder -- never as
    a broker object, and never as a callable that *could* reach one: the
    lifespan's refresher reads the paper account and writes the holder, and
    is not in here. ``tests/engine/test_scheduler.py`` walks every object
    reachable from the services the real lifespan builds (fields, partials,
    bound methods, closure cells, instance attributes) and fails on a broker,
    the service registry, the runtime or a socket supervisor.

    Every vendor is ``None`` when it is not configured; its jobs then return
    :class:`JobSkipped` with the reason, and the app boots regardless.
    """

    session_factory: Callable[[], Session]
    #: FRED, or ``None`` when ``FRED_API_KEY`` is unset -- the lifespan says so
    #: once at startup, and the FRED job's body then does nothing.
    fred: ObservationSource | None = None
    #: The process's risk-free rate, which the FRED job updates and the
    #: market-data provider reads. A private default is a rate nobody reads.
    rates: RiskFreeRateSource = field(default_factory=RiskFreeRateSource)
    #: The day's asset directory. The lifespan passes ``app.state.asset_directory``
    #: -- **the same object** -- so the news routes read what the
    #: ``asset_directory`` job refreshed. A private default is a directory no
    #: route ever sees.
    assets: AssetDirectoryHolder = field(default_factory=AssetDirectoryHolder)
    #: The one write path into the news tables: its lock is what serialises
    #: every ingest and the prune. ``None`` (a test's services) and
    #: :func:`context_jobs` builds exactly one for its job set. It must hold
    #: :attr:`assets`, or ingest would filter tags against a directory nobody
    #: refreshes -- refused in ``__post_init__``.
    news_store: NewsStore | None = None
    alpaca: AlpacaContextSource | None = None
    #: The market-data provider as the composite's price jobs read it (step 8,
    #: U5): daily bars, the historical feed's name, and option snapshots for
    #: U6. In production the same ``AlpacaProvider`` as :attr:`alpaca`, so the
    #: ``data.`` bucket is counted once -- market data, never the broker. ``None``
    #: without the paper keys; ``composite_prices`` then skips its prices part.
    macro_prices: MacroPricesSource | None = None
    finnhub: FinnhubNewsSource | None = None
    #: Massive, or ``None`` when ``MASSIVE_API_KEY`` is unset.
    massive: MassiveNewsSource | None = None
    #: The Markets page's universe -- the watch universe's ``markets`` members.
    #: Passed in, because this module may not import ``corollary.api``.
    markets: tuple[str, ...] = ()
    #: The curated universe's funds (its ``fund`` flag), which the rules
    #: tier's single-tag rule never lands on (AUDIT3-M1). Passed in, like
    #: :attr:`markets`. Read only when the services build their own news
    #: store; a store passed in brings its own name-book source. Required,
    #: keyword-only, with no default: an empty default would quietly reopen
    #: AUDIT3-M1 for a caller that forgot it -- the reason ``NameBook``
    #: refuses to default it too. ``()`` must be said, not implied.
    funds: tuple[str, ...] = field(kw_only=True)
    position_underlyings: PositionUnderlyingsSource = _no_position_underlyings
    #: The Cash book's underlyings, **for the earnings and dividends calendar
    #: scope only** (cash-session unit 2) -- or ``None``, and the calendar
    #: scopes to the watch universe alone. In production a
    #: :class:`HeldCashUnderlyings`: a holder read gated on the confirmed Cash
    #: session (rule 5), never the Cash broker. Deliberately **not** a member
    #: of the watch universe, so news polling, the name books and the
    #: sentiment audit never see it; see the calendar section's comment.
    cash_underlyings: HeldCashUnderlyings | None = None
    #: The SPDR seed, for the sector leaders. The lifespan passes
    #: ``app.state.spdr_seed_loader`` so the jobs and the watch routes agree.
    #: ``None`` means the accepted N-PORT snapshot in *this* services'
    #: database (:func:`~corollary.data.seeds.nport.load_spdr_seed_from_db`
    #: over :attr:`session_factory`), filled in by ``__post_init__`` -- never
    #: a file in the source tree (unit 4SEC-B2 retired the SSGA CSV).
    seed_loader: Callable[[], SpdrSeed | None] | None = None
    #: SEC EDGAR, for the ``spdr_holdings`` job -- or ``None`` when
    #: ``SEC_USER_AGENT`` is unset (SEC requires a declared User-Agent and
    #: none is invented); the job then skips.
    sec: NportSource | None = None
    #: The market-data provider's CUSIP -> asset lookup (Alpaca's
    #: ``/v2/assets/{cusip}``) -- or ``None``, and the ``spdr_holdings`` job
    #: skips. A reference-data read, never the broker.
    cusips: CusipResolver | None = None
    #: OpenFIGI, for the ``spdr_holdings`` job's ISIN-only lines (spec Q17)
    #: -- or ``None``, and the job passes ``UnavailableIsinResolver``: a
    #: quarter with ISIN-only lines aborts before any CUSIP lookup, stores
    #: nothing, and the job reports a skip (said at INFO), never a refusal.
    #: Optional like SEC; ``OPENFIGI_API_KEY`` unset is still
    #: a provider (keyless), so ``None`` means the app was built without one.
    #: A reference-data lookup, never the broker.
    openfigi: IsinMappingSource | None = None
    #: Where a job puts a notification (:class:`ContextNotices`). The lifespan
    #: passes the one it drains into the runtime's notification path; a
    #: private default is an outbox nobody delivers, which is what a test's
    #: services want.
    notices: ContextNotices = field(default_factory=ContextNotices)
    #: Finnhub's earnings and IPO calendars (step 7), or ``None`` when
    #: ``FINNHUB_API_KEY`` is unset; the two Finnhub calendar jobs then skip.
    finnhub_calendar: FinnhubCalendarSource | None = None
    #: Alpaca corporate actions' cash dividends (step 7) -- the market-data
    #: provider, never the broker -- or ``None`` without the paper keys; the
    #: dividends job then skips.
    dividends: CashDividendSource | None = None
    #: FRED's release calendar (step 7, Q3), or ``None`` when ``FRED_API_KEY``
    #: is unset; the releases job then skips. In production the same
    #: ``FredProvider`` as :attr:`fred`.
    fred_releases: ReleaseDatesSource | None = None
    #: FRED's vintages, for the ``econ_first_prints`` job (spec R8), or
    #: ``None`` when ``FRED_API_KEY`` is unset; the job then skips. In
    #: production the same ``FredProvider`` as :attr:`fred`, so its one
    #: ``api.stlouisfed.org`` limiter meters every FRED request.
    fred_vintages: VintageSource | None = None
    #: Owner decision Q25, re-audit finding 1: whether the sentiment audit's
    #: start-up catch-up has **settled** -- ran, skipped, deferred to the
    #: close and then ran or skipped, failed, or was cancelled. The
    #: tradeability job's verdict backfill stands aside until it is set, so
    #: it can never take the audit's run lock ahead of the catch-up's run.
    #: Created set: only a started scheduler holding the ``sentiment_audit``
    #: job clears it (:attr:`ScheduledJob.catch_up_settled`), so services
    #: with no audit job wired -- a test's, a script's -- never block the
    #: backfill. A :class:`CatchUpGate`; read with ``is_set()`` only.
    audit_catch_up_settled: CatchUpGate = field(default_factory=CatchUpGate)
    #: StockTwits (step 9, S13): the keyless symbol stream the
    #: ``social_attention`` job walks, or ``None`` when the app was built
    #: without it -- a test registry's default -- and the job skips.
    stocktwits: SocialStreamSource | None = None
    #: The symbols StockTwits answered 404 for (S1). The lifespan passes
    #: ``app.state.social_unknown_symbols`` -- **the same object** -- so the
    #: social route reads what the job published.
    social_unknown: SocialUnknownSymbols = field(default_factory=SocialUnknownSymbols)
    #: Finnhub's ``/stock/recommendation`` (step 9, S13), for the
    #: ``analyst_consensus`` job -- or ``None`` when ``FINNHUB_API_KEY`` is
    #: unset, and the job skips. In production the same ``FinnhubProvider`` as
    #: :attr:`finnhub` and :attr:`finnhub_calendar`, so ``finnhub.io``'s
    #: 60/min is counted once.
    finnhub_recommendations: RecommendationSource | None = None
    #: The latest Finnhub 401/403 refusal on ``/stock/recommendation`` (step 9,
    #: U9). The lifespan passes ``app.state.consensus_refusal`` -- **the same
    #: object** -- so the consensus route reads what the job recorded.
    consensus_refusal: ConsensusRefusal = field(default_factory=ConsensusRefusal)

    def __post_init__(self) -> None:
        if self.seed_loader is None:
            object.__setattr__(
                self,
                "seed_loader",
                functools.partial(load_spdr_seed_from_db, self.session_factory),
            )
        if self.news_store is not None and self.news_store.assets is not self.assets:
            raise ValueError(
                "the news store holds a different asset directory from the one "
                "these services refresh; ingest would filter tags against a "
                "directory nobody refreshes"
            )


async def _calendar_probe() -> None:
    """The no-op job. Its whole output is the scheduler's record that it ran."""
    return None


#: FRED publishes a daily close the next morning (the 2026-09-22 ``VIXCLS``
#: close appeared at 08:37 CT on the 23rd); 10:00 ET is after that on an
#: ordinary day. The spec's *Feeds and budgets* FRED row.
FRED_DAILY_AT = time(10, 0)


def _skipped(outcome: object) -> JobSkipped | None:
    """A refresh or poll's outcome as a job outcome.

    ``NotRefreshed`` (FRED) and ``PollSkipped`` (news) skip, with their
    reason; anything else returned is work done. A failure is a raise, and
    never reaches here.
    """
    if isinstance(outcome, (NotRefreshed, PollSkipped)):
        return JobSkipped(outcome.reason)
    return None


async def _fred_dgs3mo_refresh(services: ContextServices) -> JobSkipped | None:
    """The daily ``fred_dgs3mo`` body."""
    return _skipped(
        await refresh_dgs3mo(
            fred=services.fred,
            session_factory=services.session_factory,
            rates=services.rates,
        )
    )


async def _fred_dgs3mo_catch_up(
    services: ContextServices, clock: UtcClock
) -> JobSkipped | None:
    """The start-up ``fred_dgs3mo`` catch-up, judging staleness on ``clock``."""
    return _skipped(
        await catch_up_dgs3mo(
            fred=services.fred,
            session_factory=services.session_factory,
            rates=services.rates,
            now=clock,
        )
    )


#: ``fred_macro``'s slot (spec C13, unit U4): VIX and junk. U0 measured the
#: postings: ``VIXCLS`` at 09:37-09:38 ET; ``BAMLH0A0HYM2`` at 10:20-10:28 ET
#: on four of five full sessions, but 11:28 ET once and 12:46 ET on the
#: Nov 27 half-day. So 11:15 usually finds the previous session's junk and
#: sometimes does not -- an absent junk value is a logged ``NoValue``, and
#: U5's after-close refetch is what picks a late posting up the same day.
#: That refetch is load-bearing, not a nicety.
FRED_MACRO_AT = time(11, 15)


async def _fred_macro_refresh(
    services: ContextServices, clock: UtcClock
) -> JobSkipped | None:
    """The daily ``fred_macro`` body. Always fetches (C13).

    Handed the scheduler's clock, unlike ``fred_dgs3mo``'s: here ``now``
    decides the latest completed session, i.e. the newest session written,
    and that must be read off the clock the slot ran on.
    """
    return _skipped(
        await refresh_fred_macro(
            fred=services.fred,
            session_factory=services.session_factory,
            now=clock,
        )
    )


async def _fred_macro_catch_up(
    services: ContextServices, clock: UtcClock
) -> JobSkipped | None:
    """The start-up ``fred_macro`` catch-up; C13's staleness test runs on ``clock``."""
    return _skipped(
        await catch_up_fred_macro(
            fred=services.fred,
            session_factory=services.session_factory,
            now=clock,
        )
    )


# -- the news jobs (Phase 3 step 4, decision 21) ----------------------------

#: *Feeds and budgets*: Benzinga via Alpaca, 60 s in session, 5 min otherwise.
ALPACA_NEWS_IN_SESSION = timedelta(seconds=60)
ALPACA_NEWS_OTHERWISE = timedelta(minutes=5)
#: Finnhub ``/news?category=general``: 5 min, day and night.
FINNHUB_MARKET_NEWS_EVERY = timedelta(minutes=5)
#: Massive ``/v2/reference/news``: 15 min, day and night (a 5/min bucket).
MASSIVE_NEWS_EVERY = timedelta(minutes=15)
#: The optionable asset list: daily at 07:30 ET -- every day, not trading
#: days only, because ``MAX_DIRECTORY_AGE`` is 26 h and a weekend would lapse
#: it, and the tradeability job warns on a stale directory every run.
ASSET_DIRECTORY_AT = time(7, 30)
#: ADV / tradeability for off-watch tickers carrying a qualifying news signal: every 15 min.
TRADEABILITY_EVERY = timedelta(minutes=15)
#: Owner decision Q25 (d), 2026-11-16: after today's check, the same job
#: backfills decision 27's missing verdicts, oldest session first. **The job
#: as a whole spends no more ``paper-api.`` requests a run than the refresh's
#: own per-run bound** (``MAX_TICKERS_PER_RUN``): each backfilled pair costs
#: at most one standard-root request, and the backfill gets only what today's
#: ``root_requests`` left of the bound, so a run's worst case on the bucket
#: the order path will share is what it was before Q25. IPO lookups
#: (Finnhub) are bounded the same way, by ``MAX_IPO_LOOKUPS_PER_RUN`` less
#: today's. Bars are on the ``data.`` bucket, one request per session per
#: 200 tickers.
TRADEABILITY_BACKFILL_BOUND: Final = MAX_TICKERS_PER_RUN
#: The backfill stands aside when a scheduled sentiment-audit slot is this
#: close, before or after (inclusive). It holds the audit's run lock while it
#: works (audit finding L3), and a scheduled run that finds the lock held by
#: it waits, up to ``SENTIMENT_AUDIT_LOCK_WAIT``, then skips for the week
#: (2026-11-20; before that it skipped at once). One job interval either side
#: means no backfill starts at the slot itself, or close enough before it to
#: still be holding the lock when the slot fires -- so the wait is for the
#: rare backfill that started before this window and is still running.
TRADEABILITY_BACKFILL_AUDIT_CLEARANCE: Final = TRADEABILITY_EVERY
#: Retention: nightly at 03:00 ET. 03:00 exists exactly once on both DST
#: change days -- spring forward skips 02:00-03:00 and lands *on* 03:00 EDT,
#: fall back repeats 01:00-02:00 -- so the prune neither doubles nor vanishes.
NEWS_PRUNE_AT = time(3, 0)


class _DiscoveryPoller(Protocol):
    async def poll(self, now: datetime) -> object: ...


async def _news_watch_tier(poller: WatchTierPoller, clock: UtcClock) -> JobSkipped | None:
    """One watch-tier request: the next symbol in the round robin."""
    return _skipped(await poller.poll_next(clock()))


async def _news_discovery(poller: _DiscoveryPoller, clock: UtcClock) -> JobSkipped | None:
    """One discovery-feed call (Alpaca, Finnhub market, Massive) from its cursor."""
    return _skipped(await poller.poll(clock()))


async def _news_watch_tier_catch_up(
    poller: WatchTierPoller, clock: UtcClock
) -> JobSkipped | None:
    """One watch-tier request at start, so W is known before the first slot.

    Until the poller has built the universe once, W is unknown and taken as
    1 -- which would put the first request a whole window interval (up to an
    hour overnight) after a restart. This asks once, straight away: one
    Finnhub request per process start, against 60/min. The rotation is in
    memory, so after a restart it resumes at the first symbol.
    """
    return await _news_watch_tier(poller, clock)


async def _asset_directory_refresh(services: ContextServices) -> JobSkipped | None:
    """Fetch and hold the day's asset directory, in the holder the routes read."""
    return _skipped(await refresh_assets(services.assets, services.alpaca))


async def _asset_directory_catch_up(services: ContextServices) -> JobSkipped | None:
    """At start, only while nothing is held: the watch routes 503 until then.

    A process starts with an empty holder, so in practice this fetches once
    per start -- one ``paper-api.`` request against 200/min, which a
    ``--reload`` loop can afford -- and never while a directory is held.
    """
    if services.assets.current() is not None:
        return JobSkipped(
            "an asset directory is already held; the start-up catch-up had nothing to fill"
        )
    return await _asset_directory_refresh(services)


async def _tradeability(
    services: ContextServices, universe: UniverseSource, clock: UtcClock
) -> JobSkipped | None:
    """Check today's off-watch tickers, then backfill missing verdicts (Q25).

    Finnhub settles a partial ADV window (Q12). Today's check runs first and
    is reported as before: a skip is still a skip unless the backfill then
    **stored** a verdict (audit finding L1 -- a pair attempted against no
    asset directory faults ``refresh_skipped`` and checked nothing). The
    backfill (:func:`_off_watch_verdict_backfill`) never raises an
    ``Exception`` into the job, so a failure there cannot turn today's
    completed check into a failure.
    """
    today = await refresh_tradeability_cache(
        holder=services.assets,
        provider=services.alpaca,
        universe=universe,
        session_factory=services.session_factory,
        now=clock(),
        ipo_dates=services.finnhub,
    )
    stored = await _off_watch_verdict_backfill(services, clock, today)
    outcome = _skipped(today)
    if outcome is not None and stored:
        return None
    return outcome


_TRADEABILITY_BACKFILL_RULE: Final = (
    "owner decision Q25 (d): the daily tradeability job backfills decision 27's "
    "missing (ticker, session) verdicts, oldest first, within what today's check "
    "left of MAX_TICKERS_PER_RUN paper-api requests; a context job, never a rule 9 input"
)
_TRADEABILITY_BACKFILL_SESSION_RULE: Final = (
    "ruling P1 (Q25 audit): the daily verdict backfill runs only outside a regular "
    "NYSE session, per the market calendar, so it never spends the paper-api bucket "
    "the order path shares while the market is open; asked at the start and again "
    "before each session's refresh (re-audit finding 4)"
)
_TRADEABILITY_BACKFILL_CATCH_UP_RULE: Final = (
    "Q25 re-audit finding 1: the daily verdict backfill never tries the audit's run "
    "lock before the sentiment audit's start-up catch-up has settled, so it cannot "
    "refuse that catch-up's run and leave the missed week unaudited"
)
_TRADEABILITY_BACKFILL_DIRECTORY_RULE: Final = (
    "Q25 re-audit finding 1: with no asset directory held every attempted pair would "
    "fault refresh_skipped and check nothing, so the backfill stands aside before the "
    "run lock rather than hold it for nothing"
)
#: Who the daily job's backfill is: its job name, in every backfill log line
#: (``caller``) and on the audit's run lock while it holds it (``holder``).
_TRADEABILITY_BACKFILL_HOLDER: Final = "tradeability_cache"


def _audit_slot_near(at: datetime) -> datetime | None:
    """The scheduled sentiment-audit slot within the backfill's clearance of ``at``, or ``None``."""
    latest = latest_sentiment_audit_slot(at)
    if at - latest <= TRADEABILITY_BACKFILL_AUDIT_CLEARANCE:
        return latest
    upcoming = AtTime(SENTIMENT_AUDIT_AT, SENTIMENT_AUDIT_DAYS).next_run(at)
    if upcoming is not None and upcoming - at <= TRADEABILITY_BACKFILL_AUDIT_CLEARANCE:
        return upcoming
    return None


async def _off_watch_verdict_backfill(
    services: ContextServices, clock: UtcClock, today: RefreshResult | PollSkipped
) -> int:
    """Decision 27's need, filled by the daily job. Returns the verdicts stored.

    The need is the audit's own (:func:`load_verdicts_needed`, over the
    audit's watch universe and its degraded-universe refusals), and each pair
    is filled with ``refresh_tradeability(session_date=S)`` through the
    audit's :class:`VerdictBackfill` (:func:`sentiment_audit_deps`), which
    reads only the sessions before S. A stale but existing verdict on or
    before S is no need, so it is never replaced (decision 25). Movers'
    fail-closed reading of the cache (decision 21) is untouched: this only
    stores verdicts, through the refresh's own upsert.

    Bounded by :data:`TRADEABILITY_BACKFILL_BOUND` less today's
    ``root_requests``. It stands aside, logged with the rule, the inputs and
    the timestamp, in this order, each checked before anything is read:

    1. while a regular session is open, per the market calendar (ruling P1).
       Asked again **before each session's refresh** (the ``stop`` given to
       :func:`backfill_verdicts`, re-audit finding 4), so a run that reaches
       the open keeps what it stored and asks nothing more; the stop is
       logged as ``tradeability_backfill_stopped``;
    2. within :data:`TRADEABILITY_BACKFILL_AUDIT_CLEARANCE` of a scheduled
       sentiment-audit slot, so it never holds the run lock as one fires;
    3. when today's check used the whole bound;
    4. until the sentiment audit's start-up catch-up has settled
       (:attr:`ContextServices.audit_catch_up_settled`, re-audit finding 1):
       the job has no catch-up of its own and first runs at the next grid
       slot, which can fall a few seconds after start -- or exactly on a
       deferred catch-up's close -- while the catch-up still waits;
    5. when no asset directory is held (re-audit finding 1): every pair would
       fault ``refresh_skipped`` and check nothing;
    6. when the audit's run lock is held (audit finding L3). Otherwise it
       **holds** that lock (:func:`try_run_lock`, never blocking, recorded as
       ``tradeability_cache`` so a run refused meanwhile names it) for the
       watch universe, the need read and the backfill, so a run cannot fill
       the same pairs meanwhile.

    Gates 4-6 are checked just before the lock is tried, so a stand-aside
    there never holds it.

    The backfill reads the held directory directly: today's check has
    already logged a stale one this run (ruling P2), and the audit's
    :func:`sentiment_audit_deps` keeps its own line for its own run.
    **Rule 9:** it touches no ``engine_state`` and no watchdog, and an
    ``Exception`` from any step is logged -- the rule, the inputs, the
    timestamp, the type -- and swallowed. A cancellation propagates, and the
    lock is released on the way out.
    """
    spent_roots = today.root_requests if isinstance(today, RefreshResult) else 0
    spent_ipo = today.ipo_requests if isinstance(today, RefreshResult) else 0
    budget = max(0, TRADEABILITY_BACKFILL_BOUND - spent_roots)
    ipo_budget = max(0, MAX_IPO_LOOKUPS_PER_RUN - spent_ipo)
    at = _require_utc(clock())
    correlation_id = str(uuid.uuid4())
    inputs: dict[str, object] = {
        "max_pairs": budget,
        "max_ipo_lookups": ipo_budget,
        "today_root_requests": spent_roots,
        "today_ipo_requests": spent_ipo,
    }

    def stood_aside(
        reason: str, *, rule: str = _TRADEABILITY_BACKFILL_RULE, session_date: date | None = None
    ) -> int:
        logger.info(
            "tradeability backfill skipped: %s",
            reason,
            extra={
                "event": "tradeability_backfill_skipped",
                "reason": reason,
                "budget": budget,
                "inputs": inputs,
                "rule": rule,
                "session_date": None if session_date is None else session_date.isoformat(),
                "at": at.isoformat(),
                "correlation_id": correlation_id,
            },
        )
        return 0

    open_session = nyse_session_containing(at)
    if open_session is not None:
        return stood_aside(
            f"the regular session of {open_session.isoformat()} is open",
            rule=_TRADEABILITY_BACKFILL_SESSION_RULE,
            session_date=open_session,
        )
    slot = _audit_slot_near(at)
    if slot is not None:
        return stood_aside(
            f"the scheduled sentiment audit slot at {slot.isoformat()} is within "
            f"{TRADEABILITY_BACKFILL_AUDIT_CLEARANCE}; the run lock is left to it"
        )
    if budget < 1:
        return stood_aside("today's check used the whole paper-api bound")
    opened: list[tuple[date, datetime]] = []

    def session_opened() -> str | None:
        moment = _require_utc(clock())
        session = nyse_session_containing(moment)
        if session is None:
            return None
        opened.append((session, moment))
        return f"the regular session of {session.isoformat()} is open"

    try:
        deps = sentiment_audit_deps(services, clock)
        if deps is None or deps.backfill is None:
            return stood_aside("no Alpaca provider is configured")
        backfill = VerdictBackfill(
            inputs=deps.backfill.inputs,
            assets=services.assets.current,
            ipo_dates=deps.backfill.ipo_dates,
        )
        if not services.audit_catch_up_settled.is_set():
            return stood_aside(
                "the sentiment audit's start-up catch-up has not settled; the run lock "
                "is left to its run",
                rule=_TRADEABILITY_BACKFILL_CATCH_UP_RULE,
            )
        if services.assets.current() is None:
            return stood_aside(
                "no asset directory is held, so has_options is unknown and every pair "
                "would fault refresh_skipped",
                rule=_TRADEABILITY_BACKFILL_DIRECTORY_RULE,
            )
        with try_run_lock(_TRADEABILITY_BACKFILL_HOLDER) as taken:
            if not taken:
                return stood_aside(
                    "a sentiment audit run holds the run lock and backfills its own need"
                )
            try:
                members = await deps.watch_universe()
            except WatchUniverseUnavailable as exc:
                return stood_aside(f"the watch universe is degraded: {exc}")
            needed = await asyncio.to_thread(
                load_verdicts_needed, services.session_factory, members, at, correlation_id
            )
            if not needed:
                return 0
            outcome = await backfill_verdicts(
                backfill,
                needed,
                session_factory=services.session_factory,
                clock=clock,
                max_pairs=budget,
                max_ipo_lookups=ipo_budget,
                caller=_TRADEABILITY_BACKFILL_HOLDER,
                correlation_id=correlation_id,
                stop=session_opened,
            )
    except Exception as exc:
        logger.error(
            "tradeability backfill failed; the missing verdicts are asked again next run",
            extra={
                "event": "tradeability_backfill_failed",
                "rule": _TRADEABILITY_BACKFILL_RULE,
                "inputs": inputs,
                "at": at.isoformat(),
                "error_type": type(exc).__name__,
                "correlation_id": correlation_id,
            },
        )
        return 0
    if outcome.stopped is not None and opened:
        session, moment = opened[-1]
        logger.info(
            "tradeability backfill stopped: %s",
            outcome.stopped,
            extra={
                "event": "tradeability_backfill_stopped",
                "reason": outcome.stopped,
                "rule": _TRADEABILITY_BACKFILL_SESSION_RULE,
                "session_date": session.isoformat(),
                "inputs": {
                    **inputs,
                    "attempted": outcome.attempted,
                    "stored": len(outcome.stored),
                    "held": len(outcome.held),
                },
                "at": moment.isoformat(),
                "correlation_id": correlation_id,
            },
        )
    return len(outcome.stored)


async def _news_prune(store: NewsStore, clock: UtcClock) -> JobSkipped | None:
    """Decision 21's retention, under the store's lock so it never races an ingest."""
    await prune_news(store, clock())
    return None


def _watch_universe_source(services: ContextServices) -> UniverseSource:
    """Decision 12's watch-universe build over ``services`` -- the news and calendar jobs'.

    A fresh build per call (positions, seed and manual watches as they are
    now), never a cached set; one partial per job set, so the earnings and
    dividends jobs ask the universe the watch tier polls -- plus, for those
    two only, the confirmed Cash book's underlyings (:func:`_calendar_scope`).
    """
    seed_loader = services.seed_loader
    assert seed_loader is not None  # filled by ContextServices.__post_init__
    return functools.partial(
        build_watch_universe,
        markets=services.markets,
        position_underlyings=services.position_underlyings,
        session_factory=services.session_factory,
        seed_loader=seed_loader,
    )


def _news_jobs(services: ContextServices, clock: UtcClock) -> list[ScheduledJob]:
    """The step 4 news jobs, over one store and one poller per feed.

    Called once per job set, so a process holds exactly one
    :class:`NewsStore` (unless the services brought theirs) and one poller
    per feed. The cursors live in the pollers, in memory, recovered from the
    stored rows on each first run.
    """
    seed_loader = services.seed_loader
    assert seed_loader is not None  # filled by ContextServices.__post_init__
    store = (
        services.news_store
        if services.news_store is not None
        else NewsStore(
            session_factory=services.session_factory,
            assets=services.assets,
            books=news_name_books(
                markets=services.markets,
                position_underlyings=services.position_underlyings,
                session_factory=services.session_factory,
                seed_loader=seed_loader,
                assets=services.assets,
                funds=services.funds,
            ),
        )
    )
    universe = _watch_universe_source(services)
    universe = _watch_universe_source(services)
    watch = WatchTierPoller(provider=services.finnhub, universe=universe, store=store)
    alpaca_news = AlpacaNewsPoller(provider=services.alpaca, store=store)
    finnhub_market = FinnhubMarketNewsPoller(provider=services.finnhub, store=store)
    massive = MassiveNewsPoller(provider=services.massive, store=store)
    return [
        ScheduledJob(
            name="news_watch_tier",
            schedule=WatchTierCadence(universe_size=lambda: watch.last_universe_size),
            run=functools.partial(_news_watch_tier, watch, clock),
            catch_up=functools.partial(_news_watch_tier_catch_up, watch, clock),
            rule=(
                "decision 21's watch tier: company news for the watch universe "
                "(Markets, sector leaders, positions, manual), one symbol per "
                "request; when this fails that symbol waits for its next turn "
                "and its news goes stale"
            ),
            inputs={"host": FINNHUB_HOST, "endpoint": "/company-news"},
        ),
        ScheduledJob(
            name="news_alpaca",
            schedule=TwoRate(
                in_session=ALPACA_NEWS_IN_SESSION, otherwise=ALPACA_NEWS_OTHERWISE
            ),
            run=functools.partial(_news_discovery, alpaca_news, clock),
            rule=(
                "decision 21's discovery tier: every Benzinga headline, "
                "untickered; when this fails the cursor stays put and the next "
                "run re-reads. Never a rule 9 input: REST news, not the Alpaca "
                "socket the watchdog judges"
            ),
            inputs={"host": ALPACA_DATA_HOST, "endpoint": "/v1beta1/news"},
        ),
        ScheduledJob(
            name="news_finnhub_market",
            schedule=EveryInterval(FINNHUB_MARKET_NEWS_EVERY),
            run=functools.partial(_news_discovery, finnhub_market, clock),
            rule=(
                "decision 21's discovery tier: Finnhub general market news from "
                "the minId cursor; when this fails the cursor stays put"
            ),
            inputs={"host": FINNHUB_HOST, "endpoint": "/news", "category": "general"},
        ),
        ScheduledJob(
            name="news_massive",
            schedule=EveryInterval(MASSIVE_NEWS_EVERY),
            run=functools.partial(_news_discovery, massive, clock),
            rule=(
                "decision 21's discovery tier: Massive's vendor-scored news, "
                "untickered, from the last published_utc seen; when this fails "
                "the cursor stays put"
            ),
            inputs={"host": MASSIVE_HOST, "endpoint": "/v2/reference/news"},
        ),
        ScheduledJob(
            name="asset_directory",
            schedule=AtTime(ASSET_DIRECTORY_AT, every_day),
            run=functools.partial(_asset_directory_refresh, services),
            catch_up=functools.partial(_asset_directory_catch_up, services),
            rule=(
                "decision 21's optionable list: ingest's tag filter, has_options "
                "for tradeability, and the watch routes' ticker check, which "
                "answer 503 until one is held; when this fails the last "
                "directory stays in use, with its age"
            ),
            inputs={
                "host": ALPACA_PAPER_TRADING_HOST,
                "endpoint": "/v2/assets",
                "attributes": "has_options",
            },
        ),
        ScheduledJob(
            name="tradeability_cache",
            schedule=EveryInterval(TRADEABILITY_EVERY),
            run=functools.partial(_tradeability, services, universe, clock),
            rule=(
                "decision 21's tradeability cache for off-watch tickers carrying "
                "a qualifying news signal (ADV, last close, has_options, "
                "standard root, IPO date); "
                "when this fails those tickers stay unchecked and are asked "
                "again next run"
            ),
            inputs={
                "host": ALPACA_DATA_HOST,
                "endpoint": "/v2/stocks/bars",
                "also": (
                    f"{ALPACA_PAPER_TRADING_HOST} /v2/options/contracts, "
                    f"{FINNHUB_HOST} /stock/profile2"
                ),
            },
        ),
        ScheduledJob(
            name="news_prune",
            schedule=AtTime(NEWS_PRUNE_AT, every_day),
            run=functools.partial(_news_prune, store, clock),
            rule=(
                "decision 21's retention: null old summaries and delete old "
                "unlabelled groups; when this fails the tables grow a night "
                "longer and nothing else is affected"
            ),
            inputs={"host": "local"},
        ),
    ]


# -- the SPDR sector seed from SEC N-PORT (Phase 3 step 4, unit 4SEC-B2) ----

#: Weekly, Monday 09:00 ET: the eleven funds file NPORT-P quarterly, public
#: about 60 days after the quarter ends, so a weekly look finds a new quarter
#: within seven days of SEC posting it. The week is the clock here, not the
#: session -- EDGAR answers on a market holiday -- so the day rule is
#: :func:`on_weekdays`, not :func:`trading_days`.
SPDR_HOLDINGS_AT = time(9, 0)
SPDR_HOLDINGS_DAYS: DayRule = on_weekdays(0)
#: The start-up catch-up builds only when no attempt was ever recorded, or the
#: latest recorded attempt is older than this. Only two things are ever
#: recorded: an accepted snapshot, and a refusal that is a *fact about the
#: filing* (a fund outside 90-110 with every line answered, an unreadable or
#: ambiguous amendment, a missing fund, ...) -- so this gate is what stops a
#: real data problem costing ~474 CUSIP lookups on every ``--reload`` start.
#: Nothing else is recorded, so nothing else suppresses it: an "unchanged"
#: run (a start past this age asks SEC's index once and skips), an abort (a
#: vendor outage: SEC, the CUSIP lookup, OpenFIGI), and a skip for a missing
#: precondition (no asset directory, no ISIN source -- 2026-10-07) all leave
#: the table as it was, so the next start retries.
SPDR_HOLDINGS_CATCH_UP_AFTER = timedelta(days=7)
#: How long the start-up catch-up waits for the day's asset directory before
#: skipping. Every job's catch-up starts at once in its own task, so the SPDR
#: catch-up can reach its build before the ``asset_directory`` catch-up has
#: filled the holder (one ``paper-api.`` request, normally a second or two).
#: Without the directory no ISIN answer can be checked, so the job would skip;
#: this waits instead, bounded. A directory that has not arrived by then is a
#: directory problem with its own failure record -- the catch-up skips,
#: stores nothing, and the next start retries.
SPDR_DIRECTORY_WAIT = timedelta(minutes=5)
#: How often that wait looks at the holder, which has no event to await. The
#: wait is counted in polls slept, not on the wall clock, so it is exact under
#: a test's sleeper and never shorter than the bound in production.
SPDR_DIRECTORY_POLL = timedelta(seconds=5)


class SpdrSnapshotAborted(Exception):
    """The SPDR build stored nothing because a vendor failed; the job's failure.

    ``rule`` is the builder's :class:`~corollary.data.seeds.nport.SnapshotRule`.
    Raised, so the scheduler records a failure with the job's rule and inputs;
    the job then waits for its next weekly slot (a failure is never retried
    on a tighter loop). The builder has already logged it at ERROR.
    """

    def __init__(self, rule: SnapshotRule, reason: str) -> None:
        super().__init__(f"{rule.value}: {reason}")
        self.rule = rule
        self.reason = reason


#: Why the SPDR job does nothing without the day's asset directory.
_SPDR_NO_DIRECTORY = (
    "no asset directory is held yet, so an N-PORT line identified by ISIN alone "
    "cannot be checked against the broker's listing; a missing precondition is "
    "not a refusal, so nothing is stored and the loaded SPDR snapshot, if any, stays"
)


def _spdr_unavailable(services: ContextServices) -> JobSkipped | None:
    if services.sec is None:
        return JobSkipped(
            "SEC_USER_AGENT is unset (or unusable), so the SEC N-PORT source is "
            "unavailable; the loaded SPDR snapshot, if any, stays"
        )
    if services.cusips is None:
        return JobSkipped(
            "the market-data provider offers no CUSIP lookup, so N-PORT holdings "
            "cannot be resolved to tickers; the loaded SPDR snapshot, if any, stays"
        )
    return None


async def _spdr_holdings(
    services: ContextServices, clock: UtcClock, sleep: Sleeper
) -> JobSkipped | None:
    """Build the SPDR sector snapshot from the latest N-PORT quarter.

    * ``accepted`` -- stored and now current: work done.
    * ``refused`` -- **work done too**: the job did what it is for, and the
      builder recorded the attempt (rule and reason) and logged it with its
      rule at WARNING; the previous accepted snapshot stays current. A skip
      would say "nothing to do", which is not what happened.
    * ``unchanged`` -- :class:`JobSkipped`: no newer quarter than the loaded.
    * ``aborted`` -- :class:`SpdrSnapshotAborted`, a failure: nothing stored.
      A CUSIP lookup answered 429 is first waited out on ``sleep``, the job's
      own sleeper, up to ``nport.CUSIP_RATE_LIMIT_RETRIES`` times (2026-11-02);
      a 429 past that bound, or past the build-wide
      ``nport.SPDR_BUILD_RATE_LIMIT_RETRIES`` budget, aborts.
      :attr:`SnapshotRule.SEC_ACCESS_REFUSED` is also logged here at ERROR
      under its own event, because SEC refusing the declared User-Agent is an
      operator problem no retry fixes.

    The ISIN seam is :class:`~corollary.data.seeds.isin.OpenFigiIsinResolver`
    over :attr:`ContextServices.openfigi` (spec Q17), checked against the
    shared day's asset directory -- the same directory the builder is given.

    **A missing precondition is a skip, never a stored refusal** (2026-10-07).
    A stored refusal is a fact about the filing and suppresses the start-up
    catch-up for :data:`SPDR_HOLDINGS_CATCH_UP_AFTER`; "the directory had not
    loaded yet" is not one. So before the directory's first fetch the job
    skips without asking SEC anything, and with no OpenFIGI provider (said at
    INFO) the seam is :class:`UnavailableIsinResolver`: a quarter with
    ISIN-only lines aborts under
    :attr:`SnapshotRule.ISIN_SOURCE_UNAVAILABLE` before any CUSIP lookup, and
    that abort is returned as a skip -- configuration, like an unset
    ``SEC_USER_AGENT``, not a vendor failing. Either way nothing is stored
    and the band is never lowered.
    """
    unavailable = _spdr_unavailable(services)
    if unavailable is not None:
        return unavailable
    assert services.sec is not None and services.cusips is not None
    directory = services.assets.current()
    if directory is None:
        return JobSkipped(_SPDR_NO_DIRECTORY)
    isin_resolver: IsinResolver
    if services.openfigi is not None:
        isin_resolver = OpenFigiIsinResolver(
            services.openfigi, services.session_factory, directory=directory, clock=clock
        )
    else:
        logger.info(
            "no OpenFIGI provider is configured; a quarter with N-PORT lines "
            "identified by ISIN alone cannot be built, and nothing is stored",
            extra={"event": "spdr_isin_source_unavailable", "at": clock().isoformat()},
        )
        isin_resolver = UnavailableIsinResolver("no OpenFIGI provider is configured")
    outcome = await build_spdr_snapshot(
        services.sec,
        services.cusips,
        services.session_factory,
        isin_resolver=isin_resolver,
        directory=directory,
        clock=clock,
        sleep=sleep,
    )
    if outcome.status == "unchanged":
        loaded = outcome.report_date.isoformat() if outcome.report_date else "unknown"
        return JobSkipped(
            f"no NPORT-P quarter newer than the loaded {loaded}; nothing rebuilt"
        )
    if outcome.status == "aborted":
        rule = outcome.rule if outcome.rule is not None else SnapshotRule.SEC_UNAVAILABLE
        reason = outcome.reason or ""
        if rule is SnapshotRule.ISIN_SOURCE_UNAVAILABLE:
            # Configuration, not a vendor failing: a skip, as an unset
            # SEC_USER_AGENT is. The directory was checked above, so in the
            # job this is "no OpenFIGI provider". Nothing was stored.
            return JobSkipped(
                f"the N-PORT lines identified by ISIN alone cannot be resolved "
                f"({reason}); OpenFIGI is the ISIN source (spec Q17). Nothing is "
                f"stored and the loaded SPDR snapshot, if any, stays"
            )
        if rule is SnapshotRule.SEC_ACCESS_REFUSED:
            logger.error(
                "SEC refused access to the N-PORT source; check the declared "
                "SEC_USER_AGENT. The SPDR snapshot is not updated and the job "
                "waits for its next weekly slot",
                extra={
                    "event": "spdr_snapshot_sec_access_refused",
                    "rule": rule.value,
                    "variable": "SEC_USER_AGENT",
                    "at": clock().isoformat(),
                },
            )
        raise SpdrSnapshotAborted(rule, reason)
    if outcome.status == "accepted" and outcome.adopted_amendments:
        _notify_spdr_amended(services, outcome.snapshot_id, outcome.adopted_amendments, clock)
    return None


def _notify_spdr_amended(
    services: ContextServices,
    snapshot_id: int | None,
    adopted: Mapping[str, str],
    clock: UtcClock,
) -> None:
    """Put one ``spdr_seed_amended`` notice. **Never raises** (decision 20).

    The snapshot has already committed; a notice that cannot be built is a
    logged error and the job still succeeded. Exactly one per adoption: the
    builder only reports ``adopted_amendments`` on the run that stored them,
    and answers ``unchanged`` once they are carried.
    """
    try:
        if snapshot_id is None:
            raise ValueError("an accepted snapshot without an id")
        notice = spdr_amended_notice(services.session_factory, snapshot_id, adopted, clock())
        if notice is None:
            raise ValueError(
                f"stored snapshot {snapshot_id} does not carry the adopted amendments"
            )
        services.notices.put(notice)
    except Exception as exc:
        logger.error(
            "the spdr_seed_amended notice could not be built; the amended snapshot stands",
            extra={
                "event": "spdr_seed_amended_not_notified",
                "snapshot_id": snapshot_id,
                "error_type": type(exc).__name__,
            },
        )


async def _await_asset_directory(
    holder: AssetDirectoryHolder,
    sleep: Sleeper,
    *,
    bound: timedelta = SPDR_DIRECTORY_WAIT,
    poll: timedelta = SPDR_DIRECTORY_POLL,
) -> bool:
    """Wait, bounded, until ``holder`` holds a directory. True once it does.

    Polls, because the holder has no event and growing one is a change to the
    news side for one caller. The bound is counted in polls slept rather than
    read off a clock, so a test's sleeper makes it exact and a real
    ``asyncio.sleep`` can only make it longer, never shorter.
    """
    waited = timedelta(0)
    while holder.current() is None:
        if waited >= bound:
            return False
        await sleep(poll.total_seconds())
        waited += poll
    return True


async def _spdr_holdings_catch_up(
    services: ContextServices, clock: UtcClock, sleep: Sleeper
) -> JobSkipped | None:
    """At start: build only when nothing was ever recorded, or the last record is old.

    The seven-day gate is asked first -- a database read -- so a suppressed
    catch-up never waits. Then, because every catch-up starts at once, it
    waits up to :data:`SPDR_DIRECTORY_WAIT` for the ``asset_directory``
    catch-up to fill the shared holder. If it does not, this skips and stores
    nothing, so the next start tries again.
    """
    unavailable = _spdr_unavailable(services)
    if unavailable is not None:
        return unavailable
    attempt = latest_snapshot_attempt(services.session_factory)
    if attempt is not None and clock() - attempt.built_at <= SPDR_HOLDINGS_CATCH_UP_AFTER:
        return JobSkipped(
            f"the latest SPDR snapshot attempt ({attempt.status}, report date "
            f"{attempt.report_date.isoformat()}) was recorded at "
            f"{attempt.built_at.isoformat()}, within "
            f"{SPDR_HOLDINGS_CATCH_UP_AFTER.days} days; the weekly slot will look"
        )
    if services.assets.current() is None:
        bound_seconds = int(SPDR_DIRECTORY_WAIT.total_seconds())
        logger.info(
            "the SPDR catch-up is waiting up to %d s for the asset directory",
            bound_seconds,
            extra={
                "event": "spdr_catch_up_awaiting_directory",
                "bound_seconds": bound_seconds,
                "at": clock().isoformat(),
            },
        )
        if not await _await_asset_directory(services.assets, sleep):
            return JobSkipped(
                f"no asset directory arrived within {bound_seconds // 60} minutes of "
                f"start; {_SPDR_NO_DIRECTORY}. The next start retries"
            )
    return await _spdr_holdings(services, clock, sleep)


def _spdr_job(services: ContextServices, clock: UtcClock, sleep: Sleeper) -> ScheduledJob:
    return ScheduledJob(
        name="spdr_holdings",
        schedule=AtTime(SPDR_HOLDINGS_AT, SPDR_HOLDINGS_DAYS),
        run=functools.partial(_spdr_holdings, services, clock, sleep),
        catch_up=functools.partial(_spdr_holdings_catch_up, services, clock, sleep),
        rule=(
            "the SPDR sector seed (ticker -> sector, the sector leaders) from "
            "the Select Sector SPDRs' NPORT-P, CUSIPs resolved by the asset "
            "lookup; a refused snapshot (a fact about the filing) is recorded "
            "with its rule and the previous accepted one stays current; when "
            "this fails, or the asset directory or ISIN source is missing, "
            "nothing is stored and the loaded seed stays in use, with its dates"
        ),
        inputs={
            "host": SEC_DATA_HOST,
            "endpoint": "/submissions/CIK0001064641.json",
            "also": (
                f"{SEC_WWW_HOST} /files/company_tickers_mf.json and "
                f"/Archives/edgar/data/1064641/.../primary_doc.xml, "
                f"{ALPACA_PAPER_TRADING_HOST} /v2/assets/{{cusip}}"
            ),
        },
    )


#: The sentiment self-audit (decision 12's *Schedule*): Saturday 10:00 ET,
#: whether or not Friday was a holiday -- the week is its clock. Every window
#: it grades ended more than fifteen minutes before, so SIP historical bars
#: are free on Basic.
SENTIMENT_AUDIT_AT = time(10, 0)
SENTIMENT_AUDIT_DAYS: DayRule = on_weekdays(5)
#: The Saturday run's job name -- the one copy. ``GET /api/settings/sentiment``
#: imports it to serve this job's next slot; the scheduler never imports
#: ``corollary.api``, so the dependency runs that way only.
SENTIMENT_AUDIT_JOB: Final = "sentiment_audit"

_SENTIMENT_AUDIT_NO_BARS = (
    "no market-data provider for the audit's SIP minute bars; nothing graded, "
    "no source's status changes"
)


#: Why a degraded watch universe stops a run (fix B, finding 3). Fixed text:
#: the build's own error strings carry exception messages and are not
#: repeated here; the universe build has already logged them.
_SENTIMENT_AUDIT_POSITIONS_NEVER_READ = (
    "the paper positions have not been read since start-up, so the watch "
    "universe has no position underlyings yet; a label on a held name would "
    "be graded as off-watch permanently. Nothing graded; the next run retries"
)
#: The paper positions refresher's interval -- ``POSITION_UNDERLYINGS_TTL`` in
#: ``corollary.api.deps``, **mirrored** rather than imported: no module that
#: contributes a context job may import ``corollary.api`` (this module's
#: docstring), and ``tests/engine/test_scheduler_audit.py`` pins the two equal.
_SENTIMENT_AUDIT_POSITIONS_REFRESH: Final = timedelta(minutes=5)
#: Older than this, the holder has missed at least two refreshes in a row and
#: its positions are not this run's: the audit does not run (follow-up F3).
#: At exactly this age it still runs.
# Three intervals, not two: ``as_of`` is stamped when a read starts and the
# loop reads then sleeps, so a healthy holder runs about one interval plus
# two read latencies old, and one failed read just before Saturday 10:00
# would otherwise cost the week's audit.
_SENTIMENT_AUDIT_POSITIONS_STALE_AFTER: Final = 3 * _SENTIMENT_AUDIT_POSITIONS_REFRESH
_SENTIMENT_AUDIT_POSITIONS_STALE = (
    "the paper positions were last read more than three refresh intervals ago, "
    "so the watch universe's position underlyings may no longer be held; a "
    "label would be classified against them permanently. Nothing graded; "
    "the next run retries"
)
_SENTIMENT_AUDIT_POSITIONS_FAILED = (
    "the position underlyings could not be read this cycle, so the watch "
    "universe is missing them; nothing graded, the next run retries"
)
_SENTIMENT_AUDIT_SEED_MISSING = (
    "the SPDR seed has never been built, so the watch universe has no "
    "sector leaders; nothing graded, the next run retries"
)
_SENTIMENT_AUDIT_SEED_FAILED = (
    "the SPDR seed did not parse, so the watch universe has no sector "
    "leaders; nothing graded, the next run retries"
)


class SentimentAuditUnavailable(RuntimeError):
    """The audit cannot run here: no market-data provider was configured, or
    the watch universe is degraded (the message says which)."""


def _audit_notice_sink(notices: ContextNotices) -> NoticeSink:
    """A transition's notice onto the context outbox. ``put`` never blocks or raises."""

    def emit(notice: TransitionNotice, at: datetime, correlation_id: str) -> None:
        notices.put(
            ContextNotice(
                event=notice.event.value,
                severity=notice.severity,
                title=notice.title,
                body=notice.body,
                at=at,
                correlation_id=correlation_id,
            )
        )

    return emit


def sentiment_audit_deps(
    services: ContextServices, clock: UtcClock = _utc_now
) -> SentimentAuditDeps | None:
    """What one audit run reads and writes, built from the services -- or ``None``.

    ``None`` when no Alpaca provider is configured. The watch universe is
    :func:`build_watch_universe` over the same markets, positions, sessions
    and seed every news job reads, so the audit classifies a label against
    the universe the rest of the app shows. Notices go to
    :attr:`ContextServices.notices`, which the lifespan drains into the one
    notification path: emission never awaits Discord (decision 14).

    A missing tradeability verdict is backfilled (owner decision Q24a) from
    the daily refresh's own inputs: the Alpaca provider -- daily bars and the
    standard-root check, metered by the shared rate limiter -- the held
    asset directory, and Finnhub for a partial window's IPO date. A stale
    directory is used, as the refresh uses one, and logged when it is.
    """
    if services.alpaca is None:
        return None
    seed_loader = services.seed_loader
    assert seed_loader is not None  # filled by ContextServices.__post_init__

    positions = services.position_underlyings

    async def watch_universe() -> frozenset[str]:
        # A degraded universe would classify labels permanently -- a held
        # name's label written off-watch, a leader's graded as discovery --
        # so it stops the run before the runner writes anything (fix B,
        # finding 3). ``as_of`` exists only on production's holder view; any
        # other source is taken at its word, and its raise is
        # ``positions_error`` below.
        if isinstance(positions, HeldPositionUnderlyings):
            as_of = positions.holder.as_of
            if as_of is None:
                raise WatchUniverseUnavailable(_SENTIMENT_AUDIT_POSITIONS_NEVER_READ)
            # Stale is degraded too (follow-up F3): a refresher failing since
            # Tuesday leaves Tuesday's positions, read here as Saturday's.
            if _require_utc(clock()) - as_of > _SENTIMENT_AUDIT_POSITIONS_STALE_AFTER:
                raise WatchUniverseUnavailable(_SENTIMENT_AUDIT_POSITIONS_STALE)
        built = await build_watch_universe(
            markets=services.markets,
            position_underlyings=positions,
            session_factory=services.session_factory,
            seed_loader=seed_loader,
        )
        if built.positions_error is not None:
            raise WatchUniverseUnavailable(_SENTIMENT_AUDIT_POSITIONS_FAILED)
        if built.seed_error is not None:
            raise WatchUniverseUnavailable(_SENTIMENT_AUDIT_SEED_FAILED)
        if built.seed_missing:
            # Never built is the same degradation as malformed: no leaders,
            # so every leader's label would be classified off-watch for good.
            raise WatchUniverseUnavailable(_SENTIMENT_AUDIT_SEED_MISSING)
        return frozenset(built.universe.symbols)

    holder = services.assets

    def backfill_assets() -> AssetDirectory | None:
        directory = holder.current()
        if directory is not None and holder.is_stale():
            age = holder.age()
            logger.warning(
                "sentiment audit verdict backfill is using an asset directory %s old",
                age,
                extra={
                    "event": "asset_directory_stale_used",
                    "age_seconds": None if age is None else int(age.total_seconds()),
                    "fetched_at": None if holder.fetched_at is None else holder.fetched_at.isoformat(),
                    "rule": "decision 21: a stale directory may be used for tradeability, and says so",
                    "user": "sentiment_audit_backfill",
                },
            )
        return directory

    return SentimentAuditDeps(
        session_factory=services.session_factory,
        bars=services.alpaca,
        watch_universe=watch_universe,
        emit=_audit_notice_sink(services.notices),
        clock=clock,
        backfill=VerdictBackfill(
            inputs=services.alpaca, assets=backfill_assets, ipo_dates=services.finnhub
        ),
    )


async def run_sentiment_audit_now(
    services: ContextServices,
    *,
    trigger: AuditTrigger,
    clock: UtcClock = _utc_now,
    on_opened: OnOpened | None = None,
) -> AuditRunResult:
    """One audit run on demand -- what the manual ``POST`` (unit 6.4b) calls.

    The once-an-hour limit on the manual trigger is the route's, not this.
    Raises :class:`SentimentAuditUnavailable` with no provider (checked
    first, before the runner's lock) or a degraded watch universe -- no run
    row is written for either -- then
    :class:`~corollary.data.news.audit_runner.AuditAlreadyRunning` while
    another run is live, and re-raises a run's own failure after recording
    it ``failed``. ``on_opened`` is the runner's: called with the run id once
    its ``running`` row is committed, never for a run refused above.
    """
    deps = sentiment_audit_deps(services, clock)
    if deps is None:
        raise SentimentAuditUnavailable(_SENTIMENT_AUDIT_NO_BARS)
    try:
        return await run_sentiment_audit(deps, trigger=trigger, on_opened=on_opened)
    except WatchUniverseUnavailable as exc:
        raise SentimentAuditUnavailable(str(exc)) from exc


#: How long the Saturday slot's run waits for the daily tradeability job's
#: verdict backfill to release the run lock before it skips (2026-11-20).
#: Owner decision Q25 made that backfill hold the lock; a slot that met it
#: used to skip for the week, leaving the audit to the next start's catch-up
#: (typically Monday 08:30). ``TRADEABILITY_BACKFILL_AUDIT_CLEARANCE`` keeps a
#: backfill from *starting* near the slot, but one that started before the
#: clearance window can still hold the lock when the slot fires. The backfill
#: is bounded at ``TRADEABILITY_BACKFILL_BOUND`` pairs a run (one standard-root
#: request each, plus a bars request per session), so it lets go in minutes;
#: thirty is generous for that and still well inside the two hours
#: ``scripts/weekly_audit.py`` waits for the run (its ``RUN_DEADLINE``). A
#: backfill still holding the lock after this is a problem of its own, and
#: the slot skips as it used to, saying how long it waited.
#:
#: Only the backfill is waited for. Another audit run holding the lock grades
#: the same labels, so the slot skips at once, as before. The start-up
#: catch-up does not wait at all: the backfill stands aside until the
#: catch-up has settled (``ContextServices.audit_catch_up_settled``), so the
#: catch-up's run cannot meet the backfill's lock.
SENTIMENT_AUDIT_LOCK_WAIT: Final = timedelta(minutes=30)
#: How often that wait tries the lock again. The lock is a non-blocking
#: ``threading.Lock`` with no event to await, so the wait polls. Counted in
#: polls slept, as the SPDR directory wait is, so a test's sleeper makes it
#: exact and a real ``asyncio.sleep`` can only make it longer, never shorter.
#: A refused try fails the runner's first check and touches no database or vendor.
SENTIMENT_AUDIT_LOCK_POLL: Final = timedelta(seconds=30)

_SENTIMENT_AUDIT_LOCK_WAIT_RULE: Final = (
    "one sentiment audit run lock (owner decision Q25): a scheduled run that finds it "
    "held by the daily tradeability job's verdict backfill waits, bounded by "
    "SENTIMENT_AUDIT_LOCK_WAIT, for it to be released"
)


async def _sentiment_audit(
    services: ContextServices,
    clock: UtcClock,
    sleep: Sleeper,
    *,
    lock_wait: timedelta = SENTIMENT_AUDIT_LOCK_WAIT,
) -> JobSkipped | None:
    """The Saturday ``sentiment_audit`` body: one ``trigger = 'scheduled'`` run.

    A run refused because the daily backfill holds the run lock is tried
    again every :data:`SENTIMENT_AUDIT_LOCK_POLL`, up to ``lock_wait``, each
    refusal logged (rule 8); a run the lock frees in time is an ordinary
    scheduled run. Refused by another audit run, or still refused at the
    bound, this skips. The wait sleeps on the job's injected sleeper, so it
    never blocks the event loop or the heartbeat, and a cancellation
    (shutdown, Q26) ends it at once with nothing written. Nothing here
    touches the runtime: rule 9 is out of reach, as for every context job.
    """
    deps = sentiment_audit_deps(services, clock)
    if deps is None:
        return JobSkipped(_SENTIMENT_AUDIT_NO_BARS)
    waited = timedelta(0)
    while True:
        try:
            await run_sentiment_audit(deps, trigger="scheduled")
            return None
        except AuditAlreadyRunning as exc:
            refused = exc
        except WatchUniverseUnavailable as exc:
            return JobSkipped(str(exc))
        if refused.held_by_audit_run or waited >= lock_wait:
            return JobSkipped(_audit_lock_refusal(refused, waited=waited))
        _log_audit_lock_wait(refused, waited=waited, bound=lock_wait, at=_require_utc(clock()))
        await sleep(SENTIMENT_AUDIT_LOCK_POLL.total_seconds())
        waited += SENTIMENT_AUDIT_LOCK_POLL


_SENTIMENT_AUDIT_SLOT_COVERED_RULE: Final = (
    "one sentiment audit per Saturday slot (C13, 2026-12-09): a scheduled run "
    "does not start when a standing audit_run already covers its slot -- one "
    "that started at or after it, or one started before it that is still "
    "running or went on through it and succeeded (audit_run_covers_slot), such "
    "as a start-up catch-up's audit that overran the slot; a pre-slot run that "
    "failed does not cover it"
)


async def _sentiment_audit_slot(
    services: ContextServices, clock: UtcClock, sleep: Sleeper
) -> JobSkipped | None:
    """The Saturday slot: :func:`_sentiment_audit`, unless a run already covers it.

    ``Scheduler._run_job`` asks for the first slot from the instant before
    the start-up catch-up, so a catch-up audit still running at 10:00 ET is
    followed by this slot as soon as it ends. Without this check that was a
    second full audit: a second ``audit_run`` row and the whole bar fetch
    again. The rows decide, read off the loop (``to_thread``), by the same
    definition the catch-up and ``scripts/weekly_audit.py`` use. The skip is
    logged here, at INFO, with its rule, the slot, the newest run's start and
    the instant -- so it is returned ``quiet``, and the scheduler's own skip
    record does not say it a second time at INFO.
    """
    now = _require_utc(clock())
    slot = latest_sentiment_audit_slot(now)
    runs = await asyncio.to_thread(
        _audit_runs_since_blocking, services.session_factory, slot, now
    )
    if not runs.ran:
        return await _sentiment_audit(services, clock, sleep)
    started = runs.last_run_started
    reason = (
        f"a standing sentiment audit run already covers the {slot.isoformat()} slot "
        f"(the newest run started at {'never' if started is None else started.isoformat()}); "
        "the slot does not run a second audit"
    )
    logger.info(
        "the scheduled sentiment audit did not start: %s",
        reason,
        extra={
            "event": "sentiment_audit_slot_covered",
            "rule": _SENTIMENT_AUDIT_SLOT_COVERED_RULE,
            "slot": slot.isoformat(),
            "last_run_started": None if started is None else started.isoformat(),
            "reason": reason,
            "at": now.isoformat(),
        },
    )
    return JobSkipped(reason, quiet=True)


def _log_audit_lock_wait(
    refused: AuditAlreadyRunning, *, waited: timedelta, bound: timedelta, at: datetime
) -> None:
    """One refusal while the slot waits for the backfill's lock: rule, holder, wait, instant."""
    # The first refusal at WARNING, so a headless run's console (uvicorn shows
    # WARNING and up) says the slot is waiting; the polls after it at INFO.
    logger.log(
        logging.WARNING if waited == timedelta(0) else logging.INFO,
        "the scheduled sentiment audit was refused: the run lock is held by %s; "
        "trying again in %d s (waited %d s of %d s)",
        refused.holder,
        int(SENTIMENT_AUDIT_LOCK_POLL.total_seconds()),
        int(waited.total_seconds()),
        int(bound.total_seconds()),
        extra={
            "event": "sentiment_audit_awaiting_run_lock",
            "rule": _SENTIMENT_AUDIT_LOCK_WAIT_RULE,
            "holder": refused.holder,
            "waited_seconds": int(waited.total_seconds()),
            "bound_seconds": int(bound.total_seconds()),
            "poll_seconds": int(SENTIMENT_AUDIT_LOCK_POLL.total_seconds()),
            "at": at.isoformat(),
        },
    )


def _audit_lock_refusal(exc: AuditAlreadyRunning, *, waited: timedelta = timedelta(0)) -> str:
    """A refused scheduled run's skip reason, naming who holds the lock (re-audit finding 2).

    Only another audit run "grades the same labels". The daily tradeability
    job's verdict backfill holds the lock to store verdicts and grades
    nothing, so its refusal says so -- and, when the slot waited for it
    (:data:`SENTIMENT_AUDIT_LOCK_WAIT`), how long.
    """
    if exc.held_by_audit_run:
        return (
            "another sentiment audit run is in progress (a manual one, or another "
            "process's); it grades the same labels"
        )
    held = (
        f"the run lock is held by {exc.holder} -- the daily job's verdict backfill "
        "(owner decision Q25), which stores tradeability verdicts and grades no label -- "
    )
    if waited > timedelta(0):
        minutes = int(waited.total_seconds()) // 60
        poll = int(SENTIMENT_AUDIT_LOCK_POLL.total_seconds())
        held += (
            f"and was still held after waiting {minutes} minutes for it (tried every "
            f"{poll} s), "
        )
    return held + "so this run did not start; the next start's catch-up or the next slot runs it"


#: How long the start-up catch-up waits for the paper positions refresher's
#: first read. The refresher starts just before the scheduler and reads at
#: once, so one broker round trip is the normal wait; the bound is for a
#: broker that does not answer, after which the run skips (the universe
#: would be missing every held name) and the next start retries.
SENTIMENT_AUDIT_CATCH_UP_POSITIONS_WAIT: Final = timedelta(minutes=2)
_SENTIMENT_AUDIT_CATCH_UP_POSITIONS_POLL: Final = timedelta(seconds=5)

#: When the **next** slot is this close (inclusive), the start-up catch-up
#: runs nothing. Run last week's slot at 09:45 and, still running at 10:00,
#: today's slot then runs a second full audit straight after it (the loop's
#: first ``next_run`` is asked from the instant before the catch-up). The
#: slot's own run grades every matured label anyway, the missed week's
#: included, so standing down here costs nothing.
SENTIMENT_AUDIT_CATCH_UP_IMMINENT: Final = timedelta(minutes=30)


def latest_sentiment_audit_slot(now: datetime) -> datetime:
    """The newest Saturday 10:00 ET slot **at or before** ``now``, in UTC.

    At the slot exactly, the slot has passed: the scheduled loop asks
    ``next_run`` for the first slot strictly after the start, so a start at
    10:00:00 would otherwise miss it. Built from the same
    :data:`SENTIMENT_AUDIT_AT` and :data:`SENTIMENT_AUDIT_DAYS` the job's
    :class:`AtTime` runs on, per ET day, so DST moves the UTC instant and not
    the ET one.
    """
    moment = _require_utc(now)
    today = moment.astimezone(NYSE_TZ).date()
    for back in range(8):
        day = today - timedelta(days=back)
        if not SENTIMENT_AUDIT_DAYS(day):
            continue
        slot = datetime.combine(day, SENTIMENT_AUDIT_AT, tzinfo=NYSE_TZ).astimezone(
            timezone.utc
        )
        if slot <= moment:
            return slot
    raise AssertionError("a weekly rule always has a slot within eight days")  # pragma: no cover


def audit_run_covers_slot(
    *,
    status: str,
    started_at: datetime,
    finished_at: datetime | None,
    slot: datetime,
    now: datetime,
) -> bool:
    """Whether one **standing** (non-voided) ``audit_run`` row is ``slot``'s run.

    The one definition of "the slot's run", read by the start-up catch-up and
    the slot itself (through :func:`_audit_runs_since_blocking`) and by
    ``scripts/weekly_audit.py``, so the three cannot drift apart. Voided rows
    are the caller's to exclude: the API's ``lastRun`` already does.

    A row that **started at or after** the slot keeps the meaning it always
    had: it covers when ``succeeded`` or ``failed`` (the catch-up does not
    rerun a failure), or ``running`` and no more than
    :data:`ABANDONED_RUN_AFTER` old at ``now`` -- another process's live run,
    on the runner's own terms.

    A row that **started before** the slot covers it only when it is a run
    that went on through the slot and did not fail (owner decision,
    2026-12-09), and is no more than ``ABANDONED_RUN_AFTER`` older than the
    slot:

    * ``succeeded`` with ``finished_at`` at or after the slot -- a catch-up
      audit that overran 10:00 and graded the week;
    * or ``running`` still and live at ``now``, with ``now`` past the slot.

    A pre-slot ``failed`` row never covers, so the slot runs its own audit.
    That includes a dead process's row the runner later closed ``failed``
    (``detail.abandoned``) with its *own* start as ``finished_at``: that
    instant is always at least ``ABANDONED_RUN_AFTER`` after the dead run
    started, and says nothing about whether it was running at the slot.
    """
    started = _require_utc(started_at)
    bound = _require_utc(slot)
    moment = _require_utc(now)
    if started >= bound:
        if status in ("succeeded", "failed"):
            return True
        return status == "running" and moment - started <= ABANDONED_RUN_AFTER
    if bound - started > ABANDONED_RUN_AFTER:
        return False
    if status == "succeeded":
        return finished_at is not None and _require_utc(finished_at) >= bound
    if status == "running":
        return moment >= bound and moment - started <= ABANDONED_RUN_AFTER
    return False


@dataclass(frozen=True, slots=True)
class _AuditRunsSince:
    """What the catch-up read from ``audit_run``. Instants UTC."""

    #: A standing run that covers this slot (:func:`audit_run_covers_slot`).
    ran: bool
    #: The newest run's ``started_at``, in any state and from any week; for
    #: the decision log only.
    last_run_started: datetime | None


def _audit_runs_since_blocking(
    session_factory: Callable[[], Session], slot: datetime, now: datetime
) -> _AuditRunsSince:
    """Read ``audit_run`` newest first: does a standing run cover ``slot``?

    Each row is judged by :func:`audit_run_covers_slot`, the definition
    ``scripts/weekly_audit.py`` shares. The read stops at the newest standing
    row that started before the slot: the run lock lets one audit run at a
    time, so no older row can have been running at the slot. It stops too at
    any row more than :data:`ABANDONED_RUN_AFTER` before the slot, which can
    cover nothing.

    A **voided** run (R4, ``audit_run.voided_at``) never counts as the slot's:
    it is skipped, so voiding the slot's only run makes the next start's
    catch-up run the slot again. ``last_run_started`` still reports it -- that
    field is the newest row in any state, for the decision log.

    Compared in Python, as aware UTC, rather than in SQL.
    """
    stmt = select(
        AuditRun.started_at, AuditRun.finished_at, AuditRun.status, AuditRun.voided_at
    ).order_by(AuditRun.started_at.desc(), AuditRun.id.desc())
    last_run_started: datetime | None = None
    with session_factory() as session:
        for started_at, finished_at, status, voided_at in session.execute(stmt):
            started = _require_utc(started_at)
            if last_run_started is None:
                last_run_started = started
            if slot - started > ABANDONED_RUN_AFTER:
                break
            if voided_at is not None:
                # R4: a voided run does not stand, so it is not this slot's
                # run. The next scheduler start re-grades the slot itself --
                # see ``_sentiment_audit_catch_up``.
                continue
            if audit_run_covers_slot(
                status=status,
                started_at=started,
                finished_at=finished_at,
                slot=slot,
                now=now,
            ):
                return _AuditRunsSince(ran=True, last_run_started=last_run_started)
            if started < slot:
                break
    return _AuditRunsSince(ran=False, last_run_started=last_run_started)


def _log_audit_catch_up(
    decision: str,
    *,
    slot: datetime,
    runs: _AuditRunsSince,
    at: datetime,
    until: datetime | None = None,
    skipped: JobSkipped | None = None,
) -> None:
    """One ``sentiment_audit_catch_up`` decision.

    A ``skipped`` outcome -- the slot is left unrun -- is said at **WARNING**,
    with the reason in the message text itself: under uvicorn nothing installs
    a handler for ``corollary.*``, so the only thing that prints is
    ``logging.lastResort``, which is WARNING-only and renders the message alone,
    dropping ``extra``. Every other decision leaves nothing missing (the slot
    ran, will run, or is about to) and stays at INFO.
    """
    started = runs.last_run_started
    reason = None if skipped is None else skipped.reason
    extra = {
        "event": "sentiment_audit_catch_up",
        "decision": decision,
        "slot": slot.isoformat(),
        "last_run_started": None if started is None else started.isoformat(),
        "until": None if until is None else until.isoformat(),
        "reason": reason,
        "at": at.isoformat(),
    }
    if reason is None:
        logger.info("sentiment audit catch-up: %s", decision, extra=extra)
        return
    logger.warning(
        "sentiment audit catch-up: %s -- the %s slot was not run: %s",
        decision,
        slot.isoformat(),
        reason,
        extra=extra,
    )


async def _sleep_until_on(clock: UtcClock, sleep: Sleeper, due: datetime) -> None:
    """Sleep until ``clock`` reads ``due``, in chunks, re-reading the clock each time.

    The scheduler's own ``_sleep_until`` on the job's clock and sleeper: a
    laptop that sleeps through the wait wakes to a clock already past it.
    """
    while True:
        remaining = (due - _require_utc(clock())).total_seconds()
        if remaining <= 0:
            return
        await sleep(min(remaining, _MAX_SLEEP_SECONDS))


def _audit_not_needed(slot: datetime, runs: _AuditRunsSince) -> JobSkipped:
    started = runs.last_run_started
    return JobSkipped(
        f"the sentiment audit already ran for the {slot.isoformat()} slot (the newest "
        f"run started at {'never' if started is None else started.isoformat()}); "
        "the start-up catch-up does not run it again"
    )


async def _sentiment_audit_catch_up(
    services: ContextServices, clock: UtcClock, sleep: Sleeper
) -> JobSkipped | None:
    """The start-up catch-up (:func:`_sentiment_audit_catch_up_body`), then the gate set.

    :attr:`ContextServices.audit_catch_up_settled` is set in a ``finally``:
    whether the catch-up ran, skipped, deferred to the close, raised or was
    cancelled, the tradeability job's verdict backfill stops standing aside
    for it (owner decision Q25, re-audit finding 1). Until then that
    backfill never tries the run lock, so it cannot refuse this run.
    """
    try:
        return await _sentiment_audit_catch_up_body(services, clock, sleep)
    finally:
        services.audit_catch_up_settled.set()
        logger.info(
            "the sentiment audit's start-up catch-up has settled; the verdict backfill may run",
            extra={
                "event": "sentiment_audit_catch_up_settled",
                "at": clock().isoformat(),
            },
        )


async def _sentiment_audit_catch_up_body(
    services: ContextServices, clock: UtcClock, sleep: Sleeper
) -> JobSkipped | None:
    """At start: run the missed Saturday's audit once, decided from ``audit_run``.

    The FRED/SPDR/calendar pattern -- decide from the rows, never from process
    memory, so a restart (or a ``--reload`` save) cannot run it twice:

    1. The slot is :func:`latest_sentiment_audit_slot`. A run at or after it
       (see :func:`_audit_runs_since_blocking`) means nothing is missing.
    1a. The **next** slot within :data:`SENTIMENT_AUDIT_CATCH_UP_IMMINENT`:
       nothing (``not_needed_slot_imminent``). That slot's run is the one
       that covers the missed week.
    2. No provider: skip now (``skipped_no_provider``, at WARNING), rather
       than wait out a session for nothing.
    3. **In session, defer to the calendar's close** -- never a hardcoded
       16:00, so a half-day defers to 13:00 ET. The audit fetches SIP minute
       bars on the same Alpaca data bucket the live market polling spends.
       The rows are read again after the wait: a manual run, or another
       process's, may have landed meanwhile.
    4. Wait, bounded by :data:`SENTIMENT_AUDIT_CATCH_UP_POSITIONS_WAIT`, for
       the paper positions' first read. Every catch-up runs at start, before
       the refresher has read anything, and the run refuses a universe built
       without positions -- so without this wait the catch-up would always
       skip in production.
    5. Then the **scheduled** body, :func:`_sentiment_audit`: the run is
       ``trigger = 'scheduled'`` and carries every precondition the slot's run
       does (a degraded universe skips, and the next start or slot retries).
       It is not the manual kind and sends no ``sentiment_audit_requested``,
       which is the manual ``POST``'s alone.

    Every decision is logged as ``sentiment_audit_catch_up``: ``run_now`` when
    the run starts, after every wait, and then its outcome, ``ran`` or
    ``skipped`` (WARNING, the reason in the message). Nothing here
    holds the runtime: rule 9 is out of reach, as for every context job.
    """
    now = _require_utc(clock())
    slot = latest_sentiment_audit_slot(now)
    runs = await asyncio.to_thread(
        _audit_runs_since_blocking, services.session_factory, slot, now
    )
    if runs.ran:
        _log_audit_catch_up("not_needed", slot=slot, runs=runs, at=now)
        return _audit_not_needed(slot, runs)
    upcoming = AtTime(SENTIMENT_AUDIT_AT, SENTIMENT_AUDIT_DAYS).next_run(now)
    if upcoming is not None and upcoming - now <= SENTIMENT_AUDIT_CATCH_UP_IMMINENT:
        _log_audit_catch_up(
            "not_needed_slot_imminent", slot=slot, runs=runs, at=now, until=upcoming
        )
        return JobSkipped(
            f"the next sentiment audit slot, {upcoming.isoformat()}, is imminent; its "
            f"run grades every matured label, the missed {slot.isoformat()} slot's "
            "included, so the start-up catch-up does not run"
        )
    if services.alpaca is None:
        no_provider = JobSkipped(_SENTIMENT_AUDIT_NO_BARS)
        _log_audit_catch_up(
            "skipped_no_provider", slot=slot, runs=runs, at=now, skipped=no_provider
        )
        return no_provider
    if _in_regular_session(now):
        closes = nyse_session_close(now.astimezone(NYSE_TZ).date())
        assert closes is not None  # _in_regular_session saw one
        _log_audit_catch_up("deferred", slot=slot, runs=runs, at=now, until=closes)
        await _sleep_until_on(clock, sleep, closes)
        now = _require_utc(clock())
        runs = await asyncio.to_thread(
            _audit_runs_since_blocking, services.session_factory, slot, now
        )
        if runs.ran:
            _log_audit_catch_up("not_needed", slot=slot, runs=runs, at=now)
            return _audit_not_needed(slot, runs)
    positions = services.position_underlyings
    if isinstance(positions, HeldPositionUnderlyings):
        waited = timedelta(0)
        while (
            positions.holder.as_of is None
            and waited < SENTIMENT_AUDIT_CATCH_UP_POSITIONS_WAIT
        ):
            await sleep(_SENTIMENT_AUDIT_CATCH_UP_POSITIONS_POLL.total_seconds())
            waited += _SENTIMENT_AUDIT_CATCH_UP_POSITIONS_POLL
    # ``run_now`` is the run being started, after every wait; the run's own
    # preconditions can still skip it, so the outcome is stated as well.
    _log_audit_catch_up("run_now", slot=slot, runs=runs, at=_require_utc(clock()))
    # No lock wait here: the backfill stands aside until this catch-up has
    # settled (``audit_catch_up_settled``), so it cannot be what refuses this
    # run; any refusal skips at once, as it always has (2026-11-20).
    outcome = await _sentiment_audit(services, clock, sleep, lock_wait=timedelta(0))
    if outcome is None:
        _log_audit_catch_up("ran", slot=slot, runs=runs, at=_require_utc(clock()))
    else:
        _log_audit_catch_up(
            "skipped", slot=slot, runs=runs, at=_require_utc(clock()), skipped=outcome
        )
    return outcome


def _sentiment_audit_job(
    services: ContextServices, clock: UtcClock, sleep: Sleeper
) -> ScheduledJob:
    return ScheduledJob(
        name=SENTIMENT_AUDIT_JOB,
        schedule=AtTime(SENTIMENT_AUDIT_AT, SENTIMENT_AUDIT_DAYS),
        run=functools.partial(_sentiment_audit_slot, services, clock, sleep),
        catch_up=functools.partial(_sentiment_audit_catch_up, services, clock, sleep),
        catch_up_settled=services.audit_catch_up_settled,
        shutdown_grace=AUDIT_SHUTDOWN_GRACE,
        rule=(
            "the sentiment self-audit (decisions 12-13): grades matured labels on "
            "SIP minute bars, stores each source's accuracy and applies the "
            "52/66 transitions; when this fails the run is recorded failed, no "
            "source's status changes, and every ungraded window is retried next run. "
            "A missing tradeability verdict is backfilled for the label's own session "
            "first (Q24a); a backfill that fails leaves the label pending, never untradeable"
        ),
        inputs={
            "host": ALPACA_DATA_HOST,
            "endpoint": "/v2/stocks/bars",
            "timeframe": "1Min",
            "also": (
                f"{ALPACA_DATA_HOST} /v2/stocks/bars 1Day, "
                f"{ALPACA_PAPER_TRADING_HOST} /v2/options/contracts, "
                f"{FINNHUB_HOST} /stock/profile2 (the Q24a verdict backfill)"
            ),
        },
    )


# -- the calendar jobs (Phase 3 step 7, unit 7.2c-2) ------------------------
#
# Five jobs, one per producer of ``calendar_event`` rows other than the human:
# Finnhub earnings and IPOs, Alpaca's announced cash dividends, FRED's release
# dates, and the committed central-bank seed. Each **fetches first and writes
# only on a complete, successful fetch** -- and only then through
# :func:`~corollary.data.calendar.replace_window`, which withdraws the rows of
# its window the fetch no longer lists. Anything less withdraws nothing:
#
# * a vendor error (including a 403 premium refusal, Q15) raises, and the
#   scheduler records the failure with the job's rule and inputs;
# * a fetch that produced nothing usable (no key; FRED listing no timed
#   release) is a :class:`JobSkipped`, never a success;
# * a fetch that is **partial** -- a row the mapper could not read (its key
#   is unknown) or refused (its row is not written), a watch universe built
#   without its seed or without a *current* read of the held positions (the
#   read failed, has never happened since start, or is older than
#   :data:`HELD_POSITIONS_STALE_AFTER`) -- upserts what it read through
#   :func:`~corollary.data.calendar.upsert_events` and withdraws nothing, said
#   at WARNING as ``calendar_window_kept``. Replaced, an unreadable row would
#   withdraw its own stored predecessor, and a universe missing TSLA for one
#   cycle would withdraw TSLA's earnings.
#
# And even a complete fetch withdraws **only the tickers it was asked about**.
# Earnings and dividends pass the built watch universe to ``replace_window``
# as ``tickers``; a stored row for a ticker outside it is never withdrawn,
# because a response that never asked about a ticker says nothing about it.
# IPOs and FRED releases are market-wide and pass ``None``.
#
# **The Cash book joins the earnings and dividends scope -- and nothing else.**
# A stock held only in Cash needs its earnings and, above all, its ex-dividend
# date: a short call before its ex-date is an early-assignment risk. So the
# two ticker-scoped jobs fetch, and replace over, the watch universe **union**
# the Cash underlyings (:func:`_calendar_scope`), read through
# :class:`HeldCashUnderlyings`: the lifespan's ``CashPositionsRefresher``
# reads the Cash book only while a confirmed Cash session is active (rule 5,
# ``corollary.engine.cash_session``), and the view re-checks the session on
# every read, so an ended session drops out of the very next run.
#
# The **watch universe** is unchanged: news polling, the name books and the
# sentiment audit still read the paper positions alone. Those are standing
# per-symbol polls and permanent label classifications; a Cash session is
# transient and live, and a ticker that entered the news universe for one
# session and left with it would churn the watch tier's budget and write
# labels graded against a universe nobody can reconstruct afterwards. A
# calendar row is a fact about a company, and harmless to keep.
#
# **A Cash read that is missing or stale while the session is active is not a
# gap.** The run scopes to the watch universe alone and says so at WARNING
# (``calendar_cash_positions_unavailable``); it is still free to replace the
# watch universe's window. That is safe exactly because of the ticker scope:
# a Cash-only ticker left out of the scope is never asked about, so its
# stored rows are never withdrawn. It is the same bound the paper read is held
# to (:data:`HELD_POSITIONS_STALE_AFTER`), with a different consequence,
# because the paper positions are *inside* the scope and their absence would
# withdraw rows. The cost is that a Cash-only ticker gets no **new** rows on a
# run whose Cash read was not current.
#
# **A session confirmed after the 07:00-07:10 slots is not left to the next
# morning** (cash-session unit 2b). The lifespan's Cash positions refresher
# notices the new session within seconds, reads the Cash book at once, and
# after the first read under that session that found an underlying, wakes
# these two jobs through a :class:`JobWake` bound to
# :data:`CASH_SESSION_WAKE_JOBS` -- never the :class:`Scheduler`. Each job's
# own task then runs its ``woken`` body once between slots, at most once per
# :data:`WOKEN_RUN_MIN_INTERVAL`, and goes back to the slot it was sleeping
# toward. The woken body asks about **the Cash-only tickers** -- the Cash
# underlyings the watch universe does not already hold -- and replaces
# nothing else's window, so a midday run never rewrites the watch universe's
# rows outside the slot that is budgeted for them. With none (no session any
# more, a stale read, or Cash holding only watched names) it requests nothing
# and skips: a wake that lands after the session ended is harmless, because
# the woken body reads the same session-checked view.
#
# The FRED "actual about ten minutes after each release" job is **not** here:
# prior and actual are blocked on an owner question (unit 7.2b-R's
# ``actual_for``). Nothing in this section is a rule 9 input; every database
# write runs on a worker thread.

#: *Feeds and budgets*: earnings daily at 07:00 ET. The IPO calendar and the
#: dividends read take the next two five-minute slots, so the two Finnhub
#: requests are never in the ``finnhub.io`` bucket at once and the dividends
#: read is not stacked on the same minute either. The central-bank seed is a
#: local file and goes first, at 06:45. **Every day**, not trading days only:
#: these are forward calendars whose window starts today, and the panel is
#: read at the weekend while the week is planned. One request a day for IPOs
#: and dividends; earnings is one *sweep* a day, a request per day of its
#: window (22), because Finnhub caps a response at 1500 rows -- the sweep is
#: paced by the provider's 60/min limiter and ends well before 07:05.
CALENDAR_EARNINGS_AT: Final = time(7, 0)
CALENDAR_IPO_AT: Final = time(7, 5)
CALENDAR_DIVIDENDS_AT: Final = time(7, 10)
CALENDAR_CENTRAL_BANKS_AT: Final = time(6, 45)
#: FRED's release dates: the feeds table's FRED row, 10:00 ET on trading days
#: -- the same clock as ``fred_dgs3mo``, the other half of that row.
CALENDAR_RELEASES_AT: Final = FRED_DAILY_AT
#: The jobs a newly confirmed Cash session may wake early: the two whose
#: ticker scope Cash joins (:func:`_calendar_scope`). The lifespan binds its
#: :class:`JobWake` to exactly these names.
CASH_SESSION_WAKE_JOBS: Final = ("calendar_earnings", "calendar_dividends")
#: How old the held-position read may be before a calendar fetch counts the
#: watch universe as missing its positions: twice the paper refresher's
#: interval (``corollary.api.deps.POSITION_UNDERLYINGS_TTL``, five minutes;
#: this module may not import ``corollary.api``, so a test pins the two
#: together). One missed refresh is tolerated, two in a row is a gap.
HELD_POSITIONS_STALE_AFTER: Final = timedelta(minutes=10)
#: *The earnings drop guard.* A complete earnings fetch whose window holds
#: fewer than this fraction of the live rows already stored for the same
#: window withdraws nothing: its rows are upserted and the drop is logged as
#: a ``calendar_window_kept`` gap. Earnings reports do not vanish in bulk --
#: a cancellation or a reschedule is one row -- so a window that shrinks by
#: more than half overnight is far likelier a vendor that answered short
#: (the silent row cap, ``FINNHUB_EARNINGS_ROW_CAP``, was exactly that) than
#: a market that changed. Exactly the fraction is permitted. Counted after the
#: watch filter on the fetch side, against the stored rows the replace would
#: read for withdrawal on the other.
EARNINGS_SHARP_DROP_KEEPS_BELOW: Final = Decimal("0.5")
#: The drop guard only applies when at least this many rows are stored for
#: the window: below it a ratio is noise (two reports rescheduled out of
#: three is a real week), and a genuinely emptied small window must still be
#: able to empty.
EARNINGS_SHARP_DROP_MIN_STORED: Final = 10
#: The central-bank job imports this year's seed and this many following
#: years'. ``corollary.api.routes.calendar`` reads it to know which dates the
#: job covers, so the number lives here once.
CALENDAR_CENTRAL_BANK_YEARS_AHEAD: Final = 1

#: Q15, as a failure log leads with it.
_CALENDAR_ACCESS_DENIED_RULE: Final = (
    "Q15: Finnhub refused a calendar on this key (401/403) -- a premium "
    "endpoint, or a key that is not accepted. The refusal goes back to the "
    "owner and is never worked around; nothing was withdrawn"
)
_NO_FINNHUB_CALENDAR: Final = (
    "Finnhub is unavailable (FINNHUB_API_KEY is unset, or the provider offers "
    "no calendar); nothing was fetched and the stored rows stay"
)
_NO_DIVIDEND_SOURCE: Final = (
    "Alpaca market data is unavailable (ALPACA_PAPER_API_KEY / "
    "ALPACA_PAPER_SECRET_KEY unset, or the provider offers no corporate "
    "actions); nothing was fetched and the stored rows stay"
)


class DividendsNotFetched(Exception):
    """The corporate-actions read ``FAILED``: the dividends job's failure.

    ``fetch_dividends`` turns a provider error into an outcome rather than a
    raise, so the job raises this to make it a recorded failure -- never an
    empty window, and never a withdrawal. The fetcher has already logged it.
    """

    def __init__(self, error: str | None) -> None:
        super().__init__(error or "the corporate-actions read failed")
        self.error = error


def _et_date(moment: datetime) -> date:
    """The Eastern session date ``moment`` falls on -- what a calendar window starts at."""
    return _require_utc(moment).astimezone(NYSE_TZ).date()


def _universe_gaps(built: BuiltUniverse) -> list[str]:
    """What the watch universe was built without this cycle, as reasons not to withdraw."""
    gaps: list[str] = []
    if built.positions_error is not None:
        gaps.append(
            f"the position underlyings could not be read ({built.positions_error})"
        )
    if built.seed_error is not None:
        gaps.append(f"the SPDR seed did not parse ({built.seed_error})")
    return gaps


def _held_positions_gaps(source: PositionUnderlyingsSource, now: datetime) -> list[str]:
    """Whether the held positions the watch universe is built from are current.

    Production's reader, :class:`HeldPositionUnderlyings`, **never raises**:
    it returns whatever the holder has, which is empty until the paper
    refresher's first successful read and unchanged while every later read
    fails. So the build's ``positions_error`` can never say "never read" or
    "stale" -- the holder's ``as_of`` can, and this reads it. Without it, a
    restart whose catch-up beats the first read would build a universe
    missing every held underlying and withdraw their earnings and ex-dates
    (unit 7.2c-2 audit).

    Called **before** the universe is built: a refresh landing in between
    makes the build newer than this check says, never older. A source that is
    not a holder read (a test's coroutine, or none configured) has no read
    time and reports a failure only by raising, which ``positions_error``
    already carries.
    """
    if not isinstance(source, HeldPositionUnderlyings):
        return []
    as_of = source.holder.as_of
    if as_of is None:
        return [
            "the held positions have never been read since start (no successful "
            "paper positions read yet), so a held underlying may be missing"
        ]
    age = now - as_of
    if age > HELD_POSITIONS_STALE_AFTER:
        return [
            f"the held positions were last read at {as_of.isoformat()}, {age} ago, "
            f"past the {HELD_POSITIONS_STALE_AFTER} bound, so a held underlying "
            "may be missing"
        ]
    return []


def _calendar_scope(
    services: ContextServices, built: BuiltUniverse, *, job: str, now: datetime
) -> frozenset[str]:
    """The tickers a ticker-scoped calendar fetch asks about: the watch universe ∪ Cash.

    Cash adds its underlyings only while a confirmed session is active and its
    read is current (:meth:`HeldCashUnderlyings.read`). Otherwise the scope is
    the watch universe alone, and a session whose read is missing or stale is
    said at WARNING -- never a gap and never a skip; see the section comment.
    Cash symbols are normalised and filtered exactly as a paper position's are
    (:func:`~corollary.data.news.watchlist.watch_universe`), so a warrant
    deliverable is left out with its reason. Tickers and counts are logged;
    nothing about the account is.
    """
    scope = frozenset(built.universe.symbols)
    view = services.cash_underlyings
    if view is None:
        return scope
    read = view.read(now)
    if read.unavailable is not None:
        logger.warning(
            "the Cash positions are not current; the %s scope is the watch "
            "universe alone this run",
            job,
            extra={
                "event": "calendar_cash_positions_unavailable",
                "job": job,
                "reason": read.unavailable,
                "rule": (
                    "a Cash read that is missing or stale leaves Cash out of one "
                    "calendar run; a ticker outside the scope is never withdrawn"
                ),
            },
        )
        return scope
    if not read.symbols:
        return scope
    cash = watch_universe_of((), (), read.symbols, ())
    for skipped in cash.skipped_positions:
        logger.warning(
            "Cash position underlying %r left out of the %s scope: %s",
            skipped.raw,
            job,
            skipped.reason,
            extra={
                "event": "calendar_cash_position_skipped",
                "job": job,
                "symbol": skipped.raw,
                "reason": skipped.reason,
            },
        )
    added = frozenset(cash.polled_symbols) - scope
    logger.info(
        "the Cash positions joined the %s scope",
        job,
        extra={
            "event": "calendar_cash_positions_in_scope",
            "job": job,
            "cash_underlyings": len(cash.polled_symbols),
            "added": sorted(added),
        },
    )
    return scope | added


def _cash_only_scope(
    services: ContextServices, built: BuiltUniverse, *, job: str, now: datetime
) -> frozenset[str]:
    """A woken run's scope: the Cash underlyings the watch universe does not hold.

    :func:`_calendar_scope` minus the watch universe, so it carries the same
    rule 5 check (an ended session, or a read under another one, adds
    nothing) and the same normalisation. Logged as tickers and a count.
    """
    cash_only = _calendar_scope(services, built, job=job, now=now) - frozenset(
        built.universe.symbols
    )
    logger.info(
        "a woken %s run asks about the Cash-only tickers alone",
        job,
        extra={
            "event": "calendar_cash_only_run",
            "job": job,
            "tickers": sorted(cash_only),
            "count": len(cash_only),
        },
    )
    return cash_only


#: A woken run's skip reason when no ticker is Cash-only.
_NO_CASH_ONLY_TICKERS: Final = (
    "no Cash-only tickers to add (no confirmed Cash session, no current Cash "
    "read, or every Cash underlying is already watched)"
)


def _row_gaps(skipped: int) -> list[str]:
    """A fetched row left out of the events -- unreadable, so its key is unknown,
    or refused, so its row is not written. Either way replacing would withdraw
    the stored row it stands for."""
    if skipped == 0:
        return []
    return [f"{skipped} fetched row(s) could not be written as events"]


def _truncation_gaps(read: EarningsRead) -> list[str]:
    """Each requested day whose response may have been cut at Finnhub's row cap."""
    return [
        f"the /calendar/earnings response for {day.isoformat()} carried {count} rows, "
        f"at or above {EARNINGS_POSSIBLY_TRUNCATED_AT} (90% of the measured "
        f"{FINNHUB_EARNINGS_ROW_CAP}-row cap), so it may be truncated"
        for day, count in read.possibly_truncated
    ]


def _response_size_gaps(endpoint: str, rows: int) -> list[str]:
    """One whole-window response that may have been cut at a Finnhub row cap.

    The cap was measured on ``/calendar/earnings``; ``/calendar/ipo`` has
    never come near it (tens of rows), and is held to the same bound because
    a vendor cap is silent and can appear on any list endpoint.
    """
    if not possibly_truncated(rows):
        return []
    return [
        f"the {endpoint} response carried {rows} rows, at or above "
        f"{EARNINGS_POSSIBLY_TRUNCATED_AT} (90% of Finnhub's measured "
        f"{FINNHUB_EARNINGS_ROW_CAP}-row cap), so it may be truncated"
    ]


def _sharp_drop_gaps(fetched: int, stored: int) -> list[str]:
    """The earnings drop guard (:data:`EARNINGS_SHARP_DROP_KEEPS_BELOW`)."""
    if stored < EARNINGS_SHARP_DROP_MIN_STORED:
        return []
    if Decimal(fetched) >= Decimal(stored) * EARNINGS_SHARP_DROP_KEEPS_BELOW:
        return []
    return [
        f"the fetch listed {fetched} rows for a window holding {stored} stored rows, "
        f"under {EARNINGS_SHARP_DROP_KEEPS_BELOW} of them; a drop that sharp is "
        "taken as a short answer, not as cancellations"
    ]


def _write_calendar_blocking(
    session_factory: Callable[[], Session],
    events: Sequence[CalendarEventInput],
    *,
    job: str,
    source: CalendarSource,
    kinds: frozenset[CalendarKind],
    window_start: date,
    window_end: date,
    tickers: frozenset[str] | None,
    now: datetime,
    gaps: Sequence[str],
    drop_guard: bool = False,
) -> None:
    """Write one fetch's rows and commit. **Blocks**; called through ``asyncio.to_thread``.

    No ``gaps``: the fetch was complete, so :func:`replace_window` makes it
    the window's whole truth. Any gap: :func:`upsert_events` only, and the
    gaps are logged -- the stored rows the fetch did not list stay live.
    ``tickers`` is what the fetch was asked about, passed straight to
    :func:`replace_window`: the built watch universe ∪ the Cash underlyings
    for earnings and dividends (:func:`_calendar_scope`), so a ticker outside
    it is never withdrawn; ``None`` for the
    market-wide feeds. ``drop_guard`` adds one more gap, read in the same session as the write:
    the fetch is much smaller than what is stored (:func:`_sharp_drop_gaps`).
    """
    window = {
        "job": job,
        "source": source.value,
        "kinds": sorted(kind.value for kind in kinds),
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "tickers": None if tickers is None else len(tickers),
        "at": now.isoformat(),
    }
    with session_factory() as session:
        if drop_guard and not gaps:
            stored = count_live_in_window(
                session,
                source=source,
                kinds=kinds,
                window_start=window_start,
                window_end=window_end,
                tickers=tickers,
            )
            gaps = _sharp_drop_gaps(len(events), stored)
        if gaps:
            counts = upsert_events(session, events, now=now)
            session.commit()
            logger.warning(
                "a calendar fetch was partial; its rows were upserted and nothing "
                "was withdrawn",
                extra={
                    "event": "calendar_window_kept",
                    "rule": (
                        "a calendar window is replaced only by a complete fetch; a "
                        "partial one withdraws nothing"
                    ),
                    **window,
                    "gaps": list(gaps),
                    "inserted": counts.inserted,
                    "updated": counts.updated,
                    "unchanged": counts.unchanged,
                },
            )
            return
        result: WindowReplace = replace_window(
            session,
            events,
            source=source,
            kinds=kinds,
            window_start=window_start,
            window_end=window_end,
            tickers=tickers,
            now=now,
        )
        session.commit()
    logger.info(
        "calendar window replaced",
        extra={
            "event": "calendar_window_replaced",
            **window,
            "inserted": result.inserted,
            "updated": result.updated,
            "unchanged": result.unchanged,
            "revived": result.revived,
            "withdrawn": result.withdrawn,
            "withdrawn_keys": [f"{kind.value}:{key}" for kind, key in result.withdrawn_keys],
        },
    )


async def _read_finnhub_calendar(
    job: str,
    read: Callable[[date, date], Awaitable[Sequence[object]]],
    start: date,
    end: date,
) -> Sequence[object]:
    """One Finnhub calendar request; a premium refusal is logged as itself, then raised.

    The scheduler records the raise with ``last_error_type ==
    "CalendarAccessDenied"``, which is what tells a refusal (Q15: the owner's
    question) apart from an outage (wait for the next slot). The exception's
    text is not logged here -- the scheduler's failure line carries it,
    redacted.
    """
    try:
        return await read(start, end)
    except CalendarAccessDenied:
        logger.error(
            "Finnhub refused a calendar on this key; the owner decides (Q15). "
            "Nothing was withdrawn and the job runs again at its next slot",
            extra={
                "event": "calendar_access_denied",
                "job": job,
                "rule": _CALENDAR_ACCESS_DENIED_RULE,
                "host": FINNHUB_HOST,
                "variable": "FINNHUB_API_KEY",
                "window_start": start.isoformat(),
                "window_end": end.isoformat(),
            },
        )
        raise


async def _calendar_earnings(
    services: ContextServices,
    universe: UniverseSource,
    clock: UtcClock,
    *,
    cash_only: bool = False,
) -> JobSkipped | None:
    """Earnings for the watch universe, today -> ``EARNINGS_WINDOW``: one ``/calendar/earnings`` request **per day**.

    Never one request for the window: Finnhub silently caps a response at
    ``FINNHUB_EARNINGS_ROW_CAP`` rows and drops the *nearest* dates (measured
    in peak season, 2026-10-22), so a single window request would withdraw
    every near-term report. 22 requests a day on the 60/min ``finnhub.io``
    bucket, paced by the provider's limiter. Any request raising fails the
    whole run and writes nothing. A day still answering near the cap, or a
    window that shrank sharply against the store (``drop_guard``), upserts
    and withdraws nothing.

    ``cash_only`` is the woken run (see the section comment): the scope is
    :func:`_cash_only_scope`, taken **before** the sweep, so a run with no
    Cash-only ticker skips without a request.
    """
    source = services.finnhub_calendar
    if source is None:
        return JobSkipped(_NO_FINNHUB_CALENDAR)
    now = _require_utc(clock())
    start = _et_date(now)
    end = start + EARNINGS_WINDOW
    held_gaps = _held_positions_gaps(services.position_underlyings, now)
    built = await universe()
    woken_scope: frozenset[str] | None = None
    if cash_only:
        woken_scope = _cash_only_scope(services, built, job="calendar_earnings", now=now)
        if not woken_scope:
            return JobSkipped(_NO_CASH_ONLY_TICKERS)

    async def read_day(day_start: date, day_end: date) -> Sequence[object]:
        return await _read_finnhub_calendar(
            "calendar_earnings", source.earnings_calendar, day_start, day_end
        )

    read = await read_earnings_by_day(read_day, start=start, end=end)
    scope = (
        woken_scope
        if woken_scope is not None
        else _calendar_scope(services, built, job="calendar_earnings", now=now)
    )
    batch = await asyncio.to_thread(earnings_events, read.rows, scope)
    await asyncio.to_thread(
        _write_calendar_blocking,
        services.session_factory,
        batch.events,
        job="calendar_earnings",
        source=CalendarSource.FINNHUB,
        kinds=frozenset({CalendarKind.EARNINGS}),
        window_start=start,
        window_end=end,
        tickers=scope,
        now=now,
        gaps=[
            *held_gaps,
            *_universe_gaps(built),
            *_row_gaps(len(batch.skipped)),
            *_truncation_gaps(read),
        ],
        drop_guard=True,
    )
    return None


async def _calendar_ipos(services: ContextServices, clock: UtcClock) -> JobSkipped | None:
    """Upcoming IPOs, market-wide, today -> ``IPO_WINDOW``: one ``/calendar/ipo`` request (Q15)."""
    source = services.finnhub_calendar
    if source is None:
        return JobSkipped(_NO_FINNHUB_CALENDAR)
    now = _require_utc(clock())
    start = _et_date(now)
    end = start + IPO_WINDOW
    rows = await _read_finnhub_calendar("calendar_ipo", source.ipo_calendar, start, end)
    batch = await asyncio.to_thread(ipo_events, rows)
    await asyncio.to_thread(
        _write_calendar_blocking,
        services.session_factory,
        batch.events,
        job="calendar_ipo",
        source=CalendarSource.FINNHUB,
        kinds=frozenset({CalendarKind.IPO}),
        window_start=start,
        window_end=end,
        tickers=None,
        now=now,
        gaps=[*_row_gaps(len(batch.skipped)), *_response_size_gaps("/calendar/ipo", len(rows))],
    )
    return None


async def _calendar_dividends(
    services: ContextServices,
    universe: UniverseSource,
    clock: UtcClock,
    *,
    cash_only: bool = False,
) -> JobSkipped | None:
    """Announced cash dividends for the watch universe, over the kept ex-date window.

    Only ``ANNOUNCED`` and ``NONE_ANNOUNCED`` write -- the second empties the
    window, which is what "none announced" means. ``FAILED`` raises
    :class:`DividendsNotFetched`: a failure, nothing withdrawn.

    ``cash_only`` is the woken run: the fetch and the replace scope are
    :func:`_cash_only_scope`, and with none it skips without a request.
    """
    source = services.dividends
    if source is None:
        return JobSkipped(_NO_DIVIDEND_SOURCE)
    now = _require_utc(clock())
    held_gaps = _held_positions_gaps(services.position_underlyings, now)
    built = await universe()
    if cash_only:
        scope = _cash_only_scope(services, built, job="calendar_dividends", now=now)
        if not scope:
            return JobSkipped(_NO_CASH_ONLY_TICKERS)
    else:
        scope = _calendar_scope(services, built, job="calendar_dividends", now=now)
    fetched = await fetch_dividends(source, today=_et_date(now), watch=scope)
    if fetched.outcome is DividendOutcome.FAILED:
        raise DividendsNotFetched(fetched.error)
    await asyncio.to_thread(
        _write_calendar_blocking,
        services.session_factory,
        fetched.events,
        job="calendar_dividends",
        source=CalendarSource.ALPACA,
        kinds=frozenset({CalendarKind.DIVIDEND}),
        window_start=fetched.first_ex_date,
        window_end=fetched.last_ex_date,
        tickers=scope,
        now=now,
        gaps=[*held_gaps, *_universe_gaps(built), *_row_gaps(len(fetched.skipped))],
    )
    return None


async def _calendar_releases(
    services: ContextServices, clock: UtcClock, plan: ReleaseAttemptPlan | None = None
) -> JobSkipped | None:
    """FRED's release dates, ``FRED_RELEASES_HORIZON_DAYS`` ahead, at the committed table's ET times (Q3).

    ``ReleasesNotFetched`` -- no key, or nothing FRED listed is a timed
    release -- is a skip and withdraws nothing. The times table is read on a
    worker thread, so the fetcher does not read the file on the loop.

    Once the rows are stored, their release instants go to ``plan``, the one
    ``econ_first_prints`` schedules from, so a release stored after that
    job's last run is woken for on its own release day (handoff item D;
    :class:`ReleaseAttemptPlan`). Only after the write: an instant for a row
    that was never stored would wake the job for nothing.
    """
    now = _require_utc(clock())
    today = _et_date(now)
    fred = services.fred_releases
    if fred is None:
        outcome = await fetch_release_events(None, today=today)
    else:
        times = await asyncio.to_thread(load_econ_release_times)
        outcome = await fetch_release_events(fred, today=today, times=times)
    if isinstance(outcome, ReleasesNotFetched):
        return JobSkipped(outcome.reason)
    await asyncio.to_thread(
        _write_calendar_blocking,
        services.session_factory,
        outcome.events,
        job="calendar_releases",
        source=CalendarSource.FRED,
        kinds=frozenset({CalendarKind.ECONOMIC}),
        window_start=outcome.start,
        window_end=outcome.end,
        tickers=None,
        now=now,
        gaps=_row_gaps(len(outcome.skipped)),
    )
    if plan is not None:
        plan.add(event.at for event in outcome.events if event.at is not None)
    return None


def _import_central_banks_blocking(
    session_factory: Callable[[], Session], years: Sequence[int], now: datetime
) -> list[tuple[int, bool, list[str]]]:
    """Import each year's committed seed in **one** transaction. **Blocks.**

    A malformed seed raises ``SeedError`` and, with the session closed
    uncommitted, nothing of any year is written. Returns, per year, whether a
    file existed and the gaps the panel must state.
    """
    with session_factory() as session:
        imports = [import_central_bank_year(session, year, now=now) for year in years]
        session.commit()
    return [
        (item.year, item.counts is not None, [gap.reason for gap in item.gaps])
        for item in imports
    ]


async def _calendar_central_banks(
    services: ContextServices, clock: UtcClock
) -> JobSkipped | None:
    """The committed central-bank seed for this year and ``CALENDAR_CENTRAL_BANK_YEARS_AHEAD`` more, at start and daily.

    A local file, so no vendor and no budget: running at every start costs a
    file read and an upsert that leaves unchanged rows untouched.
    """
    now = _require_utc(clock())
    year = _et_date(now).year
    last_year = year + CALENDAR_CENTRAL_BANK_YEARS_AHEAD
    imported = await asyncio.to_thread(
        _import_central_banks_blocking,
        services.session_factory,
        tuple(range(year, last_year + 1)),
        now,
    )
    for seed_year, found, gaps in imported:
        if gaps:
            logger.info(
                "the central-bank seed has gaps the calendar panel states",
                extra={
                    "event": "calendar_central_bank_gaps",
                    "year": seed_year,
                    "file": found,
                    "gaps": gaps,
                },
            )
    if not any(found for _, found, _ in imported):
        return JobSkipped(
            f"no central-bank seed file for {year} through {last_year}; nothing imported"
        )
    return None


def _central_bank_years_in_words(years_ahead: int) -> str:
    """``this year``, ``this year and next``, ``this year and the 2 after``."""
    if years_ahead <= 0:
        return "this year"
    if years_ahead == 1:
        return "this year and next"
    return f"this year and the {years_ahead} after"


def days_in_words(span: timedelta) -> str:
    """``1 day``, ``21 days`` -- never ``str(timedelta)``'s ``1 day, 0:00:00``."""
    days = span.days
    return f"{days} day" if days == 1 else f"{days} days"


def _newest_calendar_write_blocking(
    session_factory: Callable[[], Session],
    source: CalendarSource,
    kind: CalendarKind,
    tickers: frozenset[str] | None = None,
) -> datetime | None:
    """The latest ``updated_at`` of any row, live or withdrawn, of ``source``/``kind``. **Blocks.**

    ``tickers``, when given, restricts the evidence to rows whose ticker is
    one of them (an untickered row then never counts); ``None`` reads every
    row, which is the market-wide jobs' case. Compared in Python: the
    instants are few (a few hundred rows), and SQL's ``MAX`` over a
    text-stored column is the comparison ``corollary.db.types`` warns about.
    """
    with session_factory() as session:
        rows = session.execute(
            select(CalendarEvent.ticker, CalendarEvent.updated_at).where(
                CalendarEvent.source == source.value,
                CalendarEvent.kind == kind.value,
            )
        ).all()
    if tickers is None:
        return max((stamp for _, stamp in rows), default=None)
    wanted = frozenset(ticker.strip().upper() for ticker in tickers)
    return max(
        (
            stamp
            for ticker, stamp in rows
            if ticker is not None and ticker.strip().upper() in wanted
        ),
        default=None,
    )


async def _calendar_catch_up(
    services: ContextServices,
    clock: UtcClock,
    run: JobBody,
    *,
    schedule: AtTime,
    source: CalendarSource,
    kind: CalendarKind,
    universe: UniverseSource | None = None,
) -> JobSkipped | None:
    """At start: fetch unless a row was written since the job's latest slot.

    The FRED/SPDR pattern -- decide from the rows. There is no fetch log, so
    the evidence is the newest ``updated_at`` of the job's source and kind
    (an insert, a change and a withdrawal all stamp it; an unchanged row does
    not). That is never *later* than the last successful fetch, so it errs
    only towards fetching, and a stale window is never mistaken for a fresh
    one.

    **Since the latest slot, not "under a day old"** (owner, 2026-12-22;
    step 9 spec, *Not verified* 9). The launcher starts the app at the same
    wall time every day, and a sweep stamps its rows seconds after that
    day's check, so under a one-day age the next morning's check found them
    23 h 59 m old and skipped. When the job's slot had already passed (the
    07:00 launch and earnings' 07:00 slot; the dividends skip on 2026-12-17
    under the 08:30 launch), nothing fetched that day. The latest slot at
    or before now (:meth:`AtTime.last_run`) is the run that should have
    happened most recently: a row written since was written by it or later,
    and a row written before it, however recent, cannot vouch for it. A
    start just before a slot finds yesterday's sweep after yesterday's slot
    and leaves the fetching to today's. No slot in the horizon fetches.

    **A stated deviation from "catch up only when stale".** A *quiet* feed --
    the vendor answered and changed nothing since the latest slot -- leaves
    no newer stamp, so every restart after that slot fetches again until
    something changes. An *empty* feed -- nothing ever stored for this source
    and kind, say no IPO in the window -- has no stamp at all and costs
    exactly the same: one fetch per restart per job, never more (one request;
    for earnings one sweep, a request per day of its window), pinned by
    ``test_a_quiet_feed_and_an_empty_feed_each_cost_one_request_per_restart``.
    Most sweeps are quiet: from 2026-12-16 to 12-22 the earnings and IPO
    windows were empty and FRED's release dates unchanged on every run, so
    those jobs fetched at every start under the one-day rule as well. That
    rule saved a fetch only on a restart within a day of a change. One start
    a day (the launchers) is well within the feeds table's budget; a
    ``dev_app --reload`` session pays it on every save. The proper fix is a
    persisted per-job fetch record, read here instead of the rows' stamps;
    it is **deferred** (a new table, unit 7.2c-2 review), not forgotten.

    **The per-ticker jobs read only the watch universe's rows** (``universe``
    given: earnings and dividends; cash-session unit 2b audit). A woken run
    (:func:`_cash_only_scope`) writes rows for the Cash-only tickers alone
    and stamps that instant, so counted here it would vouch for a sweep that
    never happened: a 07:00 sweep fails, a woken run succeeds at 14:00, and
    an 18:00 restart would skip as "fresh" while the watch universe's rows
    are a day old. The universe is built here, at start, and no Cash session
    survives a restart (rule 5), so it holds no Cash-only ticker; a row
    outside it is not evidence. A legitimate row wrongly left out (a ticker
    dropped from the watch list since) only makes the catch-up fetch, the
    safe direction above. The one way back the other way is a Cash-only
    ticker written by a woken run and *since added* to the watch universe:
    its row then vouches for the sweep. It can join three ways between the
    woken run and the restart, inside one period -- a manual watch, a paper
    position opened in that name (if the paper refresher's first read lands
    before this universe is built), or an SPDR seed rebuild that makes it a
    leader. Each costs at most one day's staleness until the daily slot (the
    restart adds none; it only fails to recover a gap), though the panel then
    reads ``fresh_at_start`` as of the woken stamp; the persisted fetch
    record above closes it too. The market-wide jobs (IPO, FRED) are never
    woken and keep reading every row of their source and kind.
    """
    # Read first: the scheduler asks for the first slot from the instant
    # just before this catch-up, so the decision is made at that instant too.
    # Read after the universe build and the query, it could fall past a slot
    # those straddled; the catch-up would then fetch and the slot sweep again
    # straight after it (PR #85 review).
    latest_slot = schedule.last_run(_require_utc(clock()))
    tickers: frozenset[str] | None = None
    if universe is not None:
        built = await universe()
        tickers = frozenset(built.universe.symbols)
    newest = await asyncio.to_thread(
        _newest_calendar_write_blocking, services.session_factory, source, kind, tickers
    )
    if newest is not None and latest_slot is not None and newest >= latest_slot:
        return JobSkipped(
            f"the newest stored {source.value} {kind.value} row was written at "
            f"{newest.isoformat()}, since this job's latest slot, "
            f"{latest_slot.isoformat()}; the start-up catch-up does not fetch "
            "again, and the next slot will",
            fresh_as_of=newest,
        )
    return await run()


def _calendar_jobs(
    services: ContextServices,
    universe: UniverseSource,
    clock: UtcClock,
    plan: ReleaseAttemptPlan | None = None,
) -> list[ScheduledJob]:
    """The five calendar jobs. ``universe`` is the news jobs' watch-universe build.

    ``plan`` is ``econ_first_prints``'s, which ``calendar_releases`` adds the
    releases it stores to (:class:`ReleaseAttemptPlan`); ``None`` only where
    the job set is built without that job.
    """

    def catch_up(
        run: JobBody,
        schedule: AtTime,
        source: CalendarSource,
        kind: CalendarKind,
        *,
        per_ticker: bool = False,
    ) -> JobBody:
        # ``schedule`` is the job's own: the catch-up asks whether a row was
        # written since its latest slot. ``per_ticker``: freshness is judged
        # from the watch universe's rows only, so a woken Cash-only write is
        # never a sweep's evidence.
        return functools.partial(
            _calendar_catch_up,
            services,
            clock,
            run,
            schedule=schedule,
            source=source,
            kind=kind,
            universe=universe if per_ticker else None,
        )

    earnings_at = AtTime(CALENDAR_EARNINGS_AT, every_day)
    ipo_at = AtTime(CALENDAR_IPO_AT, every_day)
    dividends_at = AtTime(CALENDAR_DIVIDENDS_AT, every_day)
    releases_at = AtTime(CALENDAR_RELEASES_AT, trading_days)

    earnings: JobBody = functools.partial(_calendar_earnings, services, universe, clock)
    ipos: JobBody = functools.partial(_calendar_ipos, services, clock)
    dividends: JobBody = functools.partial(_calendar_dividends, services, universe, clock)
    # The woken bodies (cash-session unit 2b): the Cash-only tickers alone.
    earnings_woken: JobBody = functools.partial(
        _calendar_earnings, services, universe, clock, cash_only=True
    )
    dividends_woken: JobBody = functools.partial(
        _calendar_dividends, services, universe, clock, cash_only=True
    )
    releases: JobBody = functools.partial(_calendar_releases, services, clock, plan)
    central_banks: JobBody = functools.partial(_calendar_central_banks, services, clock)
    return [
        ScheduledJob(
            name="calendar_earnings",
            schedule=earnings_at,
            run=earnings,
            catch_up=catch_up(
                earnings,
                earnings_at,
                CalendarSource.FINNHUB,
                CalendarKind.EARNINGS,
                per_ticker=True,
            ),
            woken=earnings_woken,
            rule=(
                "decision 7's earnings calendar for the watch universe, today to "
                f"+{days_in_words(EARNINGS_WINDOW)}; when this fails the stored "
                "earnings rows stay as they were and the panel reads them stale"
            ),
            inputs={"host": FINNHUB_HOST, "endpoint": "/calendar/earnings"},
        ),
        ScheduledJob(
            name="calendar_ipo",
            schedule=ipo_at,
            run=ipos,
            catch_up=catch_up(ipos, ipo_at, CalendarSource.FINNHUB, CalendarKind.IPO),
            rule=(
                "Q15's upcoming IPOs, market-wide, today to "
                f"+{days_in_words(IPO_WINDOW)}; a 403 is a "
                "premium refusal for the owner (CalendarAccessDenied); when this "
                "fails the stored IPO rows stay as they were"
            ),
            inputs={"host": FINNHUB_HOST, "endpoint": "/calendar/ipo"},
        ),
        ScheduledJob(
            name="calendar_dividends",
            schedule=dividends_at,
            run=dividends,
            catch_up=catch_up(
                dividends,
                dividends_at,
                CalendarSource.ALPACA,
                CalendarKind.DIVIDEND,
                per_ticker=True,
            ),
            woken=dividends_woken,
            rule=(
                "decision 7's announced cash dividends for the watch universe, "
                f"ex-dates today to +{days_in_words(DIVIDEND_EX_DATE_HORIZON)}; a "
                "failed read is a failure, never 'none announced', and the stored "
                "rows stay. REST corporate "
                "actions, never a rule 9 input"
            ),
            inputs={
                "host": ALPACA_DATA_HOST,
                "endpoint": "/v1/corporate-actions",
                "types": "cash_dividend",
            },
        ),
        ScheduledJob(
            name="calendar_releases",
            schedule=releases_at,
            run=releases,
            catch_up=catch_up(releases, releases_at, CalendarSource.FRED, CalendarKind.ECONOMIC),
            rule=(
                "Q3's economic calendar: FRED release dates for the next "
                f"{days_in_words(timedelta(days=FRED_RELEASES_HORIZON_DAYS))} "
                "at the committed table's ET times; when this fails the stored "
                "release rows stay as they were"
            ),
            inputs={"host": FRED_HOST, "endpoint": "/fred/releases/dates"},
        ),
        ScheduledJob(
            name="calendar_central_banks",
            schedule=AtTime(CALENDAR_CENTRAL_BANKS_AT, every_day),
            run=central_banks,
            # A local file: imported at every start, unconditionally.
            catch_up=central_banks,
            rule=(
                "decision 8's committed central-bank seed for "
                f"{_central_bank_years_in_words(CALENDAR_CENTRAL_BANK_YEARS_AHEAD)}; "
                "when this fails (a malformed file) nothing of any of those years "
                "is written and the stored rows stay"
            ),
            inputs={"host": "local", "seed": "corollary/data/seeds/central_banks_<year>.csv"},
        ),
    ]


# -- economic first prints (spec R8, unit U6e) ------------------------------

ECON_FIRST_PRINTS_JOB: Final = "econ_first_prints"

_NO_FRED_VINTAGES: Final = (
    f"FRED is unavailable ({FRED_API_KEY_ENV} is unset); no economic first print "
    "was fetched"
)


class EconFirstPrintsFailed(RuntimeError):
    """One or more releases' attempts in a run were errors. Raised **after** every due release ran.

    So the job's status reads failing -- a revoked key fails every attempt --
    while one release's failure never stopped another's attempt. Carries the
    release ids and error types only: each attempt's scrubbed detail is in
    ``econ_release_fetch`` and the attempt's own log record.
    """


def _first_prints_summary(run: FirstPrintsRun) -> str:
    parts = []
    for failed in run.errors:
        kind = "unrecorded" if failed.unrecorded else "bug" if failed.bug else "error"
        detail = failed.attempt.detail or ""
        error_type = detail.partition(":")[0].strip() or "unknown error"
        parts.append(
            f"release {failed.release_id} on {failed.release_date.isoformat()} "
            f"({failed.series_id}): {kind}, {error_type}"
        )
    return (
        f"{len(run.errors)} of {len(run.attempted)} economic first-print attempts "
        f"failed: {'; '.join(parts)}"
    )


async def _econ_first_prints(
    services: ContextServices, clock: UtcClock, plan: ReleaseAttemptPlan
) -> JobSkipped | None:
    """Attempt every stored economic release that is due now (R8). The body and its catch-up.

    No FRED key: a skip, before any read. Otherwise the committed econ seeds
    are loaded on a worker thread -- a refused seed raises ``SeedError`` and
    fails the run, as ``calendar_releases`` does; it is **not** caught here --
    and :func:`~corollary.data.econ_first_prints.fill_first_prints` attempts
    each due release in its own transaction. The plan is replaced with what
    is still pending, so the schedule wakes for the next release-day slot --
    keeping whatever ``calendar_releases`` added while this run was reading
    and fetching (:meth:`ReleaseAttemptPlan.begin`). With no source the plan
    is emptied: a job that can fetch nothing has no release-day grid to wake
    on, and the refresh's additions must not pile up behind it.
    """
    source = services.fred_vintages
    if source is None:
        plan.replace(())
        return JobSkipped(_NO_FRED_VINTAGES)
    plan.begin()
    seeds = await asyncio.to_thread(load_econ_release_seeds)
    run = await fill_first_prints(source, services.session_factory, seeds, clock=clock)
    plan.replace(run.pending)
    if run.errors:
        raise EconFirstPrintsFailed(_first_prints_summary(run))
    if not run.attempted:
        now = _require_utc(clock())
        return JobSkipped(
            f"no stored economic release was due an attempt at {now.isoformat()}; "
            f"{len(run.pending)} still to be fetched on their release day"
        )
    return None


def _econ_first_prints_job(
    services: ContextServices, clock: UtcClock, plan: ReleaseAttemptPlan | None = None
) -> ScheduledJob:
    """``econ_first_prints``: its schedule and body share one :class:`ReleaseAttemptPlan`.

    So does ``calendar_releases``, when :func:`context_jobs` hands both the
    same plan; its :attr:`~ReleaseAttemptPlan.changed` is this job's
    :attr:`~ScheduledJob.replan`, so a release stored mid-sleep re-plans it.
    """
    plan = ReleaseAttemptPlan() if plan is None else plan
    body: JobBody = functools.partial(_econ_first_prints, services, clock, plan)
    return ScheduledJob(
        name=ECON_FIRST_PRINTS_JOB,
        schedule=EconFirstPrintCadence(plan),
        run=body,
        replan=plan.changed,
        # The same body: it decides from the stored attempts what is due, so a
        # restart fetches a slot it missed and nothing it already tried.
        catch_up=body,
        rule=(
            "spec R8's economic first prints: each stored release's figure from "
            "FRED's release-day vintage, at its ET time + 10 min then every 30 min "
            "until 18:00 ET, and a 10:00 ET catch-up on trading days for every "
            "unfilled release already out; when this fails the row keeps saying "
            "awaiting, and after 7 days why it has no value. Never a rule 9 input"
        ),
        inputs={"host": FRED_HOST, "endpoint": "/fred/series/observations", "query": "vintage"},
    )


# -- the composite's price components (Phase 3 step 8, U5, C13) --------------

COMPOSITE_PRICES_JOB: Final = "composite_prices"
#: C13: an hour after each session's **calendar** close -- C14's own
#: ``AS_OF_DELAY``, so at the slot instant ``expected_as_of`` is the slot's
#: own session (a half-day's 13:00 ET close runs at 14:00 ET). The scheduler
#: never runs a slot before its instant: ``_sleep_until`` re-reads the clock
#: after every sleep and returns only once ``due - now <= 0``, so a sleep that
#: wakes early sleeps again, and the body's own clock reading is later still.
COMPOSITE_PRICES_AFTER_CLOSE: Final = AS_OF_DELAY
COMPOSITE_PRICES_RULE: Final = (
    "the Fear & Greed composite's momentum, strength, breadth and safe_haven "
    "raws (C2) from daily bars an hour after each close, then fred_macro's "
    "VIXCLS and BAMLH0A0HYM2 fetch (C13); either part failing leaves the "
    "other to run, the composite reads the last stored rows with their "
    "dates, and the next close's slot runs both again. Never a rule 9 input"
)
_NO_MACRO_PRICES: Final = (
    "no Alpaca market-data provider (the paper keys are unset), so no daily "
    "bars: the four price components were not computed"
)
_MACRO_PRICES_UNUSABLE: Final = (
    "the market-data provider offers no daily bars or no historical feed "
    "name (logged at start-up as composite_prices_source_unusable), so the "
    "four price components were not computed"
)


def _no_macro_prices(services: ContextServices) -> JobSkipped:
    """Why the prices part has no source: no provider at all, or one that lacks bars.

    Only the first is the paper keys; blaming them for the second sends
    the reader to ``.env`` for a fault that is in the provider.
    """
    return JobSkipped(_NO_MACRO_PRICES if services.alpaca is None else _MACRO_PRICES_UNUSABLE)


def _prices_seed(services: ContextServices) -> SeedLoader:
    """The services' SPDR seed loader, in the shape ``run_composite_prices`` takes.

    ``services.seed_loader`` -- in production ``app.state.spdr_seed_loader`` --
    so the composite's universe is the seed the watch routes read. It opens
    its own session, so it is safe on ``run_composite_prices``' worker thread.
    """
    loader = services.seed_loader
    assert loader is not None  # filled by ContextServices.__post_init__

    def load(_session_factory: Callable[[], Session]) -> UniverseSeed | None:
        return loader()

    return load


async def _composite_prices_part(
    services: ContextServices, now: datetime, correlation_id: str
) -> PricesRunReport | JobSkipped:
    """The prices part: C14's latest completed session at ``now``, computed and stored."""
    source = services.macro_prices
    if source is None:
        return _no_macro_prices(services)
    return await run_composite_prices(
        source,
        services.session_factory,
        latest_completed=expected_as_of(now),
        now=now,
        load_seed=_prices_seed(services),
        correlation_id=correlation_id,
    )


def _log_composite_part_failed(
    part: str, exc: Exception, *, correlation_id: str, at: datetime
) -> None:
    """One part's failure: the rule, the part, the exception **type** -- never its text.

    The text can carry a request URL, and FRED's key travels in the query
    string. The scheduler's own failure record (with the redacted detail)
    follows when the run re-raises.
    """
    logger.error(
        "a composite_prices part failed; the other part still runs",
        extra={
            "event": "composite_prices_part_failed",
            "job": COMPOSITE_PRICES_JOB,
            "rule": COMPOSITE_PRICES_RULE,
            "part": part,
            "error_type": type(exc).__name__,
            "correlation_id": correlation_id,
            "at": at.isoformat(),
        },
    )


def _fred_in_words(outcome: FredMacroRefreshed | NotRefreshed | None, failed: bool) -> str:
    if failed:
        return "failed"
    if outcome is None:
        return "not called"
    if isinstance(outcome, NotRefreshed):
        return f"not refreshed: {outcome.reason}"
    return "refreshed"


def _log_composite_summary(
    *,
    phase: str,
    prices: PricesRunReport | JobSkipped | None,
    fred: FredMacroRefreshed | NotRefreshed | None,
    failed_parts: Sequence[str],
    correlation_id: str,
    at: datetime,
) -> None:
    """The run's one summary line: what each part did, under the run's one id.

    ``written`` counts rows per component; ``strength_ineligible`` is how many
    seed names were not eligible for strength (the live Done-when). ERROR when
    a part failed, so the line names every part that did -- the scheduler's
    record that follows names only the first.
    """
    report = prices if isinstance(prices, PricesRunReport) else None
    if "prices" in failed_parts:
        prices_words = "failed"
    elif report is None:
        prices_words = "skipped"
    else:
        prices_words = "ran"
    fred_words = _fred_in_words(fred, "fred_macro" in failed_parts)
    logger.log(
        logging.ERROR if failed_parts else logging.INFO,
        "composite_prices %s: prices %s, fred_macro %s",
        phase,
        prices_words,
        fred_words,
        extra={
            "event": "composite_prices_ran",
            "job": COMPOSITE_PRICES_JOB,
            "phase": phase,
            "correlation_id": correlation_id,
            "failed_parts": list(failed_parts),
            "latest_completed": (
                None if report is None else report.latest_completed.isoformat()
            ),
            "feed": None if report is None else report.feed,
            "written": (
                None
                if report is None
                else {o.component.value: o.written for o in report.outcomes}
            ),
            "no_value": (
                None
                if report is None
                else {o.component.value: o.no_value for o in report.outcomes}
            ),
            "components_skipped": (
                None
                if report is None
                else {o.component.value: o.skipped for o in report.outcomes if o.skipped}
            ),
            "prices_skipped": prices.reason if isinstance(prices, JobSkipped) else None,
            "universe_as_of": (
                None
                if report is None or report.universe_as_of is None
                else report.universe_as_of.isoformat()
            ),
            "universe_size": None if report is None else report.universe_size,
            "strength_ineligible": None if report is None else report.strength_ineligible,
            "fetch_calls": None if report is None else report.fetch_calls,
            "fred": fred_words,
            "at": at.isoformat(),
        },
    )


async def _composite_prices(services: ContextServices, clock: UtcClock) -> JobSkipped | None:
    """The after-close body: the prices part, then ``fred_macro``'s fetch, **each regardless**.

    C13 refused one combined job because one outage would stop the other's
    components, so a failure of either part is logged and the other still
    runs; only then does the run re-raise the first failure, so the
    scheduler records it with the job's rule and inputs. ``fred=None``
    (``NotRefreshed``) is not a failure. A skip only when both parts skipped.

    ``now`` is read once, here, after the scheduler has woken at or past the
    slot, and both the prices part's ``latest_completed`` and its ``now``
    come from that one reading.
    """
    run_id = str(uuid.uuid4())
    now = _require_utc(clock())
    failures: list[tuple[str, Exception]] = []
    prices: PricesRunReport | JobSkipped | None = None
    fred: FredMacroRefreshed | NotRefreshed | None = None
    try:
        prices = await _composite_prices_part(services, now, run_id)
    except Exception as exc:
        failures.append(("prices", exc))
        _log_composite_part_failed("prices", exc, correlation_id=run_id, at=now)
    try:
        fred = await refresh_fred_macro(
            fred=services.fred, session_factory=services.session_factory, now=clock
        )
    except Exception as exc:
        failures.append(("fred_macro", exc))
        _log_composite_part_failed("fred_macro", exc, correlation_id=run_id, at=now)
    _log_composite_summary(
        phase="after_close",
        prices=prices,
        fred=fred,
        failed_parts=[part for part, _ in failures],
        correlation_id=run_id,
        at=now,
    )
    if failures:
        raise failures[0][1]
    if isinstance(prices, JobSkipped) and isinstance(fred, NotRefreshed):
        return JobSkipped(f"{prices.reason}; {fred.reason}")
    return None


def _newest_component_dates_blocking(
    session_factory: Callable[[], Session],
) -> dict[ComponentKey, date]:
    with session_factory() as session:
        return newest_dates(session)


async def _composite_prices_catch_up(
    services: ContextServices, clock: UtcClock
) -> JobSkipped | None:
    """The start-up catch-up: the prices part when C13's condition holds -- the history load.

    Runs when any of the four components' newest row is older than C14's
    latest completed session, a component with no rows included (an empty
    one loads its whole window, ``load_start`` through that session). Never
    calls FRED: ``fred_macro`` catches up in its own job. Otherwise a skip
    naming the newest dates, and a restart once all four are current does
    not re-fetch.

    **A restart does re-fetch while any component cannot land** -- the
    historical feed is not ``sip``, there is no SPDR seed yet, or SPY's or
    TLT's bar for the latest session is missing. That component's newest row
    stays behind C14's session, so C13's condition holds again on every
    start, ``dev_app``'s ``--reload`` saves included, and each re-runs the
    prices part: roughly 3 to 28 requests against ``data.``'s rate-limited
    bucket per restart, until the cause clears. Deliberate: C13 states the
    condition per component, and a component that cannot land is exactly
    the one still owed.
    """
    if services.macro_prices is None:
        return _no_macro_prices(services)
    now = _require_utc(clock())
    latest = expected_as_of(now)
    newest = await asyncio.to_thread(
        _newest_component_dates_blocking, services.session_factory
    )
    if not needs_catch_up(newest, latest):
        stored = ", ".join(
            f"{component.value} {newest[component].isoformat()}"
            for component in PRICE_COMPONENTS
        )
        return JobSkipped(
            f"the four price components are current through {latest.isoformat()} "
            f"(newest rows: {stored})"
        )
    run_id = str(uuid.uuid4())
    try:
        prices = await _composite_prices_part(services, now, run_id)
    except Exception as exc:
        _log_composite_part_failed("prices", exc, correlation_id=run_id, at=now)
        _log_composite_summary(
            phase="catch_up",
            prices=None,
            fred=None,
            failed_parts=["prices"],
            correlation_id=run_id,
            at=now,
        )
        raise
    _log_composite_summary(
        phase="catch_up",
        prices=prices,
        fred=None,
        failed_parts=[],
        correlation_id=run_id,
        at=now,
    )
    return prices if isinstance(prices, JobSkipped) else None


def _composite_prices_job(services: ContextServices, clock: UtcClock) -> ScheduledJob:
    """``composite_prices`` (C13): an hour after each close, with a start-up history load."""
    return ScheduledJob(
        name=COMPOSITE_PRICES_JOB,
        schedule=AfterClose(COMPOSITE_PRICES_AFTER_CLOSE, trading_days),
        run=functools.partial(_composite_prices, services, clock),
        catch_up=functools.partial(_composite_prices_catch_up, services, clock),
        rule=COMPOSITE_PRICES_RULE,
        inputs={
            "host": ALPACA_DATA_HOST,
            "endpoint": "/v2/stocks/bars",
            "symbols": "SPY, TLT and the SPDR seed universe",
            "also": (
                f"{FRED_HOST} /fred/series/observations "
                f"{' and '.join(FRED_MACRO_SERIES)} (fred_macro's fetch)"
            ),
        },
    )


# -- the composite's put/call component (Phase 3 step 8, U6, C4/C13) ---------

COMPOSITE_PUT_CALL_JOB: Final = "composite_put_call"
#: C4/C13: the same slot as ``composite_prices`` -- an hour after the
#: session's **calendar** close, 17:00 ET or 14:00 ET on a half-day. SPY
#: options trade to 16:15 and the indicative feed runs 15 minutes late, so
#: this is the earliest slot holding the whole session. At the slot instant
#: ``expected_as_of`` is the slot's own session.
COMPOSITE_PUT_CALL_AFTER_CLOSE: Final = AS_OF_DELAY
#: The retries after that slot, on the same evening only, and **only after a
#: transient failure** -- a read that raised (network, a failed page, a
#: 429/5xx, ``database is locked``) -- or no contract dated on the session,
#: which can be "not yet" (U0 item 1): every 15 minutes, the last strictly
#: before midnight ET ending the session's date (``put_call.read_window_end``,
#: the window U0 measured as sound), then one closing slot at midnight ET that
#: reads nothing and logs a session still without a row as a gap (a read that
#: raises at or after midnight, once the written-once check has found no row,
#: logs it itself, since the scheduler then skips
#: the closing slot as past). An empty chain or U1's other ``NoValue`` (zero
#: call volume) is final for the session (:class:`_PutCallEvening`):
#: logged once, and the later slots read nothing. So do the slots once the row
#: is written: a DB read and a DEBUG line each. How many retries an evening
#: gets is the process's uptime, not a constant: up all evening, at most 28
#: chain reads (40 on a half-day) on ``data.``'s bucket; under the unattended
#: weekday session, which stops at 18:05 ET, five on a full day (17:00 to
#: 18:00 ET) and 17 on a half-day (14:00 to 18:00 ET).
COMPOSITE_PUT_CALL_RETRY_EVERY: Final = timedelta(minutes=15)
COMPOSITE_PUT_CALL_RULE: Final = (
    "the Fear & Greed composite's put_call raw (C4): SPY's put over call "
    "dailyBar volume, over the contracts dated on the session, from one chain "
    "snapshot an hour after each close (17:00 ET, 14:00 ET on a half-day); "
    "written once per session. A read that failed with an exception (network, "
    "a failed page, a 429/5xx, a locked database) is retried every 15 minutes "
    "that evening while the process is up, up to midnight ET ending the "
    "session's date, so the number of tries depends on the close and on when "
    "the process stops (the unattended weekday session stops at 18:05 ET). So "
    "is no contract dated on the session, which can mean the feed has not yet "
    "re-dated the session's bars: logged at WARNING the first time, DEBUG "
    "after. An empty chain or zero call volume is final for the session: "
    "logged once and not read again that evening. When no snapshot is taken "
    "before midnight ET ending the session's date, the session is a gap -- "
    "there is no next-morning catch-up -- logged at midnight ET if the process "
    "is up then, otherwise by the next start's gap check (under the unattended "
    "weekday session, stopped at 18:05 ET, that is the next start); the "
    "composite reads the last stored rows with their dates. Never a rule 9 input"
)
_NO_PUT_CALL_SOURCE: Final = (
    "no Alpaca market-data provider (the paper keys are unset), so no option "
    "chain: put_call was not computed"
)
_PUT_CALL_SOURCE_UNUSABLE: Final = (
    "the market-data provider lacks daily bars, option snapshots or the "
    "historical feed's name (logged at start-up as "
    "composite_prices_source_unusable), so put_call was not computed"
)
#: Start-up's ``composite_prices_source_unusable`` check never reads
#: ``feeds.options`` (tying it in would disable the prices job too), so the
#: put/call body checks it itself and skips with this reason.
_NO_OPTIONS_FEED: Final = (
    "the market-data provider names no options feed (feeds.options; start-up "
    "does not check it), so put_call was not computed and the chain was not read"
)


#: The outcomes that are final for their session (U6 review, 2026-12-09):
#: each is logged once, with its rule, by ``put_call`` -- and the closing
#: slot's ``GAP`` is the gap record -- so the later slots that evening read
#: nothing and repeat nothing. ``ALREADY_WRITTEN`` is not here: it is the
#: stored row that answers it, every slot, and it is already quiet. A raised
#: exception is not an outcome at all, and retries. ``NO_VALUE`` is final
#: except for U1's ``NO_CONTRACTS_ON_SESSION``, which retries too
#: (``_composite_put_call``).
_PUT_CALL_FINAL_OUTCOMES: Final = frozenset(
    {
        PutCallOutcome.EMPTY_CHAIN,
        PutCallOutcome.NO_VALUE,
        PutCallOutcome.GAP,
        PutCallOutcome.AFTER_READ_WINDOW,
    }
)


@dataclass(slots=True)
class _PutCallEvening:
    """Which sessions this process has already settled, and the reason it logged.

    **Process memory, deliberately**: it decides only what is fetched and
    what is logged again, never what is written -- the row's written-once
    check reads the store every time. Filled by a final outcome
    (:data:`_PUT_CALL_FINAL_OUTCOMES`), by a missing source, or by a read
    that raised at or after the session's window end (its gap), keyed by the
    session; read before anything is fetched, so a settled session's later
    slots are a quiet skip (DEBUG). A restart starts it empty, so a restart
    inside the window -- a ``--reload`` save included -- reads that session's
    chain once more at start-up, and logs the outcome once more.
    One entry per session the process saw: a year is ~250.
    """

    settled: dict[date, str] = field(default_factory=dict)
    #: Sessions whose no-contract-dated-on-the-session outcome was logged at
    #: WARNING. Not settled -- that outcome retries -- so its repeats are
    #: DEBUG and the closing slot still logs the gap.
    no_contracts_logged: set[date] = field(default_factory=set)

    def repeat(self, session: date) -> JobSkipped | None:
        """The quiet skip for a session already settled, or ``None``."""
        reason = self.settled.get(session)
        if reason is None:
            return None
        return JobSkipped(
            f"put_call for {session.isoformat()} was settled earlier this evening and "
            f"is not read again: {reason}",
            quiet=True,
        )

    def settle(self, session: date, skip: JobSkipped) -> JobSkipped:
        self.settled[session] = skip.reason
        return skip


def _no_put_call_source(services: ContextServices) -> JobSkipped:
    """Why put_call has no source: no provider at all, or one that lacks the chain.

    Separate from :func:`_no_macro_prices` only in its words: that one names
    the four price components, and this job computes none of them.
    """
    return JobSkipped(
        _NO_PUT_CALL_SOURCE if services.alpaca is None else _PUT_CALL_SOURCE_UNUSABLE
    )


def _log_put_call_summary(report: PutCallRunReport, *, quiet: bool) -> None:
    """The run's one summary line, under the run's correlation id.

    DEBUG when ``quiet``: ``already_written``, which the retry slots reach
    every 15 minutes once the session's row is stored and is no rejection,
    and a repeat of an outcome already said at WARNING for the session.
    """
    counts = report.counts
    log = logger.debug if quiet else logger.info
    log(
        "composite_put_call after_close: %s for %s",
        report.outcome.value,
        report.session,
        extra={
            "event": "composite_put_call_ran",
            "job": COMPOSITE_PUT_CALL_JOB,
            "correlation_id": report.correlation_id,
            "outcome": report.outcome.value,
            "session": report.session.isoformat(),
            "feed": report.feed,
            "value": None if report.value is None else str(report.value),
            "members": report.members,
            "counts": None if counts is None else counts.as_log(),
            "detail": report.detail,
            "next_open": report.next_open.isoformat(),
            "read_window_end": report.read_window_end.isoformat(),
            "fetched_at": None if report.fetched_at is None else report.fetched_at.isoformat(),
        },
    )


async def _composite_put_call(
    services: ContextServices, clock: UtcClock, evening: _PutCallEvening
) -> JobSkipped | None:
    """The after-close body: one SPY chain read, one ``put_call`` row (C4).

    ``None`` when a row was written; otherwise a :class:`JobSkipped` naming
    why not (written already, a gap, an empty chain, U1's ``NoValue``), each
    already logged with its rule by ``put_call``. Written already is a
    *quiet* skip: the retry slots reach it every evening. A fetch failure
    raises, so the scheduler records it with this job's rule and inputs; no
    row is touched, and the next retry slot tries again. **Two** outcomes
    retry: a raise, and U1's no contract dated on the session, which can be
    "not yet" at 17:00 if the feed has not re-dated the session's
    ``dailyBar``s (U0 item 1) -- said at WARNING the first time for a
    session and at DEBUG after, and never settled, so the closing slot logs
    the session a gap if no row lands. Every other no-row outcome, and a
    missing source, settles the session in ``evening``: said once, and each
    later slot for that session is a quiet skip that fetches nothing.

    A read that raises when the clock is already at or past the session's
    read window's end, after the written-once check has answered that no row
    is stored, logs the session's gap here, once, and settles it before
    re-raising (a raise from that check itself is the scheduler's failure
    record alone: nothing said the session is unwritten): the scheduler skips a slot already past, so the
    closing slot would not run to log it, and the start-up check cannot
    once a later session's row is written.
    """
    session = expected_as_of(_require_utc(clock()))
    repeat = evening.repeat(session)
    if repeat is not None:
        return repeat
    source = services.macro_prices
    if source is None:
        return evening.settle(session, _no_put_call_source(services))
    if not isinstance(getattr(source.feeds, "options", None), str):
        return evening.settle(session, JobSkipped(_NO_OPTIONS_FEED))
    correlation_id = str(uuid.uuid4())
    no_value_logged = session in evening.no_contracts_logged
    # Filled only once the written-once check has answered "no row": a
    # raise before that (the check's own read, ``database is locked``) says
    # nothing about the session, so it is no gap.
    no_row: list[date] = []
    try:
        report = await run_composite_put_call(
            source,
            services.session_factory,
            clock=lambda: _require_utc(clock()),
            correlation_id=correlation_id,
            no_value_logged=no_value_logged,
            on_no_row=lambda: no_row.append(session),
        )
    except Exception as exc:
        failed_at = _require_utc(clock())
        if no_row and failed_at >= read_window_end(session):
            evening.settle(
                session,
                JobSkipped(_log_put_call_late_failure_gap(session, exc, failed_at, correlation_id)),
            )
        raise
    retries = (
        report.outcome is PutCallOutcome.NO_VALUE
        and report.no_value_rule is NoValueRule.NO_CONTRACTS_ON_SESSION
    )
    quiet = report.outcome is PutCallOutcome.ALREADY_WRITTEN or (retries and no_value_logged)
    _log_put_call_summary(report, quiet=quiet)
    if report.outcome is PutCallOutcome.WRITTEN:
        return None
    skip = JobSkipped(f"put_call for {report.session.isoformat()}: {report.detail}", quiet=quiet)
    if retries:
        evening.no_contracts_logged.add(report.session)
        return skip
    if report.outcome in _PUT_CALL_FINAL_OUTCOMES:
        # ``report.session``, which the run fixed from its own clock reading.
        return evening.settle(report.session, skip)
    return skip


def _log_put_call_late_failure_gap(
    session: date, exc: Exception, failed_at: datetime, correlation_id: str
) -> str:
    """A read that raised at or after its session's window end: the session's gap.

    Logged with :data:`put_call.GAP_RULE`, the session, the window's end and
    the instant, under the failed run's correlation id. The exception's type
    only: its text could carry a request URL. Returns the reason.
    """
    window_end = read_window_end(session)
    reason = (
        f"put_call for {session.isoformat()} is a gap: the read failed "
        f"({type(exc).__name__}) at {failed_at.isoformat()}, at or after the read "
        f"window's end {window_end.isoformat()} (midnight ET ending {session}), so "
        "no later read can fill it (C4: no next-morning catch-up)"
    )
    logger.warning(
        "composite put_call gap for %s: %s; nothing written",
        session,
        reason,
        extra={
            "event": PUT_CALL_GAP_EVENT,
            "rule": PUT_CALL_GAP_RULE,
            "correlation_id": correlation_id,
            "job": COMPOSITE_PUT_CALL_JOB,
            "session": session.isoformat(),
            "read_window_end": window_end.isoformat(),
            "error": type(exc).__name__,
            "at": failed_at.isoformat(),
        },
    )
    return reason


async def _composite_put_call_catch_up(
    services: ContextServices, clock: UtcClock, evening: _PutCallEvening
) -> JobSkipped | None:
    """The start-up check: a same-evening read, **never a next-morning catch-up**.

    Every contract expiring on the session is delisted by the next morning
    (C4, U0 item 3, 2026-12-08), so a session whose read window has closed is
    a gap. ``put_call.start_up_gap`` logs any (the rule, the sessions, the
    time); it is not handed the source, so it cannot read the chain.

    Inside the latest session's own window -- its after-close slot has come
    and midnight ET ending its date has not (``put_call.readable_session``),
    a restart at 17:03, say -- this then runs the slot's body, which reads
    the chain unless the row is already written. That is the same evening's
    read U0 measured as sound, not the catch-up C4 forbids. Outside the
    window it returns the check's skip and reads nothing.

    A missing source is said here and settles the session in ``evening``,
    so the slots after it are quiet for that session.
    """
    now = _require_utc(clock())
    if services.macro_prices is None:
        return evening.settle(expected_as_of(now), _no_put_call_source(services))
    gap = await start_up_gap(
        services.session_factory, now=now, correlation_id=str(uuid.uuid4())
    )
    if readable_session(now) is None:
        return JobSkipped(gap.reason)
    return await _composite_put_call(services, clock, evening)


def _composite_put_call_job(services: ContextServices, clock: UtcClock) -> ScheduledJob:
    """``composite_put_call`` (C13): an hour after each close, retried to midnight ET.

    At start-up, the same evening's read when inside the window; otherwise
    gaps logged only. The body and the start-up share one
    :class:`_PutCallEvening`, so a session settled by either is quiet in both.
    """
    evening = _PutCallEvening()
    return ScheduledJob(
        name=COMPOSITE_PUT_CALL_JOB,
        schedule=AfterCloseUntil(
            COMPOSITE_PUT_CALL_AFTER_CLOSE,
            COMPOSITE_PUT_CALL_RETRY_EVERY,
            read_window_end,
            trading_days,
        ),
        run=functools.partial(_composite_put_call, services, clock, evening),
        catch_up=functools.partial(_composite_put_call_catch_up, services, clock, evening),
        rule=COMPOSITE_PUT_CALL_RULE,
        inputs={
            "host": ALPACA_DATA_HOST,
            "endpoint": f"/v1beta1/options/snapshots/{PUT_CALL_UNDERLYING}",
            "symbols": f"the whole {PUT_CALL_UNDERLYING} chain, root_symbol={PUT_CALL_UNDERLYING}",
        },
    )


SOCIAL_JOB: Final = "social_attention"
SOCIAL_RULE: Final = (
    "the News page's social attention panel (step 9, S1-S7): StockTwits message "
    "counts per symbol, walked forward from a stored cursor; when a request fails "
    "the cursor waits and the next slot asks again, so a failure delays the counts "
    "and loses none"
)


async def _social_attention(walker: SocialWalker) -> JobSkipped | None:
    """One ``social_attention`` slot: at most one StockTwits request (S5)."""
    idle = await walker.run()
    if isinstance(idle, WalkIdle):
        return JobSkipped(idle.reason, quiet=idle.quiet)
    return None


def _social_job(services: ContextServices, clock: UtcClock) -> ScheduledJob:
    """``social_attention`` (step 9, U4): S1's set, S4's start, S5's pace, S13's summaries."""
    walker = SocialWalker(
        session_factory=services.session_factory,
        source=services.stocktwits,
        # One set per job: a skipped position is logged once per process.
        members=functools.partial(
            social_members, services.markets, services.position_underlyings, logged=set()
        ),
        unknown=services.social_unknown,
        clock=clock,
    )
    return ScheduledJob(
        name=SOCIAL_JOB,
        schedule=SocialCadence(walker),
        run=functools.partial(_social_attention, walker),
        rule=SOCIAL_RULE,
        inputs={
            "host": STOCKTWITS_HOST,
            "endpoint": STOCKTWITS_ENDPOINT,
            "symbols": "the Markets universe plus the paper book's position underlyings (S1)",
        },
        on_cancel=walker.stopped,
    )


#: ``analyst_consensus`` (step 9, S9): 08:45 ET on trading days, inside the
#: weekday launcher's window and before the open. *Planner assumption.*
CONSENSUS_JOB: Final = "analyst_consensus"
CONSENSUS_AT: Final = time(8, 45)
#: The phase each run's INFO summary carries (U8's live Done-when reads it).
CONSENSUS_CATCH_UP_PHASE: Final = "catch_up"
CONSENSUS_SLOT_PHASE: Final = "slot"


async def _analyst_consensus(
    services: ContextServices,
    clock: UtcClock,
    sleep: Sleeper,
    *,
    failures: ConsensusFailures,
    phase: str,
) -> JobSkipped | None:
    """One ``analyst_consensus`` run, the catch-up and the slot alike (S9, S13).

    The whole body is :func:`~corollary.data.consensus_store.run_consensus`,
    which logs each failed symbol (rule 8, with the rule and inputs) and the
    run's one INFO summary itself; nothing here logs them again. Its
    :class:`ConsensusRunIncomplete` propagates, so the scheduler records the
    run as failed under this job's ``rule`` and ``inputs``.

    * No provider or no seed: a skip with the reason, at INFO -- a missing
      input, and the body logged nothing.
    * Nothing due: a quiet skip -- the routine 08:45 answer after the 07:00
      catch-up, already said by the summary at INFO.
    """
    seed_loader = services.seed_loader
    assert seed_loader is not None  # filled by ContextServices.__post_init__
    outcome = await run_consensus(
        source=services.finnhub_recommendations,
        seed_loader=seed_loader,
        session_factory=services.session_factory,
        failures=failures,
        phase=phase,
        now=clock,
        sleep=sleep,
        refusal=services.consensus_refusal,
    )
    if isinstance(outcome, ConsensusNotRun):
        return JobSkipped(outcome.reason)
    if not outcome.due:
        return JobSkipped(
            f"every one of the {outcome.leaders} current leaders was fetched "
            "recently enough; nothing was due",
            quiet=True,
        )
    return None


def _consensus_job(services: ContextServices, clock: UtcClock, sleep: Sleeper) -> ScheduledJob:
    """``analyst_consensus`` (step 9, U8): S9's slot and catch-up, S13's rule and inputs.

    **One** :class:`ConsensusFailures` per job, shared by its catch-up and its
    slot, so the 08:45 slot labels a leader the 07:00 catch-up failed on
    ``retry``. The catch-up is the same body at **every** start, never a
    no-op and never deferred to 08:45 (S9, clarified after PR #61's review).

    **No overlapping runs**, with no lock: the scheduler gives each job one
    task, which awaits the catch-up before it asks the schedule for the first
    slot and awaits each run before it asks for the next
    (:meth:`Scheduler._run_job_loop`); ``woken`` is ``None``, so nothing else
    enters the body. A catch-up that overruns 08:45 is followed at once by
    the slot, which finds the leaders it fetched fresh.
    ``tests/engine/test_consensus_job.py`` pins it.

    Never a rule 9 producer, and no notification (S13).
    """
    failures = ConsensusFailures()
    return ScheduledJob(
        name=CONSENSUS_JOB,
        schedule=AtTime(CONSENSUS_AT, trading_days),
        run=functools.partial(
            _analyst_consensus,
            services,
            clock,
            sleep,
            failures=failures,
            phase=CONSENSUS_SLOT_PHASE,
        ),
        catch_up=functools.partial(
            _analyst_consensus,
            services,
            clock,
            sleep,
            failures=failures,
            phase=CONSENSUS_CATCH_UP_PHASE,
        ),
        rule=CONSENSUS_RULE,
        inputs=CONSENSUS_INPUTS,
    )


def context_jobs(
    services: ContextServices,
    *,
    clock: UtcClock = _utc_now,
    sleep: Sleeper = asyncio.sleep,
) -> list[ScheduledJob]:
    """The Phase 3 job set. Each feed's step adds its own.

    Every job ships whatever the configuration, so the rule 9 isolation
    tests always run all of them; a job whose vendor is not configured
    returns :class:`JobSkipped` from its body. ``clock`` is the scheduler's,
    so a catch-up judges "stale" on the same clock the slots run on, and
    ``sleep`` is too, so the SPDR catch-up's bounded wait for the asset
    directory never sleeps on the wall clock under a test.

    ``calendar_releases`` and ``econ_first_prints`` share one
    :class:`ReleaseAttemptPlan`: the dates refresh adds what it stores, and
    the first-prints job, asleep, re-plans (handoff item D).
    """
    release_plan = ReleaseAttemptPlan()
    return [
        ScheduledJob(
            name="calendar_probe",
            schedule=EveryWhileOpen(timedelta(minutes=15)),
            run=_calendar_probe,
            rule=(
                "proves the context scheduler runs on the market calendar in "
                "the lifespan; feeds no page"
            ),
        ),
        ScheduledJob(
            name="fred_dgs3mo",
            schedule=AtTime(FRED_DAILY_AT, trading_days),
            run=functools.partial(_fred_dgs3mo_refresh, services),
            catch_up=functools.partial(_fred_dgs3mo_catch_up, services, clock),
            rule=(
                "the risk-free rate derived greeks are computed at (decision "
                "19); when this fails the last stored DGS3MO observation stays "
                "in use, with its date"
            ),
            inputs={
                "host": FRED_HOST,
                "endpoint": "/fred/series/observations",
                "series_id": DGS3MO_SERIES,
            },
        ),
        ScheduledJob(
            name="fred_macro",
            schedule=AtTime(FRED_MACRO_AT, trading_days),
            run=functools.partial(_fred_macro_refresh, services, clock),
            catch_up=functools.partial(_fred_macro_catch_up, services, clock),
            rule=(
                "the composite's volatility and junk_bond components from FRED "
                "VIXCLS and BAMLH0A0HYM2 (step 8, C5/C13); when this fails the "
                "stored component rows stay as they were and the next slot "
                "refetches"
            ),
            inputs={
                "host": FRED_HOST,
                "endpoint": "/fred/series/observations",
                "series_ids": ",".join(FRED_MACRO_SERIES),
            },
        ),
        *_news_jobs(services, clock),
        _spdr_job(services, clock, sleep),
        _sentiment_audit_job(services, clock, sleep),
        *_calendar_jobs(services, _watch_universe_source(services), clock, release_plan),
        _econ_first_prints_job(services, clock, release_plan),
        _composite_prices_job(services, clock),
        _composite_put_call_job(services, clock),
        _social_job(services, clock),
        _consensus_job(services, clock, sleep),
    ]


#: How the lifespan gets its scheduler. A factory for the same reason the
#: socket supervisor has one: a test hands in a wound clock.
#: Its second argument is the secrets callable failures are redacted with.
SchedulerFactory = Callable[
    [ContextServices, Callable[[], Sequence[str]]], Scheduler | None
]


def build_context_scheduler(
    services: ContextServices,
    secrets: Callable[[], Sequence[str]],
    *,
    clock: UtcClock = _utc_now,
    sleep: Sleeper = asyncio.sleep,
) -> Scheduler:
    """The shipped scheduler: :func:`context_jobs` on the real clock."""
    return Scheduler(
        context_jobs(services, clock=clock, sleep=sleep),
        secrets=secrets,
        clock=clock,
        sleep=sleep,
    )


def no_scheduler(
    services: ContextServices, secrets: Callable[[], Sequence[str]]
) -> None:
    """No context jobs at all. What a route test's app is built with.

    Explicit, and the default, for the reason ``no_socket_supervisor`` is:
    later jobs call real vendors with keys from the environment, and a test
    app must not do that by forgetting an argument.
    """
    return None
