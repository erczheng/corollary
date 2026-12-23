"""Step 9, U9: ``GET /api/news/consensus`` and refusal holder wiring.

Spec ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
*API*, *Testing -> U9*, S9-S14, and the 2026-12-21 owner decisions.

The store is seeded through U8's :func:`store_recommendations`. Every test
checks the route over HTTP with a fixed clock and explicit environment mapping.
"""

from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from corollary.api.app import create_app
from corollary.api.consensus import (
    NO_KEY_REASON,
    NO_SEED_REASON,
    NOT_FETCHED_REASON,
    STALE_AFTER_DAYS,
    refused_reason,
)
from corollary.api.deps import (
    AccountMode,
    ServiceRegistry,
    broker_for_account,
    fundamentals_data,
    market_data,
    service_registry,
)
from corollary.api.routes.news import request_now
from corollary.api.routes.news import router as news_router
from corollary.api.routes.settings import environment
from corollary.calendars import NYSE_TZ
from corollary.data.consensus import ConsensusOutcome, RecommendationPeriod
from corollary.data.consensus_store import ConsensusRefusal, store_recommendations
from corollary.data.providers.finnhub import FINNHUB_API_KEY_ENV, Recommendations
from corollary.data.seeds import SPDR_FUNDS, SPDR_SECTORS, SpdrHolding, SpdrSeed
from corollary.db.session import take_write_lock
from corollary.engine.scheduler import ContextServices, Scheduler, build_context_scheduler
from tests.api.conftest import FakeProvider, RecordedBroker
from tests.engine.test_scheduler import FakeClock

#: Mon 2026-12-21, 10:00 ET (EST, UTC-5).
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=NYSE_TZ).astimezone(UTC)
FRESH_AT = NOW - timedelta(hours=2)
KEY_ENV = {FINNHUB_API_KEY_ENV: "not-a-real-secret-consensus-key"}

_VENDOR_DEPENDENCIES = {
    broker_for_account,
    market_data,
    fundamentals_data,
    service_registry,
}


def _calls(dependant: Any) -> set[Any]:
    found = {dependant.call}
    for child in dependant.dependencies:
        found |= _calls(child)
    return found


def _make_seed(
    overrides: dict[str, list[tuple[str, str]]] | None = None,
    *,
    as_of: date = date(2026, 9, 30),
    filed_date: date | None = date(2026, 11, 20),
    newer_report_date: date | None = None,
    stale_after_days: int = 200,
) -> SpdrSeed:
    overrides = overrides or {}
    rows: list[SpdrHolding] = []
    for etf in SPDR_FUNDS:
        held = overrides.get(etf, [(f"F{etf}", "1.00")])
        rows.extend(
            SpdrHolding(
                etf=etf,
                sector=SPDR_SECTORS[etf],
                symbol=symbol,
                weight=Decimal(weight),
            )
            for symbol, weight in held
        )
    return SpdrSeed(
        as_of=as_of,
        rows=tuple(rows),
        filed_date=filed_date,
        newer_report_date=newer_report_date,
        stale_after_days=stale_after_days,
    )


def _period(
    symbol: str,
    month: date,
    strong_buy: int = 0,
    buy: int = 0,
    hold: int = 0,
    sell: int = 0,
    strong_sell: int = 0,
) -> RecommendationPeriod:
    return RecommendationPeriod(
        symbol=symbol,
        period=month,
        strong_buy=strong_buy,
        buy=buy,
        hold=hold,
        sell=sell,
        strong_sell=strong_sell,
    )


def _seed_ok(
    engine: Engine,
    symbol: str,
    *periods: RecommendationPeriod,
    fetched_at: datetime = FRESH_AT,
) -> None:
    with Session(engine) as session:
        take_write_lock(session)
        store_recommendations(
            session,
            Recommendations(
                symbol=symbol,
                outcome=ConsensusOutcome.OK,
                periods=tuple(periods),
            ),
            fetched_at=fetched_at,
        )
        session.commit()


def _seed_no_coverage(
    engine: Engine,
    symbol: str,
    *,
    fetched_at: datetime = FRESH_AT,
) -> None:
    with Session(engine) as session:
        take_write_lock(session)
        store_recommendations(
            session,
            Recommendations(
                symbol=symbol,
                outcome=ConsensusOutcome.NO_COVERAGE,
                periods=(),
            ),
            fetched_at=fetched_at,
        )
        session.commit()


