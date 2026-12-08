"""The ``fred_macro`` job body: VIXCLS and BAMLH0A0HYM2 fetched, stored, recomputed (step 8, U4).

Spec: ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``, C5,
C13 and U4. Real SQLite file, no vendor: FRED is a fake that records the
``limit`` each call asked for.

The history the fake serves
---------------------------

The recorded fixtures ``p8_observations_vixcls.json`` and
``p8_observations_bamlh0a0hym2.json`` hold only FRED's ten newest
observations (2026-11-13 to 2026-11-26, Thanksgiving included), read here
from ``body_raw`` because ``body`` went through a float. No 400-observation
recording exists, so the fake serves those ten **as recorded** on top of 390
**synthetic** observations, one per NYSE session before 2026-11-13, from a
closed-form expression of the index (:func:`_synthetic_value`): no
randomness, so every run serves the same history.
"""

import ast
import importlib.util
import json
import logging
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from corollary.calendars import nyse_session_close, nyse_sessions_between
from corollary.data.macro import fred_macro
from corollary.data.macro.components import (
    PRECISION,
    RAW_QUANTUM,
    VOLATILITY_OBSERVATIONS,
    ComponentKey,
    NoValueRule,
)
from corollary.data.macro.composite import WINDOW_SESSIONS, load_start
from corollary.data.macro.fred_macro import (
    FRED_MACRO_HISTORY_LIMIT,
    FRED_MACRO_HISTORY_THRESHOLD,
    FRED_MACRO_RECENT_LIMIT,
    FRED_MACRO_STALE_AFTER_SESSIONS,
    JUNK_SERIES,
    VIX_SERIES,
    FredMacroRefreshed,
    catch_up_fred_macro,
    latest_completed_session,
    refresh_fred_macro,
)
from corollary.data.macro.risk_free import (
    NotRefreshed,
    dgs3mo_catch_up_threshold,
    store_observations,
)
from corollary.data.macro.store import RECHECK_SESSIONS
from corollary.data.providers.fred import FredError, FredObservation, parse_observations
from corollary.db.models import Base, CompositeComponentValue, FredObservationRecord
from corollary.db.session import create_db_engine, sqlite_url

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "fred"

#: 11:15 ET on Friday 2026-11-27, the half-day after Thanksgiving: the 11:15
#: slot's latest completed session is Wednesday 2026-11-25.
NOW = datetime(2026, 11, 27, 16, 15, tzinfo=UTC)
L = date(2026, 11, 25)
THANKSGIVING = date(2026, 11, 26)
HALF_DAY = date(2026, 11, 27)

SYNTHETIC_COUNT = 390
SERIES = (VIX_SERIES, JUNK_SERIES)


def _body(series_id: str) -> dict[str, Any]:
    fixture = json.loads(
        (FIXTURES / f"p8_observations_{series_id.lower()}.json").read_text(encoding="utf-8")
    )
    body: dict[str, Any] = json.loads(fixture["body_raw"])
    return body


def _recorded(series_id: str) -> list[FredObservation]:
    return parse_observations(series_id, _body(series_id))


def _synthetic_value(series_id: str, index: int) -> Decimal:
    if series_id == VIX_SERIES:
        return Decimal(16) + Decimal(index * 7 % 23) / Decimal(4)
    return Decimal("3.00") + Decimal(index * 3 % 13) / Decimal(100)


def _history(series_id: str) -> list[FredObservation]:
    """400 observations, newest first: the recorded ten on 390 synthetic ones."""
    recorded = _recorded(series_id)
    oldest = min(o.date for o in recorded)
    earlier = nyse_sessions_between(date(2024, 12, 1), oldest - timedelta(days=1))
    earlier = earlier[-SYNTHETIC_COUNT:]
    assert len(earlier) == SYNTHETIC_COUNT
    synthetic = [
        FredObservation(series_id, day, _synthetic_value(series_id, i))
        for i, day in enumerate(earlier)
    ]
    return sorted(recorded + synthetic, key=lambda o: o.date, reverse=True)


def _histories() -> dict[str, list[FredObservation]]:
    """A fresh :func:`_history` per series; each test may change its own copy."""
    return {s: _history(s) for s in SERIES}


class FakeFred:
    """Serves each series' newest ``limit`` observations; records every call."""

    def __init__(
        self,
        histories: dict[str, list[FredObservation]] | None = None,
        fail: dict[str, Exception] | None = None,
    ) -> None:
        self.histories = histories or _histories()
        self.fail = dict(fail or {})
        self.calls: list[tuple[str, int]] = []

    async def observations(
        self, series_id: str, *, limit: int = 10
    ) -> list[FredObservation]:
        self.calls.append((series_id, limit))
        if series_id in self.fail:
            raise self.fail[series_id]
        return list(self.histories[series_id][:limit])


def _without(history: list[FredObservation], day: date) -> list[FredObservation]:
    return [o for o in history if o.date != day]


def _blanked(history: list[FredObservation], day: date) -> list[FredObservation]:
    return [replace(o, value=None) if o.date == day else o for o in history]


def _clock(instant: datetime) -> Callable[[], datetime]:
    return lambda: instant


@pytest.fixture
def db_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(sqlite_url(tmp_path / "fred_macro.db"))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(db_engine: Engine) -> Callable[[], Session]:
    return lambda: Session(db_engine)


