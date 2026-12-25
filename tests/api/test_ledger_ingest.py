"""The loop that runs ingestion, and the shipped apps that run the loop.

``IngestService`` was complete and tested for three months with nothing in the
running app constructing it, so the Activity page read tables no process wrote.
What a pass does is ``tests/engine/test_ingest*.py``'s subject. Here: that every
shipped app makes one, when it repeats, whose book it reads, and what an outage
leaves behind.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from corollary.api.app import app as shipped_app
from corollary.api.app import create_app, dev_app, headless_app
from corollary.api.deps import ServiceRegistry
from corollary.api.ledger_ingest import (
    LEDGER_INGEST_INTERVAL,
    LEDGER_RETRY_INTERVAL,
    LedgerIngester,
)
from corollary.api.schemas import AccountMode
from corollary.db.models import Fill
from corollary.engine.cash_session import CashSessionHolder, CashSessionReader
from corollary.engine.execution.interface import (
    Activity,
    BrokerAccount,
    BrokerError,
    Order,
    OrderQueryStatus,
)
from tests.api.test_cash_positions_refresher import _confirm
from tests.engine.ledger_support import at, fill
from tests.engine.test_ingest import FakeBroker, FakeProvider, standard_terms

IWM_PUT = "IWM261218P00280000"
NOW = at(20, 0)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class DownBroker(FakeBroker):
    """A broker that stops answering, with a message rule 6 keeps out of the log."""

    down = False

    async def orders(self, **kwargs: object) -> list[Order]:  # type: ignore[override]
        if self.down:
            raise BrokerError("503 for key PKSECRETSECRET")
        return await super().orders(status=OrderQueryStatus.ALL)


def _short_put(price: str = "4.00", minute: int = 0) -> Activity:
    return fill(IWM_PUT, "sell_short", 1, price, when=at(17, minute))


def _registry(
    paper: BrokerAccount, cash: BrokerAccount | None = None, *, terms: bool = True
) -> ServiceRegistry:
    brokers: dict[AccountMode, Callable[[], BrokerAccount]] = {
        AccountMode.PAPER: lambda: paper
    }
    if cash is not None:
        brokers[AccountMode.CASH] = lambda: cash
    provider = FakeProvider(standard_terms([IWM_PUT]) if terms else {})
    return ServiceRegistry(
        brokers=brokers,
        provider=lambda: provider,
        missing_live_credentials=(
            () if cash is not None else ("ALPACA_LIVE_API_KEY", "ALPACA_LIVE_SECRET_KEY")
        ),
    )


def _ingester(
    registry: ServiceRegistry,
    engine: Engine,
    *,
    sessions: CashSessionHolder | None = None,
    clock: Callable[[], datetime] | None = None,
) -> LedgerIngester:
    return LedgerIngester(
        registry=registry,
        engine=engine,
        cash=CashSessionReader(sessions or CashSessionHolder()),
        secrets=lambda: (),
        clock=clock or Clock(),
    )


def _fills(engine: Engine) -> list[tuple[str, str]]:
    with Session(engine) as session:
        rows: Sequence[Fill] = list(session.scalars(select(Fill)))
        return sorted((row.account, str(row.price)) for row in rows)


# --------------------------------------------------------------------------
# The shipped apps
# --------------------------------------------------------------------------


def test_every_shipped_app_keeps_the_ledger() -> None:
    """The line that was missing. Any of the three may be the only one running."""
    assert shipped_app.state.ledger is True
    assert dev_app.state.ledger is True
    assert headless_app.state.ledger is True


@pytest.mark.asyncio
async def test_an_app_built_for_a_test_reads_no_broker(
    registry: ServiceRegistry, db_engine: Engine
) -> None:
    app = create_app(registry=registry, db_engine=db_engine)
    assert app.state.ledger is False
    async with app.router.lifespan_context(app):
        assert app.state.ledger_ingester is None


@pytest.mark.asyncio
async def test_a_fill_reaches_the_activity_page_from_start_up(db_engine: Engine) -> None:
    app = create_app(
        registry=_registry(FakeBroker([_short_put()])), db_engine=db_engine, ledger=True
    )
    async with app.router.lifespan_context(app):

        async def booked() -> None:
            while not _fills(db_engine):
                await asyncio.sleep(0.01)

        await asyncio.wait_for(booked(), timeout=10)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            answer = (await client.get("/api/activity")).json()
    assert [row["price"] for row in answer["items"]] == [4.0]
    assert [t for t in asyncio.all_tasks() if t.get_name() == "ledger-ingest"] == []


# --------------------------------------------------------------------------
# When it repeats
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_fill_is_booked_on_the_next_pass(db_engine: Engine) -> None:
    broker = FakeBroker([_short_put()])
    ingester = _ingester(_registry(broker), db_engine)
    slept: list[float] = []
    second_pass_done = asyncio.Event()

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 1:
            broker._activities.append(_short_put("4.10", minute=5))
        else:
            second_pass_done.set()
            await asyncio.Event().wait()

    ingester._sleep = sleep
    ingester.start()
    await asyncio.wait_for(second_pass_done.wait(), timeout=10)
    await ingester.aclose()
    await ingester.aclose()  # a second close is a no-op

    assert slept == [LEDGER_INGEST_INTERVAL.total_seconds()] * 2
    assert _fills(db_engine) == [("paper", "4.00"), ("paper", "4.10")]


@pytest.mark.asyncio
async def test_a_pass_with_nothing_new_logs_nothing(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """Once a minute, every line it repeated would push the halts out of the log."""
    ingester = _ingester(_registry(FakeBroker([_short_put()])), db_engine)
    await ingester.ingest()
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="corollary"):
        await ingester.ingest()
    assert caplog.records == []


@pytest.mark.asyncio
async def test_a_refusal_is_tried_again_on_its_own_slower_clock(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock()
    ingester = _ingester(
        _registry(FakeBroker([_short_put()]), terms=False), db_engine, clock=clock
    )

    def refusals() -> int:
        return sum(getattr(r, "event", None) == "ingest_refusal" for r in caplog.records)

    await ingester.ingest()
    assert refusals() == 1
    clock.now += LEDGER_RETRY_INTERVAL - timedelta(seconds=1)
    await ingester.ingest()
    assert refusals() == 1
    clock.now += timedelta(seconds=1)
    await ingester.ingest()
    assert refusals() == 2


# --------------------------------------------------------------------------
# Whose book
# --------------------------------------------------------------------------


@pytest.mark.risk
@pytest.mark.asyncio
async def test_cash_is_read_only_while_its_session_is_confirmed(db_engine: Engine) -> None:
    """Rule 5, asked again on every pass, and never one book under the other's name."""
    cash = FakeBroker([_short_put("9.00")])
    sessions = CashSessionHolder()
    ingester = _ingester(
        _registry(FakeBroker([_short_put()]), cash), db_engine, sessions=sessions
    )

    await ingester.ingest()
    assert cash.activity_calls == [] and cash.order_calls == []
    assert _fills(db_engine) == [("paper", "4.00")]

    _confirm(sessions)
    await ingester.ingest()
    assert _fills(db_engine) == [("cash", "9.00"), ("paper", "4.00")]

    sessions.end()
    reads = len(cash.activity_calls)
    await ingester.ingest()
    assert len(cash.activity_calls) == reads


