"""``FinnhubProvider.recommendations`` (Phase 3 step 9, U7), replayed. No live call.

Fixtures:

* ``p3_stock_recommendation_aapl`` -- **recorded** 2026-09-24: four monthly
  periods, newest first.
* ``p9_stock_recommendation_unordered`` / ``_all_zero`` / ``_403`` --
  **hand-built** from that recorded shape and from the recorded premium 403
  body (``p3_premium_etf_holdings``). Each file says so in ``hand_built``.

* ``p9_stock_recommendation_{brk_dot_b,goog,tsm,spy}_20261221`` and
  ``p9_stock_recommendation_no_coverage`` (ZZZZQ) -- **recorded** by U0 item 1
  on 2026-12-21. They answered its two questions: ``BRK.B`` is accepted with
  the dot, and no coverage is ``[]`` with a 200. They also showed that Finnhub
  labels some answers with the company's other share class (``BRK.B`` ->
  ``BRK.A``, ``GOOG`` -> ``GOOGL``); the owner accepted exactly those two on
  2026-12-22 (:data:`RECOMMENDATION_ECHO_ALIASES`).
"""

import json
from datetime import date

import httpx
import pytest

import corollary.data.providers.finnhub as finnhub_module
from corollary.data.consensus import ConsensusOutcome, RecommendationPeriod, latest_period
from corollary.data.providers.finnhub import (
    FINNHUB_TOKEN_HEADER,
    RECOMMENDATION_ECHO_ALIASES,
    RECOMMENDATION_PATH,
    ConsensusAccessDenied,
    ConsensusProviderError,
    Recommendations,
    finnhub_symbol,
)
from corollary.ratelimit import FINNHUB_HOST, HostRateLimiter
from tests.data.providers.test_finnhub_provider import (
    TEST_CREDENTIALS,
    ProviderFactory,
    RecordingTransport,
    _never_sleep,
    limiter,  # noqa: F401 - pytest fixture, used through make_provider
    make_provider,  # noqa: F401 - pytest fixture
)

PATH = "/api/v1/stock/recommendation"


def row(
    symbol: str = "AAPL",
    period: object = "2026-12-01",
    **counts: object,
) -> dict[str, object]:
    """SYNTHETIC: one period in the recorded shape, counts overridable."""
    out: dict[str, object] = {
        "symbol": symbol,
        "period": period,
        "strongBuy": 1,
        "buy": 2,
        "hold": 3,
        "sell": 4,
        "strongSell": 5,
    }
    out.update(counts)
    return out


def served(body: object, status: int = 200) -> tuple[int, str]:
    return status, json.dumps(body)


# --------------------------------------------------------------------------
# The recorded answer
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_recorded_aapl_answer_parses_to_typed_periods_newest_first(
    make_provider: ProviderFactory,
) -> None:
    provider, transport = make_provider(lambda request: "p3_stock_recommendation_aapl")
    got = await provider.recommendations("AAPL")

    assert isinstance(got, Recommendations)
    assert got.symbol == "AAPL"
    assert got.outcome is ConsensusOutcome.OK
    assert [p.period for p in got.periods] == [
        date(2026, 9, 1),
        date(2026, 8, 1),
        date(2026, 7, 1),
        date(2026, 6, 1),
    ]
    assert got.periods[0] == RecommendationPeriod(
        symbol="AAPL",
        period=date(2026, 9, 1),
        strong_buy=12,
        buy=22,
        hold=15,
        sell=3,
        strong_sell=1,
    )
    for p in got.periods:
        for count in (p.strong_buy, p.buy, p.hold, p.sell, p.strong_sell):
            assert type(count) is int

    (request,) = transport.requests
    assert request.method == "GET"
    assert request.url.path == PATH
    assert dict(request.url.params) == {"symbol": "AAPL"}
    assert request.headers[FINNHUB_TOKEN_HEADER] == TEST_CREDENTIALS.token
    assert TEST_CREDENTIALS.token not in str(request.url)