ComponentSnapshot = dict[tuple[str, date], tuple[Decimal, str, int | None, datetime]]


def _components(sessions: Callable[[], Session]) -> ComponentSnapshot:
    with sessions() as session:
        return {
            (row.component, row.date): (row.raw_value, row.source, row.members, row.computed_at)
            for row in session.scalars(select(CompositeComponentValue))
        }


def _observations(sessions: Callable[[], Session]) -> dict[tuple[str, date], Decimal | None]:
    with sessions() as session:
        return {
            (row.series_id, row.date): row.value
            for row in session.scalars(select(FredObservationRecord))
        }


def _dates(snapshot: ComponentSnapshot, component: ComponentKey) -> list[date]:
    return sorted(day for key, day in snapshot if key == component.value)


def _seed(sessions: Callable[[], Session], observations: Sequence[FredObservation]) -> None:
    with sessions() as session:
        store_observations(session, observations, fetched_at=NOW - timedelta(days=1))
        session.commit()


def _no_value_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == "fred_macro_no_value"]


def _no_value_for(caplog: pytest.LogCaptureFixture, day: date) -> logging.LogRecord:
    [record] = [r for r in _no_value_records(caplog) if r.session == day.isoformat()]  # type: ignore[attr-defined]
    return record


#: The reason text an INFO ("not yet due") record carries, in its message and
#: its ``reason`` field (owner decision 2026-12-07).
NOT_YET_PUBLISHED = "not yet published"
NEXT_MORNING = "FRED posts a session's values the next morning"


def _assert_not_yet_due(record: logging.LogRecord) -> None:
    assert record.levelno == logging.INFO
    assert record.not_yet_due is True  # type: ignore[attr-defined]
    assert NOT_YET_PUBLISHED in record.reason  # type: ignore[attr-defined]
    assert NEXT_MORNING in record.reason  # type: ignore[attr-defined]
    assert NOT_YET_PUBLISHED in record.getMessage()


def _assert_late(record: logging.LogRecord) -> None:
    assert record.levelno == logging.WARNING
    assert record.not_yet_due is False  # type: ignore[attr-defined]
    assert record.reason is None  # type: ignore[attr-defined]
    assert NOT_YET_PUBLISHED not in record.getMessage()


def _prepended(
    history: list[FredObservation], series_id: str, days: Sequence[date]
) -> list[FredObservation]:
    """``history`` with a synthetic observation for each of ``days`` on top, newest first."""
    extra = [
        FredObservation(series_id, day, _synthetic_value(series_id, i))
        for i, day in enumerate(days)
    ]
    return sorted(history + extra, key=lambda o: o.date, reverse=True)


def _floor(newest: date) -> date:
    """C1's floor, counted independently of the module: RECHECK_SESSIONS back."""
    return nyse_sessions_between(newest - timedelta(days=30), newest)[-(RECHECK_SESSIONS + 1)]


def _expected_volatility(history: Sequence[FredObservation], session: date) -> Decimal:
    values = [
        o.value for o in sorted(history, key=lambda o: o.date)
        if o.date <= session and o.value is not None
    ][-VOLATILITY_OBSERVATIONS:]
    with localcontext(prec=PRECISION, rounding=ROUND_HALF_EVEN):
        mean = sum(values, Decimal(0)) / Decimal(VOLATILITY_OBSERVATIONS)
        return (values[-1] / mean - 1).quantize(RAW_QUANTUM, rounding=ROUND_HALF_EVEN)


# --------------------------------------------------------------------------
# The first run and the second
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_first_run_loads_both_histories_and_writes_the_whole_window(
    sessions: Callable[[], Session],
) -> None:
    fred = FakeFred()
    result = await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))

    assert isinstance(result, FredMacroRefreshed)
    # An empty table asks for the history, whatever FRED's ``count`` says:
    # the recorded bodies report 9628 and 794, and neither is read.
    assert _body(VIX_SERIES)["count"] == 9628 and _body(JUNK_SERIES)["count"] == 794
    assert fred.calls == [(VIX_SERIES, FRED_MACRO_HISTORY_LIMIT), (JUNK_SERIES, FRED_MACRO_HISTORY_LIMIT)]
    assert FRED_MACRO_HISTORY_LIMIT == 400 and FRED_MACRO_HISTORY_THRESHOLD == 320

    stored = _observations(sessions)
    for series_id in SERIES:
        assert sum(1 for s, _ in stored if s == series_id) == FRED_MACRO_HISTORY_LIMIT
    # Thanksgiving is stored as FRED published it (C5) ...
    assert stored[(VIX_SERIES, THANKSGIVING)] == Decimal("26.8")
    assert stored[(JUNK_SERIES, THANKSGIVING)] == Decimal("3.77")

    rows = _components(sessions)
    # WINDOW_SESSIONS + 1 = 253, not the Done-when's 252: load_start(L) is the
    # first session of ``previous``'s window (C9), so the composite's previous
    # reading is complete on the first day. A deliberate departure.
    window = list(nyse_sessions_between(load_start(L), L))
    assert len(window) == WINDOW_SESSIONS + 1
    for component in (ComponentKey.VOLATILITY, ComponentKey.JUNK_BOND):
        # ... and belongs to no session: every row is an NYSE session through L.
        assert _dates(rows, component) == window
    assert (ComponentKey.JUNK_BOND.value, THANKSGIVING) not in rows

    junk = rows[(ComponentKey.JUNK_BOND.value, L)]
    assert junk[:3] == (Decimal("3.7700000000"), "fred:BAMLH0A0HYM2", None)
    assert junk[3] == NOW
    vix = rows[(ComponentKey.VOLATILITY.value, L)]
    assert vix[:3] == (
        _expected_volatility(_history(VIX_SERIES), L), "fred:VIXCLS", None
    )

    assert result.latest_completed_session == L
    assert [(s.series_id, s.limit, s.stored_values_before, s.observations) for s in result.series] == [
        (VIX_SERIES, 400, 0, 400),
        (JUNK_SERIES, 400, 0, 400),
    ]
    for outcome in result.components:
        assert outcome.first_session == window[0] and outcome.last_session == L
        assert outcome.written == WINDOW_SESSIONS + 1
        assert outcome.no_value == ()


