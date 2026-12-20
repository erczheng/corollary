"""Social counting, pure: buckets, windows, coverage, baselines, velocities.

Phase 3 step 9, unit U2. Decisions S3, S6, S7 and S8 of
``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``.

What this module decides, and what it leaves to others
-------------------------------------------------------

* **Buckets (S3).** Every StockTwits message counts, at all hours, into the
  30-minute interval of the **UTC** grid its ``created_at`` falls in. ET's
  offset from UTC is a whole number of hours in both EST and EDT, so the UTC
  grid *is* the ET grid, and keying by the UTC start avoids the repeated
  01:00 ET hour on the night clocks go back. A bucket stores only raw counts.
* **Windows (S3).** Two per session ``D``, derived from the market calendar
  and never stored: the **session** ``[open(D), close(D))`` and the
  **overnight** ``[close(previous session), open(D))``. Every session edge in
  the calendar's range is on the 30-minute grid (checked 2026-12-20), so every
  window is a whole number of buckets; :class:`Window` refuses one that is not
  rather than silently splitting a bucket.
* **Status (S6).** Derived from coverage intervals and the walk's
  ``stalled_since`` (S5), never stored.
* **Baselines and velocities (S7).** The session compared per minute, the
  overnight per hour, each against the mean of its 30 most recent complete
  windows within the 45 before it. ``Decimal`` throughout; served values are
  quantized to 0.01.
* **Bull share (S8).** ``bullish / labeled`` as an integer percentage,
  withheld below 20 labelled messages.
* **The panel's two windows (S7, after PR #61's review).** One session
  (``asOf``, the newest complete for any symbol) and one overnight (from the
  clock and the calendar) for the whole panel, with every symbol's figures
  for exactly those two, whatever their status (:func:`social_panel`). U5
  only serialises the :class:`Panel`.

It imports nothing from the database, the scheduler, the providers or the
API. Its inputs are plain dataclasses of ``int`` and aware ``datetime`` plus
a :class:`SessionCalendar` (``NYSE_CALENDAR`` by default), so every figure can
be checked by hand. Logging is the caller's: an unknown sentiment label is
*returned* (:attr:`PageTally.unknown_labels`) for the job to log once per
value as ``stocktwits_unknown_label``.

Choices the spec leaves open, made here and named so they can be changed in
one place:

* **Rounding.** ``ROUND_HALF_UP`` for the bull share's integer percentage and
  for the 0.01 quantum, the codebase's display rounding (the composite score,
  account and position percentages). It only matters on an exact tie.
* **What is quantized.** Velocity, and the baseline mean *scaled to the shown
  window* (``baseline_per_window``, the panel's *"780 vs 260"*). The per-unit
  mean (:attr:`Baseline.rate`) is kept exact: a quiet symbol's per-minute
  mean is ~0.003, which 0.01 would round to zero and divide by. Velocity is
  computed from exact values and quantized once, at the end.
* **Server order's "forming" group** is a row whose ``asOf`` baseline is
  forming; a formed row with no velocity (counting, incomplete, zero mean)
  sorts after it.
* **A formed baseline of zero** (30 complete silent windows) prints no
  velocity: any mention over a zero mean is undefined, not infinite.
* **The provisional overnight's rate** is its mentions over the time its walk
  has *counted* (window start to ``counted_through``), not to ``now``: the
  unwalked stretch is unobserved, and S6 forbids reading it as zeros.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Final, Literal

from corollary.calendars import (
    nyse_session_close,
    nyse_session_open,
    nyse_sessions_between,
)

#: One bucket: 30 real minutes of the UTC grid (S3).
BUCKET_LENGTH: Final = timedelta(minutes=30)
#: Complete windows a baseline needs before a velocity is printed (S7).
BASELINE_NEEDS: Final = 30
#: How many windows back the baseline may look for them (S7): up to
#: ``BASELINE_SPAN - BASELINE_NEEDS`` = 15 may be lost before it re-forms.
BASELINE_SPAN: Final = 45
#: Labelled messages below which the bull share is withheld (S8).
LABEL_FLOOR: Final = 20
#: The provisional overnight is printed from this percentage of the window
#: elapsed (S7), inclusive.
PROVISIONAL_ELAPSED_PCT: Final = 90
#: ... and only while its walk is at most this far behind ``now``, inclusive.
PROVISIONAL_MAX_LAG: Final = timedelta(minutes=30)
#: The quantum velocities and scaled baselines are served at (S7).
VELOCITY_QUANTUM: Final = Decimal("0.01")
#: Display rounding, the codebase's (module docstring).
ROUNDING: Final = ROUND_HALF_UP

#: The two labels that count (S8): ``entities.sentiment.basic``.
BULLISH_LABEL: Final = "Bullish"
BEARISH_LABEL: Final = "Bearish"

_SECOND: Final = timedelta(seconds=1)
_MICROSECOND: Final = timedelta(microseconds=1)
_MICROS_PER_MINUTE: Final = Decimal(60_000_000)
_MICROS_PER_HOUR: Final = Decimal(3_600_000_000)
_PREVIOUS_SESSION_SEARCH_DAYS: Final = 10


def _require_aware(instant: datetime, what: str) -> None:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(f"{what} must be a timezone-aware datetime, got {instant!r}")


# --------------------------------------------------------------------------
# Buckets
# --------------------------------------------------------------------------


def bucket_start(instant: datetime) -> datetime:
    """The UTC start of the 30-minute bucket holding ``instant`` (S3).

    Half-open: 09:30:00 ET starts a bucket, 09:29:59 ET is in the one before.
    """
    _require_aware(instant, "instant")
    utc = instant.astimezone(timezone.utc)
    return utc.replace(minute=utc.minute - utc.minute % 30, second=0, microsecond=0)


def _require_on_grid(instant: datetime, what: str) -> None:
    _require_aware(instant, what)
    if bucket_start(instant) != instant:
        raise ValueError(f"{what} {instant.isoformat()} is not on the 30-minute UTC grid")


@dataclass(frozen=True)
class Message:
    """One StockTwits message, as far as counting needs it.

    ``sentiment`` is the raw ``entities.sentiment.basic`` value, ``None`` when
    null or absent. U4 adapts the provider's page type to this.
    """

    id: int
    created_at: datetime
    sentiment: str | None

    def __post_init__(self) -> None:
        _require_aware(self.created_at, "created_at")
        if self.id <= 0:
            raise ValueError(f"message id must be positive, got {self.id}")


@dataclass(frozen=True)
class BucketTally:
    """One bucket's counts from one page, with the smallest id counted (S4's anchor)."""

    start: datetime
    mentions: int
    bullish: int
    bearish: int
    first_id: int


@dataclass(frozen=True)
class PageTally:
    """A page's messages counted into buckets, ascending by ``start``.

    ``unknown_labels`` holds every sentiment value that is neither
    ``"Bullish"``, ``"Bearish"`` nor null, sorted and distinct: those messages
    count as unlabelled, and the caller logs each value once (S8).
    """

    buckets: tuple[BucketTally, ...]
    unknown_labels: tuple[str, ...]


def tally_messages(messages: Iterable[Message]) -> PageTally:
    """Count one symbol's messages into buckets (S3, S8).

    Reshares and multi-symbol messages are each one message in this symbol's
    stream, so each counts once here. A message id seen twice in one call is
    refused rather than counted twice.
    """
    seen: set[int] = set()
    mentions: dict[datetime, int] = {}
    bullish: dict[datetime, int] = {}
    bearish: dict[datetime, int] = {}
    first_id: dict[datetime, int] = {}
    unknown: set[str] = set()
    for message in messages:
        if message.id in seen:
            raise ValueError(f"duplicate message id {message.id} in one tally")
        seen.add(message.id)
        start = bucket_start(message.created_at)
        mentions[start] = mentions.get(start, 0) + 1
        first_id[start] = min(first_id.get(start, message.id), message.id)
        if message.sentiment == BULLISH_LABEL:
            bullish[start] = bullish.get(start, 0) + 1
        elif message.sentiment == BEARISH_LABEL:
            bearish[start] = bearish.get(start, 0) + 1
        elif message.sentiment is not None:
            unknown.add(message.sentiment)
    return PageTally(
        buckets=tuple(
            BucketTally(
                start=start,
                mentions=mentions[start],
                bullish=bullish.get(start, 0),
                bearish=bearish.get(start, 0),
                first_id=first_id[start],
            )
            for start in sorted(mentions)
        ),
        unknown_labels=tuple(sorted(unknown)),
    )


@dataclass(frozen=True)
class BucketCounts:
    """One stored bucket row for one symbol, as the reads need it (S3).

    A bucket with no messages has no row, so ``mentions`` is at least 1.
    """

    start: datetime
    mentions: int
    bullish: int
    bearish: int

    def __post_init__(self) -> None:
        _require_on_grid(self.start, "bucket start")
        if self.mentions < 1:
            raise ValueError(f"a stored bucket has at least one mention, got {self.mentions}")
        if self.bullish < 0 or self.bearish < 0:
            raise ValueError(f"label counts must be non-negative, got {self.bullish}/{self.bearish}")
        if self.bullish + self.bearish > self.mentions:
            raise ValueError(
                f"labelled {self.bullish + self.bearish} exceeds mentions {self.mentions}"
            )


# --------------------------------------------------------------------------
# Counts and the bull share
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Counts:
    """A window's summed raw counts (S8). ``labeled`` is derived, never stored."""

    mentions: int
    bullish: int
    bearish: int

    def __post_init__(self) -> None:
        if min(self.mentions, self.bullish, self.bearish) < 0:
            raise ValueError(f"counts must be non-negative, got {self}")
        if self.bullish + self.bearish > self.mentions:
            raise ValueError(f"labelled exceeds mentions in {self}")

    @property
    def labeled(self) -> int:
        return self.bullish + self.bearish

    @property
    def bull_share(self) -> int | None:
        """``bullish / labeled`` as an integer percentage, or ``None`` below the floor."""
        if self.labeled < LABEL_FLOOR:
            return None
        share = Decimal(self.bullish) * 100 / Decimal(self.labeled)
        return int(share.quantize(Decimal(1), rounding=ROUNDING))