def _client(
    app: FastAPI,
    *,
    seed: SpdrSeed | None,
    now: datetime = NOW,
    env: dict[str, str] | None = None,
    refusal: ConsensusRefusal | None = None,
) -> TestClient:
    app.state.spdr_seed_loader = lambda: seed
    if refusal is not None:
        app.state.consensus_refusal = refusal
    app.dependency_overrides[request_now] = lambda: now
    app.dependency_overrides[environment] = lambda: (KEY_ENV if env is None else env)
    return TestClient(app)


# --------------------------------------------------------------------------
# Empty / unavailable / refused states (all 200)
# --------------------------------------------------------------------------


def test_no_seed_returns_200_with_reason_and_no_sectors(app: FastAPI) -> None:
    with _client(app, seed=None) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "seed",
        "periodFrom",
        "periodTo",
        "fetchedAt",
        "stale",
        "staleNote",
        "unavailableReason",
        "sectors",
    }
    assert body["seed"] is None
    assert body["periodFrom"] is None
    assert body["periodTo"] is None
    assert body["fetchedAt"] is None
    assert body["stale"] is False
    assert body["staleNote"] is None
    assert body["unavailableReason"] == NO_SEED_REASON
    assert body["sectors"] == []


@pytest.mark.parametrize("env", [{}, {FINNHUB_API_KEY_ENV: "   "}])
def test_unset_or_blank_finnhub_key_returns_200_with_reason(
    app: FastAPI, env: dict[str, str]
) -> None:
    seed = _make_seed()
    with _client(app, seed=seed, env=env) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unavailableReason"] == NO_KEY_REASON
    assert FINNHUB_API_KEY_ENV in body["unavailableReason"]
    assert len(body["sectors"]) == 11
    assert all(sector["buy"] is None for sector in body["sectors"])


def test_not_fetched_yet_returns_200_with_all_eleven_sectors(app: FastAPI) -> None:
    seed = _make_seed()
    with _client(app, seed=seed) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unavailableReason"] == NOT_FETCHED_REASON
    assert body["periodFrom"] is None
    assert body["periodTo"] is None
    assert body["fetchedAt"] is None
    assert body["stale"] is False
    assert body["staleNote"] is None
    assert len(body["sectors"]) == 11
    # Deterministic tiebreak when all net are None: sector name ascending.
    sector_names = [row["sector"] for row in body["sectors"]]
    assert sector_names == sorted(sector_names)
    for sector in body["sectors"]:
        assert sector["buy"] is None
        assert sector["hold"] is None
        assert sector["sell"] is None
        assert sector["net"] is None
        assert sector["leadersCovered"] == 0
        assert sector["leadersTotal"] == len(sector["leaders"])
        assert sector["periodFrom"] is None
        assert sector["periodTo"] is None
        for leader in sector["leaders"]:
            assert leader["period"] is None
            assert leader["analysts"] is None
            assert leader["excludedReason"] == "not_fetched"


def test_partial_answer_serves_covered_sectors_with_null_unavailable_reason(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed({"XLK": [("AAPL", "10.0"), ("MSFT", "8.0")]})
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 12, 1), strong_buy=4, buy=4, hold=2))

    with _client(app, seed=seed) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unavailableReason"] is None
    xlk = body["sectors"][0]
    assert xlk["etf"] == "XLK"
    assert xlk["buy"] == 80
    assert xlk["hold"] == 20
    assert xlk["sell"] == 0
    assert xlk["net"] == 80
    assert xlk["leadersCovered"] == 1
    assert xlk["leadersTotal"] == 2
    by_sym = {row["symbol"]: row for row in xlk["leaders"]}
    assert by_sym["AAPL"]["excludedReason"] is None
    assert by_sym["MSFT"]["excludedReason"] == "not_fetched"
    # Remaining 10 sectors have no coverage and sort after XLK.
    assert all(row["net"] is None for row in body["sectors"][1:])


def test_refused_returns_status_and_preserves_stored_rows(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed({"XLK": [("AAPL", "10.0")]})
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 12, 1), buy=7, hold=2, sell=1))
    holder = ConsensusRefusal()
    holder.record(403, NOW - timedelta(minutes=10))

    with _client(app, seed=seed, refusal=holder) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unavailableReason"] == refused_reason(403)
    assert "403" in body["unavailableReason"]
    # Stored row is still served beside the refusal.
    xlk = next(row for row in body["sectors"] if row["etf"] == "XLK")
    assert xlk["buy"] == 70
    assert xlk["hold"] == 20
    assert xlk["sell"] == 10
    assert xlk["net"] == 60