@pytest.mark.asyncio
async def test_a_second_run_fetches_ten_and_rewrites_only_the_recheck_window(
    sessions: Callable[[], Session],
) -> None:
    fred = FakeFred()
    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))
    before = _components(sessions)

    later = NOW + timedelta(minutes=1)
    result = await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(later))

    assert isinstance(result, FredMacroRefreshed)
    assert fred.calls[2:] == [(VIX_SERIES, FRED_MACRO_RECENT_LIMIT), (JUNK_SERIES, FRED_MACRO_RECENT_LIMIT)]
    assert FRED_MACRO_RECENT_LIMIT == 10
    after = _components(sessions)
    assert after.keys() == before.keys()
    floor = _floor(L)
    for (component, day), (value, source, members, computed_at) in after.items():
        if day >= floor:
            assert computed_at == later, (component, day)
        else:
            assert computed_at == NOW, (component, day)
        assert (value, source, members) == before[(component, day)][:3]
    for outcome in result.components:
        assert (outcome.first_session, outcome.last_session) == (floor, L)
        assert outcome.written == RECHECK_SESSIONS + 1


@pytest.mark.asyncio
async def test_after_the_half_day_closes_it_is_computed_and_thanksgiving_is_still_not(
    sessions: Callable[[], Session],
) -> None:
    """At 13:30 ET on the half-day, L is the half-day itself.

    Its volatility mean reads every observation dated on or before it --
    Thanksgiving's 26.8 included (C5) -- while Thanksgiving gets no row.
    """
    histories = _histories()
    histories[VIX_SERIES].insert(0, FredObservation(VIX_SERIES, HALF_DAY, Decimal("24.5")))
    histories[JUNK_SERIES].insert(0, FredObservation(JUNK_SERIES, HALF_DAY, Decimal("3.70")))
    fred = FakeFred(histories)
    after_close = datetime(2026, 11, 27, 18, 30, tzinfo=UTC)

    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(after_close))

    rows = _components(sessions)
    assert _dates(rows, ComponentKey.VOLATILITY)[-1] == HALF_DAY
    assert (ComponentKey.VOLATILITY.value, THANKSGIVING) not in rows
    expected = _expected_volatility(histories[VIX_SERIES], HALF_DAY)
    assert rows[(ComponentKey.VOLATILITY.value, HALF_DAY)][0] == expected
    assert rows[(ComponentKey.JUNK_BOND.value, HALF_DAY)][0] == Decimal("3.7000000000")


@pytest.mark.asyncio
async def test_nothing_after_the_latest_completed_session_is_written(
    sessions: Callable[[], Session],
) -> None:
    """At 11:15 ET on 2026-11-30 the half-day is L; a Monday print is not computed."""
    histories = _histories()
    monday = date(2026, 11, 30)
    for series_id in SERIES:
        histories[series_id][:0] = [
            FredObservation(series_id, monday, Decimal("20")),
            FredObservation(series_id, HALF_DAY, Decimal("21")),
        ]
    await refresh_fred_macro(
        fred=FakeFred(histories),
        session_factory=sessions,
        now=_clock(datetime(2026, 11, 30, 16, 15, tzinfo=UTC)),
    )
    rows = _components(sessions)
    for component in (ComponentKey.VOLATILITY, ComponentKey.JUNK_BOND):
        assert _dates(rows, component)[-1] == HALF_DAY
    assert _observations(sessions)[(VIX_SERIES, monday)] == Decimal("20")