class _BucketIndex:
    """Bucket rows sorted by start, refused on a duplicate, summed by bisection."""

    def __init__(self, rows: Iterable[BucketCounts]) -> None:
        ordered = sorted(rows, key=lambda row: row.start)
        for earlier, later in zip(ordered, ordered[1:]):
            if earlier.start == later.start:
                raise ValueError(f"duplicate bucket row at {later.start.isoformat()}")
        self._rows = ordered
        self._starts = [row.start for row in ordered]

    def counts(self, start: datetime, end: datetime) -> Counts:
        lo = bisect_left(self._starts, start)
        hi = bisect_left(self._starts, end)
        inside = self._rows[lo:hi]
        return Counts(
            mentions=sum(row.mentions for row in inside),
            bullish=sum(row.bullish for row in inside),
            bearish=sum(row.bearish for row in inside),
        )


# --------------------------------------------------------------------------
# The calendar and the two windows
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SessionCalendar:
    """The three calendar questions windows need, passed in so tests can see them.

    The ``None`` and ``ValueError`` semantics are ``corollary.calendars``'.
    """

    session_open: Callable[[date], datetime | None]
    session_close: Callable[[date], datetime | None]
    sessions_between: Callable[[date, date], tuple[date, ...]]


NYSE_CALENDAR: Final = SessionCalendar(
    session_open=nyse_session_open,
    session_close=nyse_session_close,
    sessions_between=nyse_sessions_between,
)


