"""A bad Alpaca feed variable is a stated 503, never a 500 -- and never its value.

``FeedConfigError`` is deliberately fatal: a wrong feed produces plausible
numbers rather than an error. With the keys present and a feed variable unset
or mistyped, every markets route that needs the provider used to answer a
generic 500 through the catch-all, which tells the operator nothing and logs
the exception's message -- ``NAME='raw'``, the variable's *value* -- in the
traceback.

Rule 6: someone may paste a key into the wrong variable, and a 20-character
lowercase value (a Finnhub key's shape) matches no credential shape the
redactor knows. So the body and the log name the variable and nothing else.
These tests go through the shipped registry (``ServiceRegistry.from_env``),
so the raise is the real one from ``AlpacaProvider.from_env``.
"""

import logging
from collections.abc import Mapping

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from corollary.api.app import create_app, no_socket_supervisor
from corollary.api.deps import ServiceRegistry
from corollary.data.providers.alpaca import (
    ALPACA_OPTIONS_FEED_ENV,
    ALPACA_PAPER_KEY_ENV,
    ALPACA_PAPER_SECRET_ENV,
    ALPACA_STOCK_FEED_HISTORICAL_ENV,
    ALPACA_STOCK_FEED_REALTIME_ENV,
    STOCK_REALTIME_FEEDS,
)

#: Placeholders, not keys (rule 6). Distinct enough to grep for.
_PAPER_KEY = "placeholder-paper-key-for-feed-test"
_PAPER_SECRET = "placeholder-paper-secret-for-feed-test"

#: A key pasted into a feed variable: 20 lowercase characters, the shape no
#: redactor recognises. SYNTHETIC -- not a real key.
_PASTED = "cq7tm1pr01qkl9nbv2rg"

_GOOD_FEEDS: Mapping[str, str] = {
    ALPACA_OPTIONS_FEED_ENV: "indicative",
    ALPACA_STOCK_FEED_HISTORICAL_ENV: "sip",
    ALPACA_STOCK_FEED_REALTIME_ENV: "iex",
}


def _client(env: Mapping[str, str], db_engine: Engine) -> TestClient:
    registry = ServiceRegistry.from_env(dict(env))
    app = create_app(registry=registry, db_engine=db_engine, streams=no_socket_supervisor)
    # Not re-raised: the point is what the browser receives.
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def keyed_env() -> dict[str, str]:
    return {
        ALPACA_PAPER_KEY_ENV: _PAPER_KEY,
        ALPACA_PAPER_SECRET_ENV: _PAPER_SECRET,
        **_GOOD_FEEDS,
    }


def _feed_config_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "api_feed_config_invalid"
    ]


@pytest.mark.parametrize("bad_value", ["iexx", _PASTED])
def test_a_mistyped_feed_variable_answers_503_naming_it(
    bad_value: str,
    keyed_env: dict[str, str],
    db_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    keyed_env[ALPACA_STOCK_FEED_REALTIME_ENV] = bad_value

    with caplog.at_level(logging.DEBUG), _client(keyed_env, db_engine) as client:
        response = client.get("/api/markets/stocks")

    assert response.status_code == 503, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "feed_config_invalid"
    message = body["error"]["message"]
    assert ALPACA_STOCK_FEED_REALTIME_ENV in message
    # Only the offending variable is named; the two good ones are not blamed.
    assert ALPACA_OPTIONS_FEED_ENV not in message
    assert ALPACA_STOCK_FEED_HISTORICAL_ENV not in message
    # The fix is stated on the screen: the accepted values are constants,
    # not configuration, so they are listed where the value is not.
    for accepted in STOCK_REALTIME_FEEDS:
        assert accepted in message
    assert "server log" not in message

    # Rule 6: neither the value nor either key, anywhere in the response.
    for forbidden in (bad_value, _PAPER_KEY, _PAPER_SECRET):
        assert forbidden not in response.text

    # Rule 8: one structured ERROR record naming the rule, the variable and
    # the time -- and the value in no record at all, traceback included.
    records = _feed_config_records(caplog)
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.ERROR
    assert getattr(record, "variables") == [ALPACA_STOCK_FEED_REALTIME_ENV]
    assert getattr(record, "cause") == "FeedConfigError"
    assert getattr(record, "status") == 503
    assert getattr(record, "path") == "/api/markets/stocks"
    assert getattr(record, "rule")
    assert getattr(record, "at")
    assert record.exc_info is None
    for forbidden in (bad_value, _PAPER_KEY, _PAPER_SECRET):
        assert forbidden not in caplog.text
        for each in caplog.records:
            assert forbidden not in each.getMessage()
            assert forbidden not in str(each.__dict__)


def test_an_unset_feed_variable_answers_503_naming_it(
    keyed_env: dict[str, str], db_engine: Engine
) -> None:
    del keyed_env[ALPACA_STOCK_FEED_HISTORICAL_ENV]

    with _client(keyed_env, db_engine) as client:
        response = client.get("/api/markets/stocks")

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["error"]["code"] == "feed_config_invalid"
    assert ALPACA_STOCK_FEED_HISTORICAL_ENV in body["error"]["message"]


def test_missing_keys_still_answer_503_credentials_missing(
    db_engine: Engine,
) -> None:
    """Unchanged: the keys are checked before the feeds, and keep their 503."""
    with _client(dict(_GOOD_FEEDS), db_engine) as client:
        response = client.get("/api/markets/stocks")

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["error"]["code"] == "credentials_missing"
    assert ALPACA_PAPER_KEY_ENV in body["error"]["message"]

