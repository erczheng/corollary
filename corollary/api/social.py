"""The one stored-social reader both ``GET /api/news/social`` and Settings serve.

Phase 3 step 9, unit U5. Spec
``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
*API*, S1, S5, S6, S7, S13 and S14. ``corollary.api.composite`` is the
precedent: one function reads, both routes print what it read, so the News
panel and Settings' StockTwits row cannot disagree.

What it does, in order
----------------------

1. **The social set** (S1): the 26 Markets symbols plus the paper book's
   position underlyings, through ``watch_universe`` so a symbol is normalised
   and a non-equity deliverable is skipped exactly as the watch universe
   skips it. No sector leaders, no manual watches, no ``MARKET``.
2. **The panel's two windows first** (S7, U5's *What it does*): ``asOf`` from
   every walk's coverage (:func:`~corollary.data.news.social.panel_session`)
   and the overnight from the clock and the calendar
   (:func:`~corollary.data.news.social.panel_overnight`).
3. **Then each row's figures for exactly those two**, through U2's
   :func:`~corollary.data.news.social.social_panel`, over bucket rows loaded
   from the earliest window either baseline needs. Never a row's own latest
   complete window.
4. **Stale** (S13), from the rows and the calendar; **refused** (S5) and
   **unknown symbols** (S1) from what the job publishes (below).

What U4 must publish, and where
-------------------------------

The store holds coverage, buckets and cursors. Three things it does not, and
this module reads them from the job, as the contract U4 is built against:

* **The refusal** (``refusedUntil``). The ``social_attention`` job lets the
  provider's :class:`~corollary.data.providers.stocktwits.Refused` propagate
  out of its body, so the scheduler records the failure (``last_failure``,
  ``last_error_type == "Refused"``) and logs it with the job's rule and
  inputs (rule 8). Its schedule (``SocialCadence``) then answers
  ``next_run`` with **the instant counts resume**: 15 minutes on, or the end
  of the hour plus one after three refusals in an hour.

  The refusal is **the job's latest outcome** when both of these hold:
  - ``last_failure`` is later than ``last_success`` and later than
    ``last_skipped``, wherever either is set;
  - ``last_error_type == "Refused"``.

  While it is, ``last_failure`` is served to Settings as the latest refusal
  (the status keeps no record of when a pause of several refusals began),
  whatever ``next_run`` says. ``refusedUntil`` is ``JobStatus.next_run``,
  and needs one more condition: ``next_run`` is in the future. Past it, with
  no newer outcome yet, the refusal is still a refusal but has no resume
  time to serve; and a stopped job promises neither a resume time nor a
  retry.

  So any later success **or skip** ends it. A skip matters because it does
  not clear :attr:`JobStatus.failing`: a resume slot with nothing to poll
  (every walk stalled, or an empty set) is recorded as a skip, and the next
  ``next_run`` is then an ordinary slot, not a resume time (U4's finding).
* **Before the first request** (Settings' ``disconnected``): no
  ``social_cursor`` row exists, and the job has completed no run of any
  outcome (``runs + failures + skips == 0``), or no such job is scheduled.
* **Unknown symbols** (``unknownSymbol``). A ``JobStatus`` cannot carry a
  set, so the job publishes the symbols it has dropped for a 404 on
  ``app.state.social_unknown_symbols``: any object with
  ``current() -> Collection[str]`` (:class:`UnknownSymbolSource`), defined
  outside ``corollary.api`` so the job's rule 9 import scan stays clean.
  Absent, no symbol is unknown.

Stale is **not** read from the job: S13 derives it from the rows and the
calendar, never ``Scheduler.status()``.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Final, Protocol

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from corollary.api.routes.markets import UNIVERSE_SYMBOLS
from corollary.api.schemas import (
    DataSourceStatus,
    SocialAttention,
    SocialBaseline,
    SocialIncompleteReason,
    SocialOvernight,
    SocialReason,
    SocialRow,
    SocialToday,
    SocialWindow,
    SocialWindowStatus,
)
from corollary.data.news.social import (
    BASELINE_NEEDS,
    BASELINE_SPAN,
    NYSE_CALENDAR,
    Figure,
    IncompleteReason,
    Observation,
    Panel,
    PanelOvernight,
    PanelRow,
    SessionCalendar,
    SymbolCounts,
    Window,
    WindowStatus,
    overnight_window,
    panel_overnight,
    panel_session,
    session_in_progress,
    session_window,
    sessions_before,
    social_panel,
)
from corollary.data.news.social_store import load_symbol_counts
from corollary.data.news.signals import EASTERN
from corollary.data.news.watchlist import MARKET_TICKER, Membership, watch_universe
from corollary.data.providers.stocktwits import Refused
from corollary.data.seeds import normalize_symbol
from corollary.db.models import SocialCursor
from corollary.engine.scheduler import JobStatus

__all__ = [
    "SOCIAL_JOB",
    "STALE_AFTER",
    "RowsBoundTooLate",
    "SocialRead",
    "UnknownSymbolSource",
    "read_social",
    "social_response",
    "social_read_failed",
    "social_source",
    "social_unknown_symbols",
]

logger = logging.getLogger(__name__)

#: The scheduler's name for U4's job (S13).
SOCIAL_JOB: Final = "social_attention"
#: S13: the expected session is the latest whose close passed by this much.
STALE_AFTER: Final = timedelta(hours=2)
#: What the scheduler records for a refusal: the provider's error type's name.
REFUSED_ERROR: Final = Refused.__name__
#: Settings' source name.
SOURCE_NAME: Final = "StockTwits (social)"

_EASTERN_SEARCH_DAYS: Final = 14
_STATUS: Final[Mapping[WindowStatus, SocialWindowStatus]] = {
    WindowStatus.COMPLETE: "complete",
    WindowStatus.COUNTING: "counting",
    WindowStatus.INCOMPLETE: "incomplete",
}
_REASON: Final[Mapping[IncompleteReason, SocialIncompleteReason]] = {
    IncompleteReason.STARTED_LATE: "started_late",
    IncompleteReason.GAP: "gap",
    IncompleteReason.STALLED: "stalled",
}
_MEMBERSHIP: Final[Mapping[Membership, SocialReason]] = {
    Membership.MARKETS: "markets",
    Membership.POSITION: "position",
}


# --------------------------------------------------------------------------
# Unknown symbols: what the job publishes
# --------------------------------------------------------------------------


class UnknownSymbolSource(Protocol):
    """What U4 hangs on ``app.state.social_unknown_symbols`` (module docstring)."""

    def current(self) -> Collection[str]: ...


def social_unknown_symbols(request: Request) -> frozenset[str]:
    """The symbols StockTwits answered 404 for, normalised; empty with no publisher."""
    source: UnknownSymbolSource | None = getattr(
        request.app.state, "social_unknown_symbols", None
    )
    if source is None:
        return frozenset()
    return frozenset(normalize_symbol(symbol) for symbol in source.current())


# --------------------------------------------------------------------------
# The read
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CursorFlags:
    """The two cursor fields Settings words: still behind, and stalled."""

    more: bool
    stalled_since: datetime | None


@dataclass(frozen=True)
class SocialRead:
    """Everything both routes print, read once."""

    now: datetime
    panel: Panel
    #: Each served ticker's S1 reasons, sorted.
    members: Mapping[str, tuple[SocialReason, ...]]
    unknown: frozenset[str]
    expected_as_of: date
    stale: bool
    stale_note: str | None
    refused_until: datetime | None
    #: The latest refusal (not necessarily when the pause began), set while
    #: the job's latest outcome is a refusal, even past its retry time.
    refused_from: datetime | None
    cursors: Mapping[str, CursorFlags]
    #: The ``social_attention`` job's record, ``None`` when none is scheduled.
    job: JobStatus | None
    #: Some ``social_cursor`` row exists: a request has been answered.
    any_cursor: bool


def _social_set(positions: Iterable[str]) -> dict[str, tuple[SocialReason, ...]]:
    """S1: the Markets universe plus paper position underlyings, with their reasons."""
    universe = watch_universe(
        markets=UNIVERSE_SYMBOLS, leaders=(), positions=positions, manual=()
    )
    for skipped in universe.skipped_positions:
        logger.warning(
            "a position underlying cannot be in the social set and was skipped",
            extra={
                "event": "social_position_skipped",
                "rule": "a bad position symbol is skipped and reported, never raised",
                "symbol": skipped.raw,
                "reason": skipped.reason,
            },
        )
    return {
        symbol: tuple(sorted(_MEMBERSHIP[reason] for reason in reasons if reason in _MEMBERSHIP))
        for symbol, reasons in sorted(universe.members.items())
        if symbol != MARKET_TICKER
    }


class RowsBoundTooLate(RuntimeError):
    """The bucket rows were loaded from later than a baseline reads.

    U2 reads a missing bucket inside a complete window as a real zero, so a
    late bound would lower the baseline and inflate every velocity with no
    error. This is raised instead (PR #66 review): a wrong number is worse
    than a failed read.
    """


def _windows_read(
    as_of: date | None,
    overnight_day: date | None,
    in_session: date | None,
    calendar: SessionCalendar,
) -> list[Window]:
    """Every window the panel reads bucket rows for, built with U2's own functions.

    Each shown window and, for its baseline, the window of the same kind for
    each of the :data:`BASELINE_SPAN` sessions before it -- exactly what U2's
    figures read (``sessions_before`` and the window of that kind) -- plus
    today's session in progress. Every window is listed rather than assuming
    which is earliest, so a holiday break moves the answer correctly.
    """
    windows: list[Window] = []
    if as_of is not None:
        windows.append(session_window(as_of, calendar))
        windows.extend(
            session_window(day, calendar)
            for day in sessions_before(as_of, BASELINE_SPAN, calendar)
        )
    if overnight_day is not None:
        windows.append(overnight_window(overnight_day, calendar))
        windows.extend(
            overnight_window(day, calendar)
            for day in sessions_before(overnight_day, BASELINE_SPAN, calendar)
        )
    if in_session is not None:
        windows.append(session_window(in_session, calendar))
    return windows


def _earliest_read(
    as_of: date | None,
    overnight_day: date | None,
    in_session: date | None,
    calendar: SessionCalendar,
) -> datetime | None:
    """The earliest window start the panel reads, ``None`` with no window at all."""
    starts = [w.start for w in _windows_read(as_of, overnight_day, in_session, calendar)]
    return min(starts) if starts else None


def _rows_from(
    as_of: date | None,
    overnight: PanelOvernight | None,
    now: datetime,
    calendar: SessionCalendar,
) -> datetime:
    """The bound bucket rows are loaded from: the earliest window start read.

    With no window at all nothing before ``now`` is needed.
    """
    earliest = _earliest_read(
        as_of,
        None if overnight is None else overnight.window.session_date,
        session_in_progress(now, calendar),
        calendar,
    )
    return now if earliest is None else earliest


def _require_rows_loaded(panel: Panel, rows_from: datetime, calendar: SessionCalendar) -> None:
    """Raise :class:`RowsBoundTooLate` unless the rows cover every window ``panel`` read.

    Checked against the panel actually built, not the windows the bound was
    computed for, so it also catches a bound that went stale between reads.
    """
    earliest = _earliest_read(
        panel.as_of,
        None if panel.overnight is None else panel.overnight.window.session_date,
        panel.in_session,
        calendar,
    )
    if earliest is not None and rows_from > earliest:
        logger.error(
            "social rows were loaded from after the earliest window a baseline reads",
            extra={
                "event": "social_rows_bound_too_late",
                "rule": "every bucket a baseline reads is loaded, or the read fails",
                "inputs": {
                    "rows_from": rows_from.isoformat(),
                    "earliest_read": earliest.isoformat(),
                    "as_of": None if panel.as_of is None else panel.as_of.isoformat(),
                },
            },
        )
        raise RowsBoundTooLate(
            f"rows loaded from {rows_from.isoformat()}, but a baseline reads from "
            f"{earliest.isoformat()}"
        )


def _load(
    session: Session, tickers: list[str], now: datetime, calendar: SessionCalendar
) -> tuple[tuple[SymbolCounts, ...], datetime]:
    """Coverage first, to fix the panel's windows; then the rows those windows need.

    Returns the counts and the bound their rows were loaded from. Coverage
    only ever grows, so a second read can only move ``asOf`` later, which
    needs rows from no earlier than the first read's bound. A session
    completing for the first time between the two reads is the one case that
    moves the bound earlier, and it is reloaded once. :func:`read_social`
    then checks the bound against the panel it built.
    """
    intervals_only = load_symbol_counts(session, tickers, rows_from=now)
    as_of = panel_session(now, (symbol.intervals for symbol in intervals_only), calendar)
    overnight = panel_overnight(now, calendar)
    rows_from = _rows_from(as_of, overnight, now, calendar)
    counts = load_symbol_counts(session, tickers, rows_from=rows_from)
    settled = panel_session(now, (symbol.intervals for symbol in counts), calendar)
    needed = _rows_from(settled, overnight, now, calendar)
    if needed < rows_from:
        rows_from = needed
        counts = load_symbol_counts(session, tickers, rows_from=rows_from)
    return counts, rows_from


def expected_as_of(now: datetime, calendar: SessionCalendar = NYSE_CALENDAR) -> date:
    """S13: the latest NYSE session whose close + 2 hours is at or before ``now``."""
    today = now.astimezone(timezone.utc).date()
    for day in reversed(
        calendar.sessions_between(today - timedelta(days=_EASTERN_SEARCH_DAYS), today)
    ):
        closes = calendar.session_close(day)
        if closes is not None and closes + STALE_AFTER <= now:
            return day
    raise ValueError(f"no NYSE session closed in the fortnight before {now.isoformat()}")


def _day(day: date) -> str:
    """``Tue Dec 8``: a session named for a reader."""
    return f"{day:%a} {day:%b} {day.day}"


def _stale(
    panel: Panel,
    counts: Iterable[SymbolCounts],
    expected: date,
    calendar: SessionCalendar,
) -> tuple[bool, str | None]:
    """S13: the newest complete session is older than the expected one.

    With no complete session at all, the store is stale only once some walk
    began at or before the expected session's open, so that session could
    have completed: a walk that started this morning is new, not stale.
    """
    if panel.as_of is not None:
        if panel.as_of >= expected:
            return False, None
        return True, (
            f"Social counts are complete through the {_day(panel.as_of)} session; "
            f"{_day(expected)}'s closed more than 2 hours ago and is not complete "
            "for any symbol."
        )
    opens = session_window(expected, calendar).start
    if any(symbol.intervals and min(i.start for i in symbol.intervals) <= opens for symbol in counts):
        return True, (
            f"No session is complete for any symbol; {_day(expected)}'s closed more "
            "than 2 hours ago."
        )
    return False, None


def _latest_failure(job: JobStatus) -> datetime | None:
    """``last_failure`` when the failure is the job's latest outcome, else ``None``.

    Later than ``last_success`` and later than ``last_skipped``, wherever
    either is set. ``JobStatus.failing`` is not enough on its own: a skip
    after a failure leaves it true.
    """
    failed = job.last_failure
    if failed is None:
        return None
    for later in (job.last_success, job.last_skipped):
        if later is not None and later >= failed:
            return None
    return failed


def _refusal(job: JobStatus | None, now: datetime) -> tuple[datetime | None, datetime | None]:
    """``(refused_until, refused_at)`` per the contract in the module docstring.

    ``refused_at`` is set whenever the job's latest outcome is a refusal --
    including once its retry slot has passed and no newer outcome has been
    recorded yet, which is still a refusal and never a failed run.
    ``refused_until`` is set only while ``next_run`` is in the future.
    ``refused_at`` is the **latest** refusal: ``JobStatus`` records only the
    newest failure, so when a three-refusal pause began is not derivable,
    and the Settings detail says which time it is.
    """
    if job is None or job.last_error_type != REFUSED_ERROR:
        return None, None
    refused_at = _latest_failure(job)
    if refused_at is None:
        return None, None
    if job.next_run is None or job.next_run <= now:
        return None, refused_at
    return job.next_run.astimezone(timezone.utc), refused_at


def read_social(
    session: Session,
    *,
    now: datetime,
    positions: Iterable[str],
    status: Mapping[str, JobStatus] | None,
    unknown: frozenset[str],
    calendar: SessionCalendar = NYSE_CALENDAR,
) -> SocialRead:
    """Read the stored walks into the panel, and what Settings says about them."""
    members = _social_set(positions)
    tickers = list(members)
    counts, rows_from = _load(session, tickers, now, calendar)
    panel = social_panel(counts, now, calendar)
    _require_rows_loaded(panel, rows_from, calendar)
    expected = expected_as_of(now, calendar)
    stale, stale_note = _stale(panel, counts, expected, calendar)
    job = None if status is None else status.get(SOCIAL_JOB)
    refused_until, refused_from = _refusal(job, now)
    cursors = {
        row.ticker: CursorFlags(more=row.more, stalled_since=row.stalled_since)
        for row in session.scalars(select(SocialCursor).where(SocialCursor.ticker.in_(tickers)))
    }
    any_cursor = session.scalar(select(SocialCursor.ticker).limit(1)) is not None
    return SocialRead(
        now=now,
        panel=panel,
        members=members,
        unknown=unknown,
        expected_as_of=expected,
        stale=stale,
        stale_note=stale_note,
        refused_until=refused_until,
        refused_from=refused_from,
        cursors=cursors,
        job=job,
        any_cursor=any_cursor,
    )


# --------------------------------------------------------------------------
# GET /api/news/social
# --------------------------------------------------------------------------


def _utc(instant: datetime) -> datetime:
    return instant.astimezone(timezone.utc)


def _window(figure: Figure) -> SocialWindow:
    counts = figure.counts
    reason = figure.coverage.reason
    return SocialWindow(
        start=_utc(figure.window.start),
        end=_utc(figure.window.end),
        unit=figure.window.unit,
        length=figure.window.length,
        mentions=counts.mentions,
        bullish=counts.bullish,
        bearish=counts.bearish,
        labeled=counts.labeled,
        bull_share=counts.bull_share,
        status=_STATUS[figure.coverage.status],
        incomplete_reason=None if reason is None else _REASON[reason],
        baseline=SocialBaseline(
            complete=figure.baseline.complete,
            incomplete=figure.baseline.incomplete,
            forming=figure.baseline.forming,
            per_window=figure.baseline_per_window,
        ),
        velocity=figure.velocity,
        provisional=figure.provisional,
    )


def _today(observation: Observation, front: datetime | None) -> SocialToday:
    counts = observation.counts
    return SocialToday(
        date=observation.window.session_date,
        mentions=counts.mentions,
        bullish=counts.bullish,
        bearish=counts.bearish,
        labeled=counts.labeled,
        counted_through=None if front is None else _utc(front),
        status=_STATUS[observation.coverage.status],
    )


def _row(row: PanelRow, read: SocialRead) -> SocialRow:
    return SocialRow(
        ticker=row.ticker,
        reasons=list(read.members[row.ticker]),
        unknown_symbol=row.ticker in read.unknown,
        session=None if row.session is None else _window(row.session),
        overnight=None if row.overnight is None else _window(row.overnight),
        today=None if row.today is None else _today(row.today, row.counted_through),
        counted_through=None if row.counted_through is None else _utc(row.counted_through),
    )


def social_response(read: SocialRead) -> SocialAttention:
    """Serialise the read: the panel's rows in U2's server order, nothing derived here."""
    panel = read.panel
    night = panel.overnight
    overnight = (
        None
        if night is None
        else SocialOvernight(
            start=_utc(night.window.start),
            end=_utc(night.window.end),
            hours=night.window.length,
            after_session_date=_after(night),
            in_progress=night.in_progress,
        )
    )
    return SocialAttention(
        as_of=panel.as_of,
        expected_as_of=read.expected_as_of,
        stale=read.stale,
        stale_note=read.stale_note,
        overnight=overnight,
        in_session=panel.in_session,
        refused_until=read.refused_until,
        baseline_needs=BASELINE_NEEDS,
        baseline_window=BASELINE_SPAN,
        rows=[_row(row, read) for row in panel.rows],
    )


def _after(night: PanelOvernight) -> date:
    after = night.window.after_session_date
    if after is None:
        raise ValueError("an overnight window always names the session whose close starts it")
    return after


# --------------------------------------------------------------------------
# Settings: the StockTwits row
# --------------------------------------------------------------------------


def _clock(instant: datetime, now: datetime) -> str:
    """``09:12`` today in ET, ``Sat 09:58`` on another day."""
    local = instant.astimezone(EASTERN)
    if local.date() == now.astimezone(EASTERN).date():
        return f"{local:%H:%M}"
    return f"{local:%a %H:%M}"


def _latest_open(now: datetime, calendar: SessionCalendar) -> datetime | None:
    today = now.astimezone(timezone.utc).date()
    for day in reversed(calendar.sessions_between(today - timedelta(days=10), today)):
        opens = calendar.session_open(day)
        if opens is not None and opens <= now:
            return opens
    return None


def _completed_a_window(panel: Panel) -> bool:
    if panel.as_of is not None:
        return True
    return any(
        row.overnight is not None and row.overnight.coverage.status is WindowStatus.COMPLETE
        for row in panel.rows
    )


def social_source(read: SocialRead, calendar: SessionCalendar = NYSE_CALENDAR) -> DataSourceStatus:
    """Settings' StockTwits row (*API*, S5): stated from the same read the panel serves.

    * ``disconnected`` before the first request;
    * ``degraded`` while refused, stale, any walk stalled, or draining past
      the open; while counts are stored but no job polls them (none
      scheduled, or stopped); and while the job's latest outcome is a
      failure of another kind. An unknown symbol is in none of these;
    * ``connected`` otherwise. Before the first window completes that is
      said in the detail rather than reported as a fault: counting has
      begun, and a first day is not a failure.
    """
    now = read.now
    job = read.job
    ran = job is not None and job.runs + job.failures + job.skips > 0
    if not read.any_cursor and not ran:
        if job is None:
            detail = (
                "Not polling: this app schedules no social_attention job, and "
                "nothing has been counted."
            )
        else:
            detail = "Waiting for the first request: nothing has been counted yet."
        return DataSourceStatus(name=SOURCE_NAME, status="disconnected", detail=detail)

    # A symbol StockTwits answered 404 for is reported as unknown on its row
    # and nowhere else: it is not polled, so it is neither stalled nor behind.
    fronts = {
        row.ticker: row.counted_through
        for row in read.panel.rows
        if row.ticker not in read.unknown
    }
    problems: list[str] = []
    if job is None:
        problems.append(
            "Not polling: this app schedules no social_attention job; the panel "
            "serves stored counts."
        )
    elif job.stopped:
        problems.append(
            "Not polling: the social_attention job has stopped and will not run "
            "again until the app restarts; the panel serves stored counts."
        )
    if read.refused_from is not None:
        # The job status keeps only the newest failure, so this is the latest
        # refusal, not necessarily when the pause began. Past its retry time
        # with no newer outcome yet, it is still a refusal: no future time to
        # promise, and never worded as a failed run.
        refused = f"StockTwits last refused a request at {_clock(read.refused_from, now)} ET"
        if job is not None and job.stopped:
            # The stopped sentence above already says no run follows.
            problems.append(f"{refused}.")
        elif read.refused_until is not None:
            problems.append(
                f"{refused}; counts resume by {_clock(read.refused_until, now)} ET."
            )
        else:
            problems.append(f"{refused}; the job retries on its next run.")
    elif job is not None and (failed := _latest_failure(job)) is not None:
        since = (
            f"since its last success at {_clock(job.last_success, now)} ET"
            if job.last_success is not None
            else "and no run has succeeded"
        )
        problems.append(
            f"The social_attention job's latest run failed ({job.last_error_type}) at "
            f"{_clock(failed, now)} ET, failing {since}."
        )
    if read.stale_note is not None:
        problems.append(read.stale_note)
    stalled = [
        ticker
        for ticker, flags in sorted(read.cursors.items())
        if flags.stalled_since is not None and ticker in fronts
    ]
    if stalled:
        # S5's sentence, worded from the walk's front: where the last usable
        # answer left it ("HD stalled at 09:12").
        problems.append(
            "; ".join(_stalled_at(ticker, fronts[ticker], now) for ticker in stalled)
            + ": StockTwits returned nothing usable five times running."
        )
    opens = _latest_open(now, calendar)
    draining = [
        ticker
        for ticker, flags in sorted(read.cursors.items())
        if opens is not None
        and flags.more
        and flags.stalled_since is None
        and (front := fronts.get(ticker)) is not None
        and front < opens
    ]
    if draining and opens is not None:
        problems.append(
            f"Still catching up past the {_clock(opens, now)} ET open: "
            + ", ".join(_through(ticker, fronts[ticker], now) for ticker in draining)
            + "."
        )
    if problems:
        return DataSourceStatus(name=SOURCE_NAME, status="degraded", detail=" ".join(problems))

    symbols = len(read.members)
    if read.panel.as_of is not None:
        detail = (
            f"Counting {symbols} symbols; the panel's session is {_day(read.panel.as_of)}."
        )
    elif _completed_a_window(read.panel):
        detail = f"Counting {symbols} symbols; the first overnight has completed."
    else:
        detail = (
            f"Counting {symbols} symbols; no window has completed yet. The first "
            "session completes at its close."
        )
    return DataSourceStatus(name=SOURCE_NAME, status="connected", detail=detail)


def social_read_failed(error_type: str) -> DataSourceStatus:
    """The StockTwits row when the social read itself raised.

    Settings states it rather than failing the whole sources list; the error
    *type* only, since a message could carry a stored value or a path.
    """
    return DataSourceStatus(
        name=SOURCE_NAME,
        status="degraded",
        detail=(
            f"The stored social counts could not be read ({error_type}); see "
            "logs/app.log for social_source_read_failed."
        ),
    )


def _stalled_at(ticker: str, front: datetime | None, now: datetime) -> str:
    if front is None:
        return f"{ticker} stalled before counting anything"
    return f"{ticker} stalled at {_clock(front, now)} ET"


def _through(ticker: str, front: datetime | None, now: datetime) -> str:
    if front is None:
        return f"{ticker} (nothing counted)"
    return f"{ticker} (counted through {_clock(front, now)} ET)"

