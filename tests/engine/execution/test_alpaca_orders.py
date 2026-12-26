"""``AlpacaBroker.orders()`` -- and the two-hop join the read surface exists for."""

import json
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from corollary.engine.execution.alpaca import _MAX_PAGES, ORDERS_LIMIT_MAX
from corollary.engine.execution.interface import (
    BrokerError,
    FillSide,
    OrderClass,
    OrderSide,
    PositionIntent,
)

from .conftest import Route, load_fixture, single


@pytest.mark.asyncio
async def test_nested_true_is_actually_sent(make_broker) -> None:
    """The parameter whose absence is invisible in the parsed result."""
    broker, transport = make_broker(single("orders_nested"))
    await broker.orders()
    params = transport.params_for("/v2/orders")
    assert params["nested"] == "true"
    assert params["status"] == "all"
    # Left out, Alpaca answers with its default page of 50.
    assert params["limit"] == "500"


@pytest.mark.asyncio
async def test_the_recorded_history_parses(make_broker) -> None:
    broker, _ = make_broker(single("orders_nested"))
    orders = await broker.orders()
    assert len(orders) == len(load_fixture("orders_nested")["body"]) == 11


@pytest.mark.asyncio
async def test_four_mleg_parents_each_carry_two_legs(make_broker) -> None:
    broker, _ = make_broker(single("orders_nested"))
    orders = await broker.orders()
    mlegs = [order for order in orders if order.order_class is OrderClass.MLEG]

    assert len(mlegs) == 4
    for parent in mlegs:
        assert parent.is_multi_leg is True
        assert len(parent.legs) == 2
        assert all(leg.legs == () for leg in parent.legs), "legs do not nest twice"


@pytest.mark.asyncio
async def test_an_mleg_parent_has_no_symbol_side_or_intent(make_broker) -> None:
    """The parent is the *structure*; the legs are the instruments.

    Alpaca sends ``symbol: ""``, ``side: ""`` and ``asset_class: ""`` on the
    parent, and no ``position_intent`` at all. Reading the parent's ``side``
    as an action would read an empty string.
    """
    broker, _ = make_broker(single("orders_nested"))
    parent = next(
        order
        for order in await broker.orders()
        if order.order_class is OrderClass.MLEG
    )
    assert parent.symbol == ""
    assert parent.side is None
    assert parent.position_intent is None
    assert parent.legs[0].symbol != ""


@pytest.mark.asyncio
async def test_an_mleg_net_price_is_signed_and_a_credit_is_negative(
    make_broker,
) -> None:
    """``filled_avg_price: "-2.01"`` on the parent. Direction, for free.

    The spec's grouping rule reads direction off the order's net price --
    debit long, credit short -- so the sign is the fact, not a presentation
    choice.
    """
    broker, _ = make_broker(single("orders_nested"))
    mlegs = [
        order
        for order in await broker.orders()
        if order.order_class is OrderClass.MLEG
    ]
    credits = [order for order in mlegs if order.is_credit]

    assert len(credits) == 4, "all four recorded verticals were sold for a credit"
    for order in credits:
        assert order.net_price is not None
        assert order.net_price < 0
        assert isinstance(order.net_price, Decimal)


@pytest.mark.asyncio
async def test_a_leg_carries_the_position_intent(make_broker) -> None:
    """Where the four-way action actually lives."""
    broker, _ = make_broker(single("orders_nested"))
    parent = next(
        order
        for order in await broker.orders()
        if order.order_class is OrderClass.MLEG
    )
    intents = {leg.position_intent for leg in parent.legs}
    assert intents == {PositionIntent.SELL_TO_OPEN, PositionIntent.BUY_TO_OPEN}
    for leg in parent.legs:
        assert leg.ratio_qty == Decimal(1)
        assert leg.side in (OrderSide.BUY, OrderSide.SELL)