def _extended(through: date) -> dict[str, list[FredObservation]]:
    """:func:`_histories` plus a print for every session after Thanksgiving through ``through``."""
    histories = _histories()
    later = nyse_sessions_between(THANKSGIVING + timedelta(days=1), through)
    for series_id, value in ((VIX_SERIES, Decimal("20")), (JUNK_SERIES, Decimal("3.70"))):
        histories[series_id][:0] = [FredObservation(series_id, d, value) for d in reversed(later)]
    return histories


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("newest", "computed"),
    [
        # 2026-12-01's floor, five sessions back, is 2026-11-23: on or before L,
        # so the floor through L is still computed although the newest row is
        # after L.
        (date(2026, 12, 1), (date(2026, 11, 23), L)),
        # 2026-12-04's floor is 2026-11-27, after L: nothing to compute.
        (date(2026, 12, 4), (None, None)),
    ],
)
async def test_sessions_are_empty_only_when_the_newest_row_is_past_the_recheck_window_of_l(
    sessions: Callable[[], Session],
    newest: date,
    computed: tuple[date | None, date | None],
) -> None:
    """``first_session``/``last_session`` are ``None`` only when the floor is after L."""
    assert _floor(newest) == (computed[0] or date(2026, 11, 27))
    fred = FakeFred(_extended(newest))
    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(_after_close(newest)))
    before = _components(sessions)
    assert _dates(before, ComponentKey.VOLATILITY)[-1] == newest

    # A clock behind the table (L = 2026-11-25), as after a clock correction.
    result = await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))

    assert isinstance(result, FredMacroRefreshed)
    for outcome in result.components:
        assert (outcome.first_session, outcome.last_session) == computed
        if computed[0] is None:
            assert outcome.written == 0 and outcome.no_value == ()
        else:
            assert outcome.written == len(nyse_sessions_between(computed[0], L))
    if computed[0] is None:
        assert _components(sessions) == before


