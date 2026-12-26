"""The two market-data websockets: connect, subscribe, translate, publish.

``AlpacaQuoteStream`` is the only thing in the tree that opens a market-data
socket, and it is the producer for one of rule 9's two halt conditions. So
these tests cover the protocol (auth, subscribe, acknowledge, error), the
translation (vendor message to :class:`Quote` to frame), and the restraint
(what it must *not* record).

Nothing here binds a port and nothing here sleeps: ``tests/sockets_support.py``
holds the doubles, and the delay is injected.
"""

import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import msgpack
import pytest

from corollary.api.fanout import Fanout, quote_sink
from corollary.api.schemas import WsQuoteFrame
import corollary.data.providers.alpaca as alpaca_provider
from corollary.data.providers.alpaca import (
    FATAL_STREAM_CODES,
    OPTION_STREAM_URL_TEMPLATE,
    QUOTES_CHANNEL,
    STOCK_STREAM_URL_TEMPLATE,
    AlpacaCredentials,
    AlpacaQuoteStream,
    StreamProtocolError,
    option_quote_stream,
    stock_quote_stream,
)
from corollary.data.providers.interface import Quote
from corollary.engine.stream import (
    Stream,
    contract_unit,
    plan_subscriptions,
    underlying_unit,
)
from corollary.sockets import (
    JSON_CODEC,
    MSGPACK_CODEC,
    REPEATED_WARNING_INTERVAL,
    SocketClosed,
)
from corollary.wire import ERROR_BODY_MAX
from tests.sockets_support import (
    T0,
    Clock,
    FakeConnect,
    FakeSocket,
    NoMoreSockets,
    RawFrame,
    SpyActivity,
    SpySleep,
)

pytestmark = pytest.mark.asyncio

KEY = "AKFAKEKEYFORTESTSONLY000"
SECRET = "STREAMnotarealsecretSTREAMnotareal000000"

ENV = {
    "ALPACA_OPTIONS_FEED": "indicative",
    "ALPACA_STOCK_FEED_HISTORICAL": "sip",
    "ALPACA_STOCK_FEED_REALTIME": "iex",
    "ALPACA_PAPER_API_KEY": KEY,
    "ALPACA_PAPER_SECRET_KEY": SECRET,
}

CONTRACT = "AAPL241220C00150000"
OTHER_CONTRACT = "NVDA241220C00500000"

CONNECTED = [{"T": "success", "msg": "connected"}]
AUTHENTICATED = [{"T": "success", "msg": "authenticated"}]


def option_plan(*symbols: str, cap: int = 200) -> Any:
    units = [contract_unit(f"pos-{index}", [symbol]) for index, symbol in enumerate(symbols)]
    return plan_subscriptions(
        units, at=T0, correlation_id="cid-1", cap=cap, stream=Stream.OPTION
    )


def equity_plan(*symbols: str, cap: int = 30) -> Any:
    return plan_subscriptions(
        [underlying_unit(symbol) for symbol in symbols],
        at=T0,
        correlation_id="cid-1",
        cap=cap,
        stream=Stream.EQUITY,
    )


def quote_frame(symbol: str = CONTRACT, *, bid: float = 1.24) -> dict[str, Any]:
    return {
        "T": "q",
        "S": symbol,
        "bx": "C",
        "bp": bid,
        "bs": 4,
        "ax": "C",
        "ap": 1.34,
        "as": 5,
        "c": "B",
        "t": "2026-09-14T13:30:01.123456789Z",
    }


def subscription(*symbols: str) -> dict[str, Any]:
    return {
        "T": "subscription",
        "trades": [],
        "quotes": list(symbols),
        "bars": [],
    }


def build(
    socket_frames: list[Any],
    *,
    plan: Any,
    codec: Any = MSGPACK_CODEC,
    stream: Stream = Stream.OPTION,
    activity: SpyActivity | None = None,
    on_quote: Any = None,
    hold_open: bool = False,
    now: Clock | None = None,
) -> tuple[AlpacaQuoteStream, FakeSocket, SpyActivity, list[Quote]]:
    recorder = activity or SpyActivity()
    received: list[Quote] = []
    sink = on_quote if on_quote is not None else received.append
    socket = FakeSocket(socket_frames, codec=codec, hold_open=hold_open)
    client = AlpacaQuoteStream(
        credentials=AlpacaCredentials(
            key_id=KEY, secret_key=SECRET, trading_base_url="https://paper", is_paper=True
        ),
        url="wss://stream.data.alpaca.markets/v1beta1/indicative",
        codec=codec,
        stream=stream,
        plan=plan,
        activity=recorder,
        on_quote=sink,
        connect=FakeConnect(socket),
        sleep=SpySleep(),
        now=now if now is not None else Clock(),
    )
    return client, socket, recorder, received


async def settle(predicate: Any, *, what: str, turns: int = 200) -> None:
    """Hand the loop back until ``predicate`` holds. Never sleeps for real."""
    for _ in range(turns):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError(f"timed out waiting for {what}")

# --------------------------------------------------------------------------
# The protocol
# --------------------------------------------------------------------------


async def test_the_option_stream_authenticates_then_subscribes_from_the_plan() -> None:
    """Two frames out, in that order, and never a raw symbol list.

    The subscribe carries :attr:`SubscriptionPlan.subscribed` -- what the
    budget admitted -- rather than everything the caller wanted, which is the
    whole point of planning it first.
    """
    plan = option_plan(CONTRACT, OTHER_CONTRACT)
    client, socket, _, _ = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT, OTHER_CONTRACT)],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert socket.sent == [
        {"action": "auth", "key": KEY, "secret": SECRET},
        {"action": "subscribe", "quotes": [CONTRACT, OTHER_CONTRACT]},
    ]


async def test_the_socket_transmits_nothing_but_auth_and_subscribe() -> None:
    """The positive form of ``tests/test_hard_rules.py``'s write-verb guard.

    The guard treats ``.send()`` on the vendor surface as a write verb, and
    the transport's methods are ``send_text``/``send_bytes`` so it can stay
    about HTTP verbs. This is what replaces it: whatever the vendor says, the
    handshake transmits only ``auth`` and ``subscribe``
    (``tests/test_hard_rules.py``'s ``SOCKET_ACTIONS`` holds the full
    allowlist).

    The error frame is a 500 because it has to be one the client *survives*:
    500 is the vendor's own internal error, which is exactly what a reconnect
    is for, so the session carries on and the transmitted list is complete.
    """
    plan = option_plan(CONTRACT)
    client, socket, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT),
            [quote_frame()],
            [{"T": "error", "code": 500, "msg": "internal error"}],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert {frame["action"] for frame in socket.sent} == {"auth", "subscribe"}


async def test_the_option_stream_speaks_msgpack_and_the_stock_stream_json() -> None:
    """msgpack is not configuration: the option stream has no other format."""
    option = option_quote_stream(
        plan=option_plan(CONTRACT),
        activity=SpyActivity(),
        on_quote=lambda quote: None,
        env=ENV,
    )
    stock = stock_quote_stream(
        plan=equity_plan("AAPL"),
        activity=SpyActivity(),
        on_quote=lambda quote: None,
        env=ENV,
    )
    assert option.codec is MSGPACK_CODEC
    assert stock.codec is JSON_CODEC


