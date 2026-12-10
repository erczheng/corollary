"""The composite's put/call component: fetch, map, compute, store (step 8, U6).

Spec: ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``, C4,
C13 and unit U6. Every chain here is U0's recorded ``chain-close`` sample --
the five snapshots each ``p8_option_chain_spy_close_*`` recording kept -- or
the ``expiring_raw`` pair, mapped to :class:`OptionSnapshot` the way the
provider's chain arrives. The expected ratios are derived by hand in each
test's comment, from the fixture's ``dailyBar.t`` and ``dailyBar.v``.

``tests/engine/test_composite_put_call_job.py`` is the scheduler half.
"""

from __future__ import annotations

import ast
import json
import logging
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from corollary.data.macro import put_call as put_call_module
from corollary.data.macro.components import ComponentKey, NoValueRule
from corollary.data.macro.composite import ComponentRow
from corollary.data.macro.put_call import (
    AFTER_READ_WINDOW_RULE,
    EMPTY_CHAIN_RULE,
    FETCH_RULE,
    GAP_EVENT,
    GAP_RULE,
    NO_VALUE_EVENT,
    SOURCE_PREFIX,
    UNPARSED_RULE,
    PutCallOutcome,
    read_window_end,
    run_composite_put_call,
    start_up_gap,
)
from corollary.data.macro.store import upsert_values
from corollary.data.providers.interface import AnalyticsSource, Bar, OptionSnapshot
from corollary.db.models import Base, CompositeComponentValue
from corollary.db.session import create_db_engine, sqlite_url

FIXTURES: Final = Path(__file__).resolve().parents[2] / "fixtures" / "alpaca"
PC: Final = ComponentKey.PUT_CALL

#: Monday 2026-11-30, a full session: 16:00 ET close, so the slot is 17:00 ET.
NOV_30: Final = date(2026, 11, 30)
NOV_30_SLOT: Final = datetime(2026, 11, 30, 22, 0, tzinfo=UTC)
#: Tuesday 2026-12-01's open, 09:30 ET: Nov 30's snapshot must be taken before it.
DEC_1_OPEN: Final = datetime(2026, 12, 1, 14, 30, tzinfo=UTC)
#: Midnight ET (EST) ending Nov 30's calendar date: the read window's end, always
#: before the next open (U0 item 3: the chain is depleted by 07:15 the next morning).
NOV_30_WINDOW_END: Final = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
#: The day after Thanksgiving, a half-day: 13:00 ET close, slot 14:00 ET.
NOV_27: Final = date(2026, 11, 27)
NOV_27_SLOT: Final = datetime(2026, 11, 27, 19, 0, tzinfo=UTC)

FEED: Final = "indicative"


# --- The recorded chains ------------------------------------------------------------


def _bar(symbol: str, raw: Mapping[str, Any] | None) -> Bar | None:
    if raw is None:
        return None
    return Bar(
        symbol=symbol,
        at=datetime.fromisoformat(raw["t"].replace("Z", "+00:00")),
        open=raw["o"],
        high=raw["h"],
        low=raw["l"],
        close=raw["c"],
        volume=raw["v"],
        trade_count=raw["n"],
        vwap=raw.get("vw"),
    )


def _snapshot(symbol: str, raw: Mapping[str, Any]) -> OptionSnapshot:
    return OptionSnapshot(
        symbol=symbol,
        latest_quote=None,
        latest_trade=None,
        minute_bar=_bar(symbol, raw.get("minuteBar")),
        daily_bar=_bar(symbol, raw.get("dailyBar")),
        previous_daily_bar=_bar(symbol, raw.get("prevDailyBar")),
        implied_volatility=None,
        greeks=None,
        analytics_source=AnalyticsSource.UNAVAILABLE,
    )


def _chain(name: str) -> dict[str, OptionSnapshot]:
    """One recording's snapshots. Prices parse as ``Decimal``; ``v`` is a JSON int."""
    recording = json.loads((FIXTURES / name).read_text(encoding="utf-8"), parse_float=Decimal)
    raw_body = recording.get("body_raw")
    body = (
        json.loads(raw_body, parse_float=Decimal) if raw_body is not None else recording["body"]
    )
    return {symbol: _snapshot(symbol, raw) for symbol, raw in body["snapshots"].items()}