@pytest.mark.asyncio
async def test_periods_come_back_newest_first_whatever_the_response_order(
    make_provider: ProviderFactory,
) -> None:
    provider, _ = make_provider(lambda request: "p9_stock_recommendation_unordered")
    got = await provider.recommendations("AAPL")

    assert [p.period for p in got.periods] == [
        date(2026, 9, 1),
        date(2026, 8, 1),
        date(2026, 7, 1),
        date(2026, 6, 1),
    ]
    latest = latest_period(got.periods)
    assert latest is not None and latest.period == date(2026, 9, 1)


@pytest.mark.asyncio
async def test_an_all_zero_period_is_returned_not_dropped(
    make_provider: ProviderFactory,
) -> None:
    """S10: stored; the roll-up, not the provider, treats it as no coverage."""
    provider, _ = make_provider(lambda request: "p9_stock_recommendation_all_zero")
    got = await provider.recommendations("LIN")

    assert got.outcome is ConsensusOutcome.OK
    assert [p.period for p in got.periods] == [date(2026, 12, 1), date(2026, 11, 1)]
    assert got.periods[0].is_all_zero


@pytest.mark.asyncio
async def test_a_lower_case_symbol_is_asked_for_and_reported_upper_case(
    make_provider: ProviderFactory,
) -> None:
    provider, transport = make_provider(lambda request: "p3_stock_recommendation_aapl")
    got = await provider.recommendations(" aapl ")
    assert got.symbol == "AAPL"
    assert transport.symbols_requested() == ["AAPL"]


@pytest.mark.asyncio
async def test_a_blank_symbol_is_refused_before_any_request(
    make_provider: ProviderFactory,
) -> None:
    provider, transport = make_provider(lambda request: None)
    with pytest.raises(ValueError, match="symbol"):
        await provider.recommendations("  ")
    assert transport.requests == []


# --------------------------------------------------------------------------
# Refusals and failures -- the provider's one status path
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_json_403_is_access_denied_naming_the_plan(
    make_provider: ProviderFactory,
) -> None:
    provider, _ = make_provider(lambda request: "p9_stock_recommendation_403")
    with pytest.raises(ConsensusAccessDenied) as excinfo:
        await provider.recommendations("AAPL")
    message = str(excinfo.value)
    assert "403" in message
    assert "not on this plan" in message
    assert "You don't have access to this resource." in message
    assert isinstance(excinfo.value, ConsensusProviderError)
    # S9 logs a refusal "with the status": the code rides on the exception,
    # typed, so the job need not log the message (which quotes the body).
    assert excinfo.value.status == 403


@pytest.mark.asyncio
async def test_a_401_is_access_denied(make_provider: ProviderFactory) -> None:
    provider, _ = make_provider(lambda request: served({"error": "Invalid API key"}, 401))
    with pytest.raises(ConsensusAccessDenied, match="401") as excinfo:
        await provider.recommendations("AAPL")
    assert excinfo.value.status == 401


@pytest.mark.parametrize("status", [429, 500, 502])
@pytest.mark.asyncio
async def test_other_statuses_are_failures_not_refusals(
    make_provider: ProviderFactory, status: int
) -> None:
    provider, _ = make_provider(lambda request: served({"error": "x"}, status))
    with pytest.raises(ConsensusProviderError, match=str(status)) as excinfo:
        await provider.recommendations("AAPL")
    assert not isinstance(excinfo.value, ConsensusAccessDenied)
    assert excinfo.value.status == status


@pytest.mark.asyncio
async def test_a_transport_failure_is_a_failure_not_a_refusal(
    make_provider: ProviderFactory,
) -> None:
    def boom(request: httpx.Request) -> None:
        raise httpx.ConnectError("connection refused", request=request)

    provider, _ = make_provider(boom)  # type: ignore[arg-type]
    with pytest.raises(ConsensusProviderError) as excinfo:
        await provider.recommendations("AAPL")
    assert not isinstance(excinfo.value, ConsensusAccessDenied)
    assert excinfo.value.status is None  # no response, so no status