async def test_the_feed_in_each_url_comes_from_the_environment() -> None:
    """Feed names are configuration, read only in this module. Never literals."""
    env = dict(ENV, ALPACA_OPTIONS_FEED="opra", ALPACA_STOCK_FEED_REALTIME="sip")
    option = option_quote_stream(
        plan=option_plan(CONTRACT),
        activity=SpyActivity(),
        on_quote=lambda quote: None,
        env=env,
    )
    stock = stock_quote_stream(
        plan=equity_plan("AAPL"),
        activity=SpyActivity(),
        on_quote=lambda quote: None,
        env=env,
    )
    assert option.url == OPTION_STREAM_URL_TEMPLATE.format(feed="opra")
    assert stock.url == STOCK_STREAM_URL_TEMPLATE.format(feed="sip")
    assert "v1beta1" in option.url and "v2" in stock.url


async def test_the_default_feeds_are_the_basic_plans() -> None:
    option = option_quote_stream(
        plan=option_plan(CONTRACT),
        activity=SpyActivity(),
        on_quote=lambda quote: None,
        env=ENV,
    )
    stock = stock_quote_stream(
        plan=equity_plan("AAPL"),
        activity=SpyActivity(),
        on_quote=lambda quote: None,
        env=ENV,
    )
    assert option.url.endswith("/indicative")
    assert stock.url.endswith("/iex")


async def test_an_empty_plan_subscribes_to_nothing_rather_than_to_everything() -> None:
    """A star subscription is refused for option quotes, so an empty list is empty.

    An empty book is an ordinary state -- no positions, nothing visible. The
    failure to avoid is sending ``{"action": "subscribe", "quotes": []}``,
    which Alpaca answers with a 400, or worse inventing a ``"*"``, which it
    refuses for option quotes because there are hundreds of thousands of them.
    """
    plan = option_plan()
    client, socket, _, _ = build([CONNECTED, AUTHENTICATED], plan=plan)
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert socket.sent == [{"action": "auth", "key": KEY, "secret": SECRET}]


# --------------------------------------------------------------------------
# Translation, and the fan-out
# --------------------------------------------------------------------------


async def test_a_quote_is_translated_into_a_domain_quote_with_decimal_money() -> None:
    plan = option_plan(CONTRACT)
    client, _, _, received = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT), [quote_frame()]], plan=plan
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert len(received) == 1
    quote = received[0]
    assert quote.symbol == CONTRACT
    assert quote.bid == Decimal("1.24")
    assert quote.ask == Decimal("1.34")
    assert isinstance(quote.bid, Decimal)
    assert quote.bid_size == 4
    assert quote.at.isoformat() == "2026-09-14T13:30:01.123456+00:00"


async def test_a_zero_side_is_no_bid_rather_than_a_bid_of_nothing() -> None:
    plan = option_plan(CONTRACT)
    frame = quote_frame()
    frame["bp"] = 0
    client, _, _, received = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT), [frame]], plan=plan
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert received[0].bid is None
    assert received[0].mid is None


async def test_a_quote_reaches_every_fanout_client_as_one_frame() -> None:
    """Vendor message, domain object, frame, ``publish``. One hub, no second one."""
    fanout = Fanout()
    subscriber = fanout.subscribe()
    plan = option_plan(CONTRACT)
    client, _, _, _ = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT), [quote_frame()]],
        plan=plan,
        on_quote=quote_sink(fanout),  # the composition root's wiring
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    frame = await subscriber.next_frame()
    assert isinstance(frame, WsQuoteFrame)
    assert frame.quote.symbol == CONTRACT
    assert frame.quote.bid == Decimal("1.24")
    assert frame.quote.at.isoformat() == "2026-09-14T13:30:01.123456+00:00"


async def test_a_malformed_quote_does_not_take_the_feed_down() -> None:
    """One unreadable message is logged and skipped; the next one still arrives.

    A vendor field change must not cost every other symbol its mark.
    """
    plan = option_plan(CONTRACT)
    broken = quote_frame()
    del broken["t"]
    client, _, _, received = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT),
            [broken],
            [quote_frame(bid=1.30)],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert [quote.bid for quote in received] == [Decimal("1.30")]


# --------------------------------------------------------------------------
# Acknowledgement reconciliation, and the 405
# --------------------------------------------------------------------------


async def test_fewer_symbols_acknowledged_than_subscribed_counts_as_not_streamed() -> None:
    plan = option_plan(CONTRACT, OTHER_CONTRACT)
    client, _, _, _ = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT)], plan=plan
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert client.not_streamed == 1
    assert client.message == "1 symbol not streamed"
    ack = client.acknowledgement
    assert ack is not None
    assert ack.channel == QUOTES_CHANNEL
    assert ack.absent == (OTHER_CONTRACT,)


async def test_a_405_lowers_the_effective_cap_and_re_plans() -> None:
    """The server's refusal is authoritative: re-plan, do not re-send the same list."""
    plan = option_plan(CONTRACT, OTHER_CONTRACT, cap=2)
    client, socket, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            [
                {
                    "T": "error",
                    "code": 405,
                    "msg": "symbol subscription request would put you over the limit",
                }
            ],
            subscription(CONTRACT),
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert socket.sent == [
        {"action": "auth", "key": KEY, "secret": SECRET},
        {"action": "subscribe", "quotes": [CONTRACT, OTHER_CONTRACT]},
        {"action": "subscribe", "quotes": [CONTRACT]},
    ]
    assert client.plan.cap == 1
    assert client.not_streamed == 1


async def test_a_405_after_an_acknowledgement_takes_the_servers_own_figure() -> None:
    """It acknowledged two; that *is* the cap, and it is not a guess."""
    plan = option_plan(CONTRACT, OTHER_CONTRACT, "TSLA241220C00250000", cap=200)
    client, socket, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT, OTHER_CONTRACT),
            [{"T": "error", "code": 405, "msg": "over the limit"}],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert client.plan.cap == 2


async def test_a_405_answering_a_revision_takes_the_last_acknowledged_figure() -> None:
    """The revision drops the acknowledgement; the count it stated is still the cap."""
    held = [f"SYM{letter}" for letter in "ABCDEFGHIJ"]
    client, socket, session = await _live(equity_plan(*held))
    try:
        socket.push(subscription(*held))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan(*held, "NVDA", "TSLA"))
        socket.push([{"T": "error", "code": 405, "msg": "over the limit"}])
        await settle(lambda: client.plan.cap < 30, what="the cap correction")
        assert client.plan.cap == 10
        assert client.plan.subscribed == tuple(held)

        # The figure is spent: a second refusal halves, as with nothing acknowledged.
        socket.push([{"T": "error", "code": 405, "msg": "over the limit"}])
        await settle(lambda: client.plan.cap < 10, what="the second correction")
        assert client.plan.cap == 5
    finally:
        await _quiet(session, socket)


async def test_a_cap_correction_never_raises_the_cap() -> None:
    plan = option_plan(CONTRACT, cap=1)
    client, _, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            [{"T": "error", "code": 405, "msg": "over the limit"}],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert client.plan.cap == 0
    assert client.not_streamed == 1


