"""Step 9, U4: the lifespan hands the social job StockTwits and the unknown-symbol holder.

``ContextServices.stocktwits`` comes from the registry, so every shipped app
(``:app``, ``:dev_app``, ``:headless_app`` -- each builds its registry with
``from_env``) gets the keyless provider, and a test registry, built without
the factory, gets none: no suite run can reach ``api.stocktwits.com``.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from corollary.api.app import create_app
from corollary.api.deps import AccountMode, ServiceRegistry
from corollary.data.news.social_walk import SocialUnknownSymbols
from corollary.data.providers.stocktwits import StockTwitsProvider
from corollary.engine.scheduler import ContextServices, Scheduler, build_context_scheduler
from tests.api.conftest import FakeProvider, RecordedBroker
from tests.engine.test_scheduler import FakeClock

NOW = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)


def _capturing(
    captured: list[ContextServices], clock: FakeClock
) -> Callable[[ContextServices, Callable[[], Sequence[str]]], Scheduler]:
    def factory(services: ContextServices, secrets: Callable[[], Sequence[str]]) -> Scheduler:
        captured.append(services)
        return build_context_scheduler(services, secrets, clock=clock, sleep=clock.sleep)

    return factory


@pytest.mark.asyncio
async def test_the_lifespan_hands_the_job_the_registry_s_stocktwits_and_the_route_s_holder(
    paper_broker: RecordedBroker, provider: FakeProvider, db_engine: Engine
) -> None:
    stocktwits = StockTwitsProvider()
    registry = ServiceRegistry(
        brokers={AccountMode.PAPER: lambda: paper_broker},
        provider=lambda: provider,
        stocktwits=lambda: stocktwits,
    )
    captured: list[ContextServices] = []
    clock = FakeClock(NOW, stop_at=NOW)
    app = create_app(registry=registry, db_engine=db_engine, scheduler=_capturing(captured, clock))
    assert isinstance(app.state.social_unknown_symbols, SocialUnknownSymbols)
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert services.stocktwits is stocktwits
        assert services.social_unknown is app.state.social_unknown_symbols
    await registry.aclose()


@pytest.mark.asyncio
async def test_a_test_registry_has_no_stocktwits(
    paper_broker: RecordedBroker, provider: FakeProvider, db_engine: Engine
) -> None:
    registry = ServiceRegistry(brokers={AccountMode.PAPER: lambda: paper_broker}, provider=lambda: provider)
    captured: list[ContextServices] = []
    clock = FakeClock(NOW, stop_at=NOW)
    app = create_app(registry=registry, db_engine=db_engine, scheduler=_capturing(captured, clock))
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert services.stocktwits is None


@pytest.mark.asyncio
async def test_the_shipped_registry_builds_the_keyless_provider_and_closes_it() -> None:
    registry = ServiceRegistry.from_env({})
    built = registry.stocktwits_provider()
    assert isinstance(built, StockTwitsProvider)
    assert registry.stocktwits_provider() is built  # one client, one limiter
    await registry.aclose()
    assert built._client.is_closed
