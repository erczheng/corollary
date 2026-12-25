"""What ingestion needs once it runs on an interval rather than once.

A single pass over a finished history was always right. A process that keeps
polling meets four things that pass never did: rows posted late, a session that
has not closed, a split after the settlement, and an event loop it shares with
rule 9's sockets.
"""

import asyncio
import dataclasses
import threading
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from corollary.data.providers.interface import Bar, BarAdjustment, BarTimeframe
from corollary.engine.execution.interface import Activity, PositionIntent
from corollary.engine.ingest import IngestRule, IngestService
from corollary.engine.ledger import Ledger

from .ledger_support import at, fill, option_event
from .test_ingest import (
    EXPIRATION,
    NVDA_ITM_CALL,
    NVDA_OTM_CALL,
    PAPER,
    FakeBroker,
    FakeProvider,
    an_order,
    engine,  # noqa: F401  (the fixture)
    fill_rows,
    nvda_bars,
    standard_terms,
    trade_rows,
)

IWM_PUT = "IWM261218P00280000"


class HandWoundClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _service(
    engine: Engine,
    broker: FakeBroker,
    provider: FakeProvider,
    clock: HandWoundClock,
) -> IngestService:
    return IngestService(
        broker=broker, provider=provider, engine=engine, account=PAPER, clock=clock
    )


# --------------------------------------------------------------------------
# Rows the broker posts late
# --------------------------------------------------------------------------


@pytest.mark.risk
@pytest.mark.asyncio
async def test_an_expiry_posted_after_the_days_last_fill_is_still_booked(
    engine: Engine,  # noqa: F811
) -> None:
    """The broker lists a day's non-trade rows ahead of that day's fills.

    ``activities_mixed.json`` shows it: fees created at 20:31Z and 00:06Z come
    back before a fill of 17:37Z. So an expiry posted on the evening of a day
    that had a fill lands *behind* that fill, and a cursor resting on the fill
    would never return it: no realized loss, and nothing saying so.
    """
    opened = fill(NVDA_OTM_CALL, "buy", 1, "0.02", when=at(17, 37), order_id="o-otm")
    later = fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0, day=11))
    broker = FakeBroker(
        [opened, later],
        [an_order("o-otm", NVDA_OTM_CALL, PositionIntent.BUY_TO_OPEN, "0.02")],
    )
    clock = HandWoundClock(at(20, 30, day=11))
    service = _service(
        engine, broker, FakeProvider(standard_terms([NVDA_OTM_CALL, IWM_PUT])), clock
    )
    await service.run()
    assert trade_rows(engine) == []

    broker._activities.insert(
        1, option_event("OPEXP", NVDA_OTM_CALL, -1, when=at(23, 50, day=11))
    )
    clock.now = at(0, 10, day=12)
    await service.run()

    (trade,) = trade_rows(engine)
    assert trade.close_kind == "expiry"
    assert trade.pnl == Decimal("-2.00")


@pytest.mark.risk
@pytest.mark.asyncio
async def test_a_friday_expiry_posted_on_monday_is_still_booked(
    engine: Engine,  # noqa: F811
) -> None:
    """Why the cursor waits days and not hours: the weekend comes in between."""
    opened = fill(NVDA_OTM_CALL, "buy", 1, "0.02", when=at(17, 37), order_id="o-otm")
    friday = fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0, day=11))
    broker = FakeBroker(
        [opened, friday],
        [an_order("o-otm", NVDA_OTM_CALL, PositionIntent.BUY_TO_OPEN, "0.02")],
    )
    clock = HandWoundClock(at(12, 0, day=14))
    service = _service(
        engine, broker, FakeProvider(standard_terms([NVDA_OTM_CALL, IWM_PUT])), clock
    )
    await service.run()

    broker._activities.insert(
        1, option_event("OPEXP", NVDA_OTM_CALL, -1, when=at(23, 50, day=11))
    )
    clock.now = at(13, 0, day=14)
    await service.run()

    (trade,) = trade_rows(engine)
    assert trade.close_kind == "expiry"