@pytest.mark.asyncio
async def test_side_alone_cannot_name_the_action(make_broker) -> None:
    """``sell_short`` and ``sell`` are decidable; ``buy`` is not.

    This is the whole argument for the join stated as a type: two of the four
    actions collapse onto one value of ``side``, so a ledger reading ``side``
    would book every buy-to-close as an opening lot and double the position.
    """
    assert FillSide.SELL_SHORT.implied_intent is PositionIntent.SELL_TO_OPEN
    assert FillSide.SELL.implied_intent is PositionIntent.SELL_TO_CLOSE
    assert FillSide.BUY.implied_intent is None

    broker, _ = make_broker(single("activities_fill"))
    sides = [fill.side for fill in await broker.activities()]
    assert set(sides) == {FillSide.BUY, FillSide.SELL, FillSide.SELL_SHORT}, (
        "side takes three values on this endpoint, not two"
    )
    assert sides.count(FillSide.BUY) == 9
    assert sides.count(FillSide.SELL_SHORT) == 5
    assert sides.count(FillSide.SELL) == 1


@pytest.mark.parametrize("limit", [0, -1, 501])
@pytest.mark.asyncio
async def test_a_limit_outside_the_documented_range_is_refused(
    make_broker, limit
) -> None:
    """Alpaca's ceiling is 500, and its silent default of 50 is the real trap.

    A truncated order history is a two-hop join missing its parents, which on
    screen is a book with no spreads in it rather than an error. So the limit
    is always stated, and a value the endpoint would reject is refused here.
    """
    broker, transport = make_broker(single("orders_nested"))
    with pytest.raises(ValueError):
        await broker.orders(limit=limit)
    assert transport.requests == []


@pytest.mark.asyncio
async def test_a_naive_window_bound_is_refused(make_broker) -> None:
    broker, transport = make_broker(single("orders_nested"))
    with pytest.raises(ValueError):
        await broker.orders(after=datetime(2026, 9, 10, 12, 0, 0))
    assert transport.requests == []


@pytest.mark.asyncio
async def test_an_empty_order_list_is_not_an_error(make_broker) -> None:
    """The recorded ``status=open`` response: everything has filled."""
    broker, _ = make_broker(single("orders_open"))
    assert await broker.orders() == []
    assert load_fixture("orders_open")["body"] == []


@pytest.mark.asyncio
async def test_an_empty_order_class_reads_as_simple(make_broker) -> None:
    """Alpaca spells a simple order both ``"simple"`` and ``""``."""
    broker, _ = make_broker(lambda _request: (200, EMPTY_CLASS_ORDER))
    order = (await broker.orders())[0]
    assert order.order_class is OrderClass.SIMPLE
    assert order.is_multi_leg is False


EMPTY_CLASS_ORDER = """[
  {
    "id": "1b3d0b6e-0000-4000-8000-000000000001",
    "symbol": "NVDA260911C00205000",
    "asset_class": "us_option",
    "order_class": "",
    "side": "buy",
    "position_intent": "buy_to_open",
    "type": "limit",
    "time_in_force": "day",
    "status": "filled",
    "qty": "1",
    "filled_qty": "1",
    "filled_avg_price": "14.2",
    "created_at": "2026-09-10T17:37:14.0Z",
    "legs": null
  }
]"""


# --------------------------------------------------------------------------
# More history than one page holds
# --------------------------------------------------------------------------

FIRST_ORDER_AT = datetime(2026, 9, 10, 17, 0, 0, tzinfo=timezone.utc)


def stamp(seconds: int, nanos: str = "000000000") -> str:
    moment = FIRST_ORDER_AT + timedelta(seconds=seconds)
    return f"{moment:%Y-%m-%dT%H:%M:%S}.{nanos}Z"


def order_row(number: int, submitted_at: str | None, *, legs: int = 0) -> dict[str, object]:
    row: dict[str, object] = {
        **json.loads(EMPTY_CLASS_ORDER)[0],
        "id": f"o{number:05d}",
        "submitted_at": submitted_at,
    }
    if legs:
        leg = {**row, "order_class": "mleg"}
        row["order_class"] = "mleg"
        row["legs"] = [{**leg, "id": f"{row['id']}-{index}"} for index in range(legs)]
    return row