# --------------------------------------------------------------------------
# Absences are logged, never written
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_junk_not_yet_posted_for_l_logs_at_info_and_volatility_still_writes(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    histories = _histories()
    histories[JUNK_SERIES] = _without(histories[JUNK_SERIES], L)
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    result = await refresh_fred_macro(
        fred=FakeFred(histories), session_factory=sessions, now=_clock(NOW)
    )

    rows = _components(sessions)
    assert (ComponentKey.VOLATILITY.value, L) in rows
    assert (ComponentKey.JUNK_BOND.value, L) not in rows
    assert len(_dates(rows, ComponentKey.JUNK_BOND)) == WINDOW_SESSIONS
    [record] = _no_value_records(caplog)
    # 11:15 ET on D: L is the previous NYSE session, whose junk FRED posts
    # the next morning, so its absence is not yet due -- INFO, still logged
    # (owner, 2026-12-07).
    _assert_not_yet_due(record)
    assert record.rule == NoValueRule.NO_OBSERVATION_ON_SESSION.value  # type: ignore[attr-defined]
    assert record.series_id == JUNK_SERIES  # type: ignore[attr-defined]
    assert record.component == ComponentKey.JUNK_BOND.value  # type: ignore[attr-defined]
    assert record.session == L.isoformat()  # type: ignore[attr-defined]
    assert record.at == NOW.isoformat()  # type: ignore[attr-defined]
    assert record.stored_row_kept is False  # type: ignore[attr-defined]
    assert isinstance(result, FredMacroRefreshed)
    junk = next(c for c in result.components if c.component is ComponentKey.JUNK_BOND)
    assert junk.no_value == (L,)


@pytest.mark.asyncio
async def test_vix_missing_for_l_at_11_15_is_info_like_junk(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    # VIX usually posts earlier than junk (09:38 ET in the one sample), so a
    # VIX still missing at 11:15 is later than usual. The owner's rule
    # (2026-12-07) is about the session, not the series: any absence on L,
    # judged by the clock, is not yet due. The after-close run is what
    # escalates it to WARNING if it is still missing then.
    histories = _histories()
    histories[VIX_SERIES] = _without(histories[VIX_SERIES], L)
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    await refresh_fred_macro(
        fred=FakeFred(histories), session_factory=sessions, now=_clock(NOW)
    )

    rows = _components(sessions)
    assert (ComponentKey.VOLATILITY.value, L) not in rows
    assert (ComponentKey.JUNK_BOND.value, L) in rows
    [record] = _no_value_records(caplog)
    _assert_not_yet_due(record)
    assert record.rule == NoValueRule.NO_OBSERVATION_ON_SESSION.value  # type: ignore[attr-defined]
    assert record.series_id == VIX_SERIES  # type: ignore[attr-defined]
    assert record.component == ComponentKey.VOLATILITY.value  # type: ignore[attr-defined]
    assert record.session == L.isoformat()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_a_retracted_value_for_l_logs_missing_observation_and_keeps_the_stored_row(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    await refresh_fred_macro(fred=FakeFred(), session_factory=sessions, now=_clock(NOW))
    kept = _components(sessions)[(ComponentKey.JUNK_BOND.value, L)]

    histories = _histories()
    histories[JUNK_SERIES] = _blanked(histories[JUNK_SERIES], L)
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)
    await refresh_fred_macro(
        fred=FakeFred(histories),
        session_factory=sessions,
        now=_clock(NOW + timedelta(minutes=1)),
    )

    assert _observations(sessions)[(JUNK_SERIES, L)] is None
    [record] = _no_value_records(caplog)
    assert record.rule == NoValueRule.MISSING_OBSERVATION.value  # type: ignore[attr-defined]
    assert record.session == L.isoformat()  # type: ignore[attr-defined]
    # The stored row proves FRED published L's value, so "not yet published"
    # would be false: a withdrawal is WARNING, even on L.
    _assert_late(record)
    # No delete path exists; the stored row stays and the log says so.
    assert record.stored_row_kept is True  # type: ignore[attr-defined]
    assert _components(sessions)[(ComponentKey.JUNK_BOND.value, L)] == kept


#: Monday 2026-11-30, a full session: its close, and 17:00 ET after it.
MONDAY = date(2026, 11, 30)
MONDAY_CLOSE = datetime(2026, 11, 30, 21, 0, tzinfo=UTC)
MONDAY_AFTER_CLOSE = datetime(2026, 11, 30, 22, 0, tzinfo=UTC)
#: The half-day's 13:00 ET close.
HALF_DAY_CLOSE = datetime(2026, 11, 27, 18, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_after_close_todays_absence_is_info_and_the_previous_sessions_is_warning(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    # The after-close run on D sees L = D. D's junk is not yet due; the
    # previous NYSE session's junk still missing then is genuinely late
    # (owner, 2026-12-07).
    histories = _histories()
    histories[VIX_SERIES] = _prepended(histories[VIX_SERIES], VIX_SERIES, (HALF_DAY, MONDAY))
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    result = await refresh_fred_macro(
        fred=FakeFred(histories), session_factory=sessions, now=_clock(MONDAY_AFTER_CLOSE)
    )

    assert isinstance(result, FredMacroRefreshed)
    assert result.latest_completed_session == MONDAY
    assert [r.session for r in _no_value_records(caplog)] == [  # type: ignore[attr-defined]
        HALF_DAY.isoformat(),
        MONDAY.isoformat(),
    ]
    today = _no_value_for(caplog, MONDAY)
    _assert_not_yet_due(today)
    assert today.rule == NoValueRule.NO_OBSERVATION_ON_SESSION.value  # type: ignore[attr-defined]
    assert today.series_id == JUNK_SERIES  # type: ignore[attr-defined]
    assert today.at == MONDAY_AFTER_CLOSE.isoformat()  # type: ignore[attr-defined]
    previous = _no_value_for(caplog, HALF_DAY)
    _assert_late(previous)
    assert previous.rule == NoValueRule.NO_OBSERVATION_ON_SESSION.value  # type: ignore[attr-defined]
    assert previous.series_id == JUNK_SERIES  # type: ignore[attr-defined]
    assert previous.at == MONDAY_AFTER_CLOSE.isoformat()  # type: ignore[attr-defined]
    rows = _components(sessions)
    assert (ComponentKey.VOLATILITY.value, MONDAY) in rows
    assert (ComponentKey.JUNK_BOND.value, MONDAY) not in rows


@pytest.mark.asyncio
async def test_a_dot_for_l_is_info_and_a_dot_for_an_older_session_is_warning(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    older = date(2026, 11, 24)
    histories = _histories()
    histories[JUNK_SERIES] = _blanked(_blanked(histories[JUNK_SERIES], L), older)
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    await refresh_fred_macro(fred=FakeFred(histories), session_factory=sessions, now=_clock(NOW))

    assert len(_no_value_records(caplog)) == 2
    at_l = _no_value_for(caplog, L)
    assert at_l.rule == NoValueRule.MISSING_OBSERVATION.value  # type: ignore[attr-defined]
    _assert_not_yet_due(at_l)
    # No row was ever stored for L, so nothing contradicts "not yet published".
    assert at_l.stored_row_kept is False  # type: ignore[attr-defined]
    at_older = _no_value_for(caplog, older)
    assert at_older.rule == NoValueRule.MISSING_OBSERVATION.value  # type: ignore[attr-defined]
    _assert_late(at_older)


@pytest.mark.parametrize(
    ("day", "close", "previous"),
    [
        pytest.param(MONDAY, MONDAY_CLOSE, HALF_DAY, id="full-session"),
        pytest.param(HALF_DAY, HALF_DAY_CLOSE, L, id="half-day"),
    ],
)
@pytest.mark.parametrize(
    ("offset", "after_close"),
    [
        pytest.param(timedelta(microseconds=-1), False, id="one-instant-before-close"),
        pytest.param(timedelta(0), True, id="at-close"),
        pytest.param(timedelta(hours=1), True, id="after-close"),
    ],
)
@pytest.mark.asyncio
async def test_whether_todays_absence_is_computed_turns_on_the_calendar_close(
    sessions: Callable[[], Session],
    caplog: pytest.LogCaptureFixture,
    day: date,
    close: datetime,
    previous: date,
    offset: timedelta,
    after_close: bool,
) -> None:
    # The calendar's close, not an hour written here: the half-day's is 13:00 ET.
    assert nyse_session_close(day) == close
    instant = close + offset
    histories = _histories()
    for series_id in SERIES:
        # Every session through ``day`` present, except junk on ``day`` itself.
        through = day if series_id == VIX_SERIES else previous
        extra = tuple(d for d in (HALF_DAY, MONDAY) if d <= through)
        histories[series_id] = _prepended(histories[series_id], series_id, extra)
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    result = await refresh_fred_macro(
        fred=FakeFred(histories), session_factory=sessions, now=_clock(instant)
    )

    assert isinstance(result, FredMacroRefreshed)
    expected_latest = day if after_close else previous
    assert latest_completed_session(instant) == expected_latest
    assert result.latest_completed_session == expected_latest
    for outcome in result.components:
        assert outcome.last_session == expected_latest
    records = _no_value_records(caplog)
    if after_close:
        [record] = records
        assert record.session == day.isoformat()  # type: ignore[attr-defined]
        assert record.series_id == JUNK_SERIES  # type: ignore[attr-defined]
        _assert_not_yet_due(record)
    else:
        # Today is not computed before its close: nothing about it is logged.
        assert records == []


@pytest.mark.asyncio
async def test_insufficient_history_on_l_is_not_a_posting_delay_and_stays_warning(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    histories = _histories()
    histories[VIX_SERIES] = histories[VIX_SERIES][: VOLATILITY_OBSERVATIONS - 20]
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    await refresh_fred_macro(fred=FakeFred(histories), session_factory=sessions, now=_clock(NOW))

    at_l = _no_value_for(caplog, L)
    assert at_l.rule == NoValueRule.INSUFFICIENT_HISTORY.value  # type: ignore[attr-defined]
    assert at_l.series_id == VIX_SERIES  # type: ignore[attr-defined]
    _assert_late(at_l)
    # No session of a short history is "not yet due", L included.
    assert all(r.levelno == logging.WARNING for r in _no_value_records(caplog))


@pytest.mark.asyncio
async def test_a_non_positive_mean_on_l_is_not_a_posting_delay_and_stays_warning(
    sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    # A VIX history of zeros: every 50-value mean is 0, so every session --
    # L included -- is NON_POSITIVE_MEAN, a data fault rather than FRED
    # running late.
    histories = _histories()
    histories[VIX_SERIES] = [replace(o, value=Decimal(0)) for o in histories[VIX_SERIES]]
    caplog.set_level(logging.INFO, logger=fred_macro.__name__)

    await refresh_fred_macro(fred=FakeFred(histories), session_factory=sessions, now=_clock(NOW))

    at_l = _no_value_for(caplog, L)
    assert at_l.rule == NoValueRule.NON_POSITIVE_MEAN.value  # type: ignore[attr-defined]
    assert at_l.series_id == VIX_SERIES  # type: ignore[attr-defined]
    _assert_late(at_l)
    assert all(r.levelno == logging.WARNING for r in _no_value_records(caplog))
    assert _dates(_components(sessions), ComponentKey.VOLATILITY) == []


# --------------------------------------------------------------------------
# Failures raise and write nothing
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_fetch_failure_on_the_second_series_raises_and_leaves_both_tables(
    sessions: Callable[[], Session],
) -> None:
    await refresh_fred_macro(fred=FakeFred(), session_factory=sessions, now=_clock(NOW))
    components_before = _components(sessions)
    observations_before = _observations(sessions)

    histories = _histories()
    histories[VIX_SERIES].insert(0, FredObservation(VIX_SERIES, HALF_DAY, Decimal("99")))
    fred = FakeFred(histories, fail={JUNK_SERIES: FredError("FRED answered 500")})
    with pytest.raises(FredError, match="500"):
        await refresh_fred_macro(
            fred=fred,
            session_factory=sessions,
            now=_clock(datetime(2026, 11, 27, 18, 30, tzinfo=UTC)),
        )

    assert [s for s, _ in fred.calls] == [VIX_SERIES, JUNK_SERIES]
    assert _components(sessions) == components_before
    assert _observations(sessions) == observations_before


@pytest.mark.asyncio
async def test_a_malformed_value_is_refused_not_read_as_a_gap(
    sessions: Callable[[], Session],
) -> None:
    body = _body(VIX_SERIES)
    body["observations"][0]["value"] = "n/a"

    class MalformedFred(FakeFred):
        async def observations(
            self, series_id: str, *, limit: int = 10
        ) -> list[FredObservation]:
            self.calls.append((series_id, limit))
            return parse_observations(series_id, body)

    with pytest.raises(FredError, match="n/a"):
        await refresh_fred_macro(
            fred=MalformedFred(), session_factory=sessions, now=_clock(NOW)
        )
    assert _observations(sessions) == {}
    assert _components(sessions) == {}


@pytest.mark.asyncio
async def test_without_fred_nothing_is_requested_and_nothing_written(
    sessions: Callable[[], Session],
) -> None:
    for job in (refresh_fred_macro, catch_up_fred_macro):
        result = await job(fred=None, session_factory=sessions, now=_clock(NOW))
        assert isinstance(result, NotRefreshed)
        assert "FRED_API_KEY" in result.reason
    assert _observations(sessions) == {}
    assert _components(sessions) == {}


# --------------------------------------------------------------------------
# Depth
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_depth_counts_stored_values_and_switches_at_the_threshold(
    sessions: Callable[[], Session],
) -> None:
    """319 values (plus NULL gaps) asks for 400; 320 values asks for 10."""
    vix = _history(VIX_SERIES)
    junk = _history(JUNK_SERIES)
    threshold = FRED_MACRO_HISTORY_THRESHOLD
    # 319 values and three "." rows for VIX: 322 rows, still short of 320 values.
    gaps = [replace(o, value=None) for o in vix[threshold - 1 : threshold + 2]]
    _seed(sessions, vix[: threshold - 1] + gaps)
    _seed(sessions, junk[:threshold])

    fred = FakeFred()
    result = await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))

    assert fred.calls == [(VIX_SERIES, FRED_MACRO_HISTORY_LIMIT), (JUNK_SERIES, FRED_MACRO_RECENT_LIMIT)]
    assert isinstance(result, FredMacroRefreshed)
    assert [s.stored_values_before for s in result.series] == [threshold - 1, threshold]


def _after_close(day: date) -> datetime:
    """22:00 UTC on ``day``: after a November close, so ``day`` is L."""
    return datetime.combine(day, time(22, 0), tzinfo=UTC)


@pytest.mark.parametrize(
    ("missed", "expected_limit"),
    [
        (1, FRED_MACRO_RECENT_LIMIT),
        # The boundary: 5 + RECHECK_SESSIONS == FRED_MACRO_RECENT_LIMIT is not
        # *more* than ten, so ten observations still serve.
        (FRED_MACRO_RECENT_LIMIT - RECHECK_SESSIONS, FRED_MACRO_RECENT_LIMIT),
        (FRED_MACRO_RECENT_LIMIT - RECHECK_SESSIONS + 1, FRED_MACRO_HISTORY_LIMIT),
        # Past ten missed sessions, ``limit=10`` could not even reach them all:
        # the old rule left permanent holes here.
        (12, FRED_MACRO_HISTORY_LIMIT),
    ],
)
@pytest.mark.asyncio
async def test_depth_reaches_back_over_missed_sessions_and_backfills_every_one(
    sessions: Callable[[], Session], missed: int, expected_limit: int
) -> None:
    """A full table whose newest row is ``missed`` sessions before L.

    C5's 320-value test alone would ask for ten. The depth also asks for the
    history when the sessions after the newest row through L, plus the
    recheck window, are more than ten observations can cover.
    """
    assert RECHECK_SESSIONS == 5 and FRED_MACRO_RECENT_LIMIT == 10
    through_l = nyse_sessions_between(L - timedelta(days=40), L)
    newest = through_l[-(missed + 1)]
    gap = list(through_l[-missed:])
    full = _histories()
    earlier = {s: [o for o in h if o.date <= newest] for s, h in full.items()}
    fred = FakeFred(earlier)
    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(_after_close(newest)))
    assert len(fred.calls) == 2
    assert not any(day in gap for _, day in _observations(sessions))

    fred.histories = full
    result = await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))

    assert isinstance(result, FredMacroRefreshed)
    assert fred.calls[2:] == [(VIX_SERIES, expected_limit), (JUNK_SERIES, expected_limit)]
    assert [s.limit for s in result.series] == [expected_limit, expected_limit]
    assert all(s.stored_values_before >= FRED_MACRO_HISTORY_THRESHOLD for s in result.series)
    stored = _observations(sessions)
    rows = _components(sessions)
    for series_id in SERIES:
        assert all((series_id, day) in stored for day in gap)
    for outcome in result.components:
        assert outcome.no_value == ()
        assert (outcome.first_session, outcome.last_session) == (_floor(newest), L)
        for day in nyse_sessions_between(_floor(newest), L):
            assert rows[(outcome.component.value, day)][3] == NOW, (outcome.component, day)


# --------------------------------------------------------------------------
# Catch-up at start
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_catch_up_refreshes_an_empty_table(sessions: Callable[[], Session]) -> None:
    fred = FakeFred()
    result = await catch_up_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))
    assert isinstance(result, FredMacroRefreshed)
    assert fred.calls == [(VIX_SERIES, 400), (JUNK_SERIES, 400)]


