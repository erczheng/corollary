"""VIX and junk from FRED: fetched, stored, and recomputed into the composite (step 8, U4).

Spec: ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``, C5,
C13 and unit U4. Two job bodies, mirroring ``risk_free``'s ``DGS3MO`` pair:

* :func:`refresh_fred_macro` -- **always fetches**. The 11:15 ET slot calls
  it, and so does U5's after-close prices job, so a late junk posting is
  picked up the same day.
* :func:`catch_up_fred_macro` -- at start, decides from the rows whether to
  call it (C13), and otherwise returns :class:`NotRefreshed` with the reason.

What one refresh does
---------------------

1. Counts each series' stored ``fred_observation`` rows **with a value**
   (``"."`` rows are not values, and 301 values are what 252 raw
   ``volatility`` values need). Fewer than :data:`FRED_MACRO_HISTORY_THRESHOLD`
   asks FRED for :data:`FRED_MACRO_HISTORY_LIMIT`, and so does a newest
   stored row too far behind *L* for ten observations to reach back over the
   missed sessions and the recheck window (:func:`_fetch_limit`); otherwise
   :data:`FRED_MACRO_RECENT_LIMIT`. FRED's response ``count`` is the series'
   total on FRED's side and is never read.
2. Fetches **both** series before writing anything. A fetch failure --
   :class:`~corollary.data.providers.fred.FredError` included, which is what a
   malformed value raises -- propagates to the scheduler with both tables
   untouched. A malformed value is never read as a gap.
3. In one ``asyncio.to_thread`` call, one session, one transaction: stores
   every fetched observation through
   :func:`~corollary.data.macro.risk_free.store_observations` (a date the
   NYSE did not trade -- Thanksgiving, Good Friday -- is stored as FRED
   published it and belongs to no session, C5); reads each series' stored
   observations back; computes the raw values for **NYSE sessions only**;
   upserts them through :func:`~corollary.data.macro.store.upsert_values`;
   commits. Anything that raises in there rolls the whole run back.

Which sessions are computed
---------------------------

*L* is :func:`latest_completed_session` -- the newest NYSE session whose
close is at or before ``now`` (at 11:15 ET on a trading day, the previous
session). Nothing dated after *L* is computed or written (C1: the store does
not refuse a future-dated session, so this module must not offer one).

* A component with **no stored rows** computes ``load_start(L)`` through *L*:
  ``WINDOW_SESSIONS + 1`` = 253 sessions, one more than the spec's Done-when
  says, so that U2's ``previous`` window (C9) is complete on the first day.
* A component **with rows** computes from its recheck floor --
  ``RECHECK_SESSIONS`` sessions before its newest stored row, the floor the
  store enforces -- through *L*. Nothing older is offered to the store.

The read-back is **every stored observation of the series**, not a window
cut to what the sessions need: the table grows by one row per series per
session (a few thousand rows in a decade), and an unbounded read cannot get
the 50-value volatility window wrong at its edge the way a computed bound
could.

Absences
--------

A session whose computation returns :class:`~corollary.data.macro.components.NoValue`
writes no row and is logged as ``fred_macro_no_value`` (rule 8: never silent)
with the rule, the component, the series, the session, the time of the run,
``not_yet_due`` and ``reason``. The level depends on whether the value is due
yet (owner decision, 2026-12-07):

* **INFO, ``not_yet_due=True``** -- the session is *L*, the rule is an
  absence (``no_observation_on_session``, or ``missing_observation`` for a
  ``"."``), and no component row is stored for it yet. FRED posts a session's
  values the next morning, so the value is not yet published; ``reason`` and
  the message say so. At 11:15 ET on day D, *L* is the previous NYSE session,
  so junk posting late (at 11:28, say) is INFO there; at the after-close run
  on D, *L* is D, so D's absence is INFO.
* **WARNING, ``not_yet_due=False``, ``reason`` null** -- everything else: an
  absence for any session older than *L* (the previous NYSE session still
  missing at D's after-close run is genuinely late); any other rule on *L*
  (``insufficient_history``, ``non_positive_mean``), which is not a posting
  delay; and any absence on *L* where a row is already stored. A stored row
  proves FRED published the value, so "not yet published" would be false:
  the absence is a **withdrawal**, the kept row still carries the withdrawn
  figure, and that is something to see.

If the session already has a stored row it is **left** -- no delete path
exists -- and the log says so (``stored_row_kept``).

Rule 9 does not reach here
--------------------------

A context job (decision 1). This module imports nothing from the engine
runtime, its state row, the sockets, ``corollary.api`` or ``alpaca``; a test
scans the imports transitively. Blocking SQLite work and the computation run
in ``asyncio.to_thread``: the scheduler shares the event loop with rule 9's
socket readers.
"""

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ, nyse_session_close, nyse_sessions_between
from corollary.data.macro.components import (
    ComponentKey,
    NoValue,
    NoValueRule,
    Observation,
    RawValue,
    junk_bond,
    volatility,
)
from corollary.data.macro.composite import ComponentRow, load_start
from corollary.data.macro.risk_free import (
    DGS3MO_STALE_AFTER_SESSIONS,
    NotRefreshed,
    ObservationSource,
    UtcClock,
    dgs3mo_catch_up_threshold,
    store_observations,
)
from corollary.data.macro.store import RECHECK_SESSIONS, newest_dates, upsert_values
from corollary.data.providers.fred import FredError, FredObservation
from corollary.db.models import CompositeComponentValue, FredObservationRecord
from corollary.wire import require_aware