@pytest.mark.risk
@pytest.mark.asyncio
@pytest.mark.parametrize("during", ["activities", "orders", "terms"])
async def test_a_cash_session_that_ends_mid_pass_stops_it_there(
    db_engine: Engine, caplog: pytest.LogCaptureFixture, during: str
) -> None:
    """Rule 5: no further read of the live account, and nothing it read is kept."""
    sessions = CashSessionHolder()

    class Broker(FakeBroker):
        async def activities(self, **kwargs: object) -> list[Activity]:  # type: ignore[override]
            rows = await super().activities()
            if during == "activities":
                sessions.end()
                kwargs["before_page"]()  # type: ignore[operator]  # page two
                raise AssertionError("the read went on to another page")
            return rows

        async def orders(self, **kwargs: object) -> list[Order]:  # type: ignore[override]
            if during == "orders":
                sessions.end()
            return await super().orders()

    class Provider(FakeProvider):
        async def option_contracts(self, *args: Any, **kwargs: Any) -> Any:
            if during == "terms":
                sessions.end()
            return await super().option_contracts(*args, **kwargs)

    cash = Broker([_short_put("9.00")])
    registry = ServiceRegistry(
        brokers={AccountMode.PAPER: lambda: FakeBroker([]), AccountMode.CASH: lambda: cash},
        provider=lambda: Provider(standard_terms([IWM_PUT])),
        missing_live_credentials=(),
    )
    _confirm(sessions)
    ingester = _ingester(registry, db_engine, sessions=sessions)

    with caplog.at_level(logging.INFO, logger="corollary.api.ledger_ingest"):
        await ingester.ingest()
        await ingester.ingest()

    assert not sessions.active()  # the hook above was reached
    assert len(cash.activity_calls) == 1
    assert len(cash.order_calls) == (0 if during == "activities" else 1)
    assert _fills(db_engine) == []
    assert [getattr(r, "event", None) for r in caplog.records] == ["ledger_ingest_stopped"]

    # A new confirmation starts over, and books it.
    during = ""
    _confirm(sessions)
    await ingester.ingest()
    assert _fills(db_engine) == [("cash", "9.00")]