@pytest.mark.asyncio
async def test_an_error_body_echoing_the_key_is_redacted(
    make_provider: ProviderFactory,
) -> None:
    echo = {"error": f"bad header {TEST_CREDENTIALS.token}"}
    provider, _ = make_provider(lambda request: served(echo, 403))
    with pytest.raises(ConsensusAccessDenied) as excinfo:
        await provider.recommendations("AAPL")
    assert TEST_CREDENTIALS.token not in str(excinfo.value)


@pytest.mark.asyncio
async def test_requests_are_metered_against_the_finnhub_bucket() -> None:
    limiter = HostRateLimiter(clock=lambda: 0.0, sleep=_never_sleep)
    transport = RecordingTransport(lambda request: "p3_stock_recommendation_aapl")
    provider = finnhub_module.FinnhubProvider(
        credentials=TEST_CREDENTIALS,
        client=httpx.AsyncClient(transport=transport),
        limiter=limiter,
    )
    await provider.recommendations("AAPL")
    assert limiter.bucket_for(FINNHUB_HOST).available == pytest.approx(59.0)


# --------------------------------------------------------------------------
# Shapes nobody has recorded are failures, never an answer
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"data": []}, id="object-not-list"),
        pytest.param("nope", id="string"),
        pytest.param([row(), "not-an-object"], id="row-not-object"),
        pytest.param([{k: v for k, v in row().items() if k != "hold"}], id="missing-count"),
        pytest.param([row(strongBuy=1.5)], id="fractional-count"),
        pytest.param([row(buy=-1)], id="negative-count"),
        pytest.param([row(sell=True)], id="bool-count"),
        pytest.param([row(hold="3")], id="string-count"),
        pytest.param([row(period="2026-12")], id="period-not-a-date"),
        pytest.param([row(period="20261201")], id="period-compact-form"),
        pytest.param([row(period=None)], id="period-null"),
        pytest.param([row(symbol="MSFT")], id="another-symbols-row"),
        pytest.param([{k: v for k, v in row().items() if k != "symbol"}], id="no-symbol"),
        pytest.param([row(), row()], id="one-month-twice"),
    ],
)
@pytest.mark.asyncio
async def test_a_malformed_answer_fails_the_whole_symbol(
    make_provider: ProviderFactory, body: object
) -> None:
    """A failure is retried (Q12); a partial or guessed answer would be stored."""
    provider, _ = make_provider(lambda request: served(body))
    with pytest.raises(ConsensusProviderError) as excinfo:
        await provider.recommendations("AAPL")
    assert not isinstance(excinfo.value, ConsensusAccessDenied)


@pytest.mark.asyncio
async def test_a_body_that_is_not_json_is_a_failure(make_provider: ProviderFactory) -> None:
    provider, _ = make_provider(lambda request: (200, "<html>gateway</html>"))
    with pytest.raises(ConsensusProviderError):
        await provider.recommendations("AAPL")


@pytest.mark.parametrize(
    "body",
    [
        # Past Python's 4,300-digit int conversion limit: json raises a plain
        # ValueError, not a JSONDecodeError; decode_json converts both.
        pytest.param('[{"buy": ' + "9" * 5_000 + "}]", id="5000-digit-integer"),
        # Past the recursion limit: json raises RecursionError.
        pytest.param("[" * 100_000 + "]" * 100_000, id="nested-100000-deep"),
        # Every JSON float is parsed as a Decimal, and an exponent past
        # Decimal's range raises decimal.InvalidOperation: an ArithmeticError,
        # not a ValueError.
        pytest.param('[{"buy": 1e999999999999999999999}]', id="overflowing-exponent"),
    ],
)
@pytest.mark.asyncio
async def test_a_body_the_decoder_cannot_hold_is_a_failure_that_quotes_no_body(
    make_provider: ProviderFactory, body: str
) -> None:
    """PR #66 review: these escaped untyped. They are the vendor's bad body."""
    provider, _ = make_provider(lambda request: (200, body))
    with pytest.raises(ConsensusProviderError) as excinfo:
        await provider.recommendations("AAPL")
    assert not isinstance(excinfo.value, ConsensusAccessDenied)
    message = str(excinfo.value)
    assert body not in message
    assert "9" * 50 not in message
    assert "[" * 50 not in message
    assert "1e999999999999999999999" not in message
    # Like every other recommendations() error, it names the symbol it asked for.
    assert "for AAPL" in message