def test_refused_before_any_fetch_prefers_refusal_over_not_fetched(app: FastAPI) -> None:
    seed = _make_seed()
    holder = ConsensusRefusal()
    holder.record(401, NOW)

    with _client(app, seed=seed, refusal=holder) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unavailableReason"] == refused_reason(401)
    assert "401" in body["unavailableReason"]


def test_missing_refusal_publisher_on_app_state_defaults_to_none(app: FastAPI) -> None:
    delattr(app.state, "consensus_refusal")
    seed = _make_seed()
    with _client(app, seed=seed) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    assert response.json()["unavailableReason"] == NOT_FETCHED_REASON


# --------------------------------------------------------------------------
# Staleness (S13)
# --------------------------------------------------------------------------


def test_not_stale_at_exactly_14_days(app: FastAPI, db_engine: Engine) -> None:
    seed = _make_seed({"XLK": [("AAPL", "10.0")]})
    exact = NOW - timedelta(days=STALE_AFTER_DAYS)
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 12, 1), buy=1), fetched_at=exact)

    with _client(app, seed=seed) as client:
        body = client.get("/api/news/consensus").json()

    assert body["stale"] is False
    assert body["staleNote"] is None


def test_stale_past_14_days_names_the_oldest_fetch_date(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed({"XLK": [("AAPL", "10.0"), ("MSFT", "9.0")]})
    oldest = NOW - timedelta(days=STALE_AFTER_DAYS, seconds=1)
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 12, 1), buy=1), fetched_at=oldest)
    _seed_ok(db_engine, "MSFT", _period("MSFT", date(2026, 12, 1), buy=1), fetched_at=FRESH_AT)

    with _client(app, seed=seed) as client:
        body = client.get("/api/news/consensus").json()

    assert body["stale"] is True
    oldest_et_date = oldest.astimezone(NYSE_TZ).date().isoformat()
    assert oldest_et_date in body["staleNote"]
    assert "14" in body["staleNote"]
    # fetchedAt is the newest fetch among served leaders, not the oldest.
    assert datetime.fromisoformat(body["fetchedAt"]) == FRESH_AT


# --------------------------------------------------------------------------
# Populated: both as-of dates, exclusions, two funds, XLC, order, rounding
# --------------------------------------------------------------------------


def test_populated_both_as_of_dates_and_seed_staleness(
    app: FastAPI, db_engine: Engine
) -> None:
    old_as_of = date(2026, 5, 1)  # >200 days before 2026-12-21
    newer_filing = date(2026, 9, 30)
    seed = _make_seed(
        {
            "XLK": [("AAPL", "10.0"), ("MSFT", "8.0")],
            "XLF": [("JPM", "10.0")],
        },
        as_of=old_as_of,
        filed_date=date(2026, 6, 25),
        newer_report_date=newer_filing,
    )
    t_aapl = NOW - timedelta(hours=3)
    t_msft = NOW - timedelta(hours=1)
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 11, 1), buy=3, hold=1), fetched_at=t_aapl)
    _seed_ok(db_engine, "MSFT", _period("MSFT", date(2026, 12, 1), buy=2, hold=2), fetched_at=t_msft)
    _seed_ok(db_engine, "JPM", _period("JPM", date(2026, 12, 1), buy=1, sell=1), fetched_at=t_aapl)

    with _client(app, seed=seed) as client:
        response = client.get("/api/news/consensus")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["seed"]["asOf"] == "2026-05-01"
    assert body["seed"]["filedDate"] == "2026-06-25"
    assert body["seed"]["stale"] == list(seed.staleness(NOW.astimezone(NYSE_TZ).date()))
    assert len(body["seed"]["stale"]) == 2
    assert body["periodFrom"] == "2026-11-01"
    assert body["periodTo"] == "2026-12-01"
    assert datetime.fromisoformat(body["fetchedAt"]) == t_msft
    assert body["unavailableReason"] is None
    # Key never appears in response.
    assert KEY_ENV[FINNHUB_API_KEY_ENV] not in response.text