class WindowKind(StrEnum):
    SESSION = "session"
    OVERNIGHT = "overnight"


@dataclass(frozen=True)
class Window:
    """One derived window ``[start, end)`` for session ``session_date`` (S3).

    For an overnight, ``session_date`` is the session whose open ends it and
    ``after_session_date`` the one whose close starts it (*"since Fri
    close"*). A session window has no ``after_session_date``.
    """

    kind: WindowKind
    session_date: date
    start: datetime
    end: datetime
    after_session_date: date | None = None

    def __post_init__(self) -> None:
        _require_on_grid(self.start, "window start")
        _require_on_grid(self.end, "window end")
        if self.start >= self.end:
            raise ValueError(f"window start {self.start} is not before its end {self.end}")

    @property
    def unit(self) -> Literal["minute", "hour"]:
        """The unit its rate is compared in (S7): per minute or per hour."""
        return "minute" if self.kind is WindowKind.SESSION else "hour"

    @property
    def length(self) -> Decimal:
        """Its real elapsed length in :attr:`unit`: 390 minutes, 17.5 hours."""
        return _length_in(self.unit, self.end - self.start)

    @property
    def bucket_count(self) -> int:
        return (self.end - self.start) // BUCKET_LENGTH


def _length_in(unit: Literal["minute", "hour"], span: timedelta) -> Decimal:
    micros = Decimal(span // _MICROSECOND)
    return micros / (_MICROS_PER_MINUTE if unit == "minute" else _MICROS_PER_HOUR)


def _bounds(day: date, calendar: SessionCalendar) -> tuple[datetime, datetime]:
    opens = calendar.session_open(day)
    closes = calendar.session_close(day)
    if opens is None or closes is None:
        raise ValueError(f"{day} is not a session in the calendar")
    return opens, closes


def session_window(day: date, calendar: SessionCalendar = NYSE_CALENDAR) -> Window:
    """``[open(day), close(day))``: 13 buckets on a full day, 7 on a half-day."""
    opens, closes = _bounds(day, calendar)
    return Window(WindowKind.SESSION, day, opens, closes)


def previous_session(day: date, calendar: SessionCalendar = NYSE_CALENDAR) -> date:
    """The session before ``day``. The longest real break is under five days."""
    earlier = calendar.sessions_between(
        day - timedelta(days=_PREVIOUS_SESSION_SEARCH_DAYS), day - timedelta(days=1)
    )
    if not earlier:
        raise ValueError(f"no session within {_PREVIOUS_SESSION_SEARCH_DAYS} days before {day}")
    return earlier[-1]


def overnight_window(day: date, calendar: SessionCalendar = NYSE_CALENDAR) -> Window:
    """``[close(previous session), open(day))``, real elapsed time (S3)."""
    opens, _ = _bounds(day, calendar)
    before = previous_session(day, calendar)
    _, closed = _bounds(before, calendar)
    return Window(WindowKind.OVERNIGHT, day, closed, opens, after_session_date=before)


def sessions_before(
    day: date, count: int, calendar: SessionCalendar = NYSE_CALENDAR
) -> tuple[date, ...]:
    """The ``count`` sessions before ``day``, ascending, ``day`` excluded."""
    if count < 1:
        raise ValueError(f"count must be positive, got {count}")
    # Never fewer than ~1.4 sessions per two calendar days, plus holiday slack.
    span = timedelta(days=2 * count + 14)
    earlier = calendar.sessions_between(day - span, day - timedelta(days=1))
    if len(earlier) < count:
        raise ValueError(f"only {len(earlier)} sessions found before {day}, wanted {count}")
    return earlier[-count:]


def _window_for(kind: WindowKind, day: date, calendar: SessionCalendar) -> Window:
    if kind is WindowKind.SESSION:
        return session_window(day, calendar)
    return overnight_window(day, calendar)


# --------------------------------------------------------------------------
# Coverage -> status (S6)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CoverageInterval:
    """One stretch ``[start, end]`` a symbol's walk has seen completely (S6)."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        _require_aware(self.start, "coverage start")
        _require_aware(self.end, "coverage end")
        if self.start > self.end:
            raise ValueError(f"coverage start {self.start} is after its end {self.end}")


class WindowStatus(StrEnum):
    COMPLETE = "complete"
    COUNTING = "counting"
    INCOMPLETE = "incomplete"


class IncompleteReason(StrEnum):
    STARTED_LATE = "started_late"
    GAP = "gap"
    STALLED = "stalled"


@dataclass(frozen=True)
class Coverage:
    """A window's derived status; ``reason`` is set only when ``incomplete``."""

    status: WindowStatus
    reason: IncompleteReason | None


def _ordered(intervals: Iterable[CoverageInterval]) -> list[CoverageInterval]:
    return sorted(intervals, key=lambda interval: (interval.start, interval.end))


def _walk_start(ordered: Sequence[CoverageInterval]) -> datetime | None:
    """Where the walk began: the earliest interval's start, given them ordered."""
    return ordered[0].start if ordered else None


def counted_through(intervals: Iterable[CoverageInterval]) -> datetime | None:
    """The walk's front: the open (newest-starting) interval's end, or ``None``."""
    ordered = _ordered(intervals)
    return ordered[-1].end if ordered else None


def window_coverage(
    window: Window,
    intervals: Iterable[CoverageInterval],
    *,
    stalled_since: datetime | None = None,
) -> Coverage:
    """S6: ``complete`` when one interval spans ``[a, b)``; else counting or why not.

    * ``complete``: some interval has ``start <= a`` and ``end >= b``;
    * ``counting``: the open interval has ``start <= a`` (and ``end < b``);
    * ``incomplete``/``stalled``: what would be ``counting``, while the walk
      is stalled (``stalled_since`` set, S5). The window then ends after the
      walk's front, and the status clears by itself when the stall does,
      because the interval was never closed;
    * ``incomplete``/``started_late``: ``a`` is before the earliest interval,
      or there is no interval at all;
    * ``incomplete``/``gap``: anything else, which is a window touching the
      space between two intervals.

    ``started_late`` and ``gap`` win over ``stalled``: they are permanent,
    and recovering from the stall would not complete those windows.
    """
    if stalled_since is not None:
        _require_aware(stalled_since, "stalled_since")
    ordered = _ordered(intervals)
    a, b = window.start, window.end
    if not ordered:
        return Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STARTED_LATE)
    if any(interval.start <= a and interval.end >= b for interval in ordered):
        return Coverage(WindowStatus.COMPLETE, None)
    if ordered[-1].start <= a:
        if stalled_since is not None:
            return Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STALLED)
        return Coverage(WindowStatus.COUNTING, None)
    if a < ordered[0].start:
        return Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STARTED_LATE)
    return Coverage(WindowStatus.INCOMPLETE, IncompleteReason.GAP)


