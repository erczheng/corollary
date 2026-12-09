"""The composite prices job's computation and storage (step 8, U5): ``prices.py``.

Spec ``2026-11-17-phase-3-step-8-composite.md``: C1 (the recheck window), C2
(the four price components), C3 (the universe), C13 (rule 9), *Testing ->
U4-U6* and unit U5.

The bars are synthetic and deterministic (no ``random``): a fake
:class:`PriceBarsSource` answers ``stock_bars`` from a formula over the NYSE
calendar, honouring ``start``/``end``, so a run is checked against U1's own
functions applied to the *full* series. One test reads U0's recorded SPY/TLT
fixture for the wire shape. The latest completed session throughout is Friday
2026-12-04, and ``NOW`` is that evening, after close + 60 minutes.
"""

import ast
from bisect import bisect_left, bisect_right
import asyncio
import json
import logging
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from corollary.calendars import NYSE_TZ, nyse_session_close, nyse_sessions_between
from corollary.data.macro import prices
from corollary.data.macro.components import (
    Adjustment,
    BarSeries,
    ComponentKey,
    NoValueRule,
    RawValue,
    breadth,
    momentum,
    safe_haven,
    strength_over,
)
from corollary.data.macro.composite import WINDOW_SESSIONS, load_start
from corollary.data.macro.prices import (
    GAP_SAMPLE,
    LATEST_NOT_CLOSED_RULE,
    LOOKBACK_MARGIN_SESSIONS,
    GAPS_RULE,
    FETCH_RULE,
    NO_SEED_RULE,
    NO_VALUE_EVENT,
    NON_SIP_FEED_RULE,
    PRICE_COMPONENTS,
    STOPPED_TRADING_WARN_AT,
    UNIVERSE_BATCH,
    bar_series,
    needs_catch_up,
    run_composite_prices,
)
from corollary.data.macro.store import RECHECK_SESSIONS
from corollary.data.providers.interface import Bar, BarTimeframe, OptionSnapshot
from corollary.db.models import Base, CompositeComponentValue
from corollary.db.session import create_db_engine, sqlite_url

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "alpaca"

LATEST = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 23, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
SEED_AS_OF = date(2026, 9, 30)

M = ComponentKey.MOMENTUM
ST = ComponentKey.STRENGTH
BR = ComponentKey.BREADTH
SH = ComponentKey.SAFE_HAVEN

#: Every session the fake can answer for, ascending.
CALENDAR = nyse_sessions_between(date(2023, 6, 1), date(2027, 3, 31))
INDEX = {day: i for i, day in enumerate(CALENDAR)}

#: An empty component's history load: ``load_start(latest)`` through
#: ``latest``, so U2's ``previous`` window (C9) is complete on the first day
#: -- the span U4's ``fred_macro`` loads too. One more than the window.
HISTORY_LOAD = WINDOW_SESSIONS + 1


def _before(session: date, count: int) -> date:
    """The session ``count`` sessions before ``session``."""
    return CALENDAR[INDEX[session] - count]


def _ending(session: date, count: int) -> tuple[date, ...]:
    i = INDEX[session]
    return CALENDAR[i + 1 - count : i + 1]


def _stamp(session: date) -> datetime:
    """Alpaca's daily-bar stamp: midnight ET, as aware UTC."""
    return datetime.combine(session, time(0), NYSE_TZ).astimezone(UTC)


# --- The synthetic market --------------------------------------------------------

_STEPS = tuple(Decimal(n) / Decimal(4) for n in range(41))
_SPREAD = Decimal("1.25")


def _k(symbol: str) -> int:
    return sum(map(ord, symbol))


def _bar(symbol: str, session: date, adjustment: str) -> Bar:
    i, k = INDEX[session], _k(symbol)
    close = Decimal(100 + k % 50) + _STEPS[(i * 7 + k * 3) % 41]
    if adjustment == "all":
        close += Decimal("0.5")
    return Bar(
        symbol=symbol,
        at=_stamp(session),
        open=close,
        high=close + _SPREAD,
        low=close - _SPREAD,
        close=close,
        volume=1000 + (i * 37 + k * 11) % 500,
        trade_count=10,
        vwap=None,
    )


@dataclass
class Call:
    symbols: tuple[str, ...]
    timeframe: BarTimeframe
    start: datetime | None
    end: datetime | None
    limit: int | None
    adjustment: str