def test_no_coverage_with_older_periods_and_all_zero_excluded_without_widening_range(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed(
        {
            "XLK": [("AAPL", "10.0"), ("OLD", "8.0"), ("ZERO", "6.0")],
        }
    )
    # AAPL covered in Dec 2026.
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 12, 1), strong_buy=2, buy=1, hold=1))
    # OLD has a stored Aug 2026 period, then a newer fetch saying no_coverage.
    _seed_ok(
        db_engine,
        "OLD",
        _period("OLD", date(2026, 8, 1), buy=5),
        fetched_at=NOW - timedelta(days=2),
    )
    _seed_no_coverage(db_engine, "OLD", fetched_at=NOW - timedelta(hours=1))
    # ZERO has an all-zero Sep 2026 period.
    _seed_ok(db_engine, "ZERO", _period("ZERO", date(2026, 9, 1)))

    with _client(app, seed=seed) as client:
        body = client.get("/api/news/consensus").json()

    assert body["periodFrom"] == "2026-12-01"
    assert body["periodTo"] == "2026-12-01"
    # OLD's no-coverage answer (an hour ago) is newer than any served fetch,
    # but its periods are withheld, so it does not move fetchedAt (*API*).
    assert datetime.fromisoformat(body["fetchedAt"]) == FRESH_AT
    xlk = next(row for row in body["sectors"] if row["etf"] == "XLK")
    assert xlk["periodFrom"] == "2026-12-01"
    assert xlk["periodTo"] == "2026-12-01"
    assert xlk["leadersCovered"] == 1
    assert xlk["leadersTotal"] == 3
    by_sym = {row["symbol"]: row for row in xlk["leaders"]}
    assert by_sym["AAPL"]["excludedReason"] is None
    assert by_sym["AAPL"]["analysts"] == 4
    assert by_sym["OLD"]["excludedReason"] == "no_coverage"
    assert by_sym["OLD"]["period"] is None
    assert by_sym["OLD"]["strongBuy"] is None
    assert by_sym["OLD"]["buy"] is None
    assert by_sym["OLD"]["hold"] is None
    assert by_sym["OLD"]["sell"] is None
    assert by_sym["OLD"]["strongSell"] is None
    assert by_sym["OLD"]["analysts"] is None
    assert by_sym["ZERO"]["excludedReason"] == "zero_analysts"
    assert by_sym["ZERO"]["period"] == "2026-09-01"
    assert by_sym["ZERO"]["strongBuy"] == 0
    assert by_sym["ZERO"]["buy"] == 0
    assert by_sym["ZERO"]["hold"] == 0
    assert by_sym["ZERO"]["sell"] == 0
    assert by_sym["ZERO"]["strongSell"] == 0
    assert by_sym["ZERO"]["analysts"] == 0