@dataclass(frozen=True)
class Observation:
    """One window as seen: its status and its summed counts.

    The counts are a real zero only when ``coverage`` is ``complete``; outside
    coverage an absent row is no information (S6).
    """

    window: Window
    coverage: Coverage
    counts: Counts


def window_counts(window: Window, rows: Iterable[BucketCounts]) -> Counts:
    """The sum of the bucket rows whose start lies in ``[window.start, window.end)``."""
    return _BucketIndex(rows).counts(window.start, window.end)


def observe(
    window: Window,
    rows: Iterable[BucketCounts],
    intervals: Iterable[CoverageInterval],
    *,
    stalled_since: datetime | None = None,
) -> Observation:
    return Observation(
        window,
        window_coverage(window, intervals, stalled_since=stalled_since),
        window_counts(window, rows),
    )


# --------------------------------------------------------------------------
# Baselines and velocities (S7)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Baseline:
    """The mean rate over the newest complete windows in the span (S7).

    ``complete`` is how many complete windows the mean uses (at most 30),
    ``incomplete`` how many of the span's windows were not complete, not
    counting windows that predate the walk (``"12 of 30 (3 incomplete)"``).
    ``rate`` is the exact mean mentions per unit, ``None`` while forming.
    """

    complete: int
    incomplete: int
    forming: bool
    rate: Decimal | None


