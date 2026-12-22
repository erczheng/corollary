"""A structurally malformed 200 surfaces as ``ProviderError``, never a bare one.

The U7 rules audit found the snapshot parsers indexing ``payload["t"]`` and
calling ``payload.items()`` on the body directly, so a 200 with a missing
field or a value of the wrong JSON type escaped as ``KeyError`` or
``AttributeError``. Every caller handles ``ProviderError`` -- the app maps it
to a 502, the Pulse card to its "could not be read" branch -- and nothing
handles the bare ones, so ``/api/markets/stocks`` answered 500.

Every body here is SYNTHETIC: nothing Alpaca has been recorded sending. Each is
the smallest change to a well-formed shape that breaks one structural
assumption. The last section pins that the recorded fixtures still parse to
exactly what they did.
"""

from __future__ import annotations

import json
import traceback
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import pytest

from corollary.data.providers.alpaca import AlpacaProvider
from corollary.data.providers.interface import ProviderError
from corollary.wire import as_datetime

from .conftest import TEST_CREDENTIALS, load_fixture, single

pytestmark = pytest.mark.asyncio

QUOTE = {"bp": 1, "ap": 2, "bs": 1, "as": 1, "t": "2026-09-10T15:00:00Z"}
TRADE = {"p": 1.5, "s": 10, "t": "2026-09-10T15:00:00Z"}
BAR = {"o": 1, "h": 2, "l": 1, "c": 2, "v": 10, "t": "2026-09-10T04:00:00Z"}


def _without(record: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in record.items() if k != key}


def _body(payload: Any) -> tuple[int, str]:
    return (200, json.dumps(payload))


Call = Callable[[AlpacaProvider], Awaitable[Any]]


async def _raises(make_provider: Any, payload: Any, call: Call) -> str:
    """Serve ``payload`` as a 200 to every request; the call must raise ProviderError."""
    provider, _ = make_provider(lambda _request: _body(payload))
    with pytest.raises(ProviderError) as caught:
        await call(provider)
    message = str(caught.value)
    assert TEST_CREDENTIALS.secret_key not in message
    assert TEST_CREDENTIALS.key_id not in message
    return message


# --------------------------------------------------------------------------
# stock_snapshots, and the _quote / _trade / _bar it reads through
# --------------------------------------------------------------------------


def _snapshots(provider: AlpacaProvider) -> Awaitable[Any]:
    return provider.stock_snapshots(["XLK"])


SNAPSHOT_CASES: list[tuple[str, Any, str]] = [
    # (id, body, a word the message must carry to say *what* was malformed)
    ("top level is an array", [], "/v2/stocks/snapshots"),
    ("top level is a number", 5, "/v2/stocks/snapshots"),
    ("quote missing t", {"XLK": {"latestQuote": _without(QUOTE, "t")}}, "'t'"),
    ("trade missing t", {"XLK": {"latestTrade": _without(TRADE, "t")}}, "'t'"),
    ("minute bar missing t", {"XLK": {"minuteBar": _without(BAR, "t")}}, "'t'"),
    ("daily bar missing t", {"XLK": {"dailyBar": _without(BAR, "t")}}, "'t'"),
    ("previous bar missing t", {"XLK": {"prevDailyBar": _without(BAR, "t")}}, "'t'"),
    ("quote is a string", {"XLK": {"latestQuote": "stale"}}, "quote"),
    ("quote is an array", {"XLK": {"latestQuote": [QUOTE]}}, "quote"),
    ("trade is a number", {"XLK": {"latestTrade": 7}}, "trade"),
    ("bar is an array", {"XLK": {"dailyBar": [BAR]}}, "bar"),
    ("bid is an array", {"XLK": {"latestQuote": {**QUOTE, "bp": [1]}}}, "array"),
    ("bid is a boolean", {"XLK": {"latestQuote": {**QUOTE, "bp": True}}}, "boolean"),
    ("bid size is an object", {"XLK": {"latestQuote": {**QUOTE, "bs": {}}}}, "object"),
    ("timestamp is a number", {"XLK": {"latestQuote": {**QUOTE, "t": 1}}}, "timestamp"),
    ("close is an object", {"XLK": {"dailyBar": {**BAR, "c": {"v": 1}}}}, "object"),
]


@pytest.mark.parametrize(
    ("label", "payload", "names"), SNAPSHOT_CASES, ids=[c[0] for c in SNAPSHOT_CASES]
)
async def test_a_malformed_stock_snapshot_raises_a_provider_error(
    make_provider: Any, label: str, payload: Any, names: str
) -> None:
    message = await _raises(make_provider, payload, _snapshots)
    assert names in message, message


async def test_the_missing_field_message_names_the_symbol_and_the_record(
    make_provider: Any,
) -> None:
    message = await _raises(
        make_provider, {"XLK": {"latestTrade": _without(TRADE, "t")}}, _snapshots
    )
    assert "XLK" in message
    assert "trade" in message