async def test_a_405_correction_is_logged_with_the_rule_and_the_inputs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    plan = option_plan(CONTRACT, OTHER_CONTRACT, cap=2)
    client, _, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            [{"T": "error", "code": 405, "msg": "over the limit"}],
        ],
        plan=plan,
    )
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()
    events = [
        record
        for record in caplog.records
        if getattr(record, "event", "") == "stream_cap_corrected"
    ]
    assert len(events) == 1
    assert events[0].code == 405  # type: ignore[attr-defined]
    assert events[0].cap == 1  # type: ignore[attr-defined]
    assert events[0].previous_cap == 2  # type: ignore[attr-defined]


async def test_an_authentication_failure_is_fatal_rather_than_retried() -> None:
    """A wrong key is not a transient condition, and a retry loop hides it."""
    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [CONNECTED, [{"T": "error", "code": 402, "msg": "auth failed"}]], plan=plan
    )
    with pytest.raises(StreamProtocolError) as raised:
        await client.run_session()
    assert raised.value.code == 402
    # It is still a lost feed: rule 9's condition is recorded either way.
    assert len(recorder.closes) == 1


async def test_a_vendor_error_never_quotes_a_credential(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule 6, at the one boundary that interpolates vendor text.

    Redaction runs before truncation, in ``wire.vendor_detail``; what this
    pins is that the vendor's words reach the log *through* it.
    """
    plan = option_plan(CONTRACT)
    client, _, _, _ = build(
        [
            CONNECTED,
            [{"T": "error", "code": 402, "msg": f"auth failed for key {KEY} / {SECRET}"}],
        ],
        plan=plan,
    )
    with caplog.at_level("ERROR"):
        with pytest.raises(StreamProtocolError) as raised:
            await client.run_session()

    assert KEY not in str(raised.value)
    assert SECRET not in str(raised.value)
    for record in caplog.records:
        rendered = record.getMessage() + repr(record.__dict__)
        assert KEY not in rendered
        assert SECRET not in rendered


# --------------------------------------------------------------------------
# Closes, ours and theirs
# --------------------------------------------------------------------------


async def test_a_vendor_close_records_a_stream_close() -> None:
    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [CONNECTED, AUTHENTICATED, SocketClosed("1006 abnormal closure")], plan=plan
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert len(recorder.closes) == 1
    assert "1006" in recorder.closes[0][1]


async def test_a_graceful_vendor_close_is_still_their_close() -> None:
    """A polite hangup is still a lost feed. 1000 is not an exemption."""
    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [CONNECTED, AUTHENTICATED, SocketClosed("1000 going away", code=1000)],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert len(recorder.closes) == 1


async def test_our_own_close_records_nothing() -> None:
    """Shutdown is not a fault, and the flag is set before the socket is closed.

    That ordering *is* the distinction: ``aclose`` marks the intent first, so
    every close observed afterwards is ours by construction rather than by
    guessing at a close code.
    """
    plan = option_plan(CONTRACT)
    activity = SpyActivity()
    closing: list[Any] = []
    socket = FakeSocket(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT)], codec=MSGPACK_CODEC
    )
    client = AlpacaQuoteStream(
        credentials=AlpacaCredentials(
            key_id=KEY, secret_key=SECRET, trading_base_url="https://paper", is_paper=True
        ),
        url="wss://stream.data.alpaca.markets/v1beta1/indicative",
        codec=MSGPACK_CODEC,
        stream=Stream.OPTION,
        plan=plan,
        activity=activity,
        on_quote=lambda quote: None,
        connect=FakeConnect(socket),
        sleep=SpySleep(),
        now=Clock(),
    )
    socket.push(lambda: closing.append(client.begin_close()))
    await client.run_session()

    assert closing == [None]
    assert activity.closes == []
    assert socket.closed is True


async def test_run_reconnects_after_a_vendor_close_and_backs_off() -> None:
    plan = option_plan(CONTRACT)
    activity = SpyActivity()
    sleeper = SpySleep()
    first = FakeSocket([CONNECTED, AUTHENTICATED, SocketClosed("1006")], codec=MSGPACK_CODEC)
    second = FakeSocket([CONNECTED, AUTHENTICATED, SocketClosed("1006")], codec=MSGPACK_CODEC)
    connect = FakeConnect(first, second)
    client = AlpacaQuoteStream(
        credentials=AlpacaCredentials(
            key_id=KEY, secret_key=SECRET, trading_base_url="https://paper", is_paper=True
        ),
        url="wss://stream.data.alpaca.markets/v1beta1/indicative",
        codec=MSGPACK_CODEC,
        stream=Stream.OPTION,
        plan=plan,
        activity=activity,
        on_quote=lambda quote: None,
        connect=connect,
        sleep=sleeper,
        now=Clock(),
    )
    with pytest.raises(NoMoreSockets):
        await client.run()

    assert len(connect.urls) == 3
    assert sleeper.slept == [1.0, 2.0]
    assert len(activity.closes) == 2
    assert len(activity.opens) == 2


async def test_a_connection_that_cannot_be_opened_leaves_the_process_alive() -> None:
    """Rule: the app must keep serving when Alpaca is unreachable.

    A refused connection is a :class:`SocketClosed` from ``connect``, so it
    goes down the same backoff path as a dropped one -- no exception escapes
    into whatever supervises the socket.
    """
    plan = option_plan(CONTRACT)

    class RefusingConnect:
        def __init__(self) -> None:
            self.calls = 0

        async def __call__(self, url: str, headers: Any) -> Any:
            self.calls += 1
            if self.calls > 2:
                raise NoMoreSockets(url)
            raise SocketClosed("could not connect: [Errno 111] refused")

    sleeper = SpySleep()
    activity = SpyActivity()
    client = AlpacaQuoteStream(
        credentials=AlpacaCredentials(
            key_id=KEY, secret_key=SECRET, trading_base_url="https://paper", is_paper=True
        ),
        url="wss://stream.data.alpaca.markets/v1beta1/indicative",
        codec=MSGPACK_CODEC,
        stream=Stream.OPTION,
        plan=plan,
        activity=activity,
        on_quote=lambda quote: None,
        connect=RefusingConnect(),
        sleep=sleeper,
        now=Clock(),
    )
    with pytest.raises(NoMoreSockets):
        await client.run()
    assert len(activity.closes) == 2
    assert activity.opens == []


# --------------------------------------------------------------------------
# What the socket reports to the watchdog, and what it does not
# --------------------------------------------------------------------------


async def test_every_vendor_frame_records_a_message() -> None:
    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT), [quote_frame()]], plan=plan
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert len(recorder.messages) == 4
    assert recorder.messages == [T0, T0, T0, T0]


async def test_the_stream_open_is_recorded_only_once_authenticated() -> None:
    """An open socket that has not authenticated is not a feed.

    ``record_stream_open`` is what stops the watchdog complaining about a
    closed socket, so recording it on a connection that then fails auth would
    quiet the switch on a stream carrying nothing.
    """
    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [CONNECTED, [{"T": "error", "code": 402, "msg": "auth failed"}]], plan=plan
    )
    with pytest.raises(StreamProtocolError):
        await client.run_session()
    assert recorder.opens == []


# --------------------------------------------------------------------------
# Rule 6 on the quote path, and what is contained around the sink
# --------------------------------------------------------------------------


async def test_an_unreadable_quote_is_logged_through_the_redactor(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule 6: the log *message* is scrubbed too, not only ``extra["detail"]``.

    The exception interpolates the whole vendor message, so without the
    redactor an unbounded frame reaches the log in full.
    """
    plan = option_plan(CONTRACT)
    payload = {
        "T": "q",
        "bp": 1.24,
        "note": f"{KEY} {SECRET} " + "padding-" * 200,
    }
    client, _, _, _ = build([CONNECTED, AUTHENTICATED, [payload]], plan=plan)
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()

    records = [
        record
        for record in caplog.records
        if getattr(record, "event", "") == "stream_quote_unreadable"
    ]
    assert len(records) == 1
    rendered = records[0].getMessage()
    assert KEY not in rendered
    assert SECRET not in rendered
    assert len(rendered) <= ERROR_BODY_MAX + 80, "the vendor message is unbounded"


async def test_a_sink_that_raises_costs_one_quote_and_not_the_socket(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The sink is inside the containment (see ``_publish``)."""
    delivered: list[Quote] = []

    def sink(quote: Quote) -> None:
        delivered.append(quote)
        if len(delivered) == 1:
            raise KeyError("wire_action has no branch for this PositionIntent")

    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT),
            [quote_frame()],
            [quote_frame(bid=1.30)],
        ],
        plan=plan,
        on_quote=sink,
    )
    with caplog.at_level("ERROR"):
        with pytest.raises(SocketClosed):
            await client.run_session()

    assert len(delivered) == 2, "one bad publish cost every later symbol its mark"
    assert len(recorder.closes) == 1, "the close never reached the watchdog"
    failures = [
        record
        for record in caplog.records
        if getattr(record, "event", "") == "stream_sink_failed"
    ]
    assert len(failures) == 1


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("field", ["bs", "as"])
async def test_a_non_finite_size_costs_the_frame_and_not_the_socket(
    field: str, value: float
) -> None:
    """Non-finite sizes cost one frame and not the socket (see ``wire._decimalise``)."""
    bad = quote_frame()
    bad[field] = value
    client, _, recorder, received = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT),
            [bad],
            [quote_frame(bid=1.30)],
        ],
        plan=option_plan(CONTRACT),
    )
    # The socket ran to the end of its script and reported the close *itself*
    # -- which is the assertion. An escape returned out of `run_session`
    # having recorded nothing.
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert len(received) == 1, "a later symbol must still be marked"
    assert received[0].bid == Decimal("1.30")
    assert len(recorder.closes) == 1, "rule 9's close condition still recorded"


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
async def test_a_non_finite_frame_is_logged_as_undecodable(
    value: float, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 8 on a dropped frame: the rule, the inputs, the timestamp.

    The refusal is a whole-frame one, because that is where a non-finite can
    be refused before anything builds a ``Decimal`` out of it. A silently
    dropped frame is the failure mode this log line exists to rule out.
    """
    bad = quote_frame()
    bad["bs"] = value
    client, _, _, _ = build(
        [CONNECTED, AUTHENTICATED, subscription(CONTRACT), [bad]],
        plan=option_plan(CONTRACT),
    )
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()

    dropped = [
        record
        for record in caplog.records
        if getattr(record, "event", "") == "stream_frame_undecodable"
    ]
    assert len(dropped) == 1
    assert "not a finite number" in getattr(dropped[0], "detail", "")


@pytest.mark.parametrize(
    "error",
    [
        OverflowError("cannot convert Infinity to integer"),
        InvalidOperation("comparison involving NaN"),
        ZeroDivisionError("a derived figure divided by nothing"),
    ],
)
async def test_an_arithmetic_error_in_the_translation_costs_one_quote(
    error: ArithmeticError, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defence in depth: any ``ArithmeticError`` in translation costs one quote (see ``_publish``)."""
    real = alpaca_provider._quote

    def refusing(symbol: str, payload: Any) -> Any:
        if symbol == CONTRACT:
            raise error
        return real(symbol, payload)

    monkeypatch.setattr(alpaca_provider, "_quote", refusing)
    client, _, recorder, received = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT),
            [quote_frame()],
            [quote_frame(symbol=OTHER_CONTRACT)],
        ],
        plan=option_plan(CONTRACT, OTHER_CONTRACT),
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert [quote.symbol for quote in received] == [OTHER_CONTRACT]
    assert len(recorder.closes) == 1


# --------------------------------------------------------------------------
# The refusals that recur identically on reconnect
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "message"),
    [
        pytest.param(406, "connection limit exceeded", id="406-connection-limit"),
        pytest.param(407, "slow client", id="407-slow-client"),
    ],
)
async def test_a_refusal_that_recurs_on_reconnect_is_fatal(
    code: int, message: str
) -> None:
    """``FATAL_STREAM_CODES`` includes 406 and 407 because both recur on reconnect."""
    plan = option_plan(CONTRACT)
    client, _, recorder, _ = build(
        [CONNECTED, [{"T": "error", "code": code, "msg": message}]], plan=plan
    )
    with pytest.raises(StreamProtocolError) as raised:
        await client.run_session()
    assert raised.value.code == code
    assert code in FATAL_STREAM_CODES
    # Still a lost feed: rule 9's condition is recorded either way.
    assert len(recorder.closes) == 1


async def test_a_405_does_not_count_a_surplus_acknowledgement_as_room() -> None:
    """The server's figure, minus what we never asked for (see ``_correct_cap``)."""
    plan = option_plan(CONTRACT, OTHER_CONTRACT, cap=200)
    client, _, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT, "SPY241220C00500000"),
            [{"T": "error", "code": 405, "msg": "over the limit"}],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert client.plan.cap == 1


async def test_a_re_plan_gets_a_correlation_id_of_its_own() -> None:
    """Two contradictory ``not_streamed`` summaries get distinct ids (see ``_next_correlation_id``)."""
    plan = option_plan(CONTRACT, OTHER_CONTRACT, cap=2)
    client, _, _, _ = build(
        [
            CONNECTED,
            AUTHENTICATED,
            [{"T": "error", "code": 405, "msg": "over the limit"}],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    assert client.plan.correlation_id != "cid-1"
    assert client.plan.correlation_id.startswith("cid-1")


# --------------------------------------------------------------------------
# A plan revised mid-session
# --------------------------------------------------------------------------


async def test_a_revised_plan_with_no_connection_waits_for_the_next_handshake() -> None:
    """A revised plan with no connection waits for the next handshake (see ``apply_plan``)."""
    client, socket, _, _ = build(
        [CONNECTED, AUTHENTICATED, subscription("AAPL", "NVDA")],
        plan=equity_plan("AAPL"),
        codec=JSON_CODEC,
        stream=Stream.EQUITY,
    )
    revision = await client.apply_plan(equity_plan("AAPL", "NVDA"))

    assert revision.added == 1
    assert revision.removed == 0
    assert revision.changed is True
    assert revision.dispatched is False
    assert client.plan.subscribed == ("AAPL", "NVDA")

    with pytest.raises(SocketClosed):
        await client.run_session()

    assert socket.sent == [
        {"action": "auth", "key": KEY, "secret": SECRET},
        {"action": "subscribe", "quotes": ["AAPL", "NVDA"]},
    ]


async def test_a_revised_plan_that_changes_nothing_is_not_a_resubscribe() -> None:
    """The set is what matters, not the object (see ``apply_plan``)."""
    plan = equity_plan("AAPL")
    client, _, _, _ = build(
        [CONNECTED, AUTHENTICATED],
        plan=plan,
        codec=JSON_CODEC,
        stream=Stream.EQUITY,
    )
    revision = await client.apply_plan(equity_plan("AAPL"))

    assert revision.changed is False
    assert revision.dispatched is False
    # The plan in force is kept, so the correlation id on this socket's
    # records still names the decision that reached the vendor.
    assert client.plan is plan


async def test_a_revised_plan_for_the_other_socket_is_refused() -> None:
    """The same rule the constructor enforces, at the other door.

    A list of OCC symbols fits inside thirty equity slots, is admitted, and
    is never quoted -- ``not_streamed == 0`` with no banner to say so.
    """
    client, _, _, _ = build(
        [CONNECTED, AUTHENTICATED],
        plan=equity_plan("AAPL"),
        codec=JSON_CODEC,
        stream=Stream.EQUITY,
    )
    with pytest.raises(ValueError, match="equity stream"):
        await client.apply_plan(option_plan(CONTRACT))


async def _live(
    plan: Any, *, frames: list[Any] | None = None
) -> tuple[AlpacaQuoteStream, FakeSocket, Any]:
    """An equity stream on a connection that stays up. The caller ends it.

    The script is exhausted but the socket parks rather than hanging up,
    which is the only way to reach :meth:`AlpacaQuoteStream.apply_plan` with
    a live connection under it -- the *dispatched* half of that method, which
    nothing covered before these tests.
    """
    client, socket, _, _ = build(
        frames if frames is not None else [CONNECTED, AUTHENTICATED],
        plan=plan,
        codec=JSON_CODEC,
        stream=Stream.EQUITY,
        hold_open=True,
    )
    session = asyncio.ensure_future(client.run_session())
    return client, socket, session


async def _quiet(session: Any, socket: FakeSocket) -> None:
    """End a held-open session without leaving a pending task behind."""
    socket.release()
    with pytest.raises(SocketClosed):
        await session


async def _pump(turns: int = 5) -> None:
    """Hand the loop back, so a frame already taken is also handled."""
    for _ in range(turns):
        await asyncio.sleep(0)


async def test_a_revised_plan_on_a_live_socket_sends_only_the_difference() -> None:
    """The dispatched half: unsubscribe what left, subscribe what came (see ``apply_plan``)."""
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        await settle(
            lambda: {"action": "subscribe", "quotes": ["AAPL", "TSLA"]} in socket.sent,
            what="the opening subscribe",
        )
        sent = len(socket.sent)
        revision = await client.apply_plan(equity_plan("AAPL", "NVDA"))

        assert (revision.added, revision.removed, revision.dispatched) == (1, 1, True)
        assert socket.sent[sent:] == [
            {"action": "unsubscribe", "quotes": ["TSLA"]},
            {"action": "subscribe", "quotes": ["NVDA"]},
        ]
    finally:
        await _quiet(session, socket)


async def test_the_vendors_reply_to_the_unsubscribe_is_not_read_as_a_drop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The interim acknowledgement is the old set minus what left (see ``_reconcile``).

    After revising ``{AAPL, TSLA}`` to ``{AAPL, NVDA}``, the reply ``{AAPL}``
    to the unsubscribe is interim; only the reply to the subscribe settles it.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        socket.push(subscription("AAPL", "TSLA"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "NVDA"))
        assert client.acknowledgement is None

        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            reads = socket.reads
            socket.push(subscription("AAPL"))
            await settle(
                lambda: socket.reads > reads, what="the reply to the unsubscribe"
            )
            await _pump()

            # Nothing has been refused, so nothing is claimed about the plan
            # and nothing is logged about it.
            assert client.acknowledgement is None
            assert client.not_streamed == 0
            assert caplog.records == []

            # The reply to the *subscribe* is the one that settles it.
            socket.push(subscription("AAPL", "NVDA"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the reply to the subscribe",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ()
            assert client.not_streamed == 0
            assert caplog.records == []
    finally:
        await _quiet(session, socket)


async def test_a_genuinely_unacknowledged_symbol_still_reports_after_a_revision(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The other side of the interim: suppression is one reply, not a mute button.

    A server that answers the *subscribe* without the symbol we added has
    refused it, and that is exactly the rule-8 record the previous test's
    interim reply must not be mistaken for.

    The handshake's own reply is taken first, so the only replies outstanding
    when the revision goes out are its two. That is not incidental: a third
    reply in flight is a different scenario with a different expected record
    count, and it has its own test below rather than riding in the margin of
    this one.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        socket.push(subscription("AAPL", "TSLA"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "NVDA"))
        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            # Two replies: the interim, then a second saying the same thing,
            # which is the server declining to add NVDA at all.
            socket.push(subscription("AAPL"), subscription("AAPL"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the reply to the subscribe",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ("NVDA",)
            assert client.not_streamed == 1
            assert [record.__dict__["event"] for record in caplog.records] == [
                "stream_subscription_unacknowledged"
            ]
    finally:
        await _quiet(session, socket)


async def test_a_reply_already_in_flight_cannot_steal_the_revisions_suppression(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The handshake's own reply is outstanding when the revision lands (see ``_reconcile``).

    Three replies are owed: the handshake subscribe's ``{AAPL, TSLA}``, the
    unsubscribe's ``{AAPL}``, and the subscribe's ``{AAPL, NVDA}``. Only the
    last settles the plan in force.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        await settle(
            lambda: {"action": "subscribe", "quotes": ["AAPL", "TSLA"]} in socket.sent,
            what="the handshake's subscribe",
        )
        # Its reply has *not* arrived. This is the window.
        await client.apply_plan(equity_plan("AAPL", "NVDA"))
        assert client.acknowledgement is None

        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            reads = socket.reads
            socket.push(subscription("AAPL", "TSLA"), subscription("AAPL"))
            await settle(
                lambda: socket.reads > reads + 1,
                what="the handshake's reply and the unsubscribe's",
            )
            await _pump()

            # Neither says anything about the plan in force, so neither is
            # claimed and neither is logged.
            assert client.acknowledgement is None
            assert client.not_streamed == 0
            assert caplog.records == []

            socket.push(subscription("AAPL", "NVDA"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the reply to the subscribe",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ()
            assert client.not_streamed == 0
            assert caplog.records == []
    finally:
        await _quiet(session, socket)


async def test_an_in_flight_reply_that_differs_records_out_of_step_and_not_a_refusal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An in-flight reply matching nothing records out-of-step, not a refusal (see ``reconcile_acknowledgement``).

    Three frames are owed (handshake ``{AAPL, TSLA}``, unsubscribe, subscribe
    to ``{AAPL, NVDA}``) and the handshake answers ``{AAPL}`` (TSLA refused)
    while NVDA is still unanswered. Out-of-step is logged until the last
    frame is answered, when NVDA is named unacknowledged.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        await settle(
            lambda: {"action": "subscribe", "quotes": ["AAPL", "TSLA"]} in socket.sent,
            what="the handshake's subscribe",
        )
        # Its reply has *not* arrived. This is the window.
        await client.apply_plan(equity_plan("AAPL", "NVDA"))

        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            reads = socket.reads
            # Three frames are outstanding and this answers the first of
            # them, having refused TSLA at the handshake.
            socket.push(subscription("AAPL"))
            await settle(lambda: socket.reads > reads, what="the handshake's reply")
            await _pump()

            assert [record.__dict__["event"] for record in caplog.records] == [
                "stream_subscription_out_of_step"
            ]
            out_of_step = caplog.records[0].__dict__
            # Counts, never symbols: nothing here can carry a browser string.
            assert "absent" not in out_of_step
            assert "surplus" not in out_of_step
            assert "NVDA" not in str(out_of_step)
            assert out_of_step["unanswered_frames"] == 2
            assert out_of_step["unanswered_count"] == 1
            assert out_of_step["acknowledged_count"] == 1
            assert out_of_step["subscribed_count"] == 2

            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ()
            # Not yet acknowledged is not yet streaming, so the banner counts
            # it: over-reporting a gap is the safe direction for that figure.
            assert client.not_streamed == 1

            # The unsubscribe's reply, still inside the window: same again.
            reads = socket.reads
            socket.push(subscription("AAPL"))
            await settle(lambda: socket.reads > reads, what="the unsubscribe's reply")
            await _pump()
            assert [record.__dict__["event"] for record in caplog.records] == [
                "stream_subscription_out_of_step",
                "stream_subscription_out_of_step",
            ]

            # The subscribe's reply. Every frame is answered, the claim is
            # whole again, and NVDA was genuinely never added.
            socket.push(subscription("AAPL"))
            await settle(
                lambda: any(
                    record.__dict__["event"] == "stream_subscription_unacknowledged"
                    for record in caplog.records
                ),
                what="the reply to the subscribe",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ("NVDA",)
            assert client.not_streamed == 1
    finally:
        await _quiet(session, socket)


async def test_a_405_resubscribe_racing_a_revision_claims_nothing_until_it_is_answered(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The cap correction's whole-list subscribe racing a revision (see ``_subscribe``).

    The server answers the unsubscribe with 405, triggering a whole-list
    re-subscribe; the stale reply owed to the revision predates it and must
    not be read as refusing the corrected list.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        socket.push(subscription("AAPL", "TSLA"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "NVDA"))

        with caplog.at_level("WARNING"):
            # Answering the unsubscribe with a 405: the subscribe's reply is
            # still owed, and the correction resubscribes the whole list.
            socket.push({"T": "error", "code": 405, "msg": "over the limit"})
            await settle(
                lambda: any(
                    record.__dict__.get("event") == "stream_cap_corrected"
                    for record in caplog.records
                ),
                what="the cap correction",
            )
            reads = socket.reads
            # The reply the revision was still owed. It predates the
            # correction's list and can refuse nothing in it.
            socket.push(subscription("AAPL"))
            await settle(lambda: socket.reads > reads, what="the stale reply")
            await _pump()

            events = [record.__dict__["event"] for record in caplog.records]
            assert "stream_subscription_unacknowledged" not in events
            assert events[-1] == "stream_subscription_out_of_step"
            assert "NVDA" not in str(caplog.records[-1].__dict__)
    finally:
        await _quiet(session, socket)


async def test_an_error_answering_the_unsubscribe_does_not_mute_the_refusal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An ``error`` frame answering the unsubscribe drops expectations (see ``_error``).

    The revision to ``{AAPL, NVDA}`` gets a 500 error, then
    ``{AAPL, TSLA}``; both NVDA absent and TSLA surplus must be reported.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        socket.push(subscription("AAPL", "TSLA"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "NVDA"))

        with caplog.at_level("WARNING"):
            socket.push({"T": "error", "code": 500, "msg": "unsubscribe failed"})
            await settle(
                lambda: any(
                    record.__dict__.get("event") == "stream_vendor_error"
                    for record in caplog.records
                ),
                what="the vendor's error frame",
            )
            # TSLA was never dropped and NVDA was never added.
            socket.push(subscription("AAPL", "TSLA"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the reply to the subscribe",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ("NVDA",)
            assert acknowledged.surplus == ("TSLA",)
            assert client.not_streamed == 1
            assert [record.__dict__["event"] for record in caplog.records] == [
                "stream_vendor_error",
                "stream_subscription_unacknowledged",
            ]
    finally:
        await _quiet(session, socket)


async def test_a_coalesced_reply_matching_no_interim_state_reports_what_is_unmarked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A coalesced reply matching no interim state reports what is unmarked (see ``_is_superseded``).

    After revising ``{AAPL, TSLA, MSFT}`` to ``{AAPL, MSFT, NVDA}``, one
    coalesced reply ``{AAPL, NVDA}`` omits ``MSFT`` and is reported as news.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA", "MSFT"))
    try:
        socket.push(subscription("AAPL", "TSLA", "MSFT"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "MSFT", "NVDA"))

        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            # One reply for the unsubscribe *and* the subscribe: TSLA gone as
            # asked, NVDA added as asked, and MSFT no longer streaming.
            socket.push(subscription("AAPL", "NVDA"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the coalesced reply",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ("MSFT",)
            assert client.not_streamed == 1
            assert [record.__dict__["event"] for record in caplog.records] == [
                "stream_subscription_unacknowledged"
            ]
    finally:
        await _quiet(session, socket)


async def test_a_coalesced_reply_equal_to_the_interim_state_is_the_surviving_mute(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A coalesced reply equal to the interim state is the surviving mute (see ``_is_superseded``).

    After revising ``{AAPL, TSLA, MSFT}`` to ``{AAPL, MSFT, NVDA}``, one
    coalesced reply ``{AAPL, MSFT}`` matches the interim state while another
    frame is owed; the next reply names ``NVDA`` unacknowledged.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA", "MSFT"))
    try:
        socket.push(subscription("AAPL", "TSLA", "MSFT"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "MSFT", "NVDA"))
        assert client.acknowledgement is None

        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            reads = socket.reads
            socket.push(subscription("AAPL", "MSFT"))
            await settle(lambda: socket.reads > reads, what="the coalesced reply")
            await _pump()

            assert caplog.records == []
            assert client.acknowledgement is None
            assert client.not_streamed == 0
            assert client.message is None

            # And it heals on the next word from the server, which is what
            # keeps it a mute rather than a hole: NVDA is named then.
            socket.push(subscription("AAPL", "MSFT"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the next reply, which is news",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ("NVDA",)
            assert [record.__dict__["event"] for record in caplog.records] == [
                "stream_subscription_unacknowledged"
            ]
    finally:
        await _quiet(session, socket)


async def test_two_revisions_inside_one_round_trip_claim_nothing_until_the_last(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Four frames out, four replies back, and only the fourth is news.

    Two viewport settles inside one round trip -- ``SESSION_CHECK_INTERVAL``
    is five seconds, so this needs a slow reply rather than a fast user, but
    it needs nothing else. One expectation is recorded per frame and they are
    spent in order, so the three stale replies claim nothing rather than
    reconciling against a plan they predate.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA"))
    try:
        socket.push(subscription("AAPL", "TSLA"))
        await settle(
            lambda: client.acknowledgement is not None,
            what="the opening subscribe to be acknowledged",
        )
        await client.apply_plan(equity_plan("AAPL", "NVDA"))
        await client.apply_plan(equity_plan("AAPL", "SPY"))

        with caplog.at_level("WARNING", logger="corollary.engine.stream"):
            reads = socket.reads
            socket.push(
                subscription("AAPL"),  # the first unsubscribe's
                subscription("AAPL", "NVDA"),  # the first subscribe's
                subscription("AAPL"),  # the second unsubscribe's
            )
            await settle(
                lambda: socket.reads > reads + 2, what="the three stale replies"
            )
            await _pump()

            assert client.acknowledgement is None
            assert client.not_streamed == 0
            assert caplog.records == []

            socket.push(subscription("AAPL", "SPY"))
            await settle(
                lambda: client.acknowledgement is not None,
                what="the reply to the second subscribe",
            )
            acknowledged = client.acknowledgement
            assert acknowledged is not None
            assert acknowledged.absent == ()
            assert client.not_streamed == 0
            assert caplog.records == []
    finally:
        await _quiet(session, socket)


async def test_a_revision_before_the_handshake_is_answered_is_not_dispatched() -> None:
    """A revision before auth completes is not dispatched (see ``apply_plan``)."""
    client, socket, session = await _live(equity_plan("AAPL"), frames=[CONNECTED])
    try:
        await settle(
            lambda: socket.sent == [{"action": "auth", "key": KEY, "secret": SECRET}],
            what="the auth frame",
        )
        revision = await client.apply_plan(equity_plan("AAPL", "NVDA"))

        assert revision.changed is True
        assert revision.dispatched is False
        # The auth frame, and nothing after it.
        assert socket.sent == [{"action": "auth", "key": KEY, "secret": SECRET}]

        socket.push(AUTHENTICATED[0])
        await settle(lambda: len(socket.sent) > 1, what="the handshake's subscribe")
        assert socket.sent[1] == {"action": "subscribe", "quotes": ["AAPL", "NVDA"]}
    finally:
        await _quiet(session, socket)


async def test_a_revision_may_not_widen_a_cap_the_server_lowered() -> None:
    """A 405 is the server's own figure, and a re-plan must not unlearn it.

    ``replan_at_cap`` refuses to raise a cap on the strength of a refusal;
    this is the same guard at the other door, because the supervisor builds
    every viewport re-plan from the *account's* budget and would otherwise
    put the symbols the correction dropped straight back on the wire.
    """
    client, socket, session = await _live(equity_plan("AAPL", "TSLA", "NVDA"))
    try:
        await settle(
            lambda: any(frame.get("action") == "subscribe" for frame in socket.sent),
            what="the opening subscribe",
        )
        socket.push([{"T": "error", "code": 405, "msg": "over the limit"}])
        await settle(lambda: client.plan.cap < 30, what="the cap correction")
        corrected = client.plan.cap
        sent = len(socket.sent)

        with pytest.raises(ValueError, match="cap"):
            await client.apply_plan(equity_plan("AAPL", "SPY", cap=30))

        assert client.plan.cap == corrected
        # Refused before anything reached the wire.
        assert socket.sent[sent:] == []

        # A revision *at* the corrected cap is ordinary and goes out.
        revision = await client.apply_plan(equity_plan("AAPL", "SPY", cap=corrected))
        assert revision.dispatched is True
    finally:
        await _quiet(session, socket)


# --------------------------------------------------------------------------
# The option stream's ``t`` is a msgpack Timestamp ext (found live 2026-09-29)
# --------------------------------------------------------------------------
#
# ``quote_frame`` above packs ``t`` as a string while the live stream sends
# msgpack ext -1. The fixture is SYNTHETIC: built from the Timestamp values in
# the live log line, not captured from the vendor.

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "alpaca"
TIMESTAMP_FRAME = json.loads(
    (FIXTURES / "p4_option_stream_quote_msgpack_synthetic.json").read_text(
        encoding="utf-8"
    )
)
LIVE_STAMP = msgpack.Timestamp(seconds=1790707644, nanoseconds=970813166)

#: 0xc1 is the one byte msgpack never uses, so this frame cannot decode.
UNDECODABLE = b"\xc1"


def stamped_quote(symbol: str = CONTRACT) -> dict[str, Any]:
    return {**quote_frame(symbol), "t": LIVE_STAMP}


def records_for(caplog: pytest.LogCaptureFixture, event: str) -> list[Any]:
    return [r for r in caplog.records if getattr(r, "event", "") == event]


async def test_the_synthetic_option_frame_is_labelled_as_synthetic() -> None:
    assert TIMESTAMP_FRAME["synthetic"] is True
    assert TIMESTAMP_FRAME["description"].startswith("SYNTHETIC")


async def test_an_option_quote_stamped_with_a_msgpack_timestamp_is_published() -> None:
    expected = TIMESTAMP_FRAME["expected"]
    plan = option_plan(expected["symbol"])
    client, _, _, received = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(expected["symbol"]),
            RawFrame(bytes.fromhex(TIMESTAMP_FRAME["frame_hex"])),
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()

    [quote] = received
    assert quote.symbol == expected["symbol"]
    assert quote.bid == Decimal(expected["bid"])
    assert quote.ask == Decimal(expected["ask"])
    assert quote.bid_size == expected["bid_size"]
    assert quote.at == datetime(2026, 9, 29, 18, 47, 24, 970813, tzinfo=timezone.utc)
    assert quote.at.isoformat() == expected["at"]


async def test_every_stamped_quote_in_a_frame_is_published(
    caplog: pytest.LogCaptureFixture,
) -> None:
    plan = option_plan(CONTRACT, OTHER_CONTRACT)
    client, _, _, received = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT, OTHER_CONTRACT),
            [stamped_quote(CONTRACT), stamped_quote(OTHER_CONTRACT)],
        ],
        plan=plan,
    )
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()
    assert [q.symbol for q in received] == [CONTRACT, OTHER_CONTRACT]
    assert records_for(caplog, "stream_quote_unreadable") == []


async def test_a_timestamp_the_decoder_cannot_read_still_costs_one_quote() -> None:
    """Garbage in ``t`` -- an epoch number, another ext type -- is refused."""
    plan = option_plan(CONTRACT, OTHER_CONTRACT)
    client, _, _, received = build(
        [
            CONNECTED,
            AUTHENTICATED,
            subscription(CONTRACT, OTHER_CONTRACT),
            [
                {**quote_frame(CONTRACT), "t": 1790707644},
                {**quote_frame(CONTRACT), "t": msgpack.ExtType(5, bytes(8))},
                stamped_quote(OTHER_CONTRACT),
            ],
        ],
        plan=plan,
    )
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert [q.symbol for q in received] == [OTHER_CONTRACT]


async def test_a_flood_of_unreadable_quotes_is_loud_once_then_counted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """632 lines in 25 minutes becomes one warning plus a count per minute.

    The count is reported when the session ends too, so a fault that stops
    -- or a socket that drops -- never leaves a tally unsaid.
    """
    clock = Clock()
    bad = {**quote_frame(CONTRACT), "t": 1790707644}
    frames: list[Any] = [CONNECTED, AUTHENTICATED, subscription(CONTRACT)]
    frames += [[bad] for _ in range(50)]
    frames.append(lambda: clock.advance(REPEATED_WARNING_INTERVAL.total_seconds()))
    frames += [[bad] for _ in range(10)]
    client, _, _, _ = build(frames, plan=option_plan(CONTRACT), now=clock)
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()

    records = records_for(caplog, "stream_quote_unreadable")
    assert [r.occurrence for r in records] == ["first", "aggregate", "aggregate"]
    assert [r.rule for r in records] == ["t", "t", "t"], "keyed on the field"
    assert "1790707644" in records[0].getMessage(), "the first carries its sample"
    # The first frame past the interval reports the window's 49 on arrival,
    # before its own quote is read; that quote opens the next window.
    assert records[1].suppressed == 49
    assert records[2].suppressed == 10  # the rest, reported when the session ends
    assert 1 + records[1].suppressed + records[2].suppressed == 60, "none unaccounted"


async def test_a_flood_of_undecodable_frames_is_loud_once_then_counted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    frames: list[Any] = [CONNECTED, AUTHENTICATED, subscription(CONTRACT)]
    frames += [RawFrame(UNDECODABLE) for _ in range(20)]
    client, _, _, _ = build(frames, plan=option_plan(CONTRACT))
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()
    records = records_for(caplog, "stream_frame_undecodable")
    assert [r.occurrence for r in records] == ["first", "aggregate"]
    assert records[1].suppressed == 19


@pytest.mark.risk
async def test_unreadable_frames_count_as_activity_and_never_close_the_stream() -> None:
    """Rule 9's liveness is the *socket's*, recorded before decoding.

    A frame that arrives proves the connection is up whether or not we can
    read it, so it refreshes the activity clock -- as it always did, before
    and after this fix. What it must not do is look like a close: a burst of
    bad frames records no ``record_stream_closed`` and so cannot halt. A dead
    connection is still caught, by its close or by frames ceasing, neither of
    which a bad frame can fake.
    """
    bad = {**quote_frame(CONTRACT), "t": 1790707644}
    frames: list[Any] = [CONNECTED, AUTHENTICATED, subscription(CONTRACT)]
    frames += [[bad] for _ in range(5)]
    frames += [RawFrame(UNDECODABLE) for _ in range(5)]
    client, _, recorder, received = build(frames, plan=option_plan(CONTRACT))
    with pytest.raises(SocketClosed):
        await client.run_session()
    assert received == []
    assert len(recorder.messages) == 13  # 3 handshake frames + 10 bad ones
    assert len(recorder.closes) == 1, "only the vendor close at the end"


async def test_a_new_field_fault_is_loud_while_another_fields_window_is_open(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The bucket is the field that failed, not the exception class (see ``_unreadable_field``)."""
    frames: list[Any] = [CONNECTED, AUTHENTICATED, subscription(CONTRACT)]
    frames += [[{**quote_frame(CONTRACT), "t": 1790707644}] for _ in range(5)]
    frames.append([{**quote_frame(CONTRACT), "bp": "not-a-price"}])
    frames.append([{**quote_frame(CONTRACT), "as": "not-a-size"}])
    frames.append([{k: v for k, v in quote_frame(CONTRACT).items() if k != "S"}])
    client, _, _, _ = build(frames, plan=option_plan(CONTRACT))
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()
    records = records_for(caplog, "stream_quote_unreadable")
    assert [(r.rule, r.occurrence) for r in records] == [
        ("t", "first"),
        ("bp", "first"),
        ("as", "first"),
        ("symbol", "first"),
        ("t", "aggregate"),  # the four repeats, reported when the session ends
    ]
    assert records[4].suppressed == 4
    assert "not-a-price" in records[1].getMessage(), "the new fault carries its sample"


async def test_a_bursts_tail_is_reported_within_an_interval_while_frames_flow(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A burst that stops is still counted on time, not at session end."""
    clock = Clock()
    bad = {**quote_frame(CONTRACT), "t": 1790707644}
    seen: list[int] = []

    def aggregates() -> None:
        seen.append(
            sum(
                1
                for r in records_for(caplog, "stream_quote_unreadable")
                if r.occurrence == "aggregate"
            )
        )

    frames: list[Any] = [CONNECTED, AUTHENTICATED, subscription(CONTRACT)]
    frames += [[bad] for _ in range(10)]
    for _ in range(7):  # good quotes every 10 s after the burst stops
        frames.append(lambda: clock.advance(10))
        frames.append([quote_frame(CONTRACT)])
        frames.append(aggregates)
    client, _, _, received = build(frames, plan=option_plan(CONTRACT), now=clock)
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()

    assert len(received) == 7
    # Nothing at 10..50 s; reported by the frame at 60 s -- one interval.
    assert seen == [0, 0, 0, 0, 0, 1, 1]
    records = records_for(caplog, "stream_quote_unreadable")
    assert [r.occurrence for r in records] == ["first", "aggregate"]
    assert records[1].suppressed == 9, "the whole tail, once, and not again at flush"


async def test_a_new_kind_of_undecodable_frame_is_loud_on_arrival(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Not-msgpack and non-finite are both ``WireFormatError``; not one bucket."""
    non_finite = quote_frame()
    non_finite["bs"] = float("nan")
    frames: list[Any] = [CONNECTED, AUTHENTICATED, subscription(CONTRACT)]
    frames += [RawFrame(UNDECODABLE) for _ in range(3)]
    frames.append([non_finite])
    client, _, _, _ = build(frames, plan=option_plan(CONTRACT))
    with caplog.at_level("WARNING"):
        with pytest.raises(SocketClosed):
            await client.run_session()
    records = records_for(caplog, "stream_frame_undecodable")
    assert [r.occurrence for r in records] == ["first", "first", "aggregate"]
    assert records[0].rule != records[1].rule
    assert records[2].rule == records[0].rule
    assert records[2].suppressed == 2


class _Hostile:
    """SYNTHETIC: every conversion raises -- a vendor value nobody expected."""

    def __str__(self) -> str:
        raise RecursionError("str")

    __repr__ = __str__

    def __int__(self) -> int:
        raise OverflowError("int")

    def __float__(self) -> float:
        raise MemoryError("float")


@pytest.mark.parametrize("field", ["S", "bp", "ap", "bs", "as", "t"])
async def test_the_fault_classifier_never_raises_on_a_hostile_value(field: str) -> None:
    """It runs inside ``_publish``'s except: a raise there would escape the
    session loop and kill the socket with no close recorded."""
    from corollary.data.providers.alpaca import AlpacaQuoteStream

    message = {"S": "SPY260930C00500000", "bp": 1, "ap": 1, "bs": 1, "as": 1, "t": "x", field: _Hostile()}
    assert AlpacaQuoteStream._unreadable_field(message) in {"symbol", "bp", "ap", "bs", "as", "t", "other"}


async def test_the_classifier_covers_every_field_the_quote_reader_reads() -> None:
    from corollary.data.providers.alpaca import AlpacaQuoteStream

    assert [f for f, _ in AlpacaQuoteStream._QUOTE_FIELD_READERS] == ["bp", "ap", "bs", "as", "t"]


@pytest.mark.parametrize(
    "code",
    [
        pytest.param(Decimal("1e999999999999"), id="memoryerror-before"),
        # Before the bound this hung in int(), on the loop the stream runs on.
        pytest.param(Decimal("1e99999999"), id="hung-before"),
    ],
)
async def test_an_error_code_too_large_for_an_int_is_an_unrecognised_code(
    code: Decimal, caplog: pytest.LogCaptureFixture
) -> None:
    """A code no int can hold is read as no known code (see ``_error_code``)."""
    client, socket, _, _ = build(
        [CONNECTED], plan=equity_plan("AAPL"), codec=JSON_CODEC, stream=Stream.EQUITY
    )
    with caplog.at_level("WARNING"):
        await client._handle(socket, {"T": "error", "code": code, "msg": "odd"})
        await client._handle(socket, {"T": "error", "code": "406", "msg": "odd"})
    vendor_errors = [r for r in caplog.records if getattr(r, "event", None) == "stream_vendor_error"]
    assert [getattr(r, "code", "absent") for r in vendor_errors] == [None, None]
