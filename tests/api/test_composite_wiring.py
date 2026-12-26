"""``composite_prices`` takes a market-data provider only if it has all the job needs."""

import logging
from types import SimpleNamespace

import pytest

from corollary.api.app import _macro_prices_source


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
