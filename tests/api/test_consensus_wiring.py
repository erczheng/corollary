"""The lifespan hands the consensus job the same Finnhub instance as the news and calendar jobs.

Phase 3 step 9, U8 (S13): ``ContextServices.finnhub_recommendations`` is a
``Protocol`` over ``recommendations``, ``None`` without ``FINNHUB_API_KEY``.
Decision 15: one bucket per host, so a second Finnhub client would spend
``finnhub.io``'s 60/min twice. ``:app``, ``:dev_app`` and ``:headless_app``
are all ``create_app``, whose lifespan builds the services this captures.
The object-graph walk in ``test_news_wiring.py`` walks every field, this one
included.
"""

import pytest
from sqlalchemy import Engine

from corollary.api.app import create_app
from corollary.api.deps import ServiceRegistry
from corollary.data.providers.finnhub import FinnhubProvider
from corollary.engine.scheduler import ContextServices
from tests.api.test_news_wiring import _PLACEHOLDER_ENV, _refusing_scheduler


@pytest.mark.asyncio
async def test_the_consensus_job_shares_the_news_and_calendar_jobs_finnhub(
    db_engine: Engine,
) -> None:
    registry = ServiceRegistry.from_env(_PLACEHOLDER_ENV)
    captured: list[ContextServices] = []
    app = create_app(registry=registry, db_engine=db_engine, scheduler=_refusing_scheduler(captured))
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert isinstance(services.finnhub_recommendations, FinnhubProvider)
        assert services.finnhub_recommendations is services.finnhub
        assert services.finnhub_recommendations is services.finnhub_calendar
    await registry.aclose()


@pytest.mark.asyncio
async def test_without_a_finnhub_key_the_consensus_job_has_no_source(db_engine: Engine) -> None:
    env = {k: v for k, v in _PLACEHOLDER_ENV.items() if k != "FINNHUB_API_KEY"}
    assert "FINNHUB_API_KEY" not in env and env  # the other vendors stay configured
    registry = ServiceRegistry.from_env(env)
    captured: list[ContextServices] = []
    app = create_app(registry=registry, db_engine=db_engine, scheduler=_refusing_scheduler(captured))
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert services.finnhub_recommendations is None
        assert services.finnhub is None
    await registry.aclose()