@pytest.mark.asyncio
async def test_catch_up_skips_a_current_table_with_its_reason(
    sessions: Callable[[], Session],
) -> None:
    fred = FakeFred()
    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))
    result = await catch_up_fred_macro(
        fred=fred, session_factory=sessions, now=_clock(NOW + timedelta(minutes=5))
    )
    assert isinstance(result, NotRefreshed)
    assert len(fred.calls) == 2
    # The newest row is Thanksgiving's, on or after 2026-11-24 (two sessions
    # before 2026-11-27), and each series holds 400 values.
    assert "2026-11-26" in result.reason and "2026-11-24" in result.reason
    assert "400" in result.reason


@pytest.mark.asyncio
async def test_catch_up_refreshes_a_stale_newest_row(sessions: Callable[[], Session]) -> None:
    fred = FakeFred()
    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))
    # 11:15 ET Monday 2026-12-07: two sessions back is 2026-12-03.
    result = await catch_up_fred_macro(
        fred=fred,
        session_factory=sessions,
        now=_clock(datetime(2026, 12, 7, 16, 15, tzinfo=UTC)),
    )
    assert isinstance(result, FredMacroRefreshed)
    # L is Friday 2026-12-04, six sessions after the newest row (Thanksgiving):
    # six plus the recheck window is more than ten observations cover, so the
    # catch-up asks for the history although each series holds 400 values.
    assert fred.calls[2:] == [(VIX_SERIES, 400), (JUNK_SERIES, 400)]