@dataclass
class FakeSource:
    """A ``PriceBarsSource`` over the synthetic market. Records every call.

    Also the chain half of the scheduler's ``MacroPricesSource`` (U6), so the
    rule 9 isolation tests, which pass this as ``macro_prices``, run
    ``composite_put_call`` against a fake that answers: ``option_chain`` is
    returned as-is (empty by default, which the job records as a skip).
    """

    feed: str = "sip"
    #: symbol -> its first session (its "listing"). Default: the calendar's start.
    listings: dict[str, date] = field(default_factory=dict)
    #: symbol -> its last session (it stopped trading). Default: none.
    delistings: dict[str, date] = field(default_factory=dict)
    #: (symbol, adjustment, session) with no bar.
    missing: set[tuple[str, str, date]] = field(default_factory=set)
    #: symbols that return no bars at all.
    empty: set[str] = field(default_factory=set)
    #: answer through this session whatever ``end`` says (a feed that overshoots).
    overshoot_to: date | None = None
    #: raise on the call for which this returns True.
    fail_on: Callable[[Call], bool] | None = None
    #: (symbol, adjustment) -> bars returned as-is, ignoring the range.
    prebuilt: dict[tuple[str, str], list[Bar]] = field(default_factory=dict)
    calls: list[Call] = field(default_factory=list)
    option_feed: str = "indicative"
    option_chain: dict[str, OptionSnapshot] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.feeds = SimpleNamespace(stock_historical=self.feed, options=self.option_feed)

    async def option_snapshots(self, underlying: str) -> dict[str, OptionSnapshot]:
        return dict(self.option_chain)

    async def stock_bars(
        self,
        symbols: Sequence[str],
        *,
        timeframe: BarTimeframe = BarTimeframe.DAY,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        adjustment: str = "split",
    ) -> dict[str, list[Bar]]:
        call = Call(tuple(symbols), timeframe, start, end, limit, adjustment)
        self.calls.append(call)
        if self.fail_on is not None and self.fail_on(call):
            raise ConnectionError("synthetic outage")
        assert start is not None and end is not None
        first = start.astimezone(NYSE_TZ).date()
        last = end.astimezone(NYSE_TZ).date()
        if self.overshoot_to is not None:
            last = self.overshoot_to
        out: dict[str, list[Bar]] = {}
        for symbol in symbols:
            if (symbol, adjustment) in self.prebuilt:
                out[symbol] = self.prebuilt[(symbol, adjustment)]
                continue
            if symbol in self.empty:
                continue
            lo = max(first, self.listings.get(symbol, CALENDAR[0]))
            hi = min(last, self.delistings.get(symbol, last))
            bars = [
                _bar(symbol, day, adjustment)
                for day in CALENDAR[bisect_left(CALENDAR, lo) : bisect_right(CALENDAR, hi)]
                if (symbol, adjustment, day) not in self.missing
            ]
            if bars:
                out[symbol] = bars
        return out

    def universe_calls(self) -> list[Call]:
        return [c for c in self.calls if "SPY" not in c.symbols]


def _full(source: FakeSource, symbol: str, adjustment: Adjustment) -> BarSeries:
    """The symbol's whole synthetic history through LATEST, for expected values."""
    listed = source.listings.get(symbol, CALENDAR[0])
    delisted = source.delistings.get(symbol, LATEST)
    bars = [
        _bar(symbol, day, adjustment.value)
        for day in CALENDAR
        if listed <= day <= min(delisted, LATEST) and (symbol, adjustment.value, day) not in source.missing
        and symbol not in source.empty
    ]
    return bar_series(symbol, bars, adjustment, through=LATEST)


@dataclass(frozen=True)
class StubSeed:
    as_of: date
    names: frozenset[str]

    def symbols(self) -> frozenset[str]:
        return self.names


def _seed_of(names: Sequence[str]) -> Callable[[Any], StubSeed]:
    seed = StubSeed(SEED_AS_OF, frozenset(names))
    return lambda _factory: seed


def _no_seed(_factory: Any) -> None:
    return None


NAMES = ("AAA", "BBB", "CCC", "DDD", "EEE")


# --- The database ------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "corollary.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine)


def _rows(factory: sessionmaker[Session], component: ComponentKey) -> list[CompositeComponentValue]:
    with factory() as s:
        return list(
            s.scalars(
                select(CompositeComponentValue)
                .where(CompositeComponentValue.component == component.value)
                .order_by(CompositeComponentValue.date)
            ).all()
        )


def _dates(factory: sessionmaker[Session], component: ComponentKey) -> list[date]:
    return [r.date for r in _rows(factory, component)]


def _snapshot(factory: sessionmaker[Session]) -> dict[tuple[date, str], tuple[str, datetime]]:
    with factory() as s:
        return {
            (r.date, r.component): (str(r.raw_value), r.computed_at)
            for r in s.scalars(select(CompositeComponentValue)).all()
        }


async def _run(
    source: FakeSource,
    factory: sessionmaker[Session],
    *,
    latest: date = LATEST,
    now: datetime = NOW,
    seed: Callable[[Any], Any] | None = None,
    correlation_id: str | None = None,
) -> prices.PricesRunReport:
    return await run_composite_prices(
        source,
        factory,
        latest_completed=latest,
        now=now,
        load_seed=seed if seed is not None else _seed_of(NAMES),
        correlation_id=correlation_id,
    )


def _records(caplog: pytest.LogCaptureFixture, **match: Any) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if all(getattr(r, key, None) == value for key, value in match.items())
    ]


# --- The history load ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_empty_table_loads_253_sessions_of_each_from_load_start_through_latest_completed(
    factory: sessionmaker[Session],
) -> None:
    source = FakeSource()
    report = await _run(source, factory)

    window = _ending(LATEST, HISTORY_LOAD)
    assert window[0] == load_start(LATEST)
    for component in PRICE_COMPONENTS:
        assert _dates(factory, component) == list(window), component
        outcome = report.outcome(component)
        assert (outcome.written, outcome.first, outcome.last) == (HISTORY_LOAD, window[0], LATEST)
        assert outcome.skipped is None
    assert report.strength_ineligible == 0

    # Every value equals U1's function over the *full* history.
    spy_split = _full(source, "SPY", Adjustment.SPLIT)
    spy_all = _full(source, "SPY", Adjustment.ALL)
    tlt_all = _full(source, "TLT", Adjustment.ALL)
    universe = [_full(source, n, Adjustment.SPLIT) for n in NAMES]
    expected_strength = strength_over(universe, window)
    for row in _rows(factory, M):
        value = momentum(spy_split, row.date)
        assert isinstance(value, RawValue)
        assert row.raw_value == value.value
        assert row.source == "alpaca_daily:sip"
        assert row.members is None and row.universe_as_of is None
    for row in _rows(factory, SH):
        value = safe_haven(spy_all, tlt_all, row.date)
        assert isinstance(value, RawValue)
        assert row.raw_value == value.value
    for row in _rows(factory, ST):
        value = expected_strength[row.date]
        assert isinstance(value, RawValue)
        assert (row.raw_value, row.members) == (value.value, value.members)
        assert row.universe_as_of == SEED_AS_OF
    for row in _rows(factory, BR):
        value = breadth(universe, row.date)
        assert isinstance(value, RawValue)
        assert (row.raw_value, row.members) == (value.value, value.members)
        assert row.universe_as_of == SEED_AS_OF
    for row in _rows(factory, M):
        assert row.computed_at == NOW


