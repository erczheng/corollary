"""Step 8, U7: ``GET /api/news/composite`` and ``GET /api/markets/pulse``.

Spec ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``,
*Design -> API* and *Testing -> U7*, decisions C8-C11, C14 and C15.

Both routes read a seeded store through U3's loader and U2's derivation; the
store is written here through :func:`upsert_values`, the one write path, so
the rows these tests read are rows the jobs could have written. One clock
(:data:`NOW`) drives both routes: News through ``request_now`` and Pulse
through :class:`MarketCaches`, which is what "one store, one clock" means in
the agreement test.

The sector snapshot is the **recorded** U0 response for the eleven funds,
served by the real ``AlpacaProvider`` over a mock transport -- no hand-typed
price.
"""

import asyncio
import json
import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from corollary.api.app import create_app, no_socket_supervisor
from corollary.api.deps import AccountMode, ServiceRegistry
from corollary.api.routes import markets as markets_routes
from corollary.api.routes.markets import SECTOR_SNAPSHOT_TTL, MarketCaches, _top_sector
from corollary.api.routes.news import request_now
from corollary.calendars import nyse_sessions_between
from corollary.data.macro.components import RAW_QUANTUM, ComponentKey
from corollary.data.macro.composite import ComponentRow, load_start, expected_as_of
from corollary.data.macro.store import newest_dates, upsert_values
from corollary.data.providers.alpaca import (
    AlpacaProvider,
    CredentialsError,
    FeedConfig,
    FeedConfigError,
)
from corollary.data.seeds import SPDR_FUNDS, SPDR_SECTORS
from corollary.db.models import FredObservationRecord
from corollary.ratelimit import HostRateLimiter

from .conftest import (
    BASIC_FEEDS,
    TEST_CREDENTIALS,
    RecordedBroker,
    RecordingTransport,
    Route,
    Served,
    _never_sleep,
)

#: Tuesday 2026-11-24, 18:00 ET: the 16:00 close + 60 minutes has passed, so
#: the expected as-of session (C14) is the 24th itself.
NOW = datetime(2026, 11, 24, 23, 0, tzinfo=timezone.utc)
EXPECTED = date(2026, 11, 24)
COMPUTED_AT = datetime(2026, 11, 24, 22, 30, tzinfo=timezone.utc)
SEED_DAY = date(2026, 9, 30)
SECTOR_FIXTURE = "p8_stock_snapshots_sectors_20261129_2306"

ALL = tuple(ComponentKey)


# --------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------


def _sessions_ending(end: date, count: int) -> tuple[date, ...]:
    return nyse_sessions_between(end - timedelta(days=2 * count + 30), end)[-count:]


def _value(component: ComponentKey, index: int) -> Decimal:
    """Deterministic, varying, and at RAW_QUANTUM -- the store refuses anything else."""
    offset = ALL.index(component) * 3
    return (Decimal((index * 7 + offset) % 23) / Decimal(100)).quantize(RAW_QUANTUM)


def _rows(
    component: ComponentKey, sessions: Sequence[date], *, at: datetime = COMPUTED_AT
) -> list[ComponentRow]:
    universe = (
        SEED_DAY if component in (ComponentKey.STRENGTH, ComponentKey.BREADTH) else None
    )
    source = {
        ComponentKey.VOLATILITY: "fred:VIXCLS",
        ComponentKey.JUNK_BOND: "fred:BAMLH0A0HYM2",
        ComponentKey.PUT_CALL: "alpaca_option_snapshot:indicative",
        ComponentKey.SAFE_HAVEN: "alpaca_daily_all:sip",
    }.get(component, "alpaca_daily:sip")
    members = 500 if universe is not None else None
    return [
        ComponentRow(
            component=component,
            session=day,
            raw_value=_value(component, i),
            source=source,
            members=members,
            universe_as_of=universe,
            computed_at=at,
        )
        for i, day in enumerate(sessions)
    ]


def _seed(engine: Engine, rows: Sequence[ComponentRow]) -> None:
    with Session(engine) as session:
        upsert_values(session, rows, newest_stored=newest_dates(session))
        session.commit()