def _rate(counts: Counts, length: Decimal) -> Decimal:
    return Decimal(counts.mentions) / length


def baseline(history: Sequence[Observation], *, walk_start: datetime | None) -> Baseline:
    """S7's baseline over ``history``: the (up to 45) windows before the shown one.

    The 30 most recent ``complete`` windows are averaged as mentions per unit
    of each window's own length; everything else is excluded and counted.
    Fewer than 30 complete is forming. Order of ``history`` does not matter.

    ``walk_start`` is the earliest coverage interval's start, ``None`` with
    no coverage. A window ending at or before it **predates the walk**: it is
    neither complete nor incomplete here, so a baseline forming from a first
    start reads *"12 of 30 (3 incomplete)"*, not *"(36 incomplete)"*. The
    window the walk started *inside* is ``started_late`` and does count.
    Served on its own, a predating window still reads ``started_late``
    (:func:`window_coverage` is unchanged).
    """
    if len(history) > BASELINE_SPAN:
        raise ValueError(f"baseline history holds {len(history)} windows, at most {BASELINE_SPAN}")
    kinds = {observation.window.kind for observation in history}
    if len(kinds) > 1:
        raise ValueError(f"baseline history mixes window kinds {sorted(kinds)}")
    starts = [observation.window.start for observation in history]
    if len(set(starts)) != len(starts):
        raise ValueError("baseline history holds a duplicate window")
    newest_first = sorted(history, key=lambda observation: observation.window.start, reverse=True)
    if walk_start is not None:
        _require_aware(walk_start, "walk_start")
    walked = [
        o for o in newest_first if walk_start is not None and o.window.end > walk_start
    ]
    complete = [o for o in walked if o.coverage.status is WindowStatus.COMPLETE]
    incomplete = len(walked) - len(complete)
    used = complete[:BASELINE_NEEDS]
    if len(used) < BASELINE_NEEDS:
        return Baseline(complete=len(used), incomplete=incomplete, forming=True, rate=None)
    total = sum((_rate(o.counts, o.window.length) for o in used), Decimal(0))
    return Baseline(
        complete=len(used),
        incomplete=incomplete,
        forming=False,
        rate=total / Decimal(len(used)),
    )


@dataclass(frozen=True)
class Figure:
    """One window's served figure for one symbol (S7, S8).

    ``velocity`` and ``baseline_per_window`` are printed only for a
    ``complete`` window or a provisional overnight, with a formed baseline;
    otherwise ``None`` (forming, in progress, or incomplete).
    ``measured_through`` is where the rate's time span ends: the window's end
    when complete, the walk's front when provisional, else ``None``.
    ``baseline_per_window`` is the baseline mean scaled to that span, so the
    panel can print *"780 vs 260"*.
    """

    window: Window
    coverage: Coverage
    counts: Counts
    baseline: Baseline
    velocity: Decimal | None
    baseline_per_window: Decimal | None
    provisional: bool
    measured_through: datetime | None


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(VELOCITY_QUANTUM, rounding=ROUNDING)


