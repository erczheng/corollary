"""The social store (step 9, U3): buckets, cursors and coverage, one transaction per page.

Spec ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
S2, S4, S5, S6, *Database* and unit U3. The only code that writes
``social_bucket``, ``social_cursor`` and ``social_coverage``.

Transactions
------------

Every function takes a :class:`~sqlalchemy.orm.Session` and **does not
commit**, the house pattern (``corollary.data.macro.store``). The caller runs
each write -- :func:`apply_page`, :func:`open_walk`,
:func:`record_no_progress`, :func:`refresh_cursor` -- in its own transaction
whose **first statement is** :func:`corollary.db.session.take_write_lock`,
and **the StockTwits fetch finishes before the lock is taken**::

    page = await provider.stream(ticker, since=cursor)  # no lock held
    messages = ...  # the page adapted to U2 Messages, still no lock
    with factory() as session, session.begin():
        take_write_lock(session)
        outcome = apply_page(session, ticker, messages, more=..., since=..., responded_at=...)

Hold the lock only around the store calls, never across a network request.
The lock blocks every other writer in the process for as long as it is held,
including the watchdog's halt write (rule 9), which waits
``SQLITE_BUSY_TIMEOUT_MS`` (5 s) and then fails with ``database is locked``;
a slow or timed-out fetch inside the transaction would hold it that whole
time. Read the cursor to send as ``since`` in its own short read beforehand:
:func:`apply_page` re-reads it under the lock and refuses a page that no
longer advances it.

The transaction makes :func:`apply_page`'s three writes -- the buckets, the
coverage end and the cursor (S2) -- commit together or not at all. The lock
makes the cursor read that every write starts with part of that transaction:
without it the driver begins a transaction only at the first INSERT or
UPDATE, so another connection could move the cursor between this one's read
and its write, and the same page would be counted twice. With it, a second
writer on the same database (a ``dev_app`` on another port beside the
weekday launcher) waits instead. The store does not take the lock itself:
the caller owns the transaction, and a second ``BEGIN IMMEDIATE`` inside an
open one fails.

Everything that can be checked is checked **before the first write**; a
raise after it (a database error, a fault) is left to the caller's
``session.begin()`` to roll back, and the tests prove that it does. Never
apply two pages in one transaction: a failure in the second would take the
first with it, which loses nothing but is not what S2 describes.

S2's cursor rules, as applied here
----------------------------------

* **A page with messages** sets the cursor to its largest message id. The
  vendor's ``cursor.since`` is never stored; when it is present and differs,
  :attr:`PageOutcome.since_mismatch` carries it, and the caller logs
  ``stocktwits_cursor_mismatch`` once per symbol per day (a dedupe this
  stateless module cannot hold).
* **An empty page** keeps the cursor whatever ``cursor.since`` says, writes no
  bucket and extends coverage to the response time, unless it says
  ``more: true``, in which case it is a **no-progress** poll (S5): cursor and
  coverage stay as they are, ``more`` is stored true (S2: the symbol stays
  behind), and :attr:`PageResult.EMPTY_MORE` tells the caller to log
  ``stocktwits_empty_more`` once per symbol per day. Every other no-progress
  poll leaves ``more`` alone, since it carries no trustworthy ``cursor.more``.
* **No rewind, no recount.** A page with **any** id at or below the stored
  cursor -- wholly behind it, or overlapping it -- is refused whole: no
  bucket, no coverage, no cursor. ``since`` is exclusive (S0's probe), so
  such a page is abnormal, and counting its new part would recount the
  overlap. It is logged at WARNING with :data:`CURSOR_NOT_ADVANCED_RULE`,
  the page's smallest and largest ids and the cursor (rule 8), and counted
  as a no-progress poll, so a vendor that keeps doing it surfaces as a
  stall. :func:`open_walk` never lowers the cursor either, so no path in
  this module lowers ``last_id``.

Coverage (S6) ends at the response time after ``more: false`` or an empty
page, else at the newest ``created_at`` counted. **It never moves
backwards**: the new end is the later of the stored end and that instant,
since a message created just before an earlier response time may arrive on
a later page.

Stalls (S5)
-----------

Each no-progress poll sets ``last_polled_at`` and increments
``no_progress``; the :data:`STALL_AFTER`-th sets ``stalled_since`` to its own
time and logs ``social_walk_stalled``. Any progress resets both, in the same
transaction as the page, and logs ``social_walk_resumed`` when it cleared a
stall. These two are logged here because they happen once per transition;
like any log line they are written before the caller commits.

Rule 9
------

Imports only :mod:`corollary.db`, :mod:`corollary.calendars` and the pure
sibling :mod:`corollary.data.news.social` -- a test parses the imports. It
opens no socket.
"""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ
from corollary.data.news.social import (
    BUCKET_LENGTH,
    NYSE_CALENDAR,
    BucketCounts,
    BucketTally,
    CoverageInterval,
    Message,
    SessionCalendar,
    SymbolCounts,
    bucket_start,
    tally_messages,
)
from corollary.db.models import SocialBucket, SocialCoverage, SocialCursor