@pytest.mark.asyncio
async def test_catch_up_staleness_follows_its_own_constant(
    sessions: Callable[[], Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FRED_MACRO_STALE_AFTER_SESSIONS sets the threshold, not DGS3MO's constant."""
    assert dgs3mo_catch_up_threshold(date(2026, 11, 30)) == L
    assert dgs3mo_catch_up_threshold(date(2026, 11, 30), sessions=1) == HALF_DAY

    fred = FakeFred()
    await refresh_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))
    # 11:15 ET Monday 2026-11-30; the newest row is Thanksgiving, 2026-11-26.
    monday = _clock(datetime(2026, 11, 30, 16, 15, tzinfo=UTC))
    assert FRED_MACRO_STALE_AFTER_SESSIONS == 2
    skipped = await catch_up_fred_macro(fred=fred, session_factory=sessions, now=monday)
    assert isinstance(skipped, NotRefreshed) and len(fred.calls) == 2

    # One session back is the half-day, after Thanksgiving: now stale.
    monkeypatch.setattr(fred_macro, "FRED_MACRO_STALE_AFTER_SESSIONS", 1)
    refreshed = await catch_up_fred_macro(fred=fred, session_factory=sessions, now=monday)
    assert isinstance(refreshed, FredMacroRefreshed) and len(fred.calls) == 4

    # Ten sessions back from 2026-12-07 is 2026-11-20: current again.
    monkeypatch.setattr(fred_macro, "FRED_MACRO_STALE_AFTER_SESSIONS", 10)
    skipped = await catch_up_fred_macro(
        fred=fred,
        session_factory=sessions,
        now=_clock(datetime(2026, 12, 7, 16, 15, tzinfo=UTC)),
    )
    assert isinstance(skipped, NotRefreshed) and len(fred.calls) == 4
    assert "2026-11-20" in skipped.reason and "10 sessions back" in skipped.reason