def _seed_history(
    engine: Engine,
    *,
    end: date = EXPECTED,
    count: int = 260,
    overrides: dict[ComponentKey, date] | None = None,
) -> None:
    """``count`` sessions of every component ending ``end`` (or its override)."""
    rows: list[ComponentRow] = []
    for component in ALL:
        last = (overrides or {}).get(component, end)
        rows.extend(_rows(component, _sessions_ending(last, count)))
    _seed(engine, rows)


def _seed_vix(engine: Engine, observations: Sequence[tuple[date, str | None]]) -> None:
    with Session(engine) as session:
        for day, value in observations:
            session.add(
                FredObservationRecord(
                    series_id="VIXCLS",
                    date=day,
                    value=None if value is None else Decimal(value),
                    fetched_at=COMPUTED_AT,
                )
            )
        session.commit()


# --------------------------------------------------------------------------
# Apps
# --------------------------------------------------------------------------


def _sector_route(served: Served = SECTOR_FIXTURE) -> Route:
    def choose(request: httpx.Request) -> Served:
        if request.url.path == "/v2/stocks/snapshots":
            return served
        return None

    return choose


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def make_app(
    paper_broker: RecordedBroker, db_engine: Engine
) -> Iterator[Callable[..., tuple[TestClient, RecordingTransport, Clock]]]:
    stack = ExitStack()

    def build(
        route: Route | None = None,
        *,
        provider_missing: bool = False,
        provider_raises: Exception | None = None,
    ) -> tuple[TestClient, RecordingTransport, Clock]:
        transport = RecordingTransport(route if route is not None else _sector_route())
        clock = Clock(NOW)
        built = AlpacaProvider(
            credentials=TEST_CREDENTIALS,
            feeds=BASIC_FEEDS,
            client=httpx.AsyncClient(transport=transport),
            limiter=HostRateLimiter(
                requests_per_minute=10_000, clock=lambda: 0.0, sleep=_never_sleep
            ),
            now=clock,
        )

        def provider() -> AlpacaProvider:
            if provider_missing:
                # The shipped no-keys path: ``AlpacaProvider.from_env`` raises this.
                raise CredentialsError(
                    "ALPACA_PAPER_API_KEY and ALPACA_PAPER_SECRET_KEY are not set"
                )
            if provider_raises is not None:
                raise provider_raises
            return built

        registry = ServiceRegistry(
            brokers={AccountMode.PAPER: lambda: paper_broker},
            provider=provider,
            # The provider's own source: the registry refuses a split pair.
            rates=built.rates,
            missing_live_credentials=("ALPACA_LIVE_API_KEY", "ALPACA_LIVE_SECRET_KEY"),
        )
        app = create_app(registry=registry, db_engine=db_engine, streams=no_socket_supervisor)
        app.state.market_caches = MarketCaches(now=clock)
        app.dependency_overrides[request_now] = clock
        return stack.enter_context(TestClient(app)), transport, clock

    yield build
    stack.close()


def _news(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/news/composite")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _pulse(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/markets/pulse")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _components(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["key"]: row for row in body["components"]}


# --------------------------------------------------------------------------
# GET /api/news/composite
# --------------------------------------------------------------------------