__all__ = [
    "FRED_MACRO_HISTORY_LIMIT",
    "FRED_MACRO_HISTORY_THRESHOLD",
    "FRED_MACRO_RECENT_LIMIT",
    "FRED_MACRO_SERIES",
    "FRED_MACRO_STALE_AFTER_SESSIONS",
    "JUNK_SERIES",
    "VIX_SERIES",
    "ComponentRecomputed",
    "FredMacroRefreshed",
    "SeriesFetched",
    "catch_up_fred_macro",
    "latest_completed_session",
    "refresh_fred_macro",
]

logger = logging.getLogger(__name__)

#: C5: the two series this job reads.
VIX_SERIES: Final = "VIXCLS"
JUNK_SERIES: Final = "BAMLH0A0HYM2"
FRED_MACRO_SERIES: Final = (VIX_SERIES, JUNK_SERIES)

#: C5 depth. A series with fewer stored values than the threshold is fetched
#: at the history limit (>=301 are needed for 252 raw ``volatility`` values);
#: otherwise at the recent limit, a fortnight, the way ``DGS3MO`` works.
FRED_MACRO_HISTORY_THRESHOLD: Final = 320
FRED_MACRO_HISTORY_LIMIT: Final = 400
FRED_MACRO_RECENT_LIMIT: Final = 10

#: C13: a newest stored row older than this many sessions before today makes
#: start-up catch up. The same two sessions, for the same reason, as
#: ``DGS3MO``: FRED publishes a close the next morning.
FRED_MACRO_STALE_AFTER_SESSIONS: Final = DGS3MO_STALE_AFTER_SESSIONS

#: Each component, the series it is computed from, and the function. Order is
#: the order runs report in.
_COMPONENTS: Final[
    tuple[
        tuple[ComponentKey, str, Callable[[Sequence[Observation], date], RawValue | NoValue]],
        ...,
    ]
] = (
    (ComponentKey.VOLATILITY, VIX_SERIES, volatility),
    (ComponentKey.JUNK_BOND, JUNK_SERIES, junk_bond),
)

#: How far back :func:`latest_completed_session` looks. The longest NYSE
#: closure is under a fortnight; past this the calendar has nothing to say.
_SESSION_SEARCH_DAYS: Final = 21