def _nanoseconds(value: str) -> str:
    """A stamp as text that sorts by time, down to the nanosecond."""
    head, _, tail = value.removesuffix("Z").partition(".")
    return f"{head}.{tail:0<9}"


def order_book(rows: Sequence[dict[str, object]]) -> Route:
    """The documented endpoint: ``after`` exclusive, oldest first, then ``limit``."""

    def serve(request: httpx.Request) -> tuple[int, str]:
        params = request.url.params
        assert params["direction"] == "asc"
        after = params.get("after")
        left = int(params["limit"])
        page: list[dict[str, object]] = []
        for row in rows:
            if after and _nanoseconds(str(row["submitted_at"])) <= _nanoseconds(after):
                continue
            if left == 0:
                break
            left -= 1
            page.append(row)
        return 200, json.dumps(page)

    return serve


def spread_rows(count: int) -> list[dict[str, object]]:
    """Two-leg orders, the first leg stamped just before its parent, as recorded.

    Spaced so that a page resuming a second back starts between a leg and its
    parent.
    """
    rows = []
    for n in range(count):
        parent_at = FIRST_ORDER_AT + timedelta(microseconds=999_500) * (n + 1)
        row = order_row(n, _rfc3339(parent_at), legs=2)
        for leg, offset in zip(row["legs"], (-1, 1), strict=True):  # type: ignore[call-overload]
            leg["submitted_at"] = _rfc3339(parent_at + timedelta(milliseconds=offset))
        rows.append(row)
    return rows


def _rfc3339(moment: datetime) -> str:
    return f"{moment:%Y-%m-%dT%H:%M:%S.%f}Z"


def leg_counting_book(rows: Sequence[dict[str, object]], how: str) -> Route:
    """The same endpoint if ``limit`` counted legs, in each way it could.

    ``whole`` never splits an order. ``cut`` drops the legs that don't fit.
    ``flat`` limits a flat list and then nests it, dropping a leg whose parent
    missed the page; ``strays`` returns that leg as an order of its own.
    """

    def serve(request: httpx.Request) -> tuple[int, str]:
        after = _nanoseconds(request.url.params.get("after") or "")
        limit = int(request.url.params["limit"])

        def later(row: dict[str, object]) -> bool:
            return _nanoseconds(str(row["submitted_at"])) > after

        page: list[dict[str, object]] = []
        if how in ("whole", "cut"):
            for row in filter(later, rows):
                legs: list[object] = row["legs"]  # type: ignore[assignment]
                room = limit - 1
                if room < (len(legs) if how == "whole" else 0):
                    break
                page.append({**row, "legs": legs[:room]})
                limit = room - len(legs[:room])
            return 200, json.dumps(page)

        flat = [(leg, row) for row in rows for leg in row["legs"]]  # type: ignore[attr-defined]
        flat += [(row, row) for row in rows]
        flat = sorted((pair for pair in flat if later(pair[0])), key=lambda p: str(p[0]["submitted_at"]))
        kept = {pair[0]["id"] for pair in flat[:limit]}
        for row, parent in flat[:limit]:
            if row is parent:
                legs = [leg for leg in row["legs"] if leg["id"] in kept]
                page.append({**row, "legs": legs})
            elif parent["id"] not in kept and how == "strays":
                page.append(row)
        return 200, json.dumps(page)

    return serve


@pytest.mark.asyncio
async def test_a_history_longer_than_one_page_is_read_to_the_newest_order(
    make_broker,
) -> None:
    rows = [order_row(n, stamp(n)) for n in range(2 * ORDERS_LIMIT_MAX + 7)]
    broker, transport = make_broker(order_book(rows))

    assert [order.id for order in await broker.orders()] == [row["id"] for row in rows]
    assert len(transport.requests) == 3