def test_symbol_in_two_funds_takes_each_funds_own_weight_and_xlc_two_classes(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed(
        {
            "XLC": [("GOOGL", "11.00"), ("GOOG", "9.00"), ("AMZN", "4.00")],
            "XLY": [("AMZN", "22.10"), ("TSLA", "15.00")],
        }
    )
    _seed_ok(db_engine, "GOOGL", _period("GOOGL", date(2026, 12, 1), buy=1))  # 100% buy
    _seed_ok(db_engine, "GOOG", _period("GOOG", date(2026, 12, 1), buy=1))  # 100% buy
    _seed_ok(db_engine, "AMZN", _period("AMZN", date(2026, 12, 1), hold=1))  # 100% hold
    _seed_ok(db_engine, "TSLA", _period("TSLA", date(2026, 12, 1), sell=1))  # 100% sell

    with _client(app, seed=seed) as client:
        body = client.get("/api/news/consensus").json()

    by_etf = {row["etf"]: row for row in body["sectors"]}
    xlc = by_etf["XLC"]
    xly = by_etf["XLY"]
    # XLC: GOOGL (11) + GOOG (9) = 20 of 24 = 83.33% buy; AMZN (4) = 16.67% hold.
    assert xlc["buy"] == 83
    assert xlc["hold"] == 17
    assert xlc["sell"] == 0
    assert xlc["buy"] + xlc["hold"] + xlc["sell"] == 100
    assert xlc["leadersCovered"] == 3
    assert xlc["leadersTotal"] == 3
    xlc_weights = {row["symbol"]: row["weight"] for row in xlc["leaders"]}
    xly_weights = {row["symbol"]: row["weight"] for row in xly["leaders"]}
    assert xlc_weights["AMZN"] == 4.0
    assert xly_weights["AMZN"] == 22.1
    assert xlc_weights["GOOGL"] == 11.0
    assert xlc_weights["GOOG"] == 9.0
    # XLY: AMZN (22.1) of 37.1 = 59.57% hold; TSLA (15) of 37.1 = 40.43% sell.
    assert xly["buy"] == 0
    assert xly["hold"] == 60
    assert xly["sell"] == 40
    assert xly["buy"] + xly["hold"] + xly["sell"] == 100


def test_sector_order_net_desc_tiebreak_by_name_and_no_coverage_last(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed(
        {
            "XLK": [("AAPL", "10.0")],  # 100% buy -> net +100
            "XLF": [("JPM", "10.0")],  # 1 buy, 1 hold, 1 sell -> 34/33/33, net +1
            "XLE": [("XOM", "10.0")],  # 1 buy, 1 hold, 1 sell -> 34/33/33, net +1
            "XLV": [("UNH", "10.0")],  # 100% sell -> net -100
        }
    )
    _seed_ok(db_engine, "AAPL", _period("AAPL", date(2026, 12, 1), buy=1))
    _seed_ok(db_engine, "JPM", _period("JPM", date(2026, 12, 1), buy=1, hold=1, sell=1))
    _seed_ok(db_engine, "XOM", _period("XOM", date(2026, 12, 1), buy=1, hold=1, sell=1))
    _seed_ok(db_engine, "UNH", _period("UNH", date(2026, 12, 1), sell=1))

    with _client(app, seed=seed) as client:
        body = client.get("/api/news/consensus").json()

    sectors = body["sectors"]
    assert len(sectors) == 11
    # Covered sectors first: net desc, ties broken by sector name asc.
    assert [(s["etf"], s["net"]) for s in sectors[:4]] == [
        ("XLK", 100),
        ("XLE", 1),  # Energy before Financials
        ("XLF", 1),
        ("XLV", -100),
    ]
    for s in sectors[:4]:
        assert s["buy"] + s["hold"] + s["sell"] == 100
    # Uncovered sectors last, sorted alphabetically by sector name.
    uncovered = sectors[4:]
    assert all(s["net"] is None for s in uncovered)
    assert [s["sector"] for s in uncovered] == sorted(s["sector"] for s in uncovered)


def test_consensus_leader_and_sector_camelcase_keys(
    app: FastAPI, db_engine: Engine
) -> None:
    seed = _make_seed({"XLK": [("AAPL", "10.0")]})
    _seed_ok(
        db_engine,
        "AAPL",
        _period("AAPL", date(2026, 12, 1), strong_buy=1, buy=2, hold=3, sell=4, strong_sell=5),
    )

    with _client(app, seed=seed) as client:
        body = client.get("/api/news/consensus").json()

    assert set(body["seed"]) == {"asOf", "filedDate", "stale"}
    xlk = next(row for row in body["sectors"] if row["etf"] == "XLK")
    assert set(xlk) == {
        "sector",
        "etf",
        "buy",
        "hold",
        "sell",
        "net",
        "leadersCovered",
        "leadersTotal",
        "periodFrom",
        "periodTo",
        "leaders",
    }
    leader = xlk["leaders"][0]
    assert set(leader) == {
        "symbol",
        "weight",
        "period",
        "strongBuy",
        "buy",
        "hold",
        "sell",
        "strongSell",
        "analysts",
        "excludedReason",
    }
    assert leader["analysts"] == 15


# --------------------------------------------------------------------------
# Structure and lifespan wiring
# --------------------------------------------------------------------------


@pytest.mark.risk
def test_consensus_route_depends_on_no_broker_or_provider() -> None:
    routes = [
        route
        for route in news_router.routes
        if getattr(route, "path", None) == "/api/news/consensus"
        and "GET" in getattr(route, "methods", ())
    ]
    assert len(routes) == 1
    dependant: Any = getattr(routes[0], "dependant")
    assert not (_calls(dependant) & _VENDOR_DEPENDENCIES)


@pytest.mark.asyncio
async def test_the_lifespan_hands_the_consensus_job_the_routes_refusal_holder(
    paper_broker: RecordedBroker, provider: FakeProvider, db_engine: Engine
) -> None:
    registry = ServiceRegistry(
        brokers={AccountMode.PAPER: lambda: paper_broker},
        provider=lambda: provider,
    )
    captured: list[ContextServices] = []
    clock = FakeClock(NOW, stop_at=NOW)

    def factory(
        services: ContextServices, secrets: Callable[[], Sequence[str]]
    ) -> Scheduler:
        captured.append(services)
        return build_context_scheduler(services, secrets, clock=clock, sleep=clock.sleep)

    app = create_app(registry=registry, db_engine=db_engine, scheduler=factory)
    assert isinstance(app.state.consensus_refusal, ConsensusRefusal)
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert services.consensus_refusal is app.state.consensus_refusal
    await registry.aclose()