@pytest.mark.asyncio
async def test_a_second_run_rewrites_only_the_recheck_window(
    factory: sessionmaker[Session],
) -> None:
    source = FakeSource()
    await _run(source, factory)
    before = _snapshot(factory)

    report = await _run(source, factory, now=LATER)

    after = _snapshot(factory)
    assert after.keys() == before.keys()
    floor = _before(LATEST, RECHECK_SESSIONS)
    for (day, component), (value, computed_at) in after.items():
        assert value == before[(day, component)][0]
        if day < floor:
            assert computed_at == before[(day, component)][1], (day, component)
        else:
            assert computed_at != before[(day, component)][1], (day, component)
    for component in PRICE_COMPONENTS:
        outcome = report.outcome(component)
        assert (outcome.written, outcome.first, outcome.last) == (
            RECHECK_SESSIONS + 1,
            floor,
            LATEST,
        )


@pytest.mark.asyncio
async def test_the_recheck_runs_from_five_before_the_stored_newest_and_never_older(
    factory: sessionmaker[Session],
) -> None:
    source = FakeSource()
    stored_newest = _before(LATEST, 3)
    await _run(source, factory, latest=stored_newest)
    before = _snapshot(factory)

    report = await _run(source, factory, now=LATER)

    floor = _before(stored_newest, RECHECK_SESSIONS)
    after = _snapshot(factory)
    for (day, component), (_, computed_at) in after.items():
        if day < floor:
            assert computed_at == before[(day, component)][1]
        else:
            assert computed_at != before.get((day, component), (None, None))[1]
    for component in PRICE_COMPONENTS:
        outcome = report.outcome(component)
        assert (outcome.first, outcome.last) == (floor, LATEST)
        assert outcome.written == len(nyse_sessions_between(floor, LATEST))
        assert _dates(factory, component)[-1] == LATEST


@pytest.mark.asyncio
async def test_nothing_is_written_after_latest_completed_even_when_the_feed_overshoots(
    factory: sessionmaker[Session],
) -> None:
    source = FakeSource(overshoot_to=date(2026, 12, 11))
    await _run(source, factory)
    for component in PRICE_COMPONENTS:
        assert max(_dates(factory, component)) == LATEST
    for call in source.calls:
        assert call.end is not None and call.end <= (nyse_session_close(LATEST) or NOW)


@pytest.mark.asyncio
@pytest.mark.parametrize("day", [date(2026, 12, 5), date(2026, 11, 26)])
async def test_a_latest_completed_that_is_not_a_session_raises_before_any_request(
    factory: sessionmaker[Session], day: date
) -> None:
    source = FakeSource()
    with pytest.raises(ValueError, match="not an NYSE session"):
        await _run(source, factory, latest=day)
    assert source.calls == []
    assert _snapshot(factory) == {}


@pytest.mark.asyncio
async def test_a_naive_now_or_a_datetime_session_is_refused(
    factory: sessionmaker[Session],
) -> None:
    with pytest.raises(ValueError, match="aware"):
        await _run(FakeSource(), factory, now=NOW.replace(tzinfo=None))
    with pytest.raises(TypeError):
        await run_composite_prices(
            FakeSource(), factory, latest_completed=NOW, now=NOW  # type: ignore[arg-type]
        )


#: LATEST's close + 60 minutes (C14): the first instant LATEST is the expected session.
LATEST_SETTLED = (nyse_session_close(LATEST) or NOW) + timedelta(minutes=60)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("latest", "now", "expected"),
    [
        # The next session, asked for on LATEST's evening.
        (date(2026, 12, 7), NOW, LATEST),
        # LATEST itself, one minute before its close + 60.
        (LATEST, LATEST_SETTLED - timedelta(minutes=1), _before(LATEST, 1)),
    ],
    ids=["next_session", "a_minute_early"],
)
async def test_a_latest_completed_after_the_expected_session_is_refused_and_writes_nothing(
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
    latest: date,
    now: datetime,
    expected: date,
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    source = FakeSource()
    with pytest.raises(ValueError, match="has not closed"):
        await _run(source, factory, latest=latest, now=now)
    assert source.calls == []
    assert _snapshot(factory) == {}

    refused = _records(caplog, rule=LATEST_NOT_CLOSED_RULE)
    assert len(refused) == 1
    record = refused[0]
    assert record.levelno == logging.ERROR
    assert getattr(record, "latest_completed") == latest.isoformat()
    assert getattr(record, "expected") == expected.isoformat()
    assert getattr(record, "now") == now.isoformat()
    assert getattr(record, "at") == now.isoformat()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("latest", "now"),
    [(LATEST, LATEST_SETTLED), (_before(LATEST, 1), NOW)],
    ids=["equal_at_the_boundary", "earlier"],
)
async def test_a_latest_completed_at_or_before_the_expected_session_is_accepted(
    factory: sessionmaker[Session], latest: date, now: datetime
) -> None:
    report = await _run(FakeSource(), factory, latest=latest, now=now)
    for component in PRICE_COMPONENTS:
        assert report.outcome(component).last == latest
        assert _dates(factory, component)[-1] == latest