def _history(
    kind: WindowKind,
    day: date,
    index: _BucketIndex,
    intervals: Sequence[CoverageInterval],
    calendar: SessionCalendar,
    stalled_since: datetime | None,
) -> list[Observation]:
    """One observation per session in the baseline span before ``day``, ascending.

    Each is the window of ``kind`` for that earlier session, with its own
    coverage status and counts; :func:`baseline` then picks the complete ones.
    """
    observations: list[Observation] = []
    for earlier in sessions_before(day, BASELINE_SPAN, calendar):
        window = _window_for(kind, earlier, calendar)
        coverage = window_coverage(window, intervals, stalled_since=stalled_since)
        observations.append(Observation(window, coverage, index.counts(window.start, window.end)))
    return observations


def _figure(
    shown: Observation, base: Baseline, measured_through: datetime | None, provisional: bool
) -> Figure:
    """Assemble a figure, comparing ``shown`` with ``base`` over ``measured_through``.

    ``measured_through`` is ``None`` when the window is neither complete nor
    provisional, and ``base.rate`` is ``None`` while the baseline is forming;
    either way no number is printed. A formed baseline of zero scales to a
    baseline per window of 0.00 but prints no velocity (module docstring).
    """
    velocity: Decimal | None = None
    per_window: Decimal | None = None
    if measured_through is not None and base.rate is not None:
        window = shown.window
        measured = _length_in(window.unit, measured_through - window.start)
        per_window = _quantize(base.rate * measured)
        if base.rate > 0:
            velocity = _quantize(_rate(shown.counts, measured) / base.rate)
    return Figure(
        window=shown.window,
        coverage=shown.coverage,
        counts=shown.counts,
        baseline=base,
        velocity=velocity,
        baseline_per_window=per_window,
        provisional=provisional,
        measured_through=measured_through,
    )


def session_figure(
    day: date,
    rows: Iterable[BucketCounts],
    intervals: Iterable[CoverageInterval],
    calendar: SessionCalendar = NYSE_CALENDAR,
    *,
    stalled_since: datetime | None = None,
) -> Figure:
    """Session ``day``'s figure: velocity only once complete (S7, Q32 (a)).

    In progress it carries today's counts so far and no velocity.
    """
    index = _BucketIndex(rows)
    covered = _ordered(intervals)
    window = session_window(day, calendar)
    coverage = window_coverage(window, covered, stalled_since=stalled_since)
    shown = Observation(window, coverage, index.counts(window.start, window.end))
    base = baseline(
        _history(WindowKind.SESSION, day, index, covered, calendar, stalled_since),
        walk_start=_walk_start(covered),
    )
    through = window.end if shown.coverage.status is WindowStatus.COMPLETE else None
    return _figure(shown, base, through, provisional=False)


def is_provisional(window: Window, coverage: Coverage, front: datetime | None, now: datetime) -> bool:
    """S7's provisional overnight: before the open, counting, 90% elapsed, caught up.

    Both thresholds are inclusive: 90% elapsed exactly is printed, and a walk
    exactly 30 minutes behind is printed.
    """
    if not in_provisional_stretch(window, now):
        return False
    if coverage.status is not WindowStatus.COUNTING or front is None:
        return False
    if now - front > PROVISIONAL_MAX_LAG:
        return False
    return front > window.start


def in_provisional_stretch(window: Window, now: datetime) -> bool:
    """Whether ``now`` is in an overnight's last 10%, before its open (S7).

    Inclusive at 90%: after a weekday night that is 07:45:00 ET exactly. This
    is the clock half of :func:`is_provisional`, and it alone decides whether
    the panel's overnight is the one in progress (:func:`panel_overnight`).
    """
    _require_aware(now, "now")
    if window.kind is not WindowKind.OVERNIGHT:
        return False
    if not window.start <= now < window.end:
        return False
    elapsed = now - window.start
    return elapsed * 100 >= (window.end - window.start) * PROVISIONAL_ELAPSED_PCT


