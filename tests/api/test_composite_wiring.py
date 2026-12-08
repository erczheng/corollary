"""The lifespan hands ``composite_prices`` the same market-data provider as every Alpaca job.

Step 8, U5. Decision 15: one bucket per host. ``macro_prices`` holding a
*second* Alpaca client would spend ``data.``'s budget twice, so the services
the real lifespan builds must carry the very object ``alpaca`` holds -- or
``None`` without the paper keys, and the job skips its prices part. The
object-graph walk in ``test_news_wiring.py`` covers the field too: it walks
every field.
"""

import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import Engine

from corollary.api.app import _macro_prices_source, create_app
from corollary.api.deps import ServiceRegistry
from corollary.engine.scheduler import ContextServices
from tests.api.test_news_wiring import _PLACEHOLDER_ENV, _refusing_scheduler


@pytest.mark.asyncio
async def test_macro_prices_is_the_alpaca_jobs_provider(db_engine: Engine) -> None:
    registry = ServiceRegistry.from_env(_PLACEHOLDER_ENV)
    captured: list[ContextServices] = []
    app = create_app(registry=registry, db_engine=db_engine, scheduler=_refusing_scheduler(captured))
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert services.alpaca is not None
        assert services.macro_prices is services.alpaca
        # The feed is the provider's configuration, read off the provider.
        assert services.macro_prices.feeds.stock_historical
    await registry.aclose()


@pytest.mark.asyncio
async def test_without_the_paper_keys_macro_prices_is_absent(db_engine: Engine) -> None:
    registry = ServiceRegistry.from_env({})
    captured: list[ContextServices] = []
    app = create_app(registry=registry, db_engine=db_engine, scheduler=_refusing_scheduler(captured))
    async with app.router.lifespan_context(app):
        (services,) = captured
        assert services.macro_prices is None
    await registry.aclose()


class _BarsOnly:
    """A provider that answers bars but has no option snapshots and no feed name."""

    async def stock_bars(self) -> None:  # pragma: no cover - never called
        raise AssertionError


class _NoFeed(_BarsOnly):
    async def option_snapshots(self) -> None:  # pragma: no cover - never called
        raise AssertionError

    feeds = SimpleNamespace(stock_historical=None)


@pytest.mark.parametrize(
    ("provider", "missing"),
    [
        (_BarsOnly(), ["option_snapshots", "feeds.stock_historical"]),
        (_NoFeed(), ["feeds.stock_historical"]),
    ],
)
def test_a_provider_that_fails_the_probe_is_absent_and_says_what_it_lacks(
    caplog: pytest.LogCaptureFixture, provider: object, missing: list[str]
) -> None:
    """Audit finding 5: one WARNING naming the rule and what was missing -- no key, no URL."""
    caplog.set_level(logging.DEBUG)
    assert _macro_prices_source(provider) is None  # type: ignore[arg-type]
    records = [
        r for r in caplog.records
        if getattr(r, "event", None) == "composite_prices_source_unusable"
    ]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.WARNING
    assert getattr(record, "rule")
    assert getattr(record, "missing") == missing
    text = record.getMessage() + repr(record.__dict__)
    assert "http" not in text and "KEY" not in text


def test_no_provider_is_absent_without_the_unusable_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No provider is the paper keys' case, already logged by the context source."""
    caplog.set_level(logging.DEBUG)
    assert _macro_prices_source(None) is None
    assert not [
        r for r in caplog.records
        if getattr(r, "event", None) == "composite_prices_source_unusable"
    ]