@pytest.mark.asyncio
async def test_the_cursor_rests_a_week_behind_and_moves_as_rows_age(
    engine: Engine,  # noqa: F811
) -> None:
    old = fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0, day=1))
    new = fill(IWM_PUT, "sell_short", 1, "4.10", when=at(17, 0, day=10))
    broker = FakeBroker([old, new])
    clock = HandWoundClock(at(20, 0, day=10))
    service = _service(engine, broker, FakeProvider(standard_terms([IWM_PUT])), clock)

    await service.run()
    await service.run()
    clock.now = at(20, 0, day=18)
    await service.run()
    await service.run()

    # Still the vendor's own page token: an id it returned, never one built here.
    assert broker.activity_calls == [None, old.id, old.id, new.id]
    assert len(fill_rows(engine)) == 2


# --------------------------------------------------------------------------
# The settlement price
# --------------------------------------------------------------------------


class SplitProvider(FakeProvider):
    """The bars endpoint after a 10:1 split: only ``raw`` is what printed."""

    async def stock_bars(
        self,
        symbols: Sequence[str],
        *,
        timeframe: BarTimeframe = BarTimeframe.DAY,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        adjustment: BarAdjustment = "split",
    ) -> dict[str, list[Bar]]:
        series = await super().stock_bars(
            symbols,
            timeframe=timeframe,
            start=start,
            end=end,
            limit=limit,
            adjustment=adjustment,
        )
        if adjustment == "raw":
            return series
        return {
            symbol: [
                Bar(
                    symbol=bar.symbol,
                    at=bar.at,
                    open=bar.open / 10,
                    high=bar.high / 10,
                    low=bar.low / 10,
                    close=bar.close / 10,
                    volume=bar.volume * 10,
                    trade_count=bar.trade_count,
                    vwap=bar.vwap,
                )
                for bar in bars
            ]
            for symbol, bars in series.items()
        }


def _exercise(when: datetime) -> list[Activity]:
    return [
        fill(NVDA_ITM_CALL, "buy", 1, "14.20", when=at(17, 37), order_id="o-itm"),
        option_event("OPEXC", NVDA_ITM_CALL, -1, when=when),
    ]


ITM_ORDERS = [an_order("o-itm", NVDA_ITM_CALL, PositionIntent.BUY_TO_OPEN, "14.20")]


@pytest.mark.risk
@pytest.mark.asyncio
async def test_a_split_after_the_settlement_does_not_rebook_the_exercise(
    engine: Engine,  # noqa: F811
) -> None:
    """The strike in the symbol is as printed, so the close must be too.

    Every restart asks for the settlement again. Split-adjusted, NVDA's 218.17
    comes back as 21.82 against a 205 strike: the exercise turns into a total
    loss and the right row is deleted.
    """
    activities = _exercise(at(21, 0, day=11))
    clock = HandWoundClock(at(12, 0, day=14))
    before = _service(
        engine,
        FakeBroker(activities, ITM_ORDERS),
        FakeProvider(standard_terms([NVDA_ITM_CALL]), bars=nvda_bars()),
        clock,
    )
    await before.run()

    restarted = _service(
        engine,
        FakeBroker(activities, ITM_ORDERS),
        SplitProvider(standard_terms([NVDA_ITM_CALL]), bars=nvda_bars()),
        clock,
    )
    result = await restarted.run()

    assert result.trades_removed == 0
    (trade,) = trade_rows(engine)
    assert trade.pnl == Decimal("-103.00")


@pytest.mark.risk
@pytest.mark.asyncio
async def test_an_exercise_waits_for_its_session_to_close(
    engine: Engine,  # noqa: F811
) -> None:
    """A daily bar read mid-session is that moment's price, not the close.

    It would also be kept: a settlement is cached for the life of the process.
    """
    provider = FakeProvider(
        standard_terms([NVDA_ITM_CALL]), bars={("NVDA", EXPIRATION): "211.05"}
    )
    clock = HandWoundClock(at(17, 0, day=11))
    service = _service(
        engine, FakeBroker(_exercise(at(16, 55, day=11)), ITM_ORDERS), provider, clock
    )
    first = await service.run()

    assert trade_rows(engine) == []
    assert [r.rule for r in first.refusals] == [IngestRule.SETTLEMENT_PRICE_UNAVAILABLE]
    assert "has not closed" in first.refusals[0].detail
    assert provider.bar_calls == []

    # 16:00 ET is 20:00Z. The bar is short of the close for a few minutes more.
    clock.now = at(20, 19, day=11)
    await service.run()
    assert trade_rows(engine) == []

    provider._bars = {("NVDA", EXPIRATION): Decimal("218.17")}
    clock.now = at(20, 20, day=11)
    await service.run()

    (trade,) = trade_rows(engine)
    assert trade.pnl == Decimal("-103.00")