# --- Rule 8: the feed, the seed, missing bars -----------------------------------------


@pytest.mark.asyncio
async def test_a_non_sip_feed_refuses_strength_and_breadth_and_the_others_write(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    source = FakeSource(feed="iex")
    report = await _run(source, factory)

    assert _dates(factory, ST) == [] and _dates(factory, BR) == []
    assert len(_dates(factory, M)) == HISTORY_LOAD and len(_dates(factory, SH)) == HISTORY_LOAD
    assert {r.source for r in _rows(factory, M)} == {"alpaca_daily:iex"}
    for component in (ST, BR):
        skipped = report.outcome(component).skipped
        assert skipped is not None and "iex" in skipped
    assert report.strength_ineligible is None
    assert source.universe_calls() == []

    refused = _records(caplog, rule=NON_SIP_FEED_RULE)
    assert len(refused) == 1
    record = refused[0]
    assert record.levelno == logging.WARNING
    assert getattr(record, "feed") == "iex"
    assert getattr(record, "at") == NOW.isoformat()
    assert set(getattr(record, "components")) == {"strength", "breadth"}


@pytest.mark.asyncio
async def test_no_seed_skips_strength_and_breadth_with_the_reason(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    source = FakeSource()
    report = await _run(source, factory, seed=_no_seed)

    assert _dates(factory, ST) == [] and _dates(factory, BR) == []
    assert len(_dates(factory, M)) == HISTORY_LOAD and len(_dates(factory, SH)) == HISTORY_LOAD
    for component in (ST, BR):
        assert report.outcome(component).skipped is not None
    assert source.universe_calls() == []
    skipped = _records(caplog, rule=NO_SEED_RULE)
    assert len(skipped) == 1
    assert getattr(skipped[0], "at") == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_missing_spy_or_tlt_bar_is_no_row_and_a_logged_no_value(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    spy_gap = _before(LATEST, 40)
    tlt_gap = _before(LATEST, 70)
    source = FakeSource(missing={("SPY", "split", spy_gap), ("TLT", "all", tlt_gap)})
    report = await _run(source, factory)

    assert spy_gap not in _dates(factory, M)
    assert tlt_gap not in _dates(factory, SH)
    assert len(_dates(factory, M)) == HISTORY_LOAD - 1 and len(_dates(factory, SH)) == HISTORY_LOAD - 1
    assert report.outcome(M).no_value == 1 and report.outcome(SH).no_value == 1

    momentum_gap = _records(caplog, event=NO_VALUE_EVENT, component="momentum")
    assert [getattr(r, "session") for r in momentum_gap] == [spy_gap.isoformat()]
    assert getattr(momentum_gap[0], "rule") == NoValueRule.NO_BAR_ON_SESSION.value
    assert getattr(momentum_gap[0], "at") == NOW.isoformat()
    haven_gap = _records(caplog, event=NO_VALUE_EVENT, component="safe_haven")
    assert [getattr(r, "session") for r in haven_gap] == [tlt_gap.isoformat()]


@pytest.mark.asyncio
async def test_per_name_gaps_are_one_record_a_run_with_a_bounded_sample(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    names = [f"N{i:02d}" for i in range(40)]
    gap_day = _before(LATEST, 2)
    gappy = names[:15]
    absent = names[15:27]
    source = FakeSource(
        missing={(n, "split", gap_day) for n in gappy}, empty=set(absent)
    )
    report = await _run(source, factory, seed=_seed_of(names))

    gaps = _records(caplog, rule=GAPS_RULE)
    assert len(gaps) == 1
    record = gaps[0]
    counts = getattr(record, "counts")
    samples = getattr(record, "samples")
    assert counts["no_bars"] == 12
    assert counts["missing_sessions"] == 15
    assert counts["strength_ineligible"] == 12
    for kind, sample in samples.items():
        assert len(sample) <= GAP_SAMPLE, kind
        assert sample == sorted(sample)
    assert set(samples["no_bars"]) <= set(absent)
    assert report.gaps["no_bars"].count == 12
    assert report.strength_ineligible == 12
    # The strength row on the gap day counts the names that had a bar on it.
    on_gap = [r for r in _rows(factory, ST) if r.date == gap_day]
    assert on_gap[0].members == 40 - 12 - 15


@pytest.mark.asyncio
async def test_one_names_corrupt_bars_are_rejected_and_every_component_still_writes(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    # BBB's feed repeats a session: U1 refuses the series with ValueError. Left
    # to raise, it would stop all four components on every run for as long as
    # the bar stays in strength's lookback (about a year).
    span = [d for d in CALENDAR if d <= LATEST]
    corrupt = [_bar("BBB", day, "split") for day in span]
    corrupt.insert(len(corrupt) // 2, corrupt[len(corrupt) // 2])
    source = FakeSource(prebuilt={("BBB", "split"): corrupt})

    report = await _run(source, factory)

    for component in PRICE_COMPONENTS:
        assert report.outcome(component).written == HISTORY_LOAD, component
    [record] = _records(caplog, rule=GAPS_RULE)
    assert getattr(record, "counts")["rejected_bars"] == 1
    assert getattr(record, "samples")["rejected_bars"] == ["BBB"]
    assert "BBB" in getattr(record, "rejected_reasons")
    # Refused, not absent: the feed did return bars for it.
    assert getattr(record, "counts")["no_bars"] == 0
    assert report.gaps["rejected_bars"].count == 1
    # Strength counts it ineligible, so its members are the other four.
    assert report.strength_ineligible == 1
    assert {r.members for r in _rows(factory, ST)} == {len(NAMES) - 1}


@pytest.mark.asyncio
async def test_a_gaps_record_with_only_ineligible_names_is_info(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    # NEW lists inside the latest strength window: ineligible for an expected
    # reason, with every bar since its listing present. That is not a fault.
    source = FakeSource(listings={"NEW": _before(LATEST, 250)})
    await _run(source, factory, seed=_seed_of(["AAA", "BBB", "NEW"]))

    [record] = _records(caplog, rule=GAPS_RULE)
    counts = getattr(record, "counts")
    assert counts == {
        "no_bars": 0,
        "missing_sessions": 0,
        "stopped_trading": 0,
        "rejected_bars": 0,
        "strength_ineligible": 1,
    }
    # Still emitted (rule 8), just not as a warning.
    assert record.levelno == logging.INFO


def _corrupt_bbb() -> list[Bar]:
    span = [d for d in CALENDAR if d <= LATEST]
    corrupt = [_bar("BBB", day, "split") for day in span]
    corrupt.insert(len(corrupt) // 2, corrupt[len(corrupt) // 2])
    return corrupt


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["no_bars", "missing_sessions", "rejected_bars"])
async def test_a_gaps_record_with_a_real_gap_is_a_warning(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    if kind == "no_bars":
        source = FakeSource(empty={"BBB"})
    elif kind == "missing_sessions":
        source = FakeSource(missing={("AAA", "split", _before(LATEST, 2))})
    else:
        source = FakeSource(prebuilt={("BBB", "split"): _corrupt_bbb()})
    await _run(source, factory)

    [record] = _records(caplog, rule=GAPS_RULE)
    assert getattr(record, "counts")[kind] >= 1
    assert record.levelno == logging.WARNING


@pytest.mark.asyncio
async def test_a_name_that_stopped_trading_is_info_not_a_missing_session(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    # OLD's bars end two sessions before the newest, with none missing before
    # that: a delisting the seed has not caught up with (AES and TECH on
    # 2026-12-08), not a hole in the feed. It must not warn every evening.
    last = _before(LATEST, 2)
    source = FakeSource(delistings={"OLD": last})
    report = await _run(source, factory, seed=_seed_of(["AAA", "BBB", "OLD"]))

    [record] = _records(caplog, rule=GAPS_RULE)
    counts = getattr(record, "counts")
    assert counts["stopped_trading"] == 1
    assert counts["missing_sessions"] == 0
    assert getattr(record, "samples")["stopped_trading"] == ["OLD"]
    assert getattr(record, "stopped_last_bars") == {"OLD": last.isoformat()}
    assert record.levelno == logging.INFO
    assert report.gaps["stopped_trading"].count == 1
    # Still ineligible for strength: it has no bar on the newest session.
    assert report.gaps["strength_ineligible"].sample == ("OLD",)


@pytest.mark.asyncio
async def test_a_hole_inside_a_series_is_missing_even_when_the_name_also_stopped(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    hole = _before(LATEST, 40)
    # HOL trades through LATEST with one hole; BTH has the same hole and then
    # stops. A hole is a fault either way, and a name is in one kind only.
    source = FakeSource(
        missing={("HOL", "split", hole), ("BTH", "split", hole)},
        delistings={"BTH": _before(LATEST, 3)},
    )
    report = await _run(source, factory, seed=_seed_of(["AAA", "HOL", "BTH"]))

    [record] = _records(caplog, rule=GAPS_RULE)
    counts = getattr(record, "counts")
    assert counts["missing_sessions"] == 2
    assert counts["stopped_trading"] == 0
    assert getattr(record, "samples")["missing_sessions"] == ["BTH", "HOL"]
    assert getattr(record, "stopped_last_bars") == {}
    assert record.levelno == logging.WARNING
    assert report.gaps["missing_sessions"].count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stopped", "level"),
    [(STOPPED_TRADING_WARN_AT, logging.INFO), (STOPPED_TRADING_WARN_AT + 1, logging.WARNING)],
)
async def test_many_names_stopping_at_once_is_a_warning(
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
    stopped: int,
    level: int,
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    # The threshold is a literal here, the 5 its comment names, so moving the
    # constant fails this test rather than moving the expectation with it.
    assert STOPPED_TRADING_WARN_AT == 5
    gone = [f"G{i:02d}" for i in range(stopped)]
    last = _before(LATEST, 1)
    source = FakeSource(delistings={n: last for n in gone})
    await _run(source, factory, seed=_seed_of(["AAA", "BBB", *gone]))

    [record] = _records(caplog, rule=GAPS_RULE)
    assert getattr(record, "counts")["stopped_trading"] == stopped
    assert getattr(record, "counts")["missing_sessions"] == 0
    assert getattr(record, "stopped_last_bars") == {n: last.isoformat() for n in gone}
    assert record.levelno == level


@pytest.mark.asyncio
async def test_delistings_on_different_sessions_never_add_up_to_a_warning(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    # A quarter's acquisitions close on different dates; the seed keeps listing
    # them all. Seven stopped names, at most two on any one session: INFO.
    caplog.set_level(logging.INFO, logger=prices.__name__)
    lasts = [_before(LATEST, k) for k in (1, 1, 2, 2, 3, 4, 4)]
    gone = {f"G{i:02d}": day for i, day in enumerate(lasts)}
    await _run(FakeSource(delistings=gone), factory, seed=_seed_of(["AAA", "BBB", *gone]))

    [record] = _records(caplog, rule=GAPS_RULE)
    assert getattr(record, "counts")["stopped_trading"] == 7
    assert record.levelno == logging.INFO


@pytest.mark.asyncio
async def test_a_wrong_type_from_u1_still_fails_the_run(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only a data fault is per-name. A TypeError is a code fault for every
    # name, and must not be swallowed as a "rejected" one.
    real = prices.bar_series

    def wrong_type(symbol: str, *args: Any, **kwargs: Any) -> BarSeries:
        if symbol == "BBB":
            raise TypeError("a wrong type reached U1")
        return real(symbol, *args, **kwargs)

    monkeypatch.setattr(prices, "bar_series", wrong_type)
    with pytest.raises(TypeError):
        await _run(FakeSource(), factory)
    for component in PRICE_COMPONENTS:
        assert _dates(factory, component) == []


@pytest.mark.asyncio
async def test_the_universe_fetch_starts_before_the_earliest_strength_window(
    factory: sessionmaker[Session],
) -> None:
    earliest = _ending(LATEST, HISTORY_LOAD)[0]
    earliest_window_start = _before(earliest, 251)
    latest_window_start = _before(LATEST, 251)
    listings = {
        "ONW": earliest_window_start,  # first bar on the window's first session
        "AFT": _before(earliest, 250),  # one session after it
        "NEW": _before(LATEST, 250),  # listed inside the latest window
    }
    names = ["AAA", "BBB", "ONW", "AFT", "NEW"]
    source = FakeSource(listings=listings)
    report = await _run(source, factory, seed=_seed_of(names))

    starts = {c.start for c in source.universe_calls()}
    assert len(starts) == 1
    start = starts.pop()
    # Exactly the margin before the earliest window's first session (C3, U1's
    # note), not merely before it. The margin is a literal here, the 10 its
    # docstring names, so shrinking the constant fails this test rather than
    # moving the expectation with it.
    assert LOOKBACK_MARGIN_SESSIONS == 10
    assert start is not None
    assert start.astimezone(NYSE_TZ).date() == _before(earliest_window_start, 10)

    by_date = {r.date: r for r in _rows(factory, ST)}
    # On the earliest session: AAA, BBB, ONW eligible; AFT and NEW not.
    assert by_date[earliest].members == 3
    # On LATEST: everything listed by the latest window's start, so all but NEW.
    assert latest_window_start > listings["AFT"]
    assert by_date[LATEST].members == 4
    assert report.strength_ineligible == 1
    assert report.gaps["strength_ineligible"].sample == ("NEW",)


# --- Requests --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_450_name_universe_goes_out_in_three_batches_and_adjustments_are_c2s(
    factory: sessionmaker[Session],
) -> None:
    names = [f"S{i:03d}" for i in range(450)]
    # Only a handful of names carry bars, to keep the test fast; the rest are gaps.
    source = FakeSource(empty=set(names[5:]))
    report = await _run(source, factory, seed=_seed_of(names))

    universe = source.universe_calls()
    assert [len(c.symbols) for c in universe] == [200, 200, 50]
    # ``_fetch`` calls, not HTTP requests: each call may page.
    assert report.fetch_calls == len(source.calls) == 5
    assert not hasattr(report, "requests")
    assert all(len(c.symbols) <= UNIVERSE_BATCH for c in universe)
    assert sorted(s for c in universe for s in c.symbols) == names
    assert {c.adjustment for c in universe} == {"split"}

    spy = [c for c in source.calls if "SPY" in c.symbols]
    assert sorted((c.symbols, c.adjustment) for c in spy) == [
        (("SPY",), "split"),
        (("SPY", "TLT"), "all"),
    ]
    for call in source.calls:
        assert call.timeframe is BarTimeframe.DAY
        assert call.limit is None


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["split_spy", "all"])
async def test_a_spy_or_tlt_fetch_failure_raises_logs_its_rule_and_writes_nothing(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, failing: str
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    names = [f"S{i:03d}" for i in range(250)]
    await _run(FakeSource(empty=set(names[5:])), factory, seed=_seed_of(names))
    before = _snapshot(factory)

    def fail_on(call: Call) -> bool:
        if failing == "split_spy":
            return call.symbols == ("SPY",)
        return call.adjustment == "all"

    source = FakeSource(empty=set(names[5:]), fail_on=fail_on)
    with pytest.raises(ConnectionError):
        await _run(source, factory, now=LATER, seed=_seed_of(names))
    assert _snapshot(factory) == before
    failed = _records(caplog, rule=FETCH_RULE)
    assert len(failed) == 1
    assert getattr(failed[0], "error") == "ConnectionError"
    assert "synthetic outage" not in failed[0].getMessage()


@pytest.mark.asyncio
async def test_a_universe_fetch_failure_still_writes_momentum_and_safe_haven_then_raises(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    # Owner, 2026-12-08: momentum and safe_haven need only SPY and TLT, so a
    # failed universe request skips strength and breadth for the run alone.
    caplog.set_level(logging.INFO, logger=prices.__name__)
    names = [f"S{i:03d}" for i in range(250)]

    def fail_on(call: Call) -> bool:
        return "SPY" not in call.symbols and call.symbols[0] == names[200]

    source = FakeSource(empty=set(names[5:]), fail_on=fail_on)
    with pytest.raises(ConnectionError):
        await _run(source, factory, seed=_seed_of(names), correlation_id="run-u")

    expected = list(_ending(LATEST, HISTORY_LOAD))
    assert _dates(factory, M) == expected
    assert _dates(factory, SH) == expected
    assert _dates(factory, ST) == []
    assert _dates(factory, BR) == []

    [failed] = _records(caplog, rule=FETCH_RULE)
    assert failed.levelno == logging.ERROR
    assert getattr(failed, "error") == "ConnectionError"
    assert getattr(failed, "first_symbol") == names[200]
    assert getattr(failed, "correlation_id") == "run-u"
    assert getattr(failed, "at") == NOW.isoformat()
    assert getattr(failed, "skipped_components") == ["strength", "breadth"]
    assert getattr(failed, "will_write_components") == ["momentum", "safe_haven"]
    assert "synthetic outage" not in failed.getMessage()
    assert "nothing was written" not in failed.getMessage()
    # No gaps record: the universe was not computed, so it has no gaps to report.
    assert _records(caplog, rule=GAPS_RULE) == []


@pytest.mark.asyncio
async def test_a_write_failure_after_a_universe_failure_chains_to_it(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """If momentum and safe_haven then fail to land, the write's error is what
    raises, and the universe failure that started it stays on the chain."""
    names = [f"S{i:03d}" for i in range(250)]

    def fail_on(call: Call) -> bool:
        return "SPY" not in call.symbols and call.symbols[0] == names[200]

    def locked(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(prices, "_write", locked)
    source = FakeSource(empty=set(names[5:]), fail_on=fail_on)
    with pytest.raises(RuntimeError) as raised:
        await _run(source, factory, seed=_seed_of(names))
    assert isinstance(raised.value.__cause__, ConnectionError)
    assert _dates(factory, M) == []
    assert _dates(factory, SH) == []


@pytest.mark.asyncio
async def test_a_universe_fetch_failure_leaves_strength_and_breadth_rows_untouched(
    factory: sessionmaker[Session],
) -> None:
    names = [f"S{i:03d}" for i in range(250)]
    await _run(FakeSource(empty=set(names[5:])), factory, seed=_seed_of(names))
    before = _snapshot(factory)

    def fail_on(call: Call) -> bool:
        return "SPY" not in call.symbols and call.symbols[0] == names[200]

    source = FakeSource(empty=set(names[5:]), fail_on=fail_on)
    with pytest.raises(ConnectionError):
        await _run(source, factory, now=LATER, seed=_seed_of(names))
    after = _snapshot(factory)
    assert set(after) == set(before)
    for (session, component), (value, computed_at) in after.items():
        if component in (ST.value, BR.value):
            assert (value, computed_at) == before[(session, component)]
    # The recheck rewrote momentum and safe_haven at the second run's time.
    rewritten = {key[1] for key, (_value, at) in after.items() if at != before[key][1]}
    assert rewritten == {M.value, SH.value}


# --- One correlation id a run ------------------------------------------------------------


def _scenario(name: str) -> tuple[FakeSource, Callable[[Any], Any], date, datetime]:
    """A run that emits the named records: (source, seed loader, latest, now)."""
    if name == "no_value_and_gaps":
        return (
            FakeSource(
                missing={("SPY", "split", _before(LATEST, 40)), ("AAA", "split", _before(LATEST, 2))},
                empty={"BBB"},
            ),
            _seed_of(NAMES),
            LATEST,
            NOW,
        )
    if name == "non_sip":
        return FakeSource(feed="iex"), _seed_of(NAMES), LATEST, NOW
    if name == "no_seed":
        return FakeSource(), _no_seed, LATEST, NOW
    if name == "empty_seed":
        return FakeSource(), _seed_of(()), LATEST, NOW
    if name == "fetch_failure":
        return FakeSource(fail_on=lambda call: call.adjustment == "all"), _seed_of(NAMES), LATEST, NOW
    assert name == "not_closed"
    return FakeSource(), _seed_of(NAMES), date(2026, 12, 7), NOW


_SCENARIOS = ["no_value_and_gaps", "non_sip", "no_seed", "empty_seed", "fetch_failure", "not_closed"]
_RAISES = {"fetch_failure": ConnectionError, "not_closed": ValueError}


async def _run_scenario(
    name: str, factory: sessionmaker[Session], correlation_id: str | None
) -> prices.PricesRunReport | None:
    source, seed, latest, now = _scenario(name)
    if name in _RAISES:
        with pytest.raises(_RAISES[name]):
            await _run(
                source, factory, latest=latest, now=now, seed=seed, correlation_id=correlation_id
            )
        return None
    return await _run(
        source, factory, latest=latest, now=now, seed=seed, correlation_id=correlation_id
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _SCENARIOS)
async def test_every_record_of_a_run_carries_the_callers_correlation_id(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, name: str
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    report = await _run_scenario(name, factory, "job-run-7")
    records = [r for r in caplog.records if r.name == prices.__name__]
    assert records, name
    assert [getattr(r, "correlation_id", None) for r in records] == ["job-run-7"] * len(records)
    if report is not None:
        assert report.correlation_id == "job-run-7"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _SCENARIOS)
async def test_a_run_without_a_correlation_id_generates_one_and_uses_it_throughout(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, name: str
) -> None:
    caplog.set_level(logging.INFO, logger=prices.__name__)
    report = await _run_scenario(name, factory, None)
    ids = {getattr(r, "correlation_id", None) for r in caplog.records if r.name == prices.__name__}
    assert len(ids) == 1, ids
    (run_id,) = ids
    # Hyphenated, as the app log keeps it: bare 32 hex reads <redacted>.
    assert isinstance(run_id, str)
    assert str(uuid.UUID(run_id)) == run_id
    if report is not None:
        assert report.correlation_id == run_id

    caplog.clear()
    await _run_scenario(name, factory, None)
    again = {getattr(r, "correlation_id", None) for r in caplog.records if r.name == prices.__name__}
    assert again.isdisjoint(ids)


# --- Rule 9 ------------------------------------------------------------------------------


@pytest.mark.serial
@pytest.mark.asyncio
async def test_the_event_loop_stays_responsive_while_253000_bars_are_computed(
    factory: sessionmaker[Session],
) -> None:
    names = [f"U{i:03d}" for i in range(500)]
    span = CALENDAR[INDEX[_before(_ending(LATEST, HISTORY_LOAD)[0], 251 + 20)] : INDEX[LATEST] + 1]
    prebuilt = {(n, "split"): [_bar(n, day, "split") for day in span] for n in names}
    assert sum(len(bars) for bars in prebuilt.values()) >= 253_000
    source = FakeSource(prebuilt=prebuilt)

    gaps: list[float] = []
    done = asyncio.Event()
    # The loop's own monotonic clock: what a stall is measured against.
    loop = asyncio.get_running_loop()

    async def ticker() -> None:
        last = loop.time()
        while not done.is_set():
            await asyncio.sleep(0.01)
            current = loop.time()
            gaps.append(current - last)
            last = current

    task = asyncio.create_task(ticker())
    started = loop.time()
    report = await _run(source, factory, seed=_seed_of(names))
    elapsed = loop.time() - started
    done.set()
    await task

    assert report.outcome(ST).written == HISTORY_LOAD
    assert report.outcome(BR).written == HISTORY_LOAD
    # The run was long enough to mean something, and the loop never stalled.
    assert elapsed > 0.5
    assert len(gaps) > 20
    assert max(gaps) < 0.5, f"the event loop stalled for {max(gaps):.2f}s"


def test_prices_imports_no_runtime_api_broker_or_vendor() -> None:
    tree = ast.parse(Path(prices.__file__).read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    for module in modules:
        assert not module.startswith("corollary.engine"), module
        assert not module.startswith("corollary.api"), module
        assert not module.startswith("alpaca"), module
        assert module != "corollary.data.providers.alpaca", module
        assert "sockets" not in module, module


# --- Mapping, on U0's recorded fixture ---------------------------------------------------


def _fixture_bars(name: str) -> dict[str, list[Bar]]:
    recording = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    body = json.loads(recording["body_raw"], parse_float=Decimal)
    out: dict[str, list[Bar]] = {}
    for symbol, raw in body["bars"].items():
        out[symbol] = [
            Bar(
                symbol=symbol,
                at=datetime.fromisoformat(b["t"].replace("Z", "+00:00")),
                open=b["o"],
                high=b["h"],
                low=b["l"],
                close=b["c"],
                volume=b["v"],
                trade_count=b["n"],
                vwap=b["vw"],
            )
            for b in raw
        ]
    return out


def test_recorded_spy_and_tlt_bars_map_to_exact_session_bars() -> None:
    bars = _fixture_bars("p8_stock_bars_spy_tlt_close_raw_20261127.json")
    spy = bar_series("SPY", bars["SPY"], Adjustment.SPLIT, through=date(2026, 11, 27))
    assert spy.bars[0].session == date(2026, 11, 19)
    assert spy.bars[0].close == Decimal("715.87")
    assert type(spy.bars[0].close) is Decimal
    assert spy.bars[0].volume == 76779335
    assert all(b.session.weekday() < 5 for b in spy.bars)
    assert date(2026, 11, 26) not in {b.session for b in spy.bars}
    # Bars after ``through`` are dropped.
    cut = bar_series("SPY", bars["SPY"], Adjustment.SPLIT, through=date(2026, 11, 20))
    assert [b.session for b in cut.bars] == [date(2026, 11, 19), date(2026, 11, 20)]


def test_a_summer_stamp_maps_to_its_eastern_date() -> None:
    summer = date(2026, 6, 1)
    bar = _bar("SPY", summer, "split")
    assert bar.at.hour == 4  # EDT midnight
    assert bar_series("SPY", [bar], Adjustment.SPLIT, through=summer).bars[0].session == summer


# --- The catch-up condition (C13) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("newest", "expected"),
    [
        ({}, True),
        ({c: LATEST for c in PRICE_COMPONENTS}, False),
        ({c: date(2026, 12, 7) for c in PRICE_COMPONENTS}, False),
        ({**{c: LATEST for c in PRICE_COMPONENTS}, ST: date(2026, 12, 3)}, True),
        ({c: LATEST for c in PRICE_COMPONENTS if c is not BR}, True),
        (
            {
                **{c: LATEST for c in PRICE_COMPONENTS},
                ComponentKey.PUT_CALL: date(2026, 1, 2),
            },
            False,
        ),
    ],
)
def test_needs_catch_up(newest: dict[ComponentKey, date], expected: bool) -> None:
    assert needs_catch_up(newest, LATEST) is expected