__all__ = [
    "CURSOR_NOT_ADVANCED_RULE",
    "CURSOR_REWIND_RULE",
    "STALL_AFTER",
    "WALK_INCONSISTENT_RULE",
    "CursorState",
    "MisalignedBucket",
    "NoProgressKind",
    "NoWalk",
    "PageOutcome",
    "PageResult",
    "PollBookkeeping",
    "WalkRefused",
    "WalkStart",
    "apply_page",
    "close_at_or_before",
    "load_symbol_counts",
    "open_walk",
    "read_anchor",
    "read_cursor",
    "read_front",
    "record_no_progress",
    "refresh_cursor",
]

logger = logging.getLogger(__name__)

#: S5: this many consecutive no-progress polls stall a walk.
STALL_AFTER: Final = 5

#: Rule names logged with every refusal (rule 8).
CURSOR_NOT_ADVANCED_RULE: Final = "social_cursor_not_advanced"
CURSOR_REWIND_RULE: Final = "social_cursor_rewind"
WALK_INCONSISTENT_RULE: Final = "social_walk_inconsistent"

#: The column width of ``ticker`` on all three tables.
_TICKER_MAX: Final = 16
#: How far back :func:`close_at_or_before` looks for a session close. The
#: longest real gap between sessions is four days.
_CLOSE_SEARCH_DAYS: Final = 10


class NoWalk(LookupError):
    """The symbol has no cursor or no coverage interval: :func:`open_walk` first."""


class MisalignedBucket(ValueError):
    """A bucket start that is not on the 30-minute UTC grid (S3)."""


class WalkRefused(ValueError):
    """:func:`open_walk` refused, writing nothing (each logged with its rule).

    Two cases: a restart whose cursor is below the stored one
    (:data:`CURSOR_REWIND_RULE`), and a symbol with a cursor row but no
    coverage interval, or the reverse (:data:`WALK_INCONSISTENT_RULE`). A
    start at or before the walk's front is not refused: the walk continues.
    """


class NoProgressKind(StrEnum):
    """Why a poll made no progress (S5); logged with a stall."""

    EMPTY_MORE = "empty_more"
    STALE_PAGE = "stale_page"
    SHAPE_ERROR = "shape_error"
    TRANSPORT_ERROR = "transport_error"


class WalkStart(StrEnum):
    """What :func:`open_walk` did."""

    #: The symbol had no walk: a cursor row and its first interval.
    NEW = "new"
    #: A new interval after the old front; the space between is a gap.
    RESTARTED = "restarted"
    #: ``start_at`` at or before the front: the open interval continues.
    CONTINUED = "continued"


class PageResult(StrEnum):
    #: Messages counted; the cursor advanced to the largest id.
    COUNTED = "counted"
    #: An empty page: cursor kept, coverage extended to the response time.
    EMPTY = "empty"
    #: An empty page saying ``more: true``: no progress (S2).
    EMPTY_MORE = "empty_more"
    #: Any id at or below the stored cursor: refused whole, no progress.
    STALE = "stale"


@dataclass(frozen=True)
class CursorState:
    """One ``social_cursor`` row, detached."""

    ticker: str
    last_id: int
    more: bool
    last_polled_at: datetime
    no_progress: int
    stalled_since: datetime | None