# --------------------------------------------------------------------------
# Pulling and booking, apart
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pull_says_whether_there_is_anything_new_to_book(
    engine: Engine,  # noqa: F811
) -> None:
    broker = FakeBroker([fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0))])
    service = _service(
        engine,
        broker,
        FakeProvider(standard_terms([IWM_PUT])),
        HandWoundClock(at(20, 0)),
    )

    assert await service.pull() is True
    assert await service.pull() is True  # pulled twice, still not booked
    await service.book()
    assert await service.pull() is False

    broker._orders.append(
        an_order("o-new", IWM_PUT, PositionIntent.SELL_TO_OPEN, "4.00")
    )
    assert await service.pull() is True
    await service.book()

    broker._activities.append(fill(IWM_PUT, "sell_short", 1, "4.10", when=at(18, 0)))
    assert await service.pull() is True


@pytest.mark.asyncio
async def test_a_row_the_broker_corrected_is_booked_again(
    engine: Engine,  # noqa: F811
) -> None:
    """The same id with another price is news, or the table keeps the old one."""
    broker = FakeBroker([fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0))])
    service = _service(
        engine,
        broker,
        FakeProvider(standard_terms([IWM_PUT])),
        HandWoundClock(at(20, 0)),
    )
    await service.run()

    broker._activities = [
        dataclasses.replace(broker._activities[0], price=Decimal("5.00"))  # type: ignore[arg-type]
    ]
    assert await service.pull() is True
    await service.book()

    (row,) = fill_rows(engine)
    assert row.price == Decimal("5.00")


@pytest.mark.asyncio
async def test_a_pass_the_database_refused_is_still_unbooked(
    engine: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(
        engine,
        FakeBroker([fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0))]),
        FakeProvider(standard_terms([IWM_PUT])),
        HandWoundClock(at(20, 0)),
    )

    def locked(session: Session, ledger: Ledger) -> tuple[int, int]:
        raise OperationalError("insert", {}, Exception("database is locked"))

    with monkeypatch.context() as patched:
        patched.setattr(service, "_write_fills", locked)
        with pytest.raises(OperationalError):
            await service.run()

    assert await service.pull() is True
    assert (await service.book()).fills_written == 1


# --------------------------------------------------------------------------
# The event loop, which rule 9's sockets share
# --------------------------------------------------------------------------


@pytest.mark.risk
@pytest.mark.asyncio
async def test_the_rows_are_written_off_the_loop_and_a_cancel_waits_for_them(
    engine: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A write can wait five seconds on SQLite's lock, so it may not hold the loop.

    And a thread cannot be cancelled: a pass that returned at once would let its
    commit land after the app had finished shutting down.
    """
    service = _service(
        engine,
        FakeBroker([fill(IWM_PUT, "sell_short", 1, "4.00", when=at(17, 0))]),
        FakeProvider(standard_terms([IWM_PUT])),
        HandWoundClock(at(20, 0)),
    )
    writing, release = threading.Event(), threading.Event()
    threads: list[int] = []
    write = service._write_fills

    def held(session: Session, ledger: Ledger) -> tuple[int, int]:
        threads.append(threading.get_ident())
        writing.set()
        assert release.wait(10)
        return write(session, ledger)

    monkeypatch.setattr(service, "_write_fills", held)
    run = asyncio.create_task(service.run())
    assert await asyncio.to_thread(writing.wait, 10)
    assert threads != [threading.get_ident()]

    run.cancel()
    for _ in range(5):
        await asyncio.sleep(0)
    assert not run.done()

    release.set()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert len(fill_rows(engine)) == 1