async def test_the_message_is_bounded_however_long_the_symbol_key(
    make_provider: Any,
) -> None:
    """The symbol is a vendor map key -- the one vendor string quoted."""
    key = "X" * 5000
    message = await _raises(
        make_provider, {key: {"latestQuote": _without(QUOTE, "t")}}, _snapshots
    )
    assert len(message) < 1000


# --------------------------------------------------------------------------
# The other parse paths that walked vendor JSON the same way
# --------------------------------------------------------------------------

OTHER_CASES: list[tuple[str, Any, Call]] = [
    ("stock quotes: top level array", [], lambda p: p.latest_stock_quotes(["XLK"])),
    ("stock quotes: quotes is an array", {"quotes": [QUOTE]},
     lambda p: p.latest_stock_quotes(["XLK"])),
    ("stock quotes: quote missing t", {"quotes": {"XLK": _without(QUOTE, "t")}},
     lambda p: p.latest_stock_quotes(["XLK"])),
    ("option quotes: top level array", [], lambda p: p.latest_option_quotes(["X"])),
    ("option quotes: quotes is a string", {"quotes": "none"},
     lambda p: p.latest_option_quotes(["X"])),
    ("chain: page is an array", [], lambda p: p.option_snapshots("NVDA")),
    ("chain: snapshots is an array", {"snapshots": [1], "next_page_token": None},
     lambda p: p.option_snapshots("NVDA")),
    ("chain: contract quote missing t",
     {"snapshots": {"NVDA261218C00100000": {"latestQuote": _without(QUOTE, "t")}},
      "next_page_token": None},
     lambda p: p.option_snapshots("NVDA")),
    ("stock bars: page is an array", [], lambda p: p.stock_bars(["XLK"])),
    ("stock bars: bars is an array", {"bars": [BAR], "next_page_token": None},
     lambda p: p.stock_bars(["XLK"])),
    ("stock bars: bars is an array, with a limit", {"bars": [BAR], "next_page_token": None},
     lambda p: p.stock_bars(["XLK"], limit=10)),
    ("stock bars: rows are an object", {"bars": {"XLK": BAR}, "next_page_token": None},
     lambda p: p.stock_bars(["XLK"])),
    ("stock bars: rows are a number", {"bars": {"XLK": 5}, "next_page_token": None},
     lambda p: p.stock_bars(["XLK"], limit=10)),
    ("stock bars: row missing t", {"bars": {"XLK": [_without(BAR, "t")]},
                                   "next_page_token": None},
     lambda p: p.stock_bars(["XLK"])),
    ("option bars: row is a string", {"bars": {"X": ["bar"]}, "next_page_token": None},
     lambda p: p.option_bars(["X"])),
    ("contracts: page is an array", [], lambda p: p.option_contracts("NVDA")),
    ("contracts: list is an object", {"option_contracts": {"a": 1}, "next_page_token": None},
     lambda p: p.option_contracts("NVDA")),
]


@pytest.mark.parametrize(
    ("label", "payload", "call"), OTHER_CASES, ids=[c[0] for c in OTHER_CASES]
)
async def test_every_other_market_data_parse_path_raises_a_provider_error(
    make_provider: Any, label: str, payload: Any, call: Call
) -> None:
    await _raises(make_provider, payload, call)


def _nvda_contract() -> dict[str, Any]:
    row: dict[str, Any] = dict(
        load_fixture("option_contracts_nvda")["body"]["option_contracts"][0]
    )
    # Decimals back to JSON text exactly, so the served body is the recorded one.
    return json.loads(json.dumps(row, default=str))


CONTRACT_CASES: list[tuple[str, Any, str]] = [
    ("row is a string", "a row", "contract"),
    ("missing symbol", "symbol", "'symbol'"),
    ("missing underlying", "underlying_symbol", "'underlying_symbol'"),
    ("missing expiration", "expiration_date", "'expiration_date'"),
    ("missing strike", "strike_price", "'strike_price'"),
    ("missing multiplier", "multiplier", "'multiplier'"),
    ("missing size", "size", "'size'"),
    ("missing type", "type", "'type'"),
    ("unknown type", {"type": "straddle"}, "type"),
    ("deliverable is a string", {"deliverables": ["x"]}, "deliverable"),
]


@pytest.mark.parametrize(
    ("label", "change", "names"), CONTRACT_CASES, ids=[c[0] for c in CONTRACT_CASES]
)
async def test_a_malformed_contract_row_raises_a_provider_error(
    make_provider: Any, label: str, change: Any, names: str
) -> None:
    row: Any
    if label == "row is a string":
        row = change
    elif isinstance(change, str):
        row = _without(_nvda_contract(), change)
    else:
        row = {**_nvda_contract(), **change}
    message = await _raises(
        make_provider,
        {"option_contracts": [row], "next_page_token": None},
        lambda p: p.option_contracts("NVDA"),
    )
    assert names in message, message