# --------------------------------------------------------------------------
# The class-share spelling: one constant
# --------------------------------------------------------------------------


def test_an_ordinary_symbol_is_sent_as_it_is() -> None:
    assert finnhub_symbol("AAPL") == "AAPL"


@pytest.mark.asyncio
async def test_the_class_share_separator_is_the_one_place_the_spelling_lives(
    make_provider: ProviderFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mechanism, independent of U0's answer: change the one constant and
    ``BRK.B`` goes out in that spelling, rows echoing it are accepted, and the
    result still carries the seed's ``BRK.B``."""
    monkeypatch.setattr(finnhub_module, "FINNHUB_CLASS_SHARE_SEPARATOR", "-")
    provider, transport = make_provider(lambda request: served([row(symbol="BRK-B")]))
    got = await provider.recommendations("BRK.B")

    assert transport.symbols_requested() == ["BRK-B"]
    assert got.symbol == "BRK.B"
    assert got.periods[0].symbol == "BRK.B"


@pytest.mark.asyncio
async def test_brk_b_is_sent_with_the_dot_and_its_brk_a_rows_are_accepted(
    make_provider: ProviderFactory,
) -> None:
    """U0 item 1, recorded: ``BRK.B`` goes out as it is spelled, and Finnhub's
    rows name ``BRK.A``. They are Berkshire's ratings, reported as ``BRK.B``."""
    provider, transport = make_provider(
        lambda request: "p9_stock_recommendation_brk_dot_b_20261221"
    )
    got = await provider.recommendations("BRK.B")

    assert transport.symbols_requested() == ["BRK.B"]
    assert got.outcome is ConsensusOutcome.OK
    assert got.symbol == "BRK.B"
    assert {item.symbol for item in got.periods} == {"BRK.B"}
    assert got.periods[0] == RecommendationPeriod("BRK.B", date(2026, 12, 1), 0, 1, 3, 3, 3)


@pytest.mark.asyncio
async def test_goog_is_answered_with_googl_rows_and_reported_as_goog(
    make_provider: ProviderFactory,
) -> None:
    """U0 item 1, recorded: Alphabet's class C is answered under class A.
    XLC holds both as two leaders, so each keeps its own weight (S11)."""
    provider, transport = make_provider(lambda request: "p9_stock_recommendation_goog_20261221")
    got = await provider.recommendations("GOOG")

    assert transport.symbols_requested() == ["GOOG"]
    assert got.outcome is ConsensusOutcome.OK
    assert {item.symbol for item in got.periods} == {"GOOG"}
    assert got.periods[0] == RecommendationPeriod("GOOG", date(2026, 12, 1), 20, 39, 9, 0, 0)


@pytest.mark.asyncio
async def test_an_echo_outside_the_two_aliases_still_fails_the_whole_symbol(
    make_provider: ProviderFactory,
) -> None:
    """U0 item 1, recorded: ``TSM`` is answered as ``2330.TW``, the Taiwan
    listing. Only the owner's two aliases are accepted; this one is not."""
    provider, _ = make_provider(lambda request: "p9_stock_recommendation_tsm_20261221")
    with pytest.raises(ConsensusProviderError) as excinfo:
        await provider.recommendations("TSM")
    assert not isinstance(excinfo.value, ConsensusAccessDenied)
    assert "2330.TW" in str(excinfo.value)


@pytest.mark.parametrize(
    ("asked", "echoed"),
    [
        # An alias runs one way: GOOGL is never answered as GOOG.
        pytest.param("GOOGL", "GOOG", id="googl-answered-as-goog"),
        pytest.param("BRK.A", "BRK.B", id="brk-a-answered-as-brk-b"),
        # An alias belongs to its own symbol only.
        pytest.param("BRK.B", "GOOGL", id="brk-b-answered-as-googl"),
        pytest.param("GOOG", "BRK.A", id="goog-answered-as-brk-a"),
    ],
)
@pytest.mark.asyncio
async def test_an_alias_is_accepted_only_for_the_symbol_it_belongs_to(
    make_provider: ProviderFactory, asked: str, echoed: str
) -> None:
    provider, _ = make_provider(lambda request: served([row(symbol=echoed)]))
    with pytest.raises(ConsensusProviderError):
        await provider.recommendations(asked)


@pytest.mark.asyncio
async def test_an_answer_mixing_the_symbol_and_its_alias_is_one_symbols_answer(
    make_provider: ProviderFactory,
) -> None:
    """SYNTHETIC: should Finnhub ever label some months one way and some the
    other, each is still a period of the symbol asked for."""
    body = [row(symbol="GOOGL", period="2026-12-01"), row(symbol="GOOG", period="2026-11-01")]
    provider, _ = make_provider(lambda request: served(body))
    got = await provider.recommendations("GOOG")
    assert [item.period for item in got.periods] == [date(2026, 12, 1), date(2026, 11, 1)]
    assert {item.symbol for item in got.periods} == {"GOOG"}


def test_the_aliases_are_exactly_the_two_the_owner_accepted() -> None:
    """Owner, 2026-12-22: a fixed table, never a rule that guesses. Widening
    it is a deliberate change with its own recorded answer."""
    assert dict(RECOMMENDATION_ECHO_ALIASES) == {"BRK.B": "BRK.A", "GOOG": "GOOGL"}


# --------------------------------------------------------------------------
# No coverage: one function
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "symbol"),
    [
        pytest.param("p9_stock_recommendation_no_coverage", "ZZZZQ", id="unknown-symbol"),
        pytest.param("p9_stock_recommendation_spy_20261221", "SPY", id="a-fund"),
    ],
)
@pytest.mark.asyncio
async def test_the_recorded_no_coverage_answer_is_typed_no_coverage(
    make_provider: ProviderFactory, fixture: str, symbol: str
) -> None:
    """U0 item 1, recorded: an unknown symbol and a fund both answer ``[]``."""
    provider, _ = make_provider(lambda request: fixture)
    got = await provider.recommendations(symbol)
    assert got.outcome is ConsensusOutcome.NO_COVERAGE
    assert got.periods == ()
    assert got.symbol == symbol