def test_populated_store_serves_a_composite_and_seven_rows(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_history(db_engine)
    client, _, _ = make_app()

    body = _news(client)

    assert body["asOf"] == "2026-11-24"
    assert body["expectedAsOf"] == "2026-11-24"
    assert body["stale"] is False
    assert body["provisional"] is False
    assert body["provisionalNote"] is None
    assert isinstance(body["composite"], int)
    assert 0 <= body["composite"] <= 100
    assert body["componentsAveraged"] == 7
    assert body["componentsTotal"] == 7
    assert body["unavailableReason"] is None
    assert body["computedAt"] is not None
    assert body["previous"]["asOf"] == "2026-11-23"
    assert body["previous"]["componentsAveraged"] == 7
    # Same set both days: the change is printed and no note replaces it (C9).
    assert body["change"] == body["composite"] - body["previous"]["composite"]
    assert body["changeNote"] is None

    rows = body["components"]
    assert [row["key"] for row in rows] == [key.value for key in ComponentKey]
    for row in rows:
        assert row["excludedReason"] is None
        assert isinstance(row["score"], int)
        assert row["formingNeeds"] == 60
        assert row["forming"] is False
        assert row["lagSessions"] == 0
        assert row["valueDate"] == "2026-11-24"
        assert row["observations"] == 252
        assert row["proxyOf"] and row["proxy"] and row["name"]
        # C2: the description says what the row is a proxy of.
        assert row["proxyOf"] in row["description"]
        assert row["rawLabel"]
        assert row["source"]
    by_key = _components(body)
    assert by_key["momentum"]["orientation"] == "greed_up"
    assert by_key["volatility"]["orientation"] == "fear_up"
    assert by_key["volatility"]["source"] == "fred:VIXCLS"
    assert by_key["strength"]["members"] == 500
    assert by_key["strength"]["universeAsOf"] == SEED_DAY.isoformat()
    assert by_key["momentum"]["members"] is None
    # The raw value is the stored one, exactly (C15: the latest value, for display).
    assert Decimal(str(by_key["junk_bond"]["rawValue"])) == _value(
        ComponentKey.JUNK_BOND, 259
    )


def test_the_composite_is_the_mean_of_the_served_scores(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    """C7: the headline is the rounded mean of the integer scores beside it."""
    _seed_history(db_engine)
    client, _, _ = make_app()

    body = _news(client)
    scores = [row["score"] for row in body["components"] if row["score"] is not None]

    mean = Decimal(sum(scores)) / Decimal(len(scores))
    assert body["composite"] == int(mean.quantize(Decimal(1), rounding="ROUND_HALF_UP"))


def test_a_forming_store_serves_no_composite_and_says_why(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_history(db_engine, count=30)
    client, _, _ = make_app()

    body = _news(client)

    assert body["asOf"] == "2026-11-24"
    assert body["composite"] is None
    assert body["componentsAveraged"] == 0
    assert body["componentsTotal"] == 7
    assert body["unavailableCode"] == "no_usable_components"
    assert "forming" in body["unavailableReason"]
    assert body["change"] is None
    assert len(body["components"]) == 7
    for row in body["components"]:
        assert row["forming"] is True
        assert row["excludedReason"] == "forming"
        assert row["observations"] == 30
        assert row["score"] is None
        assert row["z"] is None
        assert row["excludedDetail"]
        # The raw value still serves: the row is forming, not empty.
        assert row["rawValue"] is not None


def test_a_stale_store_names_the_session_it_is_as_of_and_the_one_expected(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    """C14: stale comes from the rows and the calendar, never the scheduler."""
    _seed_history(db_engine, end=date(2026, 11, 18))
    client, _, _ = make_app()

    body = _news(client)

    assert body["stale"] is True
    assert body["asOf"] == "2026-11-18"
    assert body["expectedAsOf"] == "2026-11-24"
    assert body["composite"] is not None


def test_one_component_more_than_a_session_behind_is_excluded_as_stale(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_history(db_engine, overrides={ComponentKey.JUNK_BOND: date(2026, 11, 19)})
    client, _, _ = make_app()

    body = _news(client)
    junk = _components(body)["junk_bond"]

    assert body["stale"] is False
    assert body["componentsAveraged"] == 6
    assert junk["excludedReason"] == "stale"
    # A stale component reports its actual lag.
    assert junk["lagSessions"] == 3
    assert junk["valueDate"] == "2026-11-19"
    assert junk["score"] is None


def test_a_one_session_lag_is_provisional_and_named(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    """C8 (Q28 b): included, lag 1, and the note names the component and its date."""
    _seed_history(db_engine, overrides={ComponentKey.PUT_CALL: date(2026, 11, 23)})
    client, _, _ = make_app()

    body = _news(client)
    put_call = _components(body)["put_call"]

    assert body["provisional"] is True
    assert "put_call" in body["provisionalNote"]
    assert "2026-11-23" in body["provisionalNote"]
    assert body["componentsAveraged"] == 7
    assert put_call["lagSessions"] == 1
    assert put_call["excludedReason"] is None


def test_an_empty_store_still_serves_seven_rows(
    make_app: Callable[..., Any],
) -> None:
    """Rule 8: never a refusal for missing data, and never fewer than seven rows."""
    client, _, _ = make_app()

    body = _news(client)

    assert body["asOf"] is None
    assert body["expectedAsOf"] == "2026-11-24"
    assert body["stale"] is False
    assert body["composite"] is None
    assert body["componentsAveraged"] == 0
    assert body["componentsTotal"] == 7
    assert body["unavailableCode"] == "no_rows"
    assert body["unavailableReason"]
    assert body["previous"] is None
    assert body["change"] is None
    assert body["computedAt"] is None
    rows = body["components"]
    assert [row["key"] for row in rows] == [key.value for key in ComponentKey]
    for row in rows:
        assert row["excludedReason"] == "no_value"
        assert row["rawValue"] is None
        assert row["rawLabel"] is None
        assert row["valueDate"] is None
        assert row["observations"] == 0
        assert row["score"] is None
        assert row["proxyOf"] in row["description"]


def test_a_stale_d_beyond_the_first_load_is_reloaded_once(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    """U2's contract: on IncompleteLoad the route reloads from ``needed_from``.

    Every Alpaca row stops ten sessions before the expected session, so *D*'s
    windows start before ``load_start(expected_as_of(now))``; the history
    reaches back far enough that a short first load would shorten them.
    """
    end = _sessions_ending(EXPECTED, 11)[0]
    assert load_start(end) < load_start(expected_as_of(NOW))
    _seed_history(db_engine, end=end, count=300)
    client, _, _ = make_app()

    body = _news(client)

    assert body["asOf"] == end.isoformat()
    assert body["stale"] is True
    # Full windows: 252 observations each, not a window cut short by the load.
    assert {row["observations"] for row in body["components"]} == {252}


# --------------------------------------------------------------------------
# GET /api/markets/pulse
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "seed",
    ["populated", "forming", "stale", "empty", "provisional"],
)
def test_news_and_pulse_agree(
    make_app: Callable[..., Any], db_engine: Engine, seed: str
) -> None:
    """C10: one store, one clock -- Pulse's summary equals News's head."""
    if seed == "populated":
        _seed_history(db_engine)
    elif seed == "forming":
        _seed_history(db_engine, count=30)
    elif seed == "stale":
        _seed_history(db_engine, end=date(2026, 11, 18))
    elif seed == "provisional":
        _seed_history(db_engine, overrides={ComponentKey.PUT_CALL: date(2026, 11, 23)})
    client, _, _ = make_app()

    news = _news(client)
    pulse = _pulse(client)["composite"]

    assert set(pulse) == {"asOf", "composite", "componentsAveraged", "componentsTotal"}
    for field in pulse:
        assert pulse[field] == news[field], field


def test_vix_is_the_newest_close_and_a_missing_observation_is_skipped(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    """C11: change against the observation before it; FRED's "." is not a close."""
    _seed_vix(
        db_engine,
        [
            (date(2026, 11, 19), "15.25"),
            (date(2026, 11, 20), "15.10"),
            (date(2026, 11, 23), "16.35"),
            # FRED's "." for the 24th: stored NULL, and skipped.
            (date(2026, 11, 24), None),
        ],
    )
    client, _, _ = make_app()

    vix = _pulse(client)["vix"]

    assert vix["date"] == "2026-11-23"
    assert Decimal(str(vix["close"])) == Decimal("16.35")
    assert Decimal(str(vix["previousClose"])) == Decimal("15.10")
    assert Decimal(str(vix["change"])) == Decimal("1.25")
    assert vix["intraday"] is False
    assert vix["source"] == "last close, FRED (CBOE)"


def test_vix_skips_a_missing_observation_between_two_closes(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_vix(
        db_engine,
        [
            (date(2026, 11, 20), "15.10"),
            (date(2026, 11, 23), None),
            (date(2026, 11, 24), "14.60"),
        ],
    )
    client, _, _ = make_app()

    vix = _pulse(client)["vix"]

    assert vix["date"] == "2026-11-24"
    assert Decimal(str(vix["previousClose"])) == Decimal("15.10")
    assert Decimal(str(vix["change"])) == Decimal("-0.50")


def test_vix_with_one_observation_has_no_change(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_vix(db_engine, [(date(2026, 11, 24), "14.60")])
    client, _, _ = make_app()

    vix = _pulse(client)["vix"]

    assert vix["date"] == "2026-11-24"
    assert vix["previousClose"] is None
    assert vix["change"] is None


def test_vix_with_no_observation_is_unavailable_not_an_error(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_vix(db_engine, [(date(2026, 11, 24), None)])
    client, _, _ = make_app()

    vix = _pulse(client)["vix"]

    assert set(vix) == {"unavailableReason"}
    assert "VIXCLS" in vix["unavailableReason"]


def test_top_sector_ranks_the_eleven_funds_by_the_markets_change_rule(
    make_app: Callable[..., Any],
) -> None:
    client, transport, _ = make_app()

    top = _pulse(client)["topSector"]

    # The recorded summary's own ranking: XLY first at +2.82%.
    assert top["etf"] == "XLY"
    assert top["sector"] == SPDR_SECTORS["XLY"]
    assert Decimal(str(top["changePct"])) == Decimal("2.82")
    assert top["sessionDate"] == "2026-11-27"
    assert top["answered"] == 11
    assert top["of"] == 11
    # The feed is configuration: whatever the provider was configured with.
    assert top["feed"] == BASIC_FEEDS.stock_realtime
    # One request, for exactly the eleven funds, against the configured feed.
    assert transport.count_for("/v2/stocks/snapshots") == 1
    params = transport.params_for("/v2/stocks/snapshots")
    assert sorted(params["symbols"].split(",")) == sorted(SPDR_FUNDS)
    assert params["feed"] == BASIC_FEEDS.stock_realtime


def test_ties_are_broken_by_symbol(make_app: Callable[..., Any]) -> None:
    def snapshot(close: int, previous: int) -> dict[str, Any]:
        return {
            "dailyBar": {"t": "2026-11-24T05:00:00Z", "o": close, "h": close,
                         "l": close, "c": close, "v": 1, "n": 1, "vw": close},
            "prevDailyBar": {"t": "2026-11-23T05:00:00Z", "o": previous,
                             "h": previous, "l": previous, "c": previous,
                             "v": 1, "n": 1, "vw": previous},
        }

    body = {
        "XLU": snapshot(101, 100),
        "XLB": snapshot(101, 100),
        "XLK": snapshot(99, 100),
    }
    client, _, _ = make_app(_sector_route((200, json.dumps(body))))

    top = _pulse(client)["topSector"]

    assert top["etf"] == "XLB"
    assert top["answered"] == 3
    assert top["of"] == 11
    assert top["sessionDate"] == "2026-11-24"


def test_before_the_open_the_top_sector_is_measured_from_the_last_close(
    make_app: Callable[..., Any],
) -> None:
    def bar(day: str, close: int) -> dict[str, Any]:
        return {"t": f"{day}T05:00:00Z", "o": close, "h": close, "l": close,
                "c": close, "v": 1, "n": 1, "vw": close}

    def snapshot(price: int, last: int, before: int) -> dict[str, Any]:
        return {
            "latestTrade": {"p": price, "s": 1, "t": "2026-11-30T14:00:00Z"},
            "dailyBar": bar("2026-11-27", last),
            "prevDailyBar": bar("2026-11-25", before),
        }

    # XLB rose on Friday; XLK leads this morning.
    body = {"XLB": snapshot(110, 110, 100), "XLK": snapshot(102, 100, 100)}
    client, _, _ = make_app(_sector_route((200, json.dumps(body))))

    top = _pulse(client)["topSector"]

    assert top["etf"] == "XLK"
    assert Decimal(str(top["changePct"])) == Decimal("2.00")
    assert top["sessionDate"] == "2026-11-30"


def test_the_sixty_second_cache_makes_one_request_for_two_calls(
    make_app: Callable[..., Any],
) -> None:
    client, transport, clock = make_app()

    first = _pulse(client)["topSector"]
    clock.at = NOW + SECTOR_SNAPSHOT_TTL - timedelta(seconds=1)
    second = _pulse(client)["topSector"]

    assert first == second
    assert transport.count_for("/v2/stocks/snapshots") == 1

    clock.at = NOW + SECTOR_SNAPSHOT_TTL
    _pulse(client)
    assert transport.count_for("/v2/stocks/snapshots") == 2


def test_the_cache_holds_sixty_seconds() -> None:
    assert SECTOR_SNAPSHOT_TTL == timedelta(seconds=60)


def test_no_provider_leaves_vix_and_the_composite_serving(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_history(db_engine)
    _seed_vix(db_engine, [(date(2026, 11, 23), "16.35"), (date(2026, 11, 24), "15.00")])
    client, transport, _ = make_app(provider_missing=True)

    body = _pulse(client)

    assert set(body["topSector"]) == {"unavailableReason"}
    assert "provider" in body["topSector"]["unavailableReason"].lower()
    assert body["vix"]["date"] == "2026-11-24"
    assert body["composite"]["composite"] == _news(client)["composite"]
    assert transport.requests == []


#: The event for a failure that is not :class:`ProviderError` -- our own code.
#: A 200 whose body the parsers cannot walk is a ``ProviderError`` from the
#: parser itself, so it is not logged here; see the malformed-snapshot cases.
INTERNAL_EVENT = "pulse_top_sector_internal_error"


def _events(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == event]


def _assert_internal_error(
    caplog: pytest.LogCaptureFixture, reason: str, cause: str
) -> logging.LogRecord:
    """The card and the log of the non-``ProviderError`` branch."""
    assert "internal error" in reason
    assert cause in reason
    assert "asked again" not in reason
    assert "could not be read" not in reason
    assert not _events(caplog, "pulse_top_sector_unavailable")
    records = _events(caplog, INTERNAL_EVENT)
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    exc_type = record.exc_info[0]
    assert exc_type is not None and exc_type.__name__ == cause
    assert getattr(record, "rule", "")
    assert getattr(record, "symbols") == list(SPDR_FUNDS)
    assert getattr(record, "cause", "").startswith(cause)
    assert getattr(record, "at", "")
    logged = record.getMessage() + str(record.__dict__)
    assert TEST_CREDENTIALS.secret_key not in logged
    assert TEST_CREDENTIALS.key_id not in logged
    return record


def test_a_provider_error_on_the_snapshot_is_unavailable_and_logged(
    make_app: Callable[..., Any], caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 8: a 200 with the reason, and a log line naming the rule -- not a 500."""
    client, _, _ = make_app(_sector_route((500, '{"message": "internal"}')))

    with caplog.at_level(logging.WARNING):
        body = _pulse(client)

    assert set(body["topSector"]) == {"unavailableReason"}
    reason = body["topSector"]["unavailableReason"]
    assert "could not be read (ProviderError)" in reason
    assert "asked again" in reason
    assert "internal" not in reason
    assert not _events(caplog, INTERNAL_EVENT)
    records = _events(caplog, "pulse_top_sector_unavailable")
    assert len(records) == 1
    record = records[0]
    # A vendor outage is expected weather: WARNING, the level of the
    # ``coalesced_fetch_failed`` line it arrives with -- not ERROR.
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert getattr(record, "rule", "")
    assert getattr(record, "symbols") == list(SPDR_FUNDS)
    assert getattr(record, "at", "")
    assert TEST_CREDENTIALS.secret_key not in record.getMessage()
    assert TEST_CREDENTIALS.key_id not in str(record.__dict__)


def test_missing_keys_name_the_keys_on_the_card(make_app: Callable[..., Any]) -> None:
    client, _, _ = make_app(provider_missing=True)

    reason = _pulse(client)["topSector"]["unavailableReason"]

    assert "keys" in reason
    assert "feed" not in reason.lower()


def _bad_feed_config() -> FeedConfigError:
    """The shipped raise: keys present, the real-time feed mistyped."""
    try:
        FeedConfig.from_env(
            {
                "ALPACA_OPTIONS_FEED": "indicative",
                "ALPACA_STOCK_FEED_HISTORICAL": "sip",
                "ALPACA_STOCK_FEED_REALTIME": "iexx",
            }
        )
    except FeedConfigError as exc:
        return exc
    raise AssertionError("FeedConfig accepted 'iexx'")


def test_a_feed_config_error_never_logs_the_variable_s_value(
    make_app: Callable[..., Any], caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 6: a key pasted into a feed variable must not reach a log.

    A 20-character lowercase value -- a Finnhub key's shape, which
    ``CREDENTIAL_SHAPES`` does not redact. The variable's name is rule 8's
    input; its value is nobody's.
    """
    pasted = "cq7tm1pr01qkl9nbv2rg"
    assert len(pasted) == 20
    try:
        FeedConfig.from_env(
            {
                "ALPACA_OPTIONS_FEED": "indicative",
                "ALPACA_STOCK_FEED_HISTORICAL": "sip",
                "ALPACA_STOCK_FEED_REALTIME": pasted,
            }
        )
    except FeedConfigError as exc:
        error = exc
    else:
        raise AssertionError("FeedConfig accepted a key as a feed")
    assert pasted in str(error)  # the premise: the raise carries the value
    client, _, _ = make_app(provider_raises=error)

    with caplog.at_level(logging.DEBUG):
        body = _pulse(client)

    assert pasted not in body["topSector"]["unavailableReason"]
    records = _events(caplog, "pulse_feed_config_invalid")
    assert len(records) == 1
    assert getattr(records[0], "variables") == ["ALPACA_STOCK_FEED_REALTIME"]
    for record in caplog.records:
        assert pasted not in record.getMessage()
        assert pasted not in str(record.__dict__)


def test_missing_keys_log_the_variable_names(
    make_app: Callable[..., Any], caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 8's inputs for the no-provider card: which variables, by name only."""
    client, _, _ = make_app(provider_missing=True)

    with caplog.at_level(logging.INFO):
        _pulse(client)

    records = _events(caplog, "pulse_no_provider")
    assert len(records) == 1
    record = records[0]
    assert getattr(record, "variables") == ["ALPACA_PAPER_API_KEY", "ALPACA_PAPER_SECRET_KEY"]
    assert getattr(record, "cause") == "CredentialsError"
    assert getattr(record, "rule", "")
    assert getattr(record, "at", "")


def test_a_feed_config_error_names_the_feed_variable_not_the_keys(
    make_app: Callable[..., Any],
    db_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A mistyped feed is not missing keys, and the card must not say it is."""
    _seed_history(db_engine)
    _seed_vix(db_engine, [(date(2026, 11, 23), "16.35"), (date(2026, 11, 24), "15.00")])
    client, transport, _ = make_app(provider_raises=_bad_feed_config())

    with caplog.at_level(logging.INFO):
        body = _pulse(client)

    reason = body["topSector"]["unavailableReason"]
    assert set(body["topSector"]) == {"unavailableReason"}
    assert "ALPACA_STOCK_FEED_REALTIME" in reason
    assert "keys" not in reason
    assert body["vix"]["date"] == "2026-11-24"
    assert body["composite"]["composite"] == _news(client)["composite"]
    assert transport.requests == []

    records = [r for r in caplog.records if getattr(r, "event", None) == "pulse_feed_config_invalid"]
    assert len(records) == 1
    record = records[0]
    assert record.levelno >= logging.WARNING
    assert getattr(record, "rule", "")
    assert getattr(record, "variables") == ["ALPACA_STOCK_FEED_REALTIME"]
    assert getattr(record, "cause") == "FeedConfigError"
    assert getattr(record, "at", "")
    logged = record.getMessage() + str(record.__dict__)
    assert TEST_CREDENTIALS.secret_key not in logged
    assert TEST_CREDENTIALS.key_id not in logged


@pytest.mark.parametrize(
    "served",
    [
        # A 200 whose quote lacks ``t``, which ``_quote`` requires.
        (200, '{"XLK": {"latestQuote": {"bp": 1, "ap": 2, "bs": 1, "as": 1}}}'),
        # A 200 whose top level is not an object.
        (200, "[]"),
    ],
    ids=["quote missing t", "top level array"],
)
def test_a_malformed_snapshot_is_unavailable_not_a_500(
    make_app: Callable[..., Any],
    db_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    served: Served,
) -> None:
    """Each card is independently available: a bad sector body costs only its own."""
    _seed_history(db_engine)
    _seed_vix(db_engine, [(date(2026, 11, 23), "16.35"), (date(2026, 11, 24), "15.00")])
    client, _, _ = make_app(_sector_route(served))

    with caplog.at_level(logging.WARNING):
        body = _pulse(client)

    assert set(body["topSector"]) == {"unavailableReason"}
    assert body["vix"]["date"] == "2026-11-24"
    assert body["composite"]["composite"] == _news(client)["composite"]
    # The parser refuses the body as a ``ProviderError``, so this is the
    # vendor's fault and reads as one: the "could not be read" branch at
    # WARNING, never the internal-error branch that our own bugs take.
    reason = body["topSector"]["unavailableReason"]
    assert "could not be read (ProviderError)" in reason
    assert "asked again" in reason
    assert "internal error" not in reason
    assert not _events(caplog, INTERNAL_EVENT)
    records = _events(caplog, "pulse_top_sector_unavailable")
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert getattr(record, "rule", "")
    assert getattr(record, "symbols") == list(SPDR_FUNDS)
    assert getattr(record, "at", "")
    logged = record.getMessage() + str(record.__dict__)
    assert TEST_CREDENTIALS.secret_key not in logged
    assert TEST_CREDENTIALS.key_id not in logged


def test_a_fault_in_our_own_ranking_is_an_error_with_its_traceback(
    make_app: Callable[..., Any],
    db_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bug fails the same way every call: it must not read as a vendor outage.

    If ranking raises on every call, the card still costs only itself, but it
    says the fault is in the terminal, and the log keeps the traceback at ERROR.
    """
    _seed_history(db_engine)
    _seed_vix(db_engine, [(date(2026, 11, 23), "16.35"), (date(2026, 11, 24), "15.00")])

    def broken(*args: object, **kwargs: object) -> Decimal:
        raise RuntimeError("ranking bug")

    monkeypatch.setattr(markets_routes, "_change_pct", broken)
    client, transport, _ = make_app()

    with caplog.at_level(logging.WARNING):
        body = _pulse(client)

    assert len(transport.requests) == 1
    assert set(body["topSector"]) == {"unavailableReason"}
    assert body["vix"]["date"] == "2026-11-24"
    assert body["composite"]["composite"] == _news(client)["composite"]
    _assert_internal_error(caplog, body["topSector"]["unavailableReason"], "RuntimeError")


def test_a_cancelled_snapshot_still_propagates() -> None:
    """The broad catch at the top-sector boundary must not swallow cancellation."""

    class Cancelled:
        stock_snapshot_feed = "iex"

        async def stock_snapshots(self, symbols: Sequence[str]) -> dict[str, Any]:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_top_sector(cast(Any, Cancelled()), MarketCaches(now=Clock(NOW))))


def test_no_fund_answering_is_unavailable(make_app: Callable[..., Any]) -> None:
    client, _, _ = make_app(_sector_route((200, "{}")))

    top = _pulse(client)["topSector"]

    assert set(top) == {"unavailableReason"}
    assert "0 of 11" in top["unavailableReason"]


# --------------------------------------------------------------------------
# C15: displayed, never exported
# --------------------------------------------------------------------------


def test_no_route_serves_fred_or_composite_history(
    make_app: Callable[..., Any],
) -> None:
    """C15: the latest value is displayed; no history, series or CSV route exists."""
    client, _, _ = make_app()
    app = client.app
    assert isinstance(app, FastAPI)
    # The OpenAPI paths, not ``app.routes``: FastAPI 0.141 keeps an included
    # router as one nested entry (``test_engine_routes.py`` says the same).
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    assert "/api/health" in paths and "/api/markets/stocks" in paths

    macro_words = ("composite", "fred", "macro", "vix", "junk", "pulse", "fear", "greed")
    macro_routes = {
        path for path in paths if any(word in path.lower() for word in macro_words)
    }
    assert macro_routes == {"/api/news/composite", "/api/markets/pulse"}
    # GET only, and neither takes a parameter that could page through a series.
    for path in macro_routes:
        assert set(paths[path]) == {"get"}
        assert not paths[path]["get"].get("parameters")


def test_the_composite_carries_one_raw_value_per_component(
    make_app: Callable[..., Any], db_engine: Engine
) -> None:
    _seed_history(db_engine)
    client, _, _ = make_app()

    body = _news(client)

    for row in body["components"]:
        assert not any(isinstance(value, list) for value in row.values())
    assert not any(
        isinstance(value, list) for key, value in body.items() if key != "components"
    )