@pytest.mark.parametrize("nanos", [("5", "5", "5"), ("123456100", "123456200", "123456900")])
@pytest.mark.asyncio
async def test_orders_sharing_a_stamp_across_a_page_boundary_are_each_read_once(
    make_broker, nanos
) -> None:
    """Including stamps that differ only below the microsecond Python keeps."""
    last = ORDERS_LIMIT_MAX - 2
    rows = [order_row(n, stamp(n)) for n in range(last)]
    rows += [order_row(last + n, stamp(last, tail)) for n, tail in enumerate(nanos)]
    rows += [order_row(last + 3, stamp(last + 1))]
    broker, _ = make_broker(order_book(rows))

    assert [order.id for order in await broker.orders()] == [row["id"] for row in rows]


@pytest.mark.parametrize("how", ["whole", "cut", "flat", "strays"])
@pytest.mark.asyncio
async def test_a_limit_that_counts_nested_legs_loses_no_order_and_no_leg(
    make_broker, how
) -> None:
    """The vendor does not say whether ``limit`` counts a parent's legs."""
    rows = spread_rows(400)
    broker, _ = make_broker(leg_counting_book(rows, how))

    orders = await broker.orders()
    assert [order.id for order in orders] == [row["id"] for row in rows]
    assert {len(order.legs) for order in orders} == {2}


@pytest.mark.asyncio
async def test_a_short_history_is_one_request(make_broker) -> None:
    broker, transport = make_broker(single("orders_nested"))
    await broker.orders()
    assert len(transport.requests) == 1
    assert "after" not in transport.params_for("/v2/orders")


@pytest.mark.asyncio
async def test_a_stated_limit_caps_the_answer(make_broker) -> None:
    rows = [order_row(n, stamp(n)) for n in range(5)]
    broker, transport = make_broker(order_book(rows))
    assert [order.id for order in await broker.orders(limit=3)] == [
        row["id"] for row in rows[:3]
    ]
    assert len(transport.requests) == 1


@pytest.mark.asyncio
async def test_a_full_page_at_one_instant_raises_rather_than_dropping_orders(
    make_broker,
) -> None:
    rows = [order_row(n, stamp(0)) for n in range(ORDERS_LIMIT_MAX + 1)]
    broker, transport = make_broker(order_book(rows))
    with pytest.raises(BrokerError):
        await broker.orders()
    assert len(transport.requests) == 2


@pytest.mark.asyncio
async def test_a_full_page_with_no_submission_time_to_resume_from_raises(
    make_broker,
) -> None:
    rows = [order_row(n, None) for n in range(ORDERS_LIMIT_MAX)]
    broker, _ = make_broker(order_book(rows))
    with pytest.raises(BrokerError):
        await broker.orders()


@pytest.mark.asyncio
async def test_an_order_history_that_never_ends_raises(make_broker) -> None:
    served = 0

    def endless(_request: httpx.Request) -> tuple[int, str]:
        nonlocal served
        page = [order_row(served + n, stamp(served + n)) for n in range(ORDERS_LIMIT_MAX)]
        served += ORDERS_LIMIT_MAX
        return 200, json.dumps(page)

    broker, transport = make_broker(endless)
    with pytest.raises(BrokerError):
        await broker.orders()
    assert len(transport.requests) == _MAX_PAGES


@pytest.mark.risk
@pytest.mark.asyncio
async def test_before_page_runs_ahead_of_every_order_request(make_broker) -> None:
    """Rule 5: a Cash session that ends between pages stops the next read."""
    rows = [order_row(n, stamp(n)) for n in range(ORDERS_LIMIT_MAX + 1)]
    broker, transport = make_broker(order_book(rows))
    asked = 0

    def may_read() -> None:
        nonlocal asked
        asked += 1
        if asked == 2:
            raise PermissionError

    with pytest.raises(PermissionError):
        await broker.orders(before_page=may_read)
    assert len(transport.requests) == 1