@dataclass(frozen=True)
class PollBookkeeping:
    """A no-progress poll's effect. ``stalled`` is true only on the poll that declared it."""

    no_progress: int
    stalled_since: datetime | None
    stalled: bool


@dataclass(frozen=True)
class PageOutcome:
    """What :func:`apply_page` did, for the caller's selection and logging.

    ``cursor`` and ``front`` are the stored values after the page.
    ``since_mismatch`` is the vendor's ``cursor.since`` when present and not
    equal to the page's largest id (only on :attr:`PageResult.COUNTED`).
    ``stalled`` is true when this poll declared a stall, ``resumed`` when this
    poll's progress cleared one. ``unknown_labels`` is U2's, for the caller's
    once-per-value log.
    """

    result: PageResult
    cursor: int
    front: datetime
    no_progress: int
    stalled_since: datetime | None
    stalled: bool
    resumed: bool
    since_mismatch: int | None
    unknown_labels: tuple[str, ...]

    @property
    def progress(self) -> bool:
        return self.result in (PageResult.COUNTED, PageResult.EMPTY)


# --------------------------------------------------------------------------
# Input checks
# --------------------------------------------------------------------------


def _require_ticker(ticker: object) -> str:
    if (
        not isinstance(ticker, str)
        or not ticker
        or len(ticker) > _TICKER_MAX
        or ticker != ticker.upper()
        or any(ch.isspace() for ch in ticker)
    ):
        raise ValueError(
            f"ticker must be a normalised symbol of 1-{_TICKER_MAX} characters, got {ticker!r}"
        )
    return ticker


def _require_aware(instant: object, what: str) -> datetime:
    if not isinstance(instant, datetime):
        raise TypeError(f"{what} must be a datetime, got {type(instant).__name__}")
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(f"{what} must be a timezone-aware datetime, got {instant!r}")
    return instant