@pytest.mark.asyncio
async def test_whatever_is_no_coverage_comes_back_typed_with_no_periods(
    make_provider: ProviderFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mechanism, independent of U0's shape: whatever ``is_no_coverage``
    accepts becomes a typed ``NO_COVERAGE`` with no periods -- never an error,
    and never an ``OK`` with an empty list."""
    sentinel = {"no": "coverage"}
    monkeypatch.setattr(finnhub_module, "is_no_coverage", lambda payload: payload == sentinel)
    provider, _ = make_provider(lambda request: served(sentinel))
    got = await provider.recommendations("SPY")
    assert got == Recommendations(symbol="SPY", outcome=ConsensusOutcome.NO_COVERAGE, periods=())


def test_recommendations_holds_its_outcome_and_periods_consistent() -> None:
    period = RecommendationPeriod("AAPL", date(2026, 9, 1), 1, 0, 0, 0, 0)
    with pytest.raises(ValueError):
        Recommendations(symbol="AAPL", outcome=ConsensusOutcome.NO_COVERAGE, periods=(period,))
    with pytest.raises(ValueError):
        Recommendations(symbol="AAPL", outcome=ConsensusOutcome.OK, periods=())


def test_the_path_is_the_recorded_one() -> None:
    assert RECOMMENDATION_PATH == "/stock/recommendation"