_NO_FRED: Final = NotRefreshed(
    reason="FRED is unavailable (FRED_API_KEY is unset); nothing was fetched"
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _source(series_id: str) -> str:
    """The stored ``source`` for a component computed from ``series_id``."""
    return f"fred:{series_id}"


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SeriesFetched:
    """One series' fetch: the depth chosen, from what, and what was stored."""

    series_id: str
    #: The ``limit`` asked of FRED.
    limit: int
    #: Stored rows with a value, counted before the fetch; the depth's input.
    stored_values_before: int
    #: Observations FRED returned and this run stored (``"."`` rows included).
    observations: int


@dataclass(frozen=True, slots=True)
class ComponentRecomputed:
    """One component's recompute: the sessions computed and what came of them."""

    component: ComponentKey
    series_id: str
    #: The sessions computed, inclusive; both ``None`` when there were none:
    #: the component's newest stored row is more than ``RECHECK_SESSIONS``
    #: sessions after *L*, so its recheck floor is after *L*. A newest row
    #: after *L* but within that many sessions still computes floor..*L*.
    first_session: date | None
    last_session: date | None
    #: Rows upserted.
    written: int
    #: Sessions that had no value, each logged with its rule.
    no_value: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class FredMacroRefreshed:
    """A completed ``fred_macro`` run."""

    #: *L*: the newest session computed may be, and no later.
    latest_completed_session: date
    #: The time of the run: ``fetched_at``, ``computed_at`` and the log's.
    at: datetime
    series: tuple[SeriesFetched, ...]
    components: tuple[ComponentRecomputed, ...]


# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------


def latest_completed_session(now: datetime) -> date:
    """The newest NYSE session whose close is at or before ``now``.

    From :mod:`corollary.calendars`, so a half-day's 13:00 ET close and a
    holiday are the calendar's answer, never hardcoded hours. At 11:15 ET on a
    trading day it is the previous session. Raises ``ValueError`` if the
    calendar has no session within :data:`_SESSION_SEARCH_DAYS` days.
    """
    require_aware(now, "now")
    today = now.astimezone(NYSE_TZ).date()
    candidates = nyse_sessions_between(today - timedelta(days=_SESSION_SEARCH_DAYS), today)
    for day in reversed(candidates):
        close = nyse_session_close(day)
        if close is not None and close <= now:
            return day
    raise ValueError(
        f"no NYSE session closed in the {_SESSION_SEARCH_DAYS} days before {now.isoformat()}"
    )


def _sessions_to_compute(newest: date | None, latest: date) -> tuple[date, ...]:
    """The sessions one component recomputes: see the module docstring."""
    if newest is None:
        start = load_start(latest)
    else:
        count = RECHECK_SESSIONS + 1
        start = nyse_sessions_between(newest - timedelta(days=2 * count + 14), newest)[-count]
    if start > latest:
        return ()
    return nyse_sessions_between(start, latest)


# --------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------


def _stored_values(session: Session, series_id: str) -> int:
    """Stored rows of ``series_id`` with a value. ``value`` is presence-tested only."""
    count = session.scalar(
        select(func.count())
        .select_from(FredObservationRecord)
        .where(
            FredObservationRecord.series_id == series_id,
            FredObservationRecord.value.is_not(None),
        )
    )
    return int(count or 0)


def _newest_row(session: Session, series_id: str) -> date | None:
    """The newest stored row's date, **gaps included** (as ``DGS3MO``'s catch-up)."""
    return session.scalars(
        select(FredObservationRecord.date)
        .where(FredObservationRecord.series_id == series_id)
        .order_by(FredObservationRecord.date.desc())
        .limit(1)
    ).first()


def _depth_inputs(
    session_factory: Callable[[], Session],
) -> dict[str, tuple[int, date | None]]:
    """Each series' stored values and newest row date (gaps included). Runs in ``to_thread``."""
    with session_factory() as session:
        return {
            series_id: (_stored_values(session, series_id), _newest_row(session, series_id))
            for series_id in FRED_MACRO_SERIES
        }


def _fetch_limit(stored_values: int, newest_row: date | None, latest: date) -> int:
    """The ``limit`` to ask FRED for one series: C5's depth, and the reach-back.

    :data:`FRED_MACRO_HISTORY_LIMIT` when the series holds fewer than
    :data:`FRED_MACRO_HISTORY_THRESHOLD` stored values (C5).

    Also :data:`FRED_MACRO_HISTORY_LIMIT` when the NYSE sessions after the
    newest stored row (any row, ``"."`` gaps included) through *L*, plus
    :data:`~corollary.data.macro.store.RECHECK_SESSIONS`, exceed
    :data:`FRED_MACRO_RECENT_LIMIT`. C5's count alone says ten for any full
    table, but after more than a few sessions of downtime the newest ten
    observations cannot reach back over the sessions the recompute covers --
    the recheck floor through *L*. Those sessions would log ``NoValue`` and,
    once they fell behind the recheck floor, freeze as permanent holes, since
    the store refuses a write older than that floor. The recheck window is
    the margin: it also absorbs observations FRED dates on days the NYSE did
    not trade, which take a slot without covering a session.

    Otherwise :data:`FRED_MACRO_RECENT_LIMIT`.
    """
    if stored_values < FRED_MACRO_HISTORY_THRESHOLD or newest_row is None:
        return FRED_MACRO_HISTORY_LIMIT
    missed = (
        len(nyse_sessions_between(newest_row + timedelta(days=1), latest))
        if newest_row < latest
        else 0
    )
    if missed + RECHECK_SESSIONS > FRED_MACRO_RECENT_LIMIT:
        return FRED_MACRO_HISTORY_LIMIT
    return FRED_MACRO_RECENT_LIMIT


def _read_observations(session: Session, series_id: str) -> list[Observation]:
    """Every stored observation of ``series_id``, ascending by date."""
    rows = session.execute(
        select(FredObservationRecord.date, FredObservationRecord.value)
        .where(FredObservationRecord.series_id == series_id)
        .order_by(FredObservationRecord.date)
    ).all()
    return [Observation(observed=day, value=value) for day, value in rows]


def _stored_component_dates(
    session: Session, component: ComponentKey, sessions: Sequence[date]
) -> set[date]:
    if not sessions:
        return set()
    return set(
        session.scalars(
            select(CompositeComponentValue.date).where(
                CompositeComponentValue.component == component.value,
                CompositeComponentValue.date >= sessions[0],
                CompositeComponentValue.date <= sessions[-1],
            )
        )
    )


# --------------------------------------------------------------------------
# The blocking half
# --------------------------------------------------------------------------


#: The ``NoValue`` rules that mean "FRED has not published this yet": no
#: observation dated the session, or a ``"."`` for it. Owner decision
#: 2026-12-07: a missing value for the latest completed session *L* is not yet
#: due, because FRED posts a session's values the next morning, and logs at
#: INFO. Only these two rules qualify, only on *L*, and only while no
#: component row is stored for *L* (see :func:`_not_yet_due`). Any other rule on *L*
#: (``INSUFFICIENT_HISTORY``, ``NON_POSITIVE_MEAN``) is not a posting delay and
#: stays at WARNING, as does an absence for any session older than *L*.
_NOT_YET_DUE_RULES: Final = frozenset(
    {NoValueRule.NO_OBSERVATION_ON_SESSION, NoValueRule.MISSING_OBSERVATION}
)

#: The ``reason`` an INFO (not yet due) record carries, and its message.
_NOT_YET_PUBLISHED: Final = (
    "not yet published: FRED posts a session's values the next morning"
)


def _not_yet_due(
    day: date, absent: NoValue, latest: date, stored_row_kept: bool
) -> bool:
    """Whether ``absent`` is FRED not having posted *L* yet: see :data:`_NOT_YET_DUE_RULES`.

    A session that already has a stored component row is never "not yet due",
    even on *L* with an absence rule. That row could only have been computed
    from a value FRED published, so "not yet published" would be false: the
    ``"."`` (or the vanished observation) is FRED **withdrawing** a value, and
    the kept row still carries the withdrawn figure. That is something to see,
    so it stays at WARNING.
    """
    if stored_row_kept:
        return False
    return day == latest and absent.rule in _NOT_YET_DUE_RULES


def _log_no_value(
    component: ComponentKey,
    series_id: str,
    day: date,
    absent: NoValue,
    at: datetime,
    stored_row_kept: bool,
    not_yet_due: bool,
) -> None:
    """Rule 8: every absence is logged; INFO if not yet due, WARNING otherwise."""
    logger.log(
        logging.INFO if not_yet_due else logging.WARNING,
        "%s has no value for %s (%s): %s%s%s",
        component.value,
        day.isoformat(),
        absent.rule.value,
        absent.detail,
        f"; {_NOT_YET_PUBLISHED}" if not_yet_due else "",
        "; the stored row is kept" if stored_row_kept else "; no row written",
        extra={
            "event": "fred_macro_no_value",
            "rule": absent.rule.value,
            "detail": absent.detail,
            "component": component.value,
            "series_id": series_id,
            "session": day.isoformat(),
            "at": at.isoformat(),
            "stored_row_kept": stored_row_kept,
            "not_yet_due": not_yet_due,
            "reason": _NOT_YET_PUBLISHED if not_yet_due else None,
        },
    )


def _store_and_recompute(
    session_factory: Callable[[], Session],
    fetched: Mapping[str, Sequence[FredObservation]],
    at: datetime,
    latest: date,
) -> tuple[ComponentRecomputed, ...]:
    """Store, read back, compute, upsert, commit -- one transaction. Only via ``to_thread``."""
    outcomes: list[ComponentRecomputed] = []
    with session_factory() as session:
        for series_id in FRED_MACRO_SERIES:
            store_observations(session, fetched[series_id], fetched_at=at)
        newest = newest_dates(session)
        rows: list[ComponentRow] = []
        for component, series_id, compute in _COMPONENTS:
            observations = _read_observations(session, series_id)
            sessions = _sessions_to_compute(newest.get(component), latest)
            already = _stored_component_dates(session, component, sessions)
            written = 0
            absent: list[date] = []
            for day in sessions:
                result = compute(observations, day)
                if isinstance(result, NoValue):
                    absent.append(day)
                    kept = day in already
                    _log_no_value(
                        component,
                        series_id,
                        day,
                        result,
                        at,
                        stored_row_kept=kept,
                        not_yet_due=_not_yet_due(day, result, latest, kept),
                    )
                    continue
                rows.append(
                    ComponentRow(
                        component=component,
                        session=day,
                        raw_value=result.value,
                        source=_source(series_id),
                        members=result.members,
                        universe_as_of=None,
                        computed_at=at,
                    )
                )
                written += 1
            outcomes.append(
                ComponentRecomputed(
                    component=component,
                    series_id=series_id,
                    first_session=sessions[0] if sessions else None,
                    last_session=sessions[-1] if sessions else None,
                    written=written,
                    no_value=tuple(absent),
                )
            )
        upsert_values(session, rows, newest_stored=newest)
        session.commit()
    return tuple(outcomes)


# --------------------------------------------------------------------------
# The job bodies
# --------------------------------------------------------------------------


async def _fetch(
    fred: ObservationSource, series_id: str, limit: int
) -> list[FredObservation]:
    observations = list(await fred.observations(series_id, limit=limit))
    for observation in observations:
        if observation.series_id != series_id:
            raise FredError(
                f"asked FRED for {series_id} and received an observation of "
                f"{observation.series_id} dated {observation.date.isoformat()}"
            )
    return observations


async def refresh_fred_macro(
    *,
    fred: ObservationSource | None,
    session_factory: Callable[[], Session],
    now: UtcClock = _utc_now,
) -> FredMacroRefreshed | NotRefreshed:
    """Fetch both series, store them, recompute ``volatility`` and ``junk_bond``.

    Always fetches (the 11:15 ET slot and U5's after-close call). ``fred=None``
    returns :class:`NotRefreshed` before any request. A fetch failure raises
    and writes nothing; see the module docstring for the rest.
    """
    if fred is None:
        return _NO_FRED
    at = now()
    require_aware(at, "now()")
    at = at.astimezone(timezone.utc)
    latest = latest_completed_session(at)

    depth = await asyncio.to_thread(_depth_inputs, session_factory)
    stored = {series_id: values for series_id, (values, _) in depth.items()}
    limits = {
        series_id: _fetch_limit(values, newest_row, latest)
        for series_id, (values, newest_row) in depth.items()
    }
    fetched: dict[str, list[FredObservation]] = {}
    for series_id in FRED_MACRO_SERIES:
        fetched[series_id] = await _fetch(fred, series_id, limits[series_id])

    components = await asyncio.to_thread(
        _store_and_recompute, session_factory, fetched, at, latest
    )
    result = FredMacroRefreshed(
        latest_completed_session=latest,
        at=at,
        series=tuple(
            SeriesFetched(
                series_id=series_id,
                limit=limits[series_id],
                stored_values_before=stored[series_id],
                observations=len(fetched[series_id]),
            )
            for series_id in FRED_MACRO_SERIES
        ),
        components=components,
    )
    logger.info(
        "fred_macro refreshed through %s",
        latest.isoformat(),
        extra={
            "event": "fred_macro_refreshed",
            "latest_completed_session": latest.isoformat(),
            "at": at.isoformat(),
            "series": [
                {
                    "series_id": s.series_id,
                    "limit": s.limit,
                    "stored_values_before": s.stored_values_before,
                    "observations": s.observations,
                }
                for s in result.series
            ],
            "components": [
                {
                    "component": c.component.value,
                    "first_session": c.first_session.isoformat() if c.first_session else None,
                    "last_session": c.last_session.isoformat() if c.last_session else None,
                    "written": c.written,
                    "no_value": [d.isoformat() for d in c.no_value],
                }
                for c in result.components
            ],
        },
    )
    return result


def _catch_up_skip_reason(
    session_factory: Callable[[], Session], now: datetime
) -> str | None:
    """Why start-up need not fetch, or ``None`` when it must. Runs in ``to_thread``.

    C13: it must fetch when either series' newest stored row (gaps included)
    is dated before :func:`~corollary.data.macro.risk_free.dgs3mo_catch_up_threshold`
    -- the :data:`FRED_MACRO_STALE_AFTER_SESSIONS`-th session before today --
    or either series holds fewer than :data:`FRED_MACRO_HISTORY_THRESHOLD`
    stored values.
    """
    with session_factory() as session:
        state = {
            series_id: (_newest_row(session, series_id), _stored_values(session, series_id))
            for series_id in FRED_MACRO_SERIES
        }
    threshold = dgs3mo_catch_up_threshold(
        now.astimezone(NYSE_TZ).date(), sessions=FRED_MACRO_STALE_AFTER_SESSIONS
    )
    if threshold is None:
        return None
    for newest, values in state.values():
        if newest is None or newest < threshold or values < FRED_MACRO_HISTORY_THRESHOLD:
            return None
    described = "; ".join(
        f"{series_id} newest row {newest.isoformat() if newest else None}, {values} values"
        for series_id, (newest, values) in state.items()
    )
    return (
        f"{described}: every newest row is on or after {threshold.isoformat()} "
        f"({FRED_MACRO_STALE_AFTER_SESSIONS} sessions back) and every series holds at "
        f"least {FRED_MACRO_HISTORY_THRESHOLD} values; nothing to catch up"
    )


async def catch_up_fred_macro(
    *,
    fred: ObservationSource | None,
    session_factory: Callable[[], Session],
    now: UtcClock = _utc_now,
) -> FredMacroRefreshed | NotRefreshed:
    """At start: :func:`refresh_fred_macro` if the rows say so (C13), else the reason.

    Decided from the rows, so a ``--reload`` loop on a current table never
    re-fetches.
    """
    if fred is None:
        return _NO_FRED
    at = now()
    require_aware(at, "now()")
    skip = await asyncio.to_thread(_catch_up_skip_reason, session_factory, at)
    if skip is not None:
        return NotRefreshed(reason=skip)
    return await refresh_fred_macro(fred=fred, session_factory=session_factory, now=now)