def _require_id(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{what} must be an int message id, got {type(value).__name__}")
    if value <= 0:
        raise ValueError(f"{what} must be a positive message id, got {value}")
    return value


def _require_on_grid(instant: datetime, what: str) -> None:
    _require_aware(instant, what)
    if bucket_start(instant) != instant:
        raise MisalignedBucket(f"{what} {instant.isoformat()} is not on the 30-minute UTC grid")


# --------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------


def _open_interval(session: Session, ticker: str) -> SocialCoverage | None:
    return session.scalars(
        select(SocialCoverage)
        .where(SocialCoverage.ticker == ticker)
        .order_by(SocialCoverage.start_at.desc(), SocialCoverage.id.desc())
        .limit(1)
    ).first()


def read_cursor(session: Session, ticker: str) -> CursorState | None:
    """The symbol's cursor row, or ``None`` when it has no walk."""
    row = session.get(SocialCursor, _require_ticker(ticker))
    if row is None:
        return None
    return CursorState(
        ticker=row.ticker,
        last_id=row.last_id,
        more=row.more,
        last_polled_at=row.last_polled_at,
        no_progress=row.no_progress,
        stalled_since=row.stalled_since,
    )


def read_front(session: Session, ticker: str) -> datetime | None:
    """The walk's front: the open coverage interval's ``end_at`` (S4), or ``None``.

    S4's 96-hour cap is measured from this, never from the cursor message's
    ``created_at`` or ``last_polled_at``.
    """
    interval = _open_interval(session, _require_ticker(ticker))
    return None if interval is None else interval.end_at


def read_anchor(session: Session, bucket: datetime) -> int | None:
    """S4's anchor: the smallest ``first_id`` over every symbol's row for ``bucket``, or ``None``.

    ``bucket`` is the half hour before a session close (15:30 ET, or 12:30
    after a half-day), and must be on the 30-minute UTC grid.
    """
    _require_on_grid(bucket, "anchor bucket")
    found = session.scalar(
        select(func.min(SocialBucket.first_id)).where(SocialBucket.bucket_start == bucket)
    )
    return None if found is None else int(found)


def close_at_or_before(
    instant: datetime, calendar: SessionCalendar = NYSE_CALENDAR
) -> datetime | None:
    """The latest session close at or before ``instant``, or ``None`` within ten days.

    *At or before*: a front exactly on a close answers that close. A
    half-day's close is its 13:00 ET.
    """
    _require_aware(instant, "instant")
    day = instant.astimezone(NYSE_TZ).date()
    for offset in range(_CLOSE_SEARCH_DAYS + 1):
        close = calendar.session_close(day - timedelta(days=offset))
        if close is not None and close <= instant:
            return close
    return None


def load_symbol_counts(
    session: Session, tickers: Iterable[str], *, rows_from: datetime
) -> tuple[SymbolCounts, ...]:
    """Each ticker's buckets from ``rows_from`` on, every coverage interval, and ``stalled_since``.

    The per-symbol input U2's :func:`~corollary.data.news.social.social_panel`
    takes. Sorted by ticker, each once; a ticker with nothing stored comes
    back with empty rows and intervals and no stall, which U2 reads as
    ``started_late``, never as zeros. ``rows_from`` is the caller's: the
    earliest window start its baselines need (S7).
    """
    if isinstance(tickers, str):
        # A str is an Iterable[str] of its characters; mypy cannot catch it.
        raise TypeError(f"tickers must be a collection of symbols, not the string {tickers!r}")
    names = sorted({_require_ticker(t) for t in tickers})
    _require_aware(rows_from, "rows_from")
    if not names:
        return ()
    # Order matters: coverage and the stall first, the buckets after. These
    # plain reads run outside any transaction, one snapshot per SELECT
    # (``corollary.db.session.take_write_lock``'s docstring), so the job may
    # commit a page between them. It writes a page's buckets and coverage end
    # in one transaction, so any coverage end read here was committed with its
    # buckets, and the later bucket read sees at least those. Read the other
    # way round, a coverage end could arrive without its page's bucket, and a
    # window would be served complete with a bucket missing. Rows newer than
    # the end read here fall in windows that are not complete; a late arrival
    # inside complete coverage is real data either way.
    intervals: dict[str, list[CoverageInterval]] = {name: [] for name in names}
    for interval in session.scalars(
        select(SocialCoverage)
        .where(SocialCoverage.ticker.in_(names))
        .order_by(SocialCoverage.ticker, SocialCoverage.start_at, SocialCoverage.id)
    ):
        intervals[interval.ticker].append(
            CoverageInterval(start=interval.start_at, end=interval.end_at)
        )
    stalled: dict[str, datetime | None] = {
        cursor.ticker: cursor.stalled_since
        for cursor in session.scalars(select(SocialCursor).where(SocialCursor.ticker.in_(names)))
    }
    rows: dict[str, list[BucketCounts]] = {name: [] for name in names}
    for bucket in session.scalars(
        select(SocialBucket)
        .where(SocialBucket.ticker.in_(names), SocialBucket.bucket_start >= rows_from)
        .order_by(SocialBucket.ticker, SocialBucket.bucket_start)
    ):
        rows[bucket.ticker].append(
            BucketCounts(
                start=bucket.bucket_start,
                mentions=bucket.mentions,
                bullish=bucket.bullish,
                bearish=bucket.bearish,
            )
        )
    return tuple(
        SymbolCounts(
            ticker=name,
            rows=tuple(rows[name]),
            intervals=tuple(intervals[name]),
            stalled_since=stalled.get(name),
        )
        for name in names
    )


# --------------------------------------------------------------------------
# Writes
# --------------------------------------------------------------------------


def open_walk(
    session: Session, ticker: str, *, start_at: datetime, cursor: int, at: datetime
) -> WalkStart:
    """Start a walk at ``cursor`` from ``start_at`` (S4, S6), or continue the one there is.

    For a symbol joining from an anchor (case 2), a restart past the 96-hour
    cap (case 1) or a fresh start (case 3); which one, and the cap itself,
    are the caller's. Three outcomes, returned as :class:`WalkStart`:

    * :attr:`WalkStart.NEW` -- no walk yet: a cursor row (``more`` true, no
      stall; ``at`` is its ``last_polled_at``, the column being NOT NULL) and
      the interval ``[start_at, start_at]``.
    * :attr:`WalkStart.RESTARTED` -- ``start_at`` after the walk's front: a
      new interval ``[start_at, start_at]`` becomes the open one, and the old
      one stays as it was (the space between is the gap). The cursor moves
      to ``cursor``, the walk is marked behind, and its no-progress count and
      stall are cleared, since they described the old cursor; a cleared
      stall logs ``social_walk_resumed`` with reason ``restart``. The poll
      time is kept: placing a cursor is not a poll.
    * :attr:`WalkStart.CONTINUED` -- ``start_at`` at or before the front.
      Ids are time-ordered and case 3's plain request returned the symbol's
      newest message, so a newest message at or before the front proves
      nothing exists after it: the walk continues, losslessly. No interval is
      added and no gap recorded. **The cursor never moves**, whatever
      ``cursor`` is offered: every counted id is at or below the stored one,
      so a larger offer names a message never counted, and since ``since``
      is exclusive, raising to it would lose that message inside coverage
      that reports itself complete (a message created just before an
      earlier response time can arrive late, as the module docstring says).
      Kept, the next poll drains from the stored cursor and counts it.
      ``more``, ``no_progress`` and ``stalled_since`` are left as they are.
      Logged at INFO as ``social_walk_continued`` with ``more``, the stored
      cursor and the offered one.

    A new interval therefore only ever starts after the open interval's end,
    which is after every older interval's, so none can start inside existing
    coverage.

    Refuses with :class:`WalkRefused`, logged with its rule (rule 8), and
    writes nothing, when a restart's ``cursor`` is below the stored one
    (:data:`CURSOR_REWIND_RULE`: rewinding would recount, S2), or when the
    symbol has a cursor row without a coverage interval or the reverse
    (:data:`WALK_INCONSISTENT_RULE`; this module never writes one without
    the other).

    The caller runs this alone in a transaction whose first statement is
    :func:`~corollary.db.session.take_write_lock`, taken only after any
    network request has finished, and held only around the store calls
    (module docstring).
    """
    _require_ticker(ticker)
    _require_aware(start_at, "start_at")
    _require_aware(at, "at")
    _require_id(cursor, "cursor")
    row = session.get(SocialCursor, ticker)
    interval = _open_interval(session, ticker)
    if (row is None) != (interval is None):
        _log_walk_refused(
            WALK_INCONSISTENT_RULE, ticker, row.last_id if row else None, cursor, interval, start_at
        )
        raise WalkRefused(f"{ticker}: a cursor row and a coverage interval must exist together")

    if row is None or interval is None:
        session.add(
            SocialCursor(
                ticker=ticker,
                last_id=cursor,
                more=True,
                last_polled_at=at,
                no_progress=0,
                stalled_since=None,
            )
        )
        session.add(SocialCoverage(ticker=ticker, start_at=start_at, end_at=start_at))
        session.flush()
        return WalkStart.NEW

    if start_at <= interval.end_at:
        # The cursor is never moved here: an offered id above it was never
        # counted, and ``since`` is exclusive, so raising to it would skip
        # that message for good. Keeping it is lossless: the next poll drains.
        logger.info(
            "continued %s's social walk: start %s is at or before its front %s; "
            "cursor kept at %d (offered %d)",
            ticker,
            start_at.isoformat(),
            interval.end_at.isoformat(),
            row.last_id,
            cursor,
            extra={
                "event": "social_walk_continued",
                "ticker": ticker,
                "start_at": start_at.isoformat(),
                "front": interval.end_at.isoformat(),
                "more": row.more,
                "stored_cursor": row.last_id,
                "offered_cursor": cursor,
            },
        )
        return WalkStart.CONTINUED

    if cursor < row.last_id:
        _log_walk_refused(CURSOR_REWIND_RULE, ticker, row.last_id, cursor, interval, start_at)
        raise WalkRefused(
            f"{ticker}: cursor {cursor} is below the stored cursor {row.last_id}; a walk never rewinds"
        )
    stalled_since = row.stalled_since
    row.last_id = cursor
    row.more = True
    row.no_progress = 0
    row.stalled_since = None
    session.add(SocialCoverage(ticker=ticker, start_at=start_at, end_at=start_at))
    session.flush()
    if stalled_since is not None:
        logger.info(
            "social walk for %s resumed by a restart at cursor %d",
            ticker,
            cursor,
            extra={
                "event": "social_walk_resumed",
                "ticker": ticker,
                "cursor": cursor,
                "stalled_since": stalled_since.isoformat(),
                "reason": "restart",
            },
        )
    return WalkStart.RESTARTED


def _log_walk_refused(
    rule: str,
    ticker: str,
    stored_cursor: int | None,
    cursor: int,
    interval: SocialCoverage | None,
    start_at: datetime,
) -> None:
    logger.warning(
        "refused to open a social walk for %s: %s; nothing was written",
        ticker,
        rule,
        extra={
            "event": "social_walk_refused",
            "rule": rule,
            "ticker": ticker,
            "stored_cursor": stored_cursor,
            "cursor": cursor,
            "front": interval.end_at.isoformat() if interval is not None else None,
            "start_at": start_at.isoformat(),
        },
    )


def apply_page(
    session: Session,
    ticker: str,
    messages: Sequence[Message],
    *,
    more: bool | None,
    since: int | None,
    responded_at: datetime,
) -> PageOutcome:
    """Fold one answer into the store: buckets, coverage end and cursor, under S2's rules.

    ``messages`` is the whole page (any order); ``more`` and ``since`` are
    the vendor's ``cursor.more`` and ``cursor.since`` as served (``None`` for
    null or absent); ``responded_at`` is the response time, which is also
    the poll's ``last_polled_at``. See the module docstring for the rules.
    The caller runs this alone in a transaction whose first statement is
    :func:`~corollary.db.session.take_write_lock` (module docstring), so the
    cursor read below and the writes after it cannot interleave with another
    writer's. Fetch the page **before** taking the lock: a request in flight
    inside the transaction would hold the lock for its whole duration, and
    every other writer, the watchdog's halt write among them, would wait and
    then fail.

    Raises before writing anything: :class:`NoWalk` with no cursor or no
    coverage interval, :class:`MisalignedBucket` for a bucket off the grid,
    ``ValueError``/``TypeError`` for a malformed argument or a message id
    twice on one page. A stale page is not an exception: it returns
    :attr:`PageResult.STALE` having written only the poll bookkeeping.
    """
    _require_ticker(ticker)
    _require_aware(responded_at, "responded_at")
    if more is not None and not isinstance(more, bool):
        raise TypeError(f"more must be a bool or None, got {type(more).__name__}")
    if since is not None and (isinstance(since, bool) or not isinstance(since, int)):
        raise TypeError(f"since must be an int or None, got {type(since).__name__}")
    page = tuple(messages)
    for message in page:
        if not isinstance(message, Message):
            raise TypeError(f"messages must be Message, got {type(message).__name__}")
    row = session.get(SocialCursor, ticker)
    interval = _open_interval(session, ticker)
    if row is None or interval is None:
        raise NoWalk(f"{ticker} has no walk to apply a page to; open_walk first")
    tally = tally_messages(page)
    for bucket in tally.buckets:
        _require_on_grid(bucket.start, "bucket start")
    front = interval.end_at

    if not page:
        if more is True:
            # The one no-progress answer with a trustworthy ``cursor.more``:
            # S2 says its symbol stays behind, so store what it said.
            row.more = True
            book = _record(row, responded_at, NoProgressKind.EMPTY_MORE)
            session.flush()
            return _no_progress_outcome(PageResult.EMPTY_MORE, row, front, book)
        _extend_coverage(interval, max(front, responded_at))
        resumed = _advance_cursor(row, last_id=row.last_id, more=False, polled_at=responded_at)
        session.flush()
        return _progress_outcome(PageResult.EMPTY, row, interval, resumed, None, tally.unknown_labels)

    largest = max(message.id for message in page)
    smallest = min(message.id for message in page)
    # Any id at or below the cursor was counted already. ``since`` is
    # exclusive (S0's probe), so such a page is abnormal; counting the rest
    # of it would recount the overlap (S2), so it is refused whole.
    if smallest <= row.last_id:
        logger.warning(
            "refused a social page for %s: ids %d..%d are not all past the stored cursor %d; "
            "nothing from the page was written",
            ticker,
            smallest,
            largest,
            row.last_id,
            extra={
                "event": "social_page_refused",
                "rule": CURSOR_NOT_ADVANCED_RULE,
                "ticker": ticker,
                "page_smallest_id": smallest,
                "page_largest_id": largest,
                "stored_cursor": row.last_id,
                "messages": len(page),
                "more": more,
                "since": since,
                "responded_at": responded_at.isoformat(),
            },
        )
        book = _record(row, responded_at, NoProgressKind.STALE_PAGE)
        session.flush()
        return _no_progress_outcome(PageResult.STALE, row, front, book)

    mismatch = since if since is not None and since != largest else None
    counted_through = (
        responded_at if more is False else max(message.created_at for message in page)
    )
    _write_buckets(session, ticker, tally.buckets)
    _extend_coverage(interval, max(front, counted_through))
    # ``more`` absent on a non-empty page is treated as behind (S2).
    resumed = _advance_cursor(row, last_id=largest, more=more is not False, polled_at=responded_at)
    session.flush()
    return _progress_outcome(PageResult.COUNTED, row, interval, resumed, mismatch, tally.unknown_labels)


def _write_buckets(session: Session, ticker: str, buckets: Sequence[BucketTally]) -> None:
    """Add each bucket's counts to its row; ``first_id`` keeps the minimum (S4)."""
    if not buckets:
        return
    statement = sqlite_insert(SocialBucket).values(
        [
            {
                "ticker": ticker,
                "bucket_start": bucket.start,
                "mentions": bucket.mentions,
                "bullish": bucket.bullish,
                "bearish": bucket.bearish,
                "first_id": bucket.first_id,
            }
            for bucket in buckets
        ]
    )
    statement = statement.on_conflict_do_update(
        index_elements=[SocialBucket.ticker, SocialBucket.bucket_start],
        set_={
            "mentions": SocialBucket.mentions + statement.excluded.mentions,
            "bullish": SocialBucket.bullish + statement.excluded.bullish,
            "bearish": SocialBucket.bearish + statement.excluded.bearish,
            # SQLite's two-argument min() is the scalar, not the aggregate.
            "first_id": func.min(SocialBucket.first_id, statement.excluded.first_id),
        },
    )
    session.execute(statement)


def _extend_coverage(interval: SocialCoverage, end_at: datetime) -> None:
    interval.end_at = end_at


def _advance_cursor(row: SocialCursor, *, last_id: int, more: bool, polled_at: datetime) -> bool:
    """A poll that made progress. Returns whether it cleared a stall."""
    if last_id < row.last_id:  # unreachable through apply_page; belt and braces
        raise WalkRefused(f"{row.ticker}: cursor {last_id} is below {row.last_id}")
    row_stalled_since = row.stalled_since
    resumed = row_stalled_since is not None
    row.last_id = last_id
    row.more = more
    row.last_polled_at = polled_at
    row.no_progress = 0
    row.stalled_since = None
    if row_stalled_since is not None:
        logger.info(
            "social walk for %s resumed at cursor %d",
            row.ticker,
            last_id,
            extra={
                "event": "social_walk_resumed",
                "ticker": row.ticker,
                "cursor": last_id,
                "stalled_since": row_stalled_since.isoformat(),
                "reason": "progress",
            },
        )
    return resumed


def _record(row: SocialCursor, polled_at: datetime, kind: NoProgressKind) -> PollBookkeeping:
    row.last_polled_at = polled_at
    row.no_progress = row.no_progress + 1
    stalled = False
    if row.no_progress >= STALL_AFTER and row.stalled_since is None:
        row.stalled_since = polled_at
        stalled = True
        logger.warning(
            "social walk for %s stalled at cursor %d: %d polls running made no progress (%s)",
            row.ticker,
            row.last_id,
            row.no_progress,
            kind.value,
            extra={
                "event": "social_walk_stalled",
                "ticker": row.ticker,
                "cursor": row.last_id,
                "kind": kind.value,
                "count": row.no_progress,
                "stalled_since": polled_at.isoformat(),
            },
        )
    return PollBookkeeping(
        no_progress=row.no_progress, stalled_since=row.stalled_since, stalled=stalled
    )


def record_no_progress(
    session: Session, ticker: str, *, polled_at: datetime, kind: NoProgressKind
) -> PollBookkeeping:
    """A poll that made no progress (S5): a shape error, or a transport error the caller counts.

    Sets ``last_polled_at`` and increments ``no_progress``; touches neither
    the cursor nor the coverage. The :data:`STALL_AFTER`-th sets
    ``stalled_since`` to ``polled_at``; later ones keep it. :func:`apply_page`
    records its own no-progress pages, so do not call this for them. Raises
    :class:`NoWalk` when the symbol has no cursor row.

    The caller runs this alone in a transaction whose first statement is
    :func:`~corollary.db.session.take_write_lock`, taken only after any
    network request has finished, and held only around the store calls
    (module docstring).
    """
    _require_ticker(ticker)
    _require_aware(polled_at, "polled_at")
    if not isinstance(kind, NoProgressKind):
        raise TypeError(f"kind must be a NoProgressKind, got {kind!r}")
    row = session.get(SocialCursor, ticker)
    if row is None:
        raise NoWalk(f"{ticker} has no walk to record a poll against")
    book = _record(row, polled_at, kind)
    session.flush()
    return book


def refresh_cursor(
    session: Session, ticker: str, *, calendar: SessionCalendar = NYSE_CALENDAR
) -> int | None:
    """S4's cursor refresh: raise the cursor to the anchor of the latest close at or before the front.

    Only when that anchor is the larger id; returns the new cursor, or
    ``None`` when the cursor was kept (no walk, no close found, no anchor
    stored, or an anchor not past the cursor). Coverage is untouched: the
    refresh is lossless (the walk's coverage proves nothing lies between the
    cursor and its front, and the anchor's messages predate a close at or
    before it), so it is not a jump. Whether the walk is within the 96-hour
    cap, and that this runs at job start, are the caller's.

    The caller runs this alone in a transaction whose first statement is
    :func:`~corollary.db.session.take_write_lock`, taken only after any
    network request has finished, and held only around the store calls
    (module docstring).
    """
    _require_ticker(ticker)
    row = session.get(SocialCursor, ticker)
    interval = _open_interval(session, ticker)
    if row is None or interval is None:
        return None
    close = close_at_or_before(interval.end_at, calendar)
    if close is None:
        return None
    anchor = read_anchor(session, close - BUCKET_LENGTH)
    if anchor is None or anchor <= row.last_id:
        return None
    previous = row.last_id
    row.last_id = anchor
    session.flush()
    logger.info(
        "raised %s's social cursor from %d to the anchor %d of the %s close",
        ticker,
        previous,
        anchor,
        close.isoformat(),
        extra={
            "event": "social_cursor_refreshed",
            "ticker": ticker,
            "previous": previous,
            "cursor": anchor,
            "close": close.isoformat(),
            "front": interval.end_at.isoformat(),
        },
    )
    return anchor


def _no_progress_outcome(
    result: PageResult, row: SocialCursor, front: datetime, book: PollBookkeeping
) -> PageOutcome:
    return PageOutcome(
        result=result,
        cursor=row.last_id,
        front=front,
        no_progress=book.no_progress,
        stalled_since=book.stalled_since,
        stalled=book.stalled,
        resumed=False,
        since_mismatch=None,
        unknown_labels=(),
    )


def _progress_outcome(
    result: PageResult,
    row: SocialCursor,
    interval: SocialCoverage,
    resumed: bool,
    mismatch: int | None,
    unknown_labels: tuple[str, ...],
) -> PageOutcome:
    return PageOutcome(
        result=result,
        cursor=row.last_id,
        front=interval.end_at,
        no_progress=row.no_progress,
        stalled_since=row.stalled_since,
        stalled=False,
        resumed=resumed,
        since_mismatch=mismatch,
        unknown_labels=unknown_labels,
    )