# --------------------------------------------------------------------------
# A string in a number's place that does not read as one
# --------------------------------------------------------------------------
#
# The second U7 audit: ``wire.as_int`` reads a string with a bare ``int()``,
# whose ``ValueError`` ``translating`` does not catch, so ``"1.5"`` in a size
# escaped as a 500. ``wire.as_decimal`` already raised a translated error for
# ``"abc"``, but its message quoted the vendor's string verbatim and unbounded.
# Both now say what was wrong in our words and quote nothing -- not in the
# message, and not in a chained exception a logged traceback would print.


def _contract_with(**fields: Any) -> dict[str, Any]:
    return {**_nvda_contract(), **fields}


def _contracts_body(row: dict[str, Any]) -> Any:
    return {"option_contracts": [row], "next_page_token": None}


def _contracts(provider: AlpacaProvider) -> Awaitable[Any]:
    return provider.option_contracts("NVDA")


UNREADABLE_CASES: list[tuple[str, str, Any, Call]] = [
    # (id, the vendor value, body, call)
    *[
        (f"bid size {value!r}", value,
         {"XLK": {"latestQuote": {**QUOTE, "bs": value}}}, _snapshots)
        for value in ("abc", "1.5", "1e3")
    ],
    ("ask size", "zzq", {"XLK": {"latestQuote": {**QUOTE, "as": "zzq"}}}, _snapshots),
    ("trade size", "zzq", {"XLK": {"latestTrade": {**TRADE, "s": "zzq"}}}, _snapshots),
    ("bar volume", "zzq", {"XLK": {"dailyBar": {**BAR, "v": "zzq"}}}, _snapshots),
    ("bar trade count", "zzq", {"XLK": {"dailyBar": {**BAR, "n": "zzq"}}}, _snapshots),
    ("open interest", "zzq", _contracts_body(_contract_with(open_interest="zzq")),
     _contracts),
    ("a size of 5000 digits", "9" * 5000,
     {"XLK": {"latestQuote": {**QUOTE, "bs": "9" * 5000}}}, _snapshots),
    ("bid price", "zzq", {"XLK": {"latestQuote": {**QUOTE, "bp": "zzq"}}}, _snapshots),
    ("bid price 'NaN'", "NaN", {"XLK": {"latestQuote": {**QUOTE, "bp": "NaN"}}},
     _snapshots),
    ("trade price", "zzq", {"XLK": {"latestTrade": {**TRADE, "p": "zzq"}}}, _snapshots),
    ("bar close", "zzq", {"XLK": {"dailyBar": {**BAR, "c": "zzq"}}}, _snapshots),
    ("strike", "zzq", _contracts_body(_contract_with(strike_price="zzq")), _contracts),
    ("close price", "zzq", _contracts_body(_contract_with(close_price="zzq")),
     _contracts),
    ("a price of 5000 letters", "q" * 5000,
     {"XLK": {"latestQuote": {**QUOTE, "ap": "q" * 5000}}}, _snapshots),
]


@pytest.mark.parametrize(
    ("label", "value", "payload", "call"),
    UNREADABLE_CASES,
    ids=[c[0] for c in UNREADABLE_CASES],
)
async def test_a_string_that_is_not_a_number_raises_a_provider_error_quoting_nothing(
    make_provider: Any, label: str, value: str, payload: Any, call: Call
) -> None:
    provider, _ = make_provider(lambda _request: _body(payload))
    with pytest.raises(ProviderError) as caught:
        await call(provider)
    message = str(caught.value)
    assert "malformed response" in message, message
    assert value not in message, message
    assert len(message) < 1000
    rendered = "".join(traceback.format_exception(caught.value))
    assert value not in rendered


# --------------------------------------------------------------------------
# Well-formed bodies parse exactly as before
# --------------------------------------------------------------------------


def _exact(raw: Any) -> Decimal | None:
    return None if raw is None else Decimal(str(raw))