@pytest.mark.asyncio
async def test_catch_up_refreshes_a_series_short_of_the_threshold(
    sessions: Callable[[], Session],
) -> None:
    _seed(sessions, _history(VIX_SERIES)[: FRED_MACRO_HISTORY_THRESHOLD - 1])
    _seed(sessions, _history(JUNK_SERIES))
    fred = FakeFred()
    result = await catch_up_fred_macro(fred=fred, session_factory=sessions, now=_clock(NOW))
    assert isinstance(result, FredMacroRefreshed)
    assert fred.calls == [(VIX_SERIES, 400), (JUNK_SERIES, 10)]


# --------------------------------------------------------------------------
# The latest completed session
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        # 11:15 ET on a trading day: the previous session.
        (datetime(2026, 12, 7, 16, 15, tzinfo=UTC), date(2026, 12, 4)),
        # The close is the boundary: one second before it, still the previous.
        (datetime(2026, 12, 7, 20, 59, 59, tzinfo=UTC), date(2026, 12, 4)),
        (datetime(2026, 12, 7, 21, 0, tzinfo=UTC), date(2026, 12, 7)),
        # Thanksgiving is no session.
        (datetime(2026, 11, 26, 16, 15, tzinfo=UTC), date(2026, 11, 25)),
        # The half-day after it: 11:15 ET is before its 13:00 close.
        (datetime(2026, 11, 27, 16, 15, tzinfo=UTC), date(2026, 11, 25)),
        (datetime(2026, 11, 27, 17, 59, 59, tzinfo=UTC), date(2026, 11, 25)),
        (datetime(2026, 11, 27, 18, 0, tzinfo=UTC), date(2026, 11, 27)),
        # The Monday after: the half-day is a session like any other.
        (datetime(2026, 11, 30, 16, 15, tzinfo=UTC), date(2026, 11, 27)),
    ],
)
def test_the_latest_completed_session(instant: datetime, expected: date) -> None:
    assert latest_completed_session(instant) == expected


def test_the_latest_completed_session_refuses_a_naive_instant() -> None:
    with pytest.raises((TypeError, ValueError)):
        latest_completed_session(datetime(2026, 12, 7, 11, 15))


# --------------------------------------------------------------------------
# Rule 9: the module reaches no runtime
# --------------------------------------------------------------------------


def _imports(module_name: str) -> set[str]:
    spec = importlib.util.find_spec(module_name)
    assert spec is not None and spec.origin is not None, module_name
    names: set[str] = set()
    for node in ast.walk(ast.parse(Path(spec.origin).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{module_name} uses a relative import"
            assert node.module is not None
            names.add(node.module)
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def _is_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def _reachable(start: str) -> tuple[set[str], set[str]]:
    """``corollary`` modules reachable from ``start``, and everything they import."""
    seen: set[str] = set()
    imported: set[str] = set()
    frontier = [start]
    while frontier:
        name = frontier.pop()
        if name in seen or not _is_module(name):
            continue
        seen.add(name)
        parts = name.split(".")
        frontier.extend(".".join(parts[:i]) for i in range(1, len(parts)))
        direct = _imports(name)
        imported |= direct
        frontier.extend(n for n in direct if n.split(".")[0] == "corollary")
    return seen, imported


def test_the_module_reaches_no_engine_no_api_and_no_vendor_sdk() -> None:
    reachable, imported = _reachable(fred_macro.__name__)
    assert "corollary.data.macro.store" in reachable  # the scan follows imports
    banned = ("corollary.engine", "corollary.api")
    assert sorted(n for n in reachable for b in banned if n == b or n.startswith(b + ".")) == []
    assert sorted(n for n in imported if n.split(".")[0] == "alpaca") == []
    direct = {n for n in _imports(fred_macro.__name__) if _is_module(n)}
    outside = {
        n for n in direct
        if n.split(".")[0] not in sys.stdlib_module_names
        and n.split(".")[0] != "sqlalchemy"
        and not n.startswith(("corollary.data.", "corollary.db.", "corollary.calendars", "corollary.wire"))
    }
    assert outside == set()