def overnight_figure(
    day: date,
    rows: Iterable[BucketCounts],
    intervals: Iterable[CoverageInterval],
    now: datetime,
    calendar: SessionCalendar = NYSE_CALENDAR,
    *,
    stalled_since: datetime | None = None,
) -> Figure:
    """The overnight ending at ``day``'s open, per hour (S7).

    Complete: compared over its whole length. Before the open and
    provisional (:func:`is_provisional`): compared over the time counted so
    far. Otherwise counts only.
    """
    index = _BucketIndex(rows)
    covered = _ordered(intervals)
    window = overnight_window(day, calendar)
    coverage = window_coverage(window, covered, stalled_since=stalled_since)
    shown = Observation(window, coverage, index.counts(window.start, window.end))
    base = baseline(
        _history(WindowKind.OVERNIGHT, day, index, covered, calendar, stalled_since),
        walk_start=_walk_start(covered),
    )
    if coverage.status is WindowStatus.COMPLETE:
        return _figure(shown, base, window.end, provisional=False)
    front = counted_through(covered)
    if front is not None and is_provisional(window, coverage, front, now):
        return _figure(shown, base, front, provisional=True)
    return _figure(shown, base, None, provisional=False)


# --------------------------------------------------------------------------
# The panel's two windows (S7, settled after PR #61's review)
# --------------------------------------------------------------------------
#
# One session and one overnight for the whole panel, and every row pinned to
# them: a row never shows a figure for a different window from the one the
# header names, because a 17.5-hour number under a "65.5 h" label is a wrong
# number with a confident label. The per-row "latest complete window" this
# module first had is the rejected design.

def _sessions_through(now: datetime, days_back: int, calendar: SessionCalendar) -> tuple[date, ...]:
    # A session's ET date is never after the UTC date of any instant past its
    # open, so the UTC date bounds the candidates from above.
    today = now.astimezone(timezone.utc).date()
    return calendar.sessions_between(today - timedelta(days=days_back), today)


def overnight_in_progress(now: datetime, calendar: SessionCalendar = NYSE_CALENDAR) -> date | None:
    """The session whose overnight contains ``now``, or ``None`` inside a session."""
    _require_aware(now, "now")
    today = now.astimezone(timezone.utc).date()
    for day in calendar.sessions_between(
        today - timedelta(days=1), today + timedelta(days=_PREVIOUS_SESSION_SEARCH_DAYS)
    ):
        window = overnight_window(day, calendar)
        if window.start <= now < window.end:
            return day
    return None


def session_in_progress(now: datetime, calendar: SessionCalendar = NYSE_CALENDAR) -> date | None:
    """The session whose ``[open, close)`` contains ``now`` (the API's ``inSession``)."""
    _require_aware(now, "now")
    for day in reversed(_sessions_through(now, _PREVIOUS_SESSION_SEARCH_DAYS, calendar)):
        window = session_window(day, calendar)
        if window.start <= now < window.end:
            return day
    return None


@dataclass(frozen=True)
class PanelOvernight:
    """The panel's overnight, from the clock and the calendar alone (S7).

    ``in_progress`` (the API's ``inProgress``) is true from 90% elapsed until
    its open; whether a *row* is provisional also depends on its walk.
    """

    window: Window
    in_progress: bool


def panel_overnight(now: datetime, calendar: SessionCalendar = NYSE_CALENDAR) -> PanelOvernight | None:
    """S7: the overnight in progress from 90% elapsed until its open, otherwise
    the most recent overnight that has ended (the one ending at the latest open).

    After a weekday night that switches at 07:45:00 ET; after a weekend at
    about 03:00 ET Monday, so the weekend's is the panel's from launch.
    """
    _require_aware(now, "now")
    current = overnight_in_progress(now, calendar)
    if current is not None:
        window = overnight_window(current, calendar)
        if in_provisional_stretch(window, now):
            return PanelOvernight(window, in_progress=True)
    for day in reversed(_sessions_through(now, _PREVIOUS_SESSION_SEARCH_DAYS, calendar)):
        opens, _ = _bounds(day, calendar)
        if opens <= now:
            return PanelOvernight(overnight_window(day, calendar), in_progress=False)
    return None


def panel_session(
    now: datetime,
    coverages: Iterable[Iterable[CoverageInterval]],
    calendar: SessionCalendar = NYSE_CALENDAR,
) -> date | None:
    """S7's ``asOf``: the newest session ended by ``now`` that is ``complete``
    for at least one symbol, given each symbol's coverage intervals.

    ``None`` exactly when no session is complete for any symbol. The search
    is bounded by the earliest coverage start across symbols: no session
    opening before every walk began can be complete.
    """
    _require_aware(now, "now")
    per_symbol = [_ordered(intervals) for intervals in coverages]
    starts = [covered[0].start for covered in per_symbol if covered]
    if not starts:
        return None
    earliest = min(starts)
    # A session's ET date is at least the UTC date of its open less one day.
    days_back = (now.astimezone(timezone.utc).date() - earliest.astimezone(timezone.utc).date()).days + 1
    for day in reversed(_sessions_through(now, max(days_back, 0), calendar)):
        window = session_window(day, calendar)
        if window.start < earliest:
            break
        if window.end > now:
            continue
        if any(
            window_coverage(window, covered).status is WindowStatus.COMPLETE
            for covered in per_symbol
        ):
            return day
    return None