async def test_the_recorded_snapshots_still_parse_field_for_field(
    make_provider: Any,
) -> None:
    body = load_fixture("stock_snapshots")["body"]
    provider, _ = make_provider(single("stock_snapshots"))
    parsed = await provider.stock_snapshots(list(body))

    assert set(parsed) == set(body)
    for symbol, raw in body.items():
        snapshot = parsed[symbol]
        quote, trade = snapshot.latest_quote, snapshot.latest_trade
        assert quote is not None and trade is not None
        assert quote.bid == _exact(raw["latestQuote"]["bp"])
        assert quote.ask == _exact(raw["latestQuote"]["ap"])
        assert quote.bid_size == raw["latestQuote"]["bs"]
        assert quote.ask_size == raw["latestQuote"]["as"]
        assert quote.at == as_datetime(raw["latestQuote"]["t"])
        assert trade.price == _exact(raw["latestTrade"]["p"])
        assert trade.size == raw["latestTrade"]["s"]
        assert trade.at == as_datetime(raw["latestTrade"]["t"])
        for name, key in (
            ("minute_bar", "minuteBar"),
            ("daily_bar", "dailyBar"),
            ("previous_daily_bar", "prevDailyBar"),
        ):
            bar, row = getattr(snapshot, name), raw[key]
            assert bar is not None
            assert bar.at == as_datetime(row["t"])
            assert (bar.open, bar.high, bar.low, bar.close) == tuple(
                _exact(row[k]) for k in ("o", "h", "l", "c")
            )
            assert bar.volume == row["v"]
            assert bar.vwap == _exact(row.get("vw"))
            for value in (bar.open, bar.high, bar.low, bar.close):
                assert isinstance(value, Decimal)


async def test_an_empty_record_is_still_absent_not_malformed(make_provider: Any) -> None:
    """``{}``, ``null`` and ``[]`` were read as "no record" before; still are."""
    provider, _ = make_provider(
        lambda _r: _body(
            {"XLK": {"latestQuote": {}, "latestTrade": None, "dailyBar": []}}
        )
    )
    snapshot = (await provider.stock_snapshots(["XLK"]))["XLK"]
    assert snapshot.latest_quote is None
    assert snapshot.latest_trade is None
    assert snapshot.daily_bar is None
    assert snapshot.minute_bar is None


async def test_the_recorded_empty_bodies_still_parse_to_nothing(make_provider: Any) -> None:
    provider, _ = make_provider(single("stock_snapshot_empty"))
    assert await provider.stock_snapshots(["XLK"]) == {}
    provider, _ = make_provider(single("option_chain_end"))
    assert await provider.option_snapshots("NVDA") == {}
    provider, _ = make_provider(single("option_contracts_end"))
    assert await provider.option_contracts("NVDA") == []


async def test_a_float_still_reaches_the_decimal_boundary_as_a_type_error() -> None:
    """The container/boolean guard must not swallow the float tripwire."""
    from corollary.data.providers.alpaca import _as_decimal, _as_int

    with pytest.raises(TypeError, match="float"):
        _as_decimal(4.019)
    with pytest.raises(TypeError):
        _as_int(4.5)



async def test_the_vendor_text_survives_only_for_the_stream_log() -> None:
    """The quote stream's WARNING still shows what arrived; the message does not.

    ``test_a_new_field_fault_is_loud_while_another_fields_window_is_open`` in
    ``test_alpaca_stream.py`` pins the stream end of this.
    """
    from corollary.data.providers.alpaca import _as_decimal, _as_int

    for coerce, value in ((_as_decimal, "not-a-price"), (_as_int, "not-a-size")):
        with pytest.raises(ProviderError) as caught:
            coerce(value)
        assert value not in str(caught.value)
        assert value in getattr(caught.value, "vendor_text")


@pytest.mark.parametrize("value", ["1e5000", Decimal("1e-5000")])
async def test_a_number_past_the_exponent_bound_is_not_called_unreadable(
    value: object,
) -> None:
    """A bound refusal names the bound, and never says "not a finite number"."""
    from corollary.data.providers.alpaca import _as_decimal
    from corollary.wire import MAX_ADJUSTED_EXPONENT

    with pytest.raises(ProviderError) as caught:
        _as_decimal(value)
    message = str(caught.value)
    assert f"{MAX_ADJUSTED_EXPONENT:,}" in message
    assert "not a finite number" not in message
    assert "5000" not in message
    # Nothing of the vendor's is kept: the message already names the bound, and
    # a second copy is what printed it twice in the stream's WARNING.
    assert getattr(caught.value, "vendor_text") is None
    logged = caught.value.log_text()  # type: ignore[attr-defined]
    assert logged.count(f"{MAX_ADJUSTED_EXPONENT:,}") == 1
    assert "5000" not in logged


async def test_the_stream_log_text_carries_the_vendor_text_once() -> None:
    """A real non-number keeps its wording, and its bounded sample, in the log."""
    from corollary.data.providers.alpaca import _as_decimal

    with pytest.raises(ProviderError) as caught:
        _as_decimal("not-a-price")
    logged = caught.value.log_text()  # type: ignore[attr-defined]
    assert logged.startswith(str(caught.value))
    assert "not a finite number" in logged
    assert logged.count("not-a-price") == 1


async def test_a_string_that_is_not_a_number_keeps_its_wording() -> None:
    from corollary.data.providers.alpaca import _as_decimal

    with pytest.raises(ProviderError, match="not a finite number"):
        _as_decimal("not-a-price")