def _nov_30() -> dict[str, OptionSnapshot]:
    return _chain("p8_option_chain_spy_close_20261130.json")


def _nov_27() -> dict[str, OptionSnapshot]:
    return _chain("p8_option_chain_spy_close_20261127.json")


def _renamed(snapshot: OptionSnapshot, symbol: str, *, volume: int | None = None) -> OptionSnapshot:
    bar = snapshot.daily_bar
    assert bar is not None
    new_bar = Bar(
        symbol=symbol,
        at=bar.at,
        open=bar.open,
        high=bar.high,
        low=bar.low,
        close=bar.close,
        volume=bar.volume if volume is None else volume,
        trade_count=bar.trade_count,
        vwap=bar.vwap,
    )
    return OptionSnapshot(
        symbol=symbol,
        latest_quote=None,
        latest_trade=None,
        minute_bar=None,
        daily_bar=new_bar,
        previous_daily_bar=None,
        implied_volatility=None,
        greeks=None,
        analytics_source=AnalyticsSource.UNAVAILABLE,
    )


# --- The source and the clock ---------------------------------------------------------


class Clock:
    """A clock a test sets by hand; the fake source can move it during a fetch."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class FakeChain:
    """``option_snapshots`` over a fixed chain. Records every call and its arguments."""

    def __init__(
        self,
        snapshots: Mapping[str, OptionSnapshot],
        *,
        feed: str = FEED,
        fail: Exception | None = None,
        during_fetch: Callable[[], None] | None = None,
    ) -> None:
        self.snapshots = dict(snapshots)
        self.feeds = SimpleNamespace(options=feed, stock_historical="sip")
        self.fail = fail
        self.during_fetch = during_fetch
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def option_snapshots(self, *args: Any, **kwargs: Any) -> dict[str, OptionSnapshot]:
        self.calls.append((args, kwargs))
        if self.during_fetch is not None:
            self.during_fetch()
        if self.fail is not None:
            raise self.fail
        return dict(self.snapshots)


# --- The database ----------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "corollary.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine)


def _rows(factory: sessionmaker[Session]) -> list[tuple[date, str, str, int | None, str]]:
    with factory() as s:
        return [
            (r.date, str(r.raw_value), r.source, r.members, r.computed_at.isoformat())
            for r in s.scalars(
                select(CompositeComponentValue)
                .where(CompositeComponentValue.component == PC.value)
                .order_by(CompositeComponentValue.date)
            ).all()
        ]


def _store(factory: sessionmaker[Session], session: date, value: str, members: int) -> None:
    row = ComponentRow(
        component=PC,
        session=session,
        raw_value=Decimal(value),
        source="alpaca_option_snapshot:indicative",
        members=members,
        universe_as_of=None,
        computed_at=datetime(2026, 11, 1, tzinfo=UTC),
    )
    with factory() as s:
        upsert_values(s, [row], newest_stored={})
        s.commit()


def _records(caplog: pytest.LogCaptureFixture, **match: Any) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if all(getattr(r, key, None) == value for key, value in match.items())
    ]


# --- The session filter, on U0's chains -------------------------------------------------


@pytest.mark.asyncio
async def test_a_contract_with_a_stale_daily_bar_is_excluded(
    factory: sessionmaker[Session],
) -> None:
    # Nov 30's sample: dated Nov 30 are P700 (4948), P773 (48), P806 (3) and
    # C724 (143); P617's dailyBar is dated Nov 27, so its 211 is excluded.
    # 4999 / 143 = 34.95804195804..., four members.
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(source, factory, clock=Clock(NOV_30_SLOT))

    assert report.outcome is PutCallOutcome.WRITTEN
    assert report.session == NOV_30
    assert report.value == Decimal("34.9580419580")
    assert report.members == 4
    assert report.counts is not None
    assert report.counts.contracts == 5
    assert report.counts.dated_other_session == 1
    assert report.counts.dated_on_session == 4
    assert (report.counts.put_volume, report.counts.call_volume) == (4999, 143)
    assert _rows(factory) == [
        (NOV_30, "34.9580419580", f"{SOURCE_PREFIX}:{FEED}", 4, NOV_30_SLOT.isoformat())
    ]


@pytest.mark.asyncio
async def test_a_large_stale_call_is_excluded_on_the_half_day(
    factory: sessionmaker[Session],
) -> None:
    # Nov 27 (half-day) sample: dated Nov 27 are P620 (453) and C805 (8).
    # C835's 4712 is dated Nov 20, P798's 2 Nov 10 and C560's 16 Nov 25: all
    # excluded. Unfiltered the calls would be 4736 and the ratio ~0.1. 453/8.
    source = FakeChain(_nov_27())
    report = await run_composite_put_call(source, factory, clock=Clock(NOV_27_SLOT))

    assert report.session == NOV_27
    assert report.value == Decimal("56.6250000000")
    assert report.members == 2
    assert [row[:4] for row in _rows(factory)] == [
        (NOV_27, "56.6250000000", f"{SOURCE_PREFIX}:{FEED}", 2)
    ]


@pytest.mark.asyncio
async def test_the_expiring_contracts_count_and_an_undated_one_is_excluded(
    factory: sessionmaker[Session],
) -> None:
    # Nov 30's sample plus ten Nov 30 expiries: C500 (28), C495 (3) and C475
    # (10) are dated Nov 30; four carry a Nov 27 bar and three none at all.
    # Calls 143 + 41 = 184, puts 4999: 27.16847826086..., seven members.
    chain = _nov_30() | _chain("p8_option_chain_spy_close_expiring_raw_20261130.json")
    report = await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))

    assert report.value == Decimal("27.1684782609")
    assert report.members == 7
    assert report.counts is not None
    assert report.counts.contracts == 15
    assert report.counts.no_daily_bar == 3
    assert report.counts.dated_other_session == 5


@pytest.mark.asyncio
async def test_an_adjusted_root_is_excluded(factory: sessionmaker[Session]) -> None:
    # An SPY1 contract dated Nov 30 with a large call volume: counted, it would
    # move the ratio far from 4999/143. It is dropped and counted as adjusted.
    chain = _nov_30()
    chain["SPY1261202C00724000"] = _renamed(
        chain["SPY261202C00724000"], "SPY1261202C00724000", volume=1_000_000
    )
    report = await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))

    assert report.value == Decimal("34.9580419580")
    assert report.members == 4
    assert report.counts is not None
    assert report.counts.adjusted == 1


@pytest.mark.asyncio
async def test_the_whole_chain_is_requested_with_no_filter(
    factory: sessionmaker[Session],
) -> None:
    source = FakeChain(_nov_30())
    await run_composite_put_call(source, factory, clock=Clock(NOV_30_SLOT))
    assert source.calls == [(("SPY",), {})]


@pytest.mark.asyncio
async def test_an_unparseable_symbol_is_excluded_and_logged(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    chain = _nov_30()
    chain["NOT-AN-OCC"] = _renamed(chain["SPY261202C00724000"], "NOT-AN-OCC", volume=9)
    report = await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))

    assert report.value == Decimal("34.9580419580")
    assert report.counts is not None
    assert report.counts.unparsed == 1
    (record,) = _records(caplog, rule=UNPARSED_RULE)
    assert record.levelno == logging.WARNING
    assert record.unparsed == 1
    assert record.sample == ["NOT-AN-OCC"]
    assert record.session == NOV_30.isoformat()


@pytest.mark.asyncio
async def test_a_float_volume_is_refused_and_nothing_is_written(
    factory: sessionmaker[Session],
) -> None:
    chain = _nov_30()
    bad = chain["SPY261202C00724000"]
    chain["SPY261202C00724000"] = _renamed(bad, "SPY261202C00724000", volume=143.0)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))
    assert _rows(factory) == []


# --- Rule 8: nothing written, the rule logged ---------------------------------------------


@pytest.mark.asyncio
async def test_zero_call_volume_writes_nothing_and_logs_the_rule(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    chain = _nov_30()
    del chain["SPY261202C00724000"]  # the only call dated Nov 30
    report = await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))

    assert report.outcome is PutCallOutcome.NO_VALUE
    assert _rows(factory) == []
    (record,) = _records(caplog, event=NO_VALUE_EVENT)
    assert record.levelno == logging.WARNING
    assert record.rule == NoValueRule.ZERO_CALL_VOLUME.value
    assert record.component == PC.value
    assert record.session == NOV_30.isoformat()
    assert record.contracts == 4
    assert record.dated_on_session == 3
    assert record.put_volume == 4999
    assert record.call_volume == 0
    assert record.at == NOV_30_SLOT.isoformat()


@pytest.mark.asyncio
async def test_an_empty_chain_writes_nothing_and_logs_the_rule(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # U0's Nov 27 expiries read on Nov 29: an empty snapshots map.
    chain = _chain("p8_option_chain_spy_close_expiring_raw_20261127.json")
    assert chain == {}
    report = await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))

    assert report.outcome is PutCallOutcome.EMPTY_CHAIN
    assert _rows(factory) == []
    (record,) = _records(caplog, rule=EMPTY_CHAIN_RULE)
    assert record.levelno == logging.WARNING
    assert record.session == NOV_30.isoformat()
    assert record.contracts == 0
    assert record.at == NOV_30_SLOT.isoformat()


@pytest.mark.asyncio
async def test_no_contract_dated_on_the_session_writes_nothing_and_logs_the_rule(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # Nov 27's chain read as if it were Nov 30's: nothing is dated Nov 30.
    report = await run_composite_put_call(
        FakeChain(_nov_27()), factory, clock=Clock(NOV_30_SLOT)
    )
    assert report.outcome is PutCallOutcome.NO_VALUE
    assert _rows(factory) == []
    (record,) = _records(caplog, event=NO_VALUE_EVENT)
    assert record.rule == NoValueRule.NO_CONTRACTS_ON_SESSION.value
    assert record.contracts == 5
    assert record.dated_on_session == 0


@pytest.mark.asyncio
async def test_a_snapshot_returning_at_midnight_et_is_discarded_as_a_gap(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # The run starts at the 17:00 slot, inside the window, but the fetch only
    # returns at midnight ET: the window has closed, so it is not Nov 30's.
    clock = Clock(NOV_30_SLOT)

    def slow_fetch() -> None:
        clock.now = NOV_30_WINDOW_END

    source = FakeChain(_nov_30(), during_fetch=slow_fetch)
    report = await run_composite_put_call(source, factory, clock=clock)

    assert report.outcome is PutCallOutcome.AFTER_READ_WINDOW
    assert report.value is None
    assert report.read_window_end == NOV_30_WINDOW_END
    assert _rows(factory) == []
    (record,) = _records(caplog, rule=AFTER_READ_WINDOW_RULE)
    assert record.event == GAP_EVENT
    assert record.levelno == logging.WARNING
    assert record.session == NOV_30.isoformat()
    assert record.contracts == 5
    assert record.read_window_end == NOV_30_WINDOW_END.isoformat()
    assert record.next_open == DEC_1_OPEN.isoformat()
    assert record.started == NOV_30_SLOT.isoformat()
    assert record.fetched_at == NOV_30_WINDOW_END.isoformat()
    assert record.at == NOV_30_WINDOW_END.isoformat()


@pytest.mark.asyncio
async def test_a_snapshot_returning_one_microsecond_before_midnight_et_is_written(
    factory: sessionmaker[Session],
) -> None:
    clock = Clock(NOV_30_SLOT)
    just_before = NOV_30_WINDOW_END - timedelta(microseconds=1)

    def slow_fetch() -> None:
        clock.now = just_before

    report = await run_composite_put_call(
        FakeChain(_nov_30(), during_fetch=slow_fetch), factory, clock=clock
    )
    assert report.outcome is PutCallOutcome.WRITTEN
    # computed_at is when the snapshot came back, not when the slot began.
    assert _rows(factory)[0][4] == just_before.isoformat()


@pytest.mark.asyncio
async def test_a_late_slot_the_next_morning_before_the_open_is_a_gap_and_never_reads_the_chain(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # The laptop slept through Nov 30's 17:00 slot and woke at 08:00 ET Dec 1,
    # before the 09:30 open. U0 item 3: by 07:15 the session's expiring
    # contracts are delisted (1.1193 against 1.2669 that evening), so the
    # overdue slot must not read the depleted chain and write it as Nov 30's.
    morning = datetime(2026, 12, 1, 13, 0, tzinfo=UTC)
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(source, factory, clock=Clock(morning))

    assert report.session == NOV_30
    assert report.outcome is PutCallOutcome.GAP
    assert source.calls == []
    assert _rows(factory) == []
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.rule == GAP_RULE
    assert record.read_window_end == NOV_30_WINDOW_END.isoformat()
    assert record.started == morning.isoformat()
    assert record.fetched_at is None


@pytest.mark.asyncio
async def test_a_friday_session_read_on_saturday_is_a_gap(
    factory: sessionmaker[Session],
) -> None:
    # Friday Dec 4's slot missed; the machine wakes Saturday 10:00 ET. The next
    # open is Monday, but the window closed at midnight ending Friday.
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(
        source, factory, clock=Clock(datetime(2026, 12, 5, 15, 0, tzinfo=UTC))
    )
    assert report.session == date(2026, 12, 4)
    assert report.read_window_end == datetime(2026, 12, 5, 5, 0, tzinfo=UTC)
    assert report.outcome is PutCallOutcome.GAP
    assert source.calls == []
    assert _rows(factory) == []


def test_the_read_window_ends_at_midnight_et_on_either_side_of_the_fall_back() -> None:
    # Nov 1 2026 is the fall-back. Friday Oct 30 is EDT (UTC-4), Monday Nov 2
    # is EST (UTC-5): the bound moves with the zone, not a fixed offset.
    assert read_window_end(date(2026, 10, 30)) == datetime(2026, 10, 31, 4, 0, tzinfo=UTC)
    assert read_window_end(date(2026, 11, 2)) == datetime(2026, 11, 3, 5, 0, tzinfo=UTC)
    assert read_window_end(NOV_30) == NOV_30_WINDOW_END


@pytest.mark.asyncio
async def test_a_run_at_23_30_est_after_the_fall_back_is_inside_the_window(
    factory: sessionmaker[Session],
) -> None:
    # 04:30 UTC Nov 3 is 23:30 EST on Nov 2 -- inside the window. Under the
    # summer offset it would read as 00:30 Nov 3 and be wrongly called a gap.
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(
        source, factory, clock=Clock(datetime(2026, 11, 3, 4, 30, tzinfo=UTC))
    )
    assert report.session == date(2026, 11, 2)
    assert report.outcome is not PutCallOutcome.GAP
    assert len(source.calls) == 1


@pytest.mark.asyncio
async def test_a_body_running_after_the_next_open_is_a_gap_and_never_reads_the_chain(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # The machine slept through Nov 30's 17:00 slot and woke at 10:00 ET on
    # Dec 1: the latest completed session is still Nov 30, its next open has
    # passed, so it is a gap -- nothing is fetched (C4: no catch-up).
    late = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(source, factory, clock=Clock(late))

    assert report.outcome is PutCallOutcome.GAP
    assert source.calls == []
    assert _rows(factory) == []
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.rule == GAP_RULE
    assert record.levelno == logging.WARNING
    assert record.session == NOV_30.isoformat()
    assert record.next_open == DEC_1_OPEN.isoformat()
    assert record.read_window_end == NOV_30_WINDOW_END.isoformat()
    assert record.at == late.isoformat()


@pytest.mark.asyncio
async def test_one_microsecond_before_the_slot_never_writes_todays_session(
    factory: sessionmaker[Session],
) -> None:
    # At 16:59:59.999999 ET on Nov 30 the latest completed session is Nov 27,
    # whose read window (to midnight ET ending Nov 27) has closed: a gap,
    # never a Nov 30 row.
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(
        source, factory, clock=Clock(NOV_30_SLOT - timedelta(microseconds=1))
    )
    assert report.session == NOV_27
    assert report.outcome is PutCallOutcome.GAP
    assert source.calls == []
    assert _rows(factory) == []


# --- Written once --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_existing_row_for_the_session_is_not_rewritten_or_refetched(
    factory: sessionmaker[Session],
) -> None:
    _store(factory, NOV_30, "1.2345000000", 99)
    before = _rows(factory)
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(source, factory, clock=Clock(NOV_30_SLOT))

    assert report.outcome is PutCallOutcome.ALREADY_WRITTEN
    assert source.calls == []
    assert _rows(factory) == before


@pytest.mark.asyncio
async def test_an_earlier_row_stays_and_the_new_session_is_added(
    factory: sessionmaker[Session],
) -> None:
    _store(factory, NOV_27, "0.9443888729", 5296)
    await run_composite_put_call(FakeChain(_nov_30()), factory, clock=Clock(NOV_30_SLOT))
    assert [row[:2] for row in _rows(factory)] == [
        (NOV_27, "0.9443888729"),
        (NOV_30, "34.9580419580"),
    ]


# --- Rule 9: a fetch failure -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_fetch_failure_raises_logs_its_rule_and_leaves_earlier_rows_untouched(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_27, "0.9443888729", 5296)
    before = _rows(factory)
    secret = "https://example.invalid/?api_key=NOT-A-REAL-KEY-7731"
    source = FakeChain(_nov_30(), fail=ConnectionError(secret))

    with pytest.raises(ConnectionError):
        await run_composite_put_call(source, factory, clock=Clock(NOV_30_SLOT))

    assert _rows(factory) == before
    (record,) = _records(caplog, rule=FETCH_RULE)
    assert record.levelno == logging.ERROR
    assert record.session == NOV_30.isoformat()
    assert record.error == "ConnectionError"
    assert not [r for r in caplog.records if secret in r.getMessage() or secret in repr(r.__dict__)]


# --- Correlation ids --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_every_record_of_a_run_carries_the_callers_correlation_id(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=put_call_module.__name__)
    run_id = str(uuid.uuid4())
    chain = _nov_30()
    chain["NOT-AN-OCC"] = _renamed(chain["SPY261202C00724000"], "NOT-AN-OCC")
    report = await run_composite_put_call(
        FakeChain(chain), factory, clock=Clock(NOV_30_SLOT), correlation_id=run_id
    )
    ours = [r for r in caplog.records if r.name == put_call_module.__name__]
    assert ours
    assert {getattr(r, "correlation_id", None) for r in ours} == {run_id}
    assert report.correlation_id == run_id


@pytest.mark.asyncio
async def test_a_run_without_a_correlation_id_generates_a_hyphenated_one(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=put_call_module.__name__)
    chain = _nov_30()
    del chain["SPY261202C00724000"]
    report = await run_composite_put_call(FakeChain(chain), factory, clock=Clock(NOV_30_SLOT))
    assert str(uuid.UUID(report.correlation_id)) == report.correlation_id
    ours = [r for r in caplog.records if r.name == put_call_module.__name__]
    assert {getattr(r, "correlation_id", None) for r in ours} == {report.correlation_id}


# --- Rule 9: mapping and summation off the event loop ---------------------------------------------


@pytest.mark.asyncio
async def test_the_mapping_and_the_summation_run_off_the_event_loop_thread(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    # 12,000-odd contracts compute in milliseconds, so a loop-stall test (U5's
    # form) could not fail. This asserts the thread instead: moving either
    # step onto the loop fails it.
    loop_thread = threading.get_ident()
    seen: dict[str, int] = {}
    real_parse = put_call_module.parse_occ_symbol
    real_sum = put_call_module.put_call

    def parse(symbol: str) -> Any:
        seen.setdefault("parse", threading.get_ident())
        return real_parse(symbol)

    def summed(*args: Any, **kwargs: Any) -> Any:
        seen["put_call"] = threading.get_ident()
        return real_sum(*args, **kwargs)

    monkeypatch.setattr(put_call_module, "parse_occ_symbol", parse)
    monkeypatch.setattr(put_call_module, "put_call", summed)
    report = await run_composite_put_call(FakeChain(_nov_30()), factory, clock=Clock(NOV_30_SLOT))

    assert report.outcome is PutCallOutcome.WRITTEN
    assert set(seen) == {"parse", "put_call"}
    assert loop_thread not in seen.values()


def test_put_call_imports_no_runtime_api_broker_or_vendor() -> None:
    tree = ast.parse(Path(put_call_module.__file__).read_text(encoding="utf-8"))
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


# --- The start-up check: no catch-up, a gap is logged ------------------------------------------------


@pytest.mark.asyncio
async def test_a_start_up_after_a_missed_evening_logs_the_gap_and_writes_nothing(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_27, "0.9443888729", 5296)
    before = _rows(factory)
    # 08:00 ET Dec 1: Nov 30's evening was missed, and the chain is never read
    # (start_up_gap takes no source at all).
    morning = datetime(2026, 12, 1, 13, 0, tzinfo=UTC)
    gap = await start_up_gap(factory, now=morning)

    assert gap.latest_completed == NOV_30
    assert gap.newest_stored == NOV_27
    assert gap.missed == (NOV_30,)
    assert NOV_30.isoformat() in gap.reason
    # The actual reason, not a claim about the next open (which may be hours away).
    assert "after-close slot did not run in this process" in gap.reason
    assert "no catch-up" in gap.reason
    assert "next open" not in gap.reason
    assert _rows(factory) == before
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.rule == GAP_RULE
    assert record.levelno == logging.WARNING
    assert record.missed == 1
    assert record.first_missed == NOV_30.isoformat()
    assert record.last_missed == NOV_30.isoformat()
    assert record.newest_stored == NOV_27.isoformat()
    assert record.at == morning.isoformat()


@pytest.mark.asyncio
async def test_a_start_up_after_several_missed_sessions_counts_them(
    factory: sessionmaker[Session],
) -> None:
    _store(factory, NOV_27, "0.9443888729", 5296)
    # Saturday Dec 5: Nov 30 through Dec 4 were all missed.
    gap = await start_up_gap(factory, now=datetime(2026, 12, 5, 15, 0, tzinfo=UTC))
    assert gap.missed == (
        date(2026, 11, 30),
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        date(2026, 12, 4),
    )


@pytest.mark.asyncio
async def test_a_start_up_when_current_logs_no_gap(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_30, "1.2669000000", 6139)
    gap = await start_up_gap(factory, now=datetime(2026, 12, 1, 13, 0, tzinfo=UTC))
    assert gap.missed == ()
    assert "current" in gap.reason
    assert _records(caplog, event=GAP_EVENT) == []


@pytest.mark.asyncio
async def test_a_start_up_with_no_rows_yet_is_no_gap(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    gap = await start_up_gap(factory, now=datetime(2026, 12, 1, 13, 0, tzinfo=UTC))
    assert gap.newest_stored is None
    assert gap.missed == ()
    assert "no history to load" in gap.reason
    assert _records(caplog, event=GAP_EVENT) == []


# --- Inside the session's own read window ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_start_up_inside_the_window_does_not_count_tonights_session_as_missed(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, NOV_27, "0.9443888729", 5296)
    # 17:03 ET Nov 30: Nov 30's chain is still readable, so it is no gap yet.
    gap = await start_up_gap(factory, now=NOV_30_SLOT + timedelta(minutes=3))
    assert gap.latest_completed == NOV_30
    assert gap.missed == ()
    assert _records(caplog, event=GAP_EVENT) == []
    # One microsecond before midnight ET it is still readable; at midnight, missed.
    almost = await start_up_gap(factory, now=NOV_30_WINDOW_END - timedelta(microseconds=1))
    assert almost.missed == ()
    late = await start_up_gap(factory, now=NOV_30_WINDOW_END)
    assert late.missed == (NOV_30,)


@pytest.mark.asyncio
async def test_a_start_up_inside_the_window_still_counts_the_earlier_missed_sessions(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _store(factory, date(2026, 11, 25), "0.9000000000", 5000)
    gap = await start_up_gap(factory, now=NOV_30_SLOT + timedelta(minutes=3))
    assert gap.missed == (NOV_27,)
    (record,) = _records(caplog, event=GAP_EVENT)
    assert record.last_missed == NOV_27.isoformat()


@pytest.mark.asyncio
async def test_the_already_written_path_logs_nothing_at_info(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    # The retry slots hit this path every 15 minutes after a write: quiet.
    caplog.set_level(logging.DEBUG)
    _store(factory, NOV_30, "1.2669000000", 6139)
    report = await run_composite_put_call(
        FakeChain(_nov_30()), factory, clock=Clock(NOV_30_SLOT + timedelta(hours=3))
    )
    assert report.outcome is PutCallOutcome.ALREADY_WRITTEN
    assert [r for r in caplog.records if r.levelno >= logging.INFO] == []


@pytest.mark.asyncio
async def test_a_written_session_run_late_after_the_window_is_not_called_a_gap(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    # The 23:45 slot ran at 08:00 ET after the laptop slept, and 17:00 had
    # written the row: nothing is missing, so no gap is claimed.
    caplog.set_level(logging.INFO)
    _store(factory, NOV_30, "1.2669000000", 6139)
    source = FakeChain(_nov_30())
    report = await run_composite_put_call(
        source, factory, clock=Clock(datetime(2026, 12, 1, 13, 0, tzinfo=UTC))
    )
    assert report.outcome is PutCallOutcome.ALREADY_WRITTEN
    assert source.calls == []
    assert _records(caplog, event=GAP_EVENT) == []