@dataclass(frozen=True)
class SymbolCounts:
    """One symbol's stored rows, coverage and stall: the panel's per-symbol input.

    ``stalled_since`` is ``social_cursor.stalled_since`` (S5), ``None`` while
    the walk is not stalled. Required, so a caller cannot forget it and serve
    a stalled walk as ``counting``.
    """

    ticker: str
    rows: tuple[BucketCounts, ...]
    intervals: tuple[CoverageInterval, ...]
    stalled_since: datetime | None

    def __post_init__(self) -> None:
        if self.stalled_since is not None:
            _require_aware(self.stalled_since, "stalled_since")


@dataclass(frozen=True)
class PanelRow:
    """One symbol's figures for exactly the panel's two windows (S7).

    ``session`` is for ``Panel.as_of`` and ``overnight`` for
    ``Panel.overnight``, whatever their status; each is ``None`` only when
    the panel has no such window. ``today`` is the session in progress,
    counts only (Q32 (a)), ``None`` outside a session. ``counted_through``
    is the walk's front, and ``stalled_since`` the stall's time for the row's
    wording (*"HD stalled at 09:12"*), ``None`` when not stalled.
    """

    ticker: str
    session: Figure | None
    overnight: Figure | None
    today: Observation | None
    counted_through: datetime | None
    stalled_since: datetime | None


@dataclass(frozen=True)
class Panel:
    """``GET /api/news/social``'s computed half: U5 serialises it.

    ``rows`` are in server order: session velocity descending, then rows
    whose session baseline is forming, then the rest; ticker breaks ties.
    """

    as_of: date | None
    overnight: PanelOvernight | None
    in_session: date | None
    rows: tuple[PanelRow, ...]


def _row_order(row: PanelRow) -> tuple[int, Decimal, str]:
    """Sort key: group, then negated velocity, then ticker.

    Group 0 has a session velocity (so ``-velocity`` sorts highest first),
    group 1 has a forming session baseline, group 2 is everything else. The
    velocity slot is a constant zero outside group 0, so ticker breaks ties.
    """
    session = row.session
    if session is not None and session.velocity is not None:
        return (0, -session.velocity, row.ticker)
    if session is not None and session.baseline.forming:
        return (1, Decimal(0), row.ticker)
    return (2, Decimal(0), row.ticker)


def social_panel(
    symbols: Iterable[SymbolCounts],
    now: datetime,
    calendar: SessionCalendar = NYSE_CALENDAR,
) -> Panel:
    """The social panel at ``now``: its two windows and every row's figures for them.

    ``asOf`` comes from the rows' coverage (:func:`panel_session`), the
    overnight from the clock and the calendar (:func:`panel_overnight`).
    Each row then gets its own figures for exactly those two windows:
    complete with a velocity, provisional with its rate so far, or counting
    or incomplete with no number. No row ever carries an older window.
    """
    _require_aware(now, "now")
    inputs = list(symbols)
    tickers = [symbol.ticker for symbol in inputs]
    if len(set(tickers)) != len(tickers):
        raise ValueError("duplicate ticker in the social panel's input")
    as_of = panel_session(now, (symbol.intervals for symbol in inputs), calendar)
    overnight = panel_overnight(now, calendar)
    in_session = session_in_progress(now, calendar)
    rows: list[PanelRow] = []
    for symbol in inputs:
        session = (
            None
            if as_of is None
            else session_figure(
                as_of, symbol.rows, symbol.intervals, calendar, stalled_since=symbol.stalled_since
            )
        )
        night = (
            None
            if overnight is None
            else overnight_figure(
                overnight.window.session_date,
                symbol.rows,
                symbol.intervals,
                now,
                calendar,
                stalled_since=symbol.stalled_since,
            )
        )
        today = (
            None
            if in_session is None
            else observe(
                session_window(in_session, calendar),
                symbol.rows,
                symbol.intervals,
                stalled_since=symbol.stalled_since,
            )
        )
        rows.append(
            PanelRow(
                ticker=symbol.ticker,
                session=session,
                overnight=night,
                today=today,
                counted_through=counted_through(symbol.intervals),
                stalled_since=symbol.stalled_since,
            )
        )
    return Panel(
        as_of=as_of,
        overnight=overnight,
        in_session=in_session,
        rows=tuple(sorted(rows, key=_row_order)),
    )