# --------------------------------------------------------------------------
# An outage
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_outage_logs_once_by_class_name_and_heals(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    broker = DownBroker([_short_put()])
    broker.down = True
    clock = Clock()
    ingester = _ingester(_registry(broker), db_engine, clock=clock)

    with caplog.at_level(logging.INFO, logger="corollary.api.ledger_ingest"):
        await ingester.ingest()
        clock.now += LEDGER_INGEST_INTERVAL
        await ingester.ingest()
        broker.down = False
        clock.now += LEDGER_RETRY_INTERVAL
        await ingester.ingest()

    events = [getattr(r, "event", None) for r in caplog.records]
    assert events.count("ledger_ingest_failed") == 1
    assert events.count("ledger_ingest_recovered") == 1
    assert "BrokerError" in str(vars(caplog.records[0]))
    assert "PKSECRETSECRET" not in str([vars(r) for r in caplog.records])
    assert _fills(db_engine) == [("paper", "4.00")]


@pytest.mark.asyncio
async def test_a_failing_book_is_tried_less_and_less_often(db_engine: Engine) -> None:
    """A cold start past the broker's page limit costs fifty requests a try, and a
    pass whose write fails logs every refusal again. Neither may run each minute."""
    broker = DownBroker([_short_put()])
    broker.down = True
    clock = Clock()
    ingester = _ingester(_registry(broker), db_engine, clock=clock)

    tried: list[int] = []
    for minute in range(100):
        before = len(broker.activity_calls)
        await ingester.ingest()
        if len(broker.activity_calls) > before:
            tried.append(minute)
        clock.now += LEDGER_INGEST_INTERVAL
    assert tried == [0, 1, 3, 7, 15, 31, 61, 91]

    broker.down = False
    clock.now += LEDGER_RETRY_INTERVAL
    await ingester.ingest()
    before = len(broker.activity_calls)
    clock.now += LEDGER_INGEST_INTERVAL
    await ingester.ingest()
    assert len(broker.activity_calls) == before + 1  # back to every minute


@pytest.mark.asyncio
async def test_one_book_failing_does_not_stop_the_other(db_engine: Engine) -> None:
    paper = DownBroker([_short_put()])
    paper.down = True
    sessions = CashSessionHolder()
    _confirm(sessions)
    ingester = _ingester(
        _registry(paper, FakeBroker([_short_put("9.00")])), db_engine, sessions=sessions
    )
    await ingester.ingest()
    assert _fills(db_engine) == [("cash", "9.00")]


@pytest.mark.asyncio
async def test_a_database_with_no_tables_is_stated_and_never_raises(
    unmigrated_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    ingester = _ingester(_registry(FakeBroker([_short_put()])), unmigrated_engine)
    await ingester.ingest()
    (record,) = [
        r for r in caplog.records if getattr(r, "event", None) == "ledger_ingest_failed"
    ]
    assert getattr(record, "error_type") == "OperationalError"


@pytest.mark.asyncio
async def test_a_cash_session_that_ends_while_failing_is_not_a_recovery(
    db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    cash = DownBroker([_short_put("9.00")])
    cash.down = True
    sessions = CashSessionHolder()
    _confirm(sessions)
    ingester = _ingester(
        _registry(FakeBroker([_short_put()]), cash), db_engine, sessions=sessions
    )
    with caplog.at_level(logging.INFO, logger="corollary.api.ledger_ingest"):
        await ingester.ingest()
        sessions.end()
        await ingester.ingest()
    assert [getattr(r, "event", None) for r in caplog.records] == ["ledger_ingest_failed"]
