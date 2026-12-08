"""``corollary/logsetup.py`` and ``corollary/logconfig.json``: the app log.

What is pinned, against the rule 6 list in
``docs/superpowers/specs/2026-12-08-app-logging.md``:

* a key-shaped query parameter in an httpx-style URL, raised and logged with
  ``logger.exception``, appears nowhere in the written line;
* a 20-character lowercase credential env value -- no shape catches it, only
  the literal -- is redacted from the message, an extra, a nested extra and
  an exception message, including when it was set **after** the formatter was
  built (uvicorn configures logging before it loads ``--env-file``);
* each credential shape (``PK...``, ``sk-ant-...``, a Discord webhook URL, a
  32+ run) is redacted in each field kind;
* a record that fails to format yields the fallback line, carrying neither the
  message nor the secret, and nothing escapes;
* the field-scoped exemptions keep their values verbatim -- an id under any
  ``*_id``/``*_ids`` key at any depth and in lists and tuples (a UUID,
  Alpaca's activity form, a ``#replan-N`` suffix), a sha256 under
  ``fingerprint``, snake_case in
  ``event``, ``rule`` and key names with every segment under 20, and a long
  snake_case name in free text -- and in every one of those places a
  key-shaped value (a 20-character key in env, a 32-hex FRED-shaped key in
  none, ``sk-ant-``, ``PK...``) is still redacted, as is an exempt shape that
  is itself a current credential; every ``event`` literal in the source
  passes the snake_case rule;
* colliding scrubbed keys keep both values; ``color_message`` is skipped;
  every ``dev_app`` route path renders verbatim; a double-spaced secret is
  redacted;
* ``handleError`` writes nothing from the record;
* rotation rotates, a failed rollover keeps writing without eating a
  backup, and the next attempt waits for the file to grow by 1 MB more;
* ``logconfig.json`` through ``dictConfig`` wires what the spec says (the
  ``httpx``, ``httpcore`` and ``watchfiles`` pins included), and a
  destination that cannot be written fails per record, never at
  ``dictConfig``;
* importing ``corollary.api`` adds no root handler.

Every logger here is **detached** from the logging tree (constructed, not
fetched), so nothing reaches the root and no global logging state is changed.
The two ``dictConfig`` tests run in a fresh interpreter for the same reason:
``dictConfig`` replaces the root's handlers, which would take ``caplog`` with
them.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import stat
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from corollary import logsetup
from corollary.engine.runtime import notification_log_id
from corollary.logsetup import (
    AppLogFileHandler,
    RedactedStderrHandler,
    RedactingJsonFormatter,
)
from corollary.secret_env import SECRET_ENV_VARS
from corollary.wire import REDACTED

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_CONFIG = REPO_ROOT / "corollary" / "logconfig.json"

# Every value below is invented for these tests and obviously fake (rule 6).
#: 20 lowercase letters: below every shape, so only the env literal can catch it.
FAKE_FRED_KEY = "fakefredkeyfortestsx"
#: 20 lowercase letters set in **no** variable: only the query-param shape can.
ROTATED_KEY = "rotatedawayfakekeyzz"
FAKE_KEY_ID = "PKLOGSETUPLOGSETUP"
FAKE_ANTHROPIC_KEY = "sk-ant-fake-not-a-real-key"
FAKE_WEBHOOK_TOKEN = "fake-webhook-token-for-tests"
FAKE_WEBHOOK = f"https://discord.com/api/webhooks/000000000000000000/{FAKE_WEBHOOK_TOKEN}"
FAKE_LONG_RUN = "fakefakefakefakefakefakefakefake0123"
SHAPES = {
    "alpaca_key_id": FAKE_KEY_ID,
    "anthropic": FAKE_ANTHROPIC_KEY,
    "discord_webhook": FAKE_WEBHOOK,
    "long_run": FAKE_LONG_RUN,
}

#: 1 Dec 2026 15:00:00.250 UTC.
CREATED = 1796137200.25


@pytest.fixture(autouse=True)
def _no_ambient_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever the shell running the tests holds, these tests see only the
    fakes they set themselves."""
    for name in SECRET_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def fallback_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where held records go: never the real ``%LOCALAPPDATA%``."""
    target = tmp_path / "fallback"
    monkeypatch.setattr(logsetup, "DEFAULT_FALLBACK_DIR", target)
    return target


@pytest.fixture
def log_file(tmp_path: Path) -> Path:
    return tmp_path / "logs" / "app.log"


@pytest.fixture
def handler(log_file: Path) -> Iterator[AppLogFileHandler]:
    built = AppLogFileHandler(log_file)
    built.setFormatter(RedactingJsonFormatter())
    yield built
    built.close()


def _detached(name: str, *handlers: logging.Handler) -> logging.Logger:
    """A logger with no parent: records reach ``handlers`` and nothing else."""
    detached = logging.Logger(name, logging.DEBUG)
    for each in handlers:
        detached.addHandler(each)
    return detached


@pytest.fixture
def logger(handler: AppLogFileHandler) -> logging.Logger:
    return _detached("corollary.tests.logsetup", handler)


def _raw(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in _raw(path).splitlines()]


def _record(**fields: Any) -> logging.LogRecord:
    base: dict[str, Any] = {
        "name": "corollary.tests.logsetup",
        "levelno": logging.INFO,
        "levelname": "INFO",
        "msg": "plain",
        "args": (),
        "created": CREATED,
    }
    base.update(fields)
    return logging.makeLogRecord(base)


def _fred_url(key: str) -> str:
    return (
        "https://api.stlouisfed.org/fred/series/observations"
        f"?series_id=DGS10&api_key={key}&file_type=json"
    )


# ----------------------------------------------------------------- the line


def test_a_line_is_one_json_object_with_the_core_fields_first(
    handler: AppLogFileHandler, log_file: Path
) -> None:
    handler.handle(_record(msg="two\nlines %s", args=("here",), event="probe"))
    raw = _raw(log_file)
    assert raw.count("\n") == 1
    (line,) = _lines(log_file)
    assert list(line)[:4] == ["ts", "level", "logger", "message"]
    assert line["ts"] == "2026-12-01T15:00:00.250Z"
    assert line["level"] == "INFO"
    assert line["logger"] == "corollary.tests.logsetup"
    assert line["message"] == "two lines here"
    assert line["event"] == "probe"


def test_the_timestamp_is_utc_whatever_the_local_zone() -> None:
    line = json.loads(RedactingJsonFormatter().format(_record()))
    expected = datetime.fromtimestamp(CREATED, tz=timezone.utc)
    assert datetime.fromisoformat(line["ts"].replace("Z", "+00:00")) == expected
    assert line["ts"].endswith("Z")


def test_extras_that_are_not_json_native_fall_back_to_text() -> None:
    class Opaque:
        def __str__(self) -> str:
            return "opaque-thing"

    line = json.loads(
        RedactingJsonFormatter().format(
            _record(
                money=Decimal("7.50"),
                at=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc),
                day=date(2026, 12, 1),
                inputs={"limits": (Decimal("1"), 2, True, None), 3: {"x"}},
                thing=Opaque(),
                ratio=1.5,
                bad=float("nan"),
            )
        )
    )
    assert line["money"] == "7.50"
    assert line["at"] == "2026-12-01T15:00:00+00:00"
    assert line["day"] == "2026-12-01"
    assert line["inputs"] == {"limits": ["1", 2, True, None], "3": ["x"]}
    assert line["thing"] == "opaque-thing"
    assert line["ratio"] == 1.5
    assert line["bad"] == "nan"


def test_a_self_referential_extra_is_bounded_not_a_recursion_error(
    handler: AppLogFileHandler, log_file: Path
) -> None:
    loop: list[Any] = []
    loop.append(loop)
    handler.handle(_record(inputs=loop))
    (line,) = _lines(log_file)
    assert line["message"] == "plain"
    depth, node = 0, line["inputs"]
    while isinstance(node, list):
        depth, node = depth + 1, node[0]
    assert node == logsetup.TOO_DEEP
    assert depth == logsetup.MAX_DEPTH


def test_an_extra_named_like_a_core_field_cannot_replace_it() -> None:
    line = json.loads(RedactingJsonFormatter().format(_record(level="spoofed", ts="spoofed")))
    assert line["level"] == "INFO"
    assert line["ts"] == "2026-12-01T15:00:00.250Z"
    assert line["extra_level"] == "spoofed" and line["extra_ts"] == "spoofed"


def test_an_exception_is_its_type_and_a_readable_list_of_lines(
    logger: logging.Logger, log_file: Path
) -> None:
    try:
        raise ValueError("first line\nsecond line")
    except ValueError:
        logger.exception("failed")
    (line,) = _lines(log_file)
    assert line["exc_type"] == "ValueError"
    lines = line["exc_traceback"]
    assert isinstance(lines, list) and all(isinstance(each, str) for each in lines)
    assert lines[0] == "Traceback (most recent call last):"
    assert any(each.startswith("  File ") for each in lines)  # indentation kept
    assert lines[-2:] == ["ValueError: first line", "second line"]


# ------------------------------------------------------------------- rule 6


def test_a_url_query_key_in_a_chained_httpx_error_appears_nowhere(
    logger: logging.Logger, log_file: Path
) -> None:
    """The FRED case: an httpx error names the URL, ``api_key=`` and all, and
    the key is one no variable of this process holds (rotated, another
    machine), so the literal pass cannot see it and no credential shape is
    short enough. Only the query-parameter shape stands between it and disk."""
    url = _fred_url(ROTATED_KEY)
    request = httpx.Request("GET", url)
    try:
        try:
            raise httpx.ConnectError(f"connection refused for url '{url}'", request=request)
        except httpx.ConnectError as cause:
            raise RuntimeError(f"fred_macro failed: GET {url}") from cause
    except RuntimeError:
        logger.exception("context job failed: %s", url, extra={"url": url})
    assert ROTATED_KEY not in _raw(log_file)
    (line,) = _lines(log_file)
    assert line["exc_type"] == "RuntimeError"
    # Still readable: the redaction takes the value, not the URL.
    assert "series_id=DGS10" in line["message"]
    assert f"api_key={REDACTED}" in line["message"]
    assert f"api_key={REDACTED}" in line["url"]
    assert any("httpx.ConnectError" in each for each in line["exc_traceback"])


@pytest.mark.parametrize(
    "name", ["api_key", "API_KEY", "apikey", "token", "access_token", "key", "secret"]
)
def test_each_credential_query_name_is_redacted_case_insensitively(name: str) -> None:
    text = f"GET https://example.test/v1/thing?symbol=AAPL&{name}={ROTATED_KEY}"
    line = json.loads(RedactingJsonFormatter().format(_record(msg=text)))
    assert ROTATED_KEY not in line["message"]
    assert line["message"].endswith(f"&{name}={REDACTED}")
    assert "symbol=AAPL" in line["message"]


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("https://x.test/y?series_id=A&amp;api_key={k}", "&amp;api_key="),
        ("https://x.test/y?a=1;token={k}", ";token="),
        ("https://x.test/y?api%5Fkey={k}", "?api%5Fkey="),
        ("https://x.test/r?next=https%3A%2F%2Fy%2Fz%3Fapi_key%3D{k}", "%3Fapi_key%3D"),
        ("https://x.test/r?next=https%3A%2F%2Fy%3Fa%3D1%26token%3D{k}", "%26token%3D"),
        ('{{"api_key": "{k}", "symbol": "AAPL"}}', '"api_key": "'),
        ('{{"token":"{k}"}}', '"token":"'),
        ("{{'X-Finnhub-Token': '{k}'}}", "'X-Finnhub-Token': '"),
        ("{{'APCA-API-SECRET-KEY': '{k}'}}", "'APCA-API-SECRET-KEY': '"),
        ("X-Finnhub-Token: {k}", "X-Finnhub-Token: "),
        ("Authorization: Bearer {k}", "Bearer "),
        ("{{'Authorization': 'Bearer {k}'}}", "Bearer "),
    ],
    ids=[
        "html_escaped_amp", "semicolon", "encoded_name", "nested_encoded_question",
        "nested_encoded_amp", "json_body", "json_compact", "header_repr",
        "alpaca_header_repr", "header_line", "bearer", "bearer_in_repr",
    ],
)
def test_a_credential_value_in_every_written_form_is_redacted(text: str, kept: str) -> None:
    """A key short of every credential shape and set in no variable, in each
    form a URL, a body or a header dump writes it: only the value goes."""
    rendered = text.format(k=ROTATED_KEY)
    line = json.loads(RedactingJsonFormatter().format(_record(msg=rendered)))
    assert ROTATED_KEY not in line["message"]
    assert f"{kept}{REDACTED}" in line["message"]


@pytest.mark.parametrize(
    "prose",
    [
        "cache key: AAPL missed",
        "the bearer of bad news",
        "Basic plan, 200 req/min",
        'quote "AAPL" key=AAPL',
        "token count 12; key AAPL",
    ],
)
def test_prose_that_names_a_credential_is_left_alone(prose: str) -> None:
    line = json.loads(RedactingJsonFormatter().format(_record(msg=prose)))
    assert line["message"] == prose


def test_key_equals_outside_a_query_string_is_left_alone() -> None:
    """The query shape needs ``?`` or ``&`` before the name, so prose that
    happens to say ``key=`` stays readable."""
    line = json.loads(RedactingJsonFormatter().format(_record(msg="cache key=AAPL missed")))
    assert line["message"] == "cache key=AAPL missed"


def test_a_short_env_secret_is_redacted_from_every_field_kind(
    logger: logging.Logger, log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The FeedConfigError case: a value echoed back as ``NAME='raw'``.
    Twenty lowercase characters, so only the literal pass catches it."""
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    secret = FAKE_FRED_KEY
    try:
        raise RuntimeError(f"FRED_API_KEY={secret!r} is not accepted")
    except RuntimeError:
        logger.exception(
            "echo %s",
            secret,
            extra={
                "inputs": secret,
                "nested": {"deeper": [secret, {secret: (secret,)}]},
            },
        )
    assert FAKE_FRED_KEY not in _raw(log_file)
    (line,) = _lines(log_file)
    assert line["message"] == f"echo {REDACTED}"
    assert line["inputs"] == REDACTED
    assert line["nested"] == {"deeper": [REDACTED, {REDACTED: [REDACTED]}]}
    assert f"RuntimeError: FRED_API_KEY='{REDACTED}' is not accepted" in line["exc_traceback"]


def test_an_env_secret_set_after_the_formatter_was_built_is_redacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """uvicorn builds the formatter at ``configure_logging()`` and loads
    ``--env-file`` after, so a value captured at construction would be empty."""
    formatter = RedactingJsonFormatter()
    monkeypatch.setenv("FINNHUB_API_KEY", FAKE_FRED_KEY)
    rendered = formatter.format(_record(msg="token %s", args=(FAKE_FRED_KEY,)))
    assert FAKE_FRED_KEY not in rendered
    monkeypatch.setenv("FINNHUB_API_KEY", ROTATED_KEY)
    rendered = formatter.format(_record(msg="token %s", args=(ROTATED_KEY,)))
    assert ROTATED_KEY not in rendered


def test_a_configured_webhooks_token_alone_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A message that echoes only the token, not the URL: ``url_secrets``
    expansion, as ``operator_text`` does it. The token is below the 32-run."""
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", FAKE_WEBHOOK)
    rendered = RedactingJsonFormatter().format(
        _record(msg="webhook answered 401 for token %s", args=(FAKE_WEBHOOK_TOKEN,))
    )
    assert FAKE_WEBHOOK_TOKEN not in rendered


def test_a_numeric_secret_is_redacted_from_a_number_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Numbers are written as numbers unless their text is redacted -- then the
    redacted text is written instead, so no value bypasses the scrubber by
    not being a string."""
    monkeypatch.setenv("MASSIVE_API_KEY", "98765432109876543210")
    line = json.loads(
        RedactingJsonFormatter().format(_record(n=98765432109876543210, m=42))
    )
    assert line["n"] == REDACTED
    assert line["m"] == 42


@pytest.mark.parametrize("shape", list(SHAPES.values()), ids=list(SHAPES))
@pytest.mark.parametrize("field", ["message", "extra_value", "extra_key", "nested", "exception"])
def test_a_credential_shape_is_redacted_in_each_field_kind(
    shape: str, field: str, logger: logging.Logger, log_file: Path
) -> None:
    """No variable is set: these are caught by shape alone."""
    if field == "message":
        logger.warning("posting to %s failed", shape)
    elif field == "extra_value":
        logger.warning("failed", extra={"target": shape})
    elif field == "extra_key":
        logger.warning("failed", extra={"by_target": {shape: 1}})
    elif field == "nested":
        logger.warning("failed", extra={"inputs": {"a": [{"b": (shape,)}]}})
    else:
        try:
            raise ConnectionError(f"posting to {shape} failed")
        except ConnectionError:
            logger.exception("failed")
    raw = _raw(log_file)
    assert shape not in raw
    assert REDACTED in raw


def test_the_stack_info_is_scrubbed_line_by_line(
    logger: logging.Logger, log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    record = _record(stack_info=f"Stack (most recent call last):\n  File x, line 1\n    f({FAKE_FRED_KEY!r})")
    logger.handlers[0].handle(record)
    (line,) = _lines(log_file)
    assert FAKE_FRED_KEY not in _raw(log_file)
    assert line["stack_info"][1] == "  File x, line 1"
    assert line["stack_info"][2] == f"    f('{REDACTED}')"


def test_a_secret_with_a_double_space_is_redacted_from_a_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scrubber collapses the text's whitespace, so the secret is
    collapsed the same way; otherwise this one never matches."""
    agent = "Fake  Research fake@example.test"
    monkeypatch.setenv("SEC_USER_AGENT", agent)
    rendered = RedactingJsonFormatter().format(
        _record(msg="SEC refused agent %s", args=(agent,), inputs={"agent": agent})
    )
    assert "fake@example.test" not in rendered
    line = json.loads(rendered)
    assert line["message"] == f"SEC refused agent {REDACTED}"
    assert line["inputs"] == {"agent": REDACTED}


def test_colliding_keys_after_scrubbing_keep_every_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two keys that scrub to the same text: neither value is dropped. The
    later one is prefixed ``extra_``, as a top-level extra named like a core
    field is."""
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    monkeypatch.setenv("FINNHUB_API_KEY", ROTATED_KEY)
    line = json.loads(
        RedactingJsonFormatter().format(
            _record(inputs={FAKE_FRED_KEY: 1, ROTATED_KEY: 2, 7: "int", "7": "str"})
        )
    )
    assert line["inputs"] == {
        REDACTED: 1,
        f"extra_{REDACTED}": 2,
        "7": "int",
        "extra_7": "str",
    }


def test_uvicorns_color_message_is_not_written_as_an_extra() -> None:
    """uvicorn attaches an ANSI-coloured copy of some messages as
    ``color_message``. It is a rendering hint, not an extra the call site
    meant: the line carries the message once."""
    line = json.loads(
        RedactingJsonFormatter().format(
            _record(msg="Uvicorn running", color_message="\x1b[1mUvicorn\x1b[0m running")
        )
    )
    assert "color_message" not in line
    assert line["message"] == "Uvicorn running"


# ----------------------------------------------- field-scoped shape exemptions

#: A canonical UUID, from ``tests/fixtures/alpaca/activities_fill.json``.
CANONICAL_UUID = "a9d576c2-d7da-5c87-b90a-ddfbd97c88c3"
#: Alpaca's activity id: 17 digits, ``::``, a canonical UUID (same fixture).
ALPACA_ACTIVITY_ID = f"20260910131125217::{CANONICAL_UUID}"
#: What ``AlpacaProvider`` mints for a re-planned stream subscription.
REPLAN_ID = f"{CANONICAL_UUID}#replan-1"
#: ``uuid.uuid4().hex``, as ``Notification.id`` is minted: version nibble ``4``
#: at index 12, variant ``8``-``b`` at index 16. Exactly a FRED key's shape too.
NOTIFICATION_HEX = "5f2c8e1a9b3d4c7e8f0a1b2c3d4e5f60"
#: ``hashlib.sha256(...).hexdigest()``, as a refusal's ``fingerprint`` is.
FINGERPRINT = hashlib.sha256(b"ledger\nunknown_intent\nactivity").hexdigest()
#: A snake_case name past the 32-character run.
LONG_EVENT = "sentiment_audit_shutdown_grace_expired"
#: 32 lowercase hex: a FRED key's shape, and set in no variable. No underscore
#: and no hyphen, so no exemption below admits it.
FRED_SHAPED_KEY = "deadbeef" * 4
#: 20 lowercase characters **with** underscores: it passes the snake_case
#: exemption, so only the literal pass stands between it and the file.
FAKE_SNAKE_KEY = "fake_fred_key_tests1"
#: A canonical UUID used as a credential value: passes the id exemption.
FAKE_UUID_SECRET = "0f0f0f0f-1e1e-4d4d-8c8c-0123456789ab"
#: A CHECK constraint name past the 32-character run, every segment under 20.
CONSTRAINT = "ck_ledger_rejection_source_is_a_known_vocabulary"

_ID_FIELDS = [
    "correlation_id",
    "previous_correlation_id",
    "order_id",
    "client_order_id",
    "activity_id",
    "notification_id",
    "position_id",
    "group_id",
    "shutdown_correlation_id",
]


def _rendered(**fields: Any) -> str:
    return RedactingJsonFormatter().format(_record(**fields))


def _exc_info(message: str) -> Any:
    try:
        raise RuntimeError(message)
    except RuntimeError:
        return sys.exc_info()


@pytest.mark.parametrize("field", _ID_FIELDS)
@pytest.mark.parametrize("value", [CANONICAL_UUID, ALPACA_ACTIVITY_ID, REPLAN_ID])
def test_an_id_in_any_field_named_like_one_is_kept_verbatim(field: str, value: str) -> None:
    """By field name: the UUID id fields and any ``*correlation_id``. A
    canonical UUID, Alpaca's activity form, and a re-plan suffix on either."""
    line = json.loads(_rendered(**{field: value}))
    assert line[field] == value


def test_ids_are_kept_at_any_depth_and_in_lists_and_tuples() -> None:
    """``ingest_refusal`` logs ``activity_ids`` as a list, and call sites nest
    ``activity_id`` and ``order_id`` inside ``inputs``."""
    replanned = f"{ALPACA_ACTIVITY_ID}#replan-12"
    line = json.loads(
        _rendered(
            activity_ids=[ALPACA_ACTIVITY_ID, replanned],
            order_ids=(CANONICAL_UUID,),
            inputs={
                "activity_id": ALPACA_ACTIVITY_ID,
                "order_id": CANONICAL_UUID,
                "legs": [{"order_id": REPLAN_ID}],
                "activity_ids": [[CANONICAL_UUID]],
            },
        )
    )
    assert line["activity_ids"] == [ALPACA_ACTIVITY_ID, replanned]
    assert line["order_ids"] == [CANONICAL_UUID]
    assert line["inputs"] == {
        "activity_id": ALPACA_ACTIVITY_ID,
        "order_id": CANONICAL_UUID,
        "legs": [{"order_id": REPLAN_ID}],
        "activity_ids": [[CANONICAL_UUID]],
    }


def test_unhyphenated_hex_is_redacted_in_every_field_notification_id_included() -> None:
    """``Notification.id`` is ``uuid.uuid4().hex`` for a ``String(32)`` column,
    which is exactly a FRED key's shape, so no field takes it -- not even
    ``notification_id``. Call sites log the hyphenated form instead."""
    for field in ("notification_id", "order_id", "notification_ids", "correlation_id", "detail"):
        assert json.loads(_rendered(**{field: NOTIFICATION_HEX}))[field] == REDACTED
    line = json.loads(_rendered(inputs={"notification_id": uuid.uuid4().hex}))
    assert line["inputs"] == {"notification_id": REDACTED}


def test_a_notification_id_logs_hyphenated_and_reads_back_to_the_row() -> None:
    """``notification_log_id`` writes the canonical UUID, which the id rule
    keeps verbatim and which converts back to the stored hex."""
    minted = [uuid.uuid4().hex for _ in range(64)]
    for each in minted:
        logged = json.loads(_rendered(notification_id=notification_log_id(each)))["notification_id"]
        assert logged != REDACTED
        assert uuid.UUID(logged).hex == each
    assert notification_log_id("ghost") == "ghost"


@pytest.mark.parametrize(
    "field", ["vendor_id", "other_id", "api_key_id", "article_id", "audit_run_id", "series_ids"]
)
def test_a_uuid_under_an_id_field_that_mints_none_is_redacted(field: str) -> None:
    """Not any ``*_id``: some vendors issue API keys as UUIDs, and one under
    ``vendor_id`` that the environment does not hold (rotated, or another
    machine's) would otherwise reach the file verbatim."""
    line = json.loads(_rendered(**{field: FAKE_UUID_SECRET}, inputs={field: [FAKE_UUID_SECRET]}))
    assert line[field] == REDACTED
    assert line["inputs"] == {field: [REDACTED]}


def test_a_fingerprint_is_kept_only_as_64_lowercase_hex_under_its_own_key() -> None:
    """``activity_rejection_source_unreadable`` logs a refusal's sha256."""
    line = json.loads(_rendered(fingerprint=FINGERPRINT, inputs={"fingerprint": FINGERPRINT}))
    assert line["fingerprint"] == FINGERPRINT
    assert line["inputs"] == {"fingerprint": FINGERPRINT}
    for value in (FINGERPRINT.upper(), FINGERPRINT[:-1], f"{FINGERPRINT}0", f" {FINGERPRINT}"):
        assert REDACTED in json.loads(_rendered(fingerprint=value))["fingerprint"]
    for field in ("digest", "fingerprint_id", "fingerprints", "order_id"):
        assert json.loads(_rendered(**{field: FINGERPRINT}))[field] == REDACTED


def test_a_uuid_outside_the_id_fields_is_still_redacted() -> None:
    line = json.loads(
        _rendered(
            id=CANONICAL_UUID,
            uuid=CANONICAL_UUID,
            identifier=CANONICAL_UUID,
            id_other=CANONICAL_UUID,
            detail=f"order {CANONICAL_UUID} refused",
            subjects=[CANONICAL_UUID],
            inputs={"symbol": CANONICAL_UUID, "legs": [CANONICAL_UUID]},
        )
    )
    for field in ("id", "uuid", "identifier", "id_other"):
        assert line[field] == REDACTED
    assert line["detail"] == f"order {REDACTED} refused"
    assert line["subjects"] == [REDACTED]
    assert line["inputs"] == {"symbol": REDACTED, "legs": [REDACTED]}


def test_a_set_of_ids_takes_no_exemption() -> None:
    """Lists and tuples only. A set gets the full scrub: over-redaction."""
    assert json.loads(_rendered(activity_ids={CANONICAL_UUID}))["activity_ids"] == [REDACTED]


def test_a_snake_case_event_rule_and_key_names_are_kept_verbatim() -> None:
    nested = "notification_delivery_soft_reference_count"
    line = json.loads(
        _rendered(event=LONG_EVENT, rule=LONG_EVENT, **{nested: 1}, inputs={nested: {nested: 2}})
    )
    assert line["event"] == LONG_EVENT
    assert line["rule"] == LONG_EVENT
    assert line[nested] == 1
    assert line["inputs"] == {nested: {nested: 2}}


def test_every_refusal_rule_renders_verbatim_as_rule() -> None:
    """``VoidRule.NOT_LATEST_NON_VOIDED_TERMINAL_RUN`` is 34 characters, so it
    read ``<redacted>`` before ``rule`` took the snake_case exemption."""
    from corollary.data.news.audit_void import VoidRule
    from corollary.engine.ingest import IngestRule
    from corollary.engine.ledger import RejectionRule

    values = [m.value for enum in (VoidRule, IngestRule, RejectionRule) for m in enum]
    assert "not_latest_non_voided_terminal_run" in values
    assert [v for v in values if json.loads(_rendered(rule=v))["rule"] != v] == []


def test_prose_in_rule_is_scrubbed_as_any_other_value() -> None:
    """Most ``rule`` values are sentences; the exemption is for a name."""
    prose = "a refusal is served under its own vocabulary or not at all"
    assert json.loads(_rendered(rule=prose))["rule"] == prose
    assert json.loads(_rendered(rule=f"refused {FRED_SHAPED_KEY}"))["rule"] == f"refused {REDACTED}"


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        (f"{'a' * 19}_{'b' * 19}", True),  # both segments at the 19 bound
        (f"{'a' * 20}_{'b' * 19}", False),  # first segment over it
        (f"{'a' * 19}_{'b' * 20}", False),  # a later segment over it
        (f"key_{FRED_SHAPED_KEY}", False),  # a key glued on by an underscore
        (f"refused_{ROTATED_KEY}_for_the_test", False),  # a 20-char key inside
    ],
)
def test_every_snake_case_segment_is_at_most_19_characters(name: str, kept: bool) -> None:
    """20 characters is the shortest key shape in play, so a 20-character
    segment is not a word. Pinned in each place the snake_case rule applies:
    ``event``, ``rule``, a top-level and a nested key name, and free text."""
    line = json.loads(_rendered(msg=f"saw {name}", event=name, rule=name, **{name: 1}, inputs={name: 2}))
    if kept:
        assert (line["event"], line["rule"], line[name], line["inputs"]) == (name, name, 1, {name: 2})
        assert line["message"] == f"saw {name}"
    else:
        assert (line["event"], line["rule"]) == (REDACTED, REDACTED)
        assert line[REDACTED] == 1 and line["inputs"] == {REDACTED: 2}
        assert line["message"] == f"saw {REDACTED}"


def _event_literals() -> list[tuple[str, str]]:
    """Every literal ``"event": "..."`` and ``event="..."`` under ``corollary/``."""
    keyed = re.compile(r"""["']event["']\s*:\s*["']([^"'\n]*)["']""")
    keyword = re.compile(r"""\bevent\s*=\s*["']([^"'\n]*)["']""")
    found: list[tuple[str, str]] = []
    for path in sorted((REPO_ROOT / "corollary").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        where = path.relative_to(REPO_ROOT).as_posix()
        found.extend((m.group(1), where) for p in (keyed, keyword) for m in p.finditer(text))
    return found


def test_every_event_literal_in_the_source_passes_the_snake_case_exemption() -> None:
    """A new event name a segment too long, or not snake_case, would read
    ``<redacted>`` in ``app.log`` once it reached 32 characters. Fail here
    instead, whatever its length today."""
    literals = _event_literals()
    assert len(literals) >= 300  # the scan is finding them, not passing on none
    failing = sorted({(v, w) for v, w in literals if not logsetup.SNAKE_CASE_NAME.fullmatch(v)})
    assert failing == []


def test_a_long_constraint_name_survives_in_free_text_beside_each_key(
    logger: logging.Logger, log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A traceback or message naming a constraint keeps the name, and the key
    beside it -- by literal or by shape -- is still redacted."""
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    keys = [FAKE_FRED_KEY, FRED_SHAPED_KEY, FAKE_ANTHROPIC_KEY, FAKE_KEY_ID]
    for key in keys:
        try:
            raise RuntimeError(f"CHECK constraint failed: {CONSTRAINT} near {key}")
        except RuntimeError:
            logger.exception("insert refused: %s %s", CONSTRAINT, key)
    raw = _raw(log_file)
    for key in keys:
        assert key not in raw
    for line in _lines(log_file):
        assert line["message"] == f"insert refused: {CONSTRAINT} {REDACTED}"
        assert f"RuntimeError: CHECK constraint failed: {CONSTRAINT} near {REDACTED}" in line[
            "exc_traceback"
        ]


@pytest.mark.parametrize(
    "text",
    [
        f"{CONSTRAINT}_{FRED_SHAPED_KEY}",  # glued on: one run, not snake_case
        f"GET /x?token={CONSTRAINT}",  # a credential-named query value
        f"GET /x?api_key=abc.{CONSTRAINT}",  # the query value runs past the '.'
        f"{FAKE_WEBHOOK}/{CONSTRAINT}",  # the rest of a webhook URL
        f"{FAKE_WEBHOOK}#{CONSTRAINT}",
    ],
)
def test_a_snake_case_run_another_shape_touches_is_not_kept_in_free_text(text: str) -> None:
    """Only the bare 32+ run is lifted. A run inside a query value, or inside
    what a webhook URL's shape takes, goes with the shape that took it."""
    line = json.loads(_rendered(msg=text, exc_info=_exc_info(text), stack_info=text))
    for rendered in (line["message"], *line["exc_traceback"], *line["stack_info"]):
        assert CONSTRAINT not in rendered
        for secret in (FRED_SHAPED_KEY, FAKE_WEBHOOK_TOKEN):
            assert secret not in rendered


def test_free_text_spares_only_wires_bare_long_run_shape() -> None:
    """If ``wire.py``'s 32+ run changes, it lands among the other shapes and
    nothing is spared any more. This fails, so the change is seen."""
    from corollary.wire import CREDENTIAL_SHAPES

    assert logsetup._LONG_RUN_PATTERN in [p.pattern for p in CREDENTIAL_SHAPES]
    assert len(logsetup._OTHER_SHAPES) == (
        len(logsetup.QUERY_SECRET_SHAPES) + len(CREDENTIAL_SHAPES) - 1
    )


def test_free_text_holding_the_placeholder_character_gets_the_full_scrub() -> None:
    text = f" {CONSTRAINT}"
    assert json.loads(_rendered(msg=text))["message"] == f" {REDACTED}"


def test_free_text_over_the_field_bound_is_bounded_and_still_redacted() -> None:
    text = f"{CONSTRAINT} " * 400 + FRED_SHAPED_KEY
    message = json.loads(_rendered(msg=text))["message"]
    assert len(message) <= logsetup.FIELD_MAX
    assert FRED_SHAPED_KEY not in message


@pytest.mark.parametrize(
    "value",
    [
        "0123456789abcdef0123456789abcdef",  # unhyphenated hex
        CANONICAL_UUID.upper(),
        f"{CANONICAL_UUID}x",
        f" {CANONICAL_UUID}",
        f"{CANONICAL_UUID}#replan-",
        f"{CANONICAL_UUID}#replan-x",
        f"{CANONICAL_UUID}#replan-1#replan-2",
        f"{CANONICAL_UUID}#replan-1234567890",  # a counter, not a digit string
        f"2026091013112521::{CANONICAL_UUID}",  # 16 digits
        f"202609101311252170::{CANONICAL_UUID}",  # 18 digits
        f"20260910131125217:{CANONICAL_UUID}",
        LONG_EVENT.replace("_", ""),  # no underscore: a FRED key's case
    ],
)
def test_a_near_miss_gets_the_full_scrub(value: str) -> None:
    line = json.loads(_rendered(correlation_id=value, event=value, rule=value))
    for field in ("correlation_id", "event", "rule"):
        assert line[field] != value.strip() and REDACTED in line[field]


_KEY_SHAPED = {
    "env_20_lowercase": FAKE_FRED_KEY,
    "env_20_snake_case": FAKE_SNAKE_KEY,
    "fred_shaped_32_hex": FRED_SHAPED_KEY,
    "anthropic": FAKE_ANTHROPIC_KEY,
    "alpaca_key_id": FAKE_KEY_ID,
}
_EXEMPT_PLACES = [
    *_ID_FIELDS,
    "fingerprint",
    "event",
    "rule",
    "nested_activity_id",
    "nested_order_id",
    "nested_notification_id",
    "nested_fingerprint",
    "activity_ids_list",
    "activity_ids_tuple",
    "nested_activity_ids_list",
    "key_top_level",
    "key_nested",
    "message",
    "exc_traceback",
    "stack_info",
]


def _place(where: str, value: str) -> dict[str, Any]:
    if where == "key_top_level":
        return {value: 1}
    if where == "key_nested":
        return {"inputs": {"a": {value: 1}}}
    if where.startswith("nested_") and where != "nested_activity_ids_list":
        return {"inputs": {where.removeprefix("nested_"): value}}
    if where == "activity_ids_list":
        return {"activity_ids": [CANONICAL_UUID, value]}
    if where == "activity_ids_tuple":
        return {"activity_ids": (value, CANONICAL_UUID)}
    if where == "nested_activity_ids_list":
        return {"inputs": {"activity_ids": [value]}}
    if where == "message":
        return {"msg": f"{CONSTRAINT} {value}"}
    if where == "exc_traceback":
        return {"exc_info": _exc_info(f"{CONSTRAINT} {value}")}
    if where == "stack_info":
        return {"stack_info": f"  File x, in {CONSTRAINT}\n    {value}"}
    return {where: value}


@pytest.mark.parametrize("where", _EXEMPT_PLACES)
@pytest.mark.parametrize("kind", list(_KEY_SHAPED), ids=list(_KEY_SHAPED))
def test_a_key_shaped_value_in_an_exempt_place_is_still_redacted(
    kind: str, where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exemptions are from the **shapes** only, and only for a value that
    is wholly an allowed shape. A key in the same place is caught: by the
    literal pass when the environment holds it, by shape when not."""
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    monkeypatch.setenv("MASSIVE_API_KEY", FAKE_SNAKE_KEY)
    value = _KEY_SHAPED[kind]
    rendered = _rendered(**_place(where, value))
    assert value not in rendered
    assert REDACTED in rendered


@pytest.mark.parametrize(
    ("field", "value", "secret"),
    [
        *(pytest.param(f, FAKE_UUID_SECRET, FAKE_UUID_SECRET, id=f) for f in _ID_FIELDS),
        pytest.param(
            "activity_id", f"20260910131125217::{FAKE_UUID_SECRET}", FAKE_UUID_SECRET,
            id="activity_form",
        ),
        pytest.param("correlation_id", f"{FAKE_UUID_SECRET}#replan-1", FAKE_UUID_SECRET, id="replan"),
        pytest.param("fingerprint", FINGERPRINT, FINGERPRINT, id="fingerprint"),
        pytest.param("event", f"{FAKE_SNAKE_KEY}_and_more_words", FAKE_SNAKE_KEY, id="event"),
        pytest.param("rule", f"{FAKE_SNAKE_KEY}_and_more_words", FAKE_SNAKE_KEY, id="rule"),
        pytest.param(
            "msg", f"{CONSTRAINT} {FAKE_SNAKE_KEY}_and_more_words_past_32", FAKE_SNAKE_KEY,
            id="free_text",
        ),
    ],
)
def test_an_exempt_shape_that_holds_a_current_credential_is_redacted(
    field: str, value: str, secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exemption lifts the shapes, never the literal pass."""
    monkeypatch.setenv("ALPACA_PAPER_SECRET_KEY", secret)
    rendered = _rendered(**{field: value})
    assert secret not in rendered
    assert REDACTED in rendered


def _registered_paths() -> list[str]:
    """Every path on ``dev_app``: the OpenAPI document (FastAPI 0.141 nests an
    included router as one ``_IncludedRouter`` entry, see
    ``tests/api/test_engine_routes.py``'s ``served_paths``), plus the
    top-level routes and the included routers' own, which reach the
    websocket route the OpenAPI document leaves out."""
    from corollary.api import dev_app

    paths = set(dev_app.openapi()["paths"])
    for route in dev_app.routes:
        path = getattr(route, "path", None)
        if isinstance(path, str):
            paths.add(path)
        original = getattr(route, "original_router", None)
        if original is not None:
            prefix = getattr(getattr(route, "include_context", None), "prefix", "") or ""
            for inner in original.routes:
                inner_path = getattr(inner, "path", None)
                if isinstance(inner_path, str):
                    paths.add(prefix + inner_path)
    return sorted(paths)


def test_every_registered_route_path_renders_verbatim_as_route() -> None:
    """No exemption covers ``route``: this pins that none is needed, because
    the ``{param}`` braces break every path's run below 32."""
    paths = _registered_paths()
    assert len(paths) >= 36 and "/api/ws" in paths
    changed = [p for p in paths if json.loads(_rendered(route=p))["route"] != p]
    assert changed == []


# ------------------------------------------------------------ format failure


class _Exploding:
    """An object whose text cannot be rendered, and whose failure names a secret."""

    def __str__(self) -> str:
        raise ValueError(f"refusing to render {FAKE_FRED_KEY}")

    __repr__ = __str__


def _assert_fallback(line: dict[str, Any], error_type: str) -> None:
    assert line["event"] == "log_format_failed"
    assert line["error_type"] == error_type
    assert set(line) == {"ts", "level", "logger", "event", "error_type"}


@pytest.mark.parametrize(
    ("emit", "error_type"),
    [
        (lambda log: log.info("distinctive-message %d", FAKE_FRED_KEY), "TypeError"),
        (lambda log: log.info("distinctive-message %s %s", FAKE_FRED_KEY), "TypeError"),
        (lambda log: log.info("distinctive-message %s", _Exploding()), "ValueError"),
        (
            lambda log: log.info("distinctive-message", extra={"thing": _Exploding()}),
            "ValueError",
        ),
        (
            lambda log: log.info("distinctive-message", extra={"m": {_Exploding(): 1}}),
            "ValueError",
        ),
    ],
    ids=["bad_percent_type", "too_few_args", "raising_str_arg", "raising_str_extra", "raising_key"],
)
def test_a_record_that_cannot_format_becomes_the_fallback_line(
    emit: Callable[[logging.Logger], None],
    error_type: str,
    logger: logging.Logger,
    log_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    emit(logger)  # nothing escapes: a raise here fails the test
    raw = _raw(log_file)
    assert "distinctive-message" not in raw
    assert FAKE_FRED_KEY not in raw
    assert "refusing to render" not in raw
    (line,) = _lines(log_file)
    _assert_fallback(line, error_type)
    assert line["level"] == "INFO"
    assert line["logger"] == "corollary.tests.logsetup"


def test_a_fallback_line_still_names_its_event_rule_and_correlation_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rejection whose message is broken still says which rejection, which
    rule and which decision (rule 8), scrubbed as ``_render`` would. Never
    the message, its args, or ``inputs``."""
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    record = _record(
        msg="distinctive-message %s for %s",
        args=(FAKE_FRED_KEY,),
        event="order_rejected",
        rule="max_daily_loss_pct",
        correlation_id=CANONICAL_UUID,
        inputs={"symbol": "distinctive-input", "key": FAKE_FRED_KEY},
    )
    rendered = RedactingJsonFormatter().format(record)
    assert "distinctive-" not in rendered and FAKE_FRED_KEY not in rendered
    line = json.loads(rendered)
    assert line["event"] == "log_format_failed" and line["error_type"] == "TypeError"
    assert line["original_event"] == "order_rejected"
    assert line["rule"] == "max_daily_loss_pct"
    assert line["correlation_id"] == CANONICAL_UUID
    assert "inputs" not in line


def test_a_fallback_lines_context_is_scrubbed_and_never_raises() -> None:
    record = _record(
        msg="%d",
        args=("x",),
        event=FRED_SHAPED_KEY,
        rule=_Exploding(),
        correlation_id=f"{CANONICAL_UUID} {FRED_SHAPED_KEY}",
    )
    line = json.loads(RedactingJsonFormatter().format(record))
    assert FRED_SHAPED_KEY not in json.dumps(line)
    assert REDACTED in line["original_event"] and REDACTED in line["correlation_id"]
    assert "rule" not in line  # not a string: left out


def test_even_a_record_with_broken_core_fields_formats_without_raising() -> None:
    record = _record(msg="distinctive-message %d", args=(FAKE_FRED_KEY,))
    record.created = "not-a-time"  # type: ignore[assignment]
    record.levelname = _Exploding()  # type: ignore[assignment]
    record.name = _Exploding()  # type: ignore[assignment]
    rendered = RedactingJsonFormatter().format(record)
    assert "distinctive-message" not in rendered and FAKE_FRED_KEY not in rendered
    line = json.loads(rendered)
    _assert_fallback(line, "TypeError")
    assert line["level"] == logsetup.UNAVAILABLE and line["logger"] == logsetup.UNAVAILABLE


# -------------------------------------------------------------- handleError


@pytest.mark.parametrize("handler_class", [AppLogFileHandler, RedactedStderrHandler])
def test_handle_error_writes_nothing_from_the_record(
    handler_class: type[logging.Handler],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The stdlib default prints the raw message and arguments to stderr."""
    built = (
        AppLogFileHandler(tmp_path / "app.log")
        if handler_class is AppLogFileHandler
        else RedactedStderrHandler(io.StringIO())
    )
    try:
        record = _record(msg="distinctive-message %s", args=(FAKE_FRED_KEY,))
        # Not an OSError: the file handler holds a record only when the
        # *write* failed (see the self-healing tests below).
        try:
            raise ValueError(f"disk full while writing {FAKE_FRED_KEY}")
        except ValueError:
            built.handleError(record)
    finally:
        built.close()
    err = capsys.readouterr().err
    assert FAKE_FRED_KEY not in err and "distinctive-message" not in err
    assert "disk full" not in err
    assert json.loads(err) == {"event": "log_write_failed", "error_type": "ValueError"}


def test_a_failing_write_holds_the_record_redacted_and_nothing_escapes(
    handler: AppLogFileHandler,
    logger: logging.Logger,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FRED_API_KEY", FAKE_FRED_KEY)
    class BrokenStream(io.StringIO):
        def write(self, text: str) -> int:
            raise OSError("the disk went away")

    if handler.stream is not None:  # opened lazily: delay=True
        handler.stream.close()
    handler.stream = BrokenStream()  # type: ignore[assignment]
    logger.info("distinctive-message %s", FAKE_FRED_KEY)
    # Nothing on stderr, nothing raised: the record is held, redacted.
    assert capsys.readouterr().err == ""
    assert handler.degraded
    held = _lines(handler.fallback_path)
    assert [line["event"] for line in held[:1]] == ["app_log_unwritable"]
    assert held[0]["error_type"] == "OSError"
    assert held[1]["message"] == f"distinctive-message {REDACTED}"
    assert FAKE_FRED_KEY not in _raw(handler.fallback_path)


# ------------------------------------------------------------ self-healing


class _Clock:
    """The handler's monotonic clock, moved by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _healing(
    log_file: Path, fallback: Path, **kwargs: Any
) -> tuple[AppLogFileHandler, _Clock, logging.Logger]:
    built = AppLogFileHandler(log_file, fallbackDir=fallback, recoverySeconds=30.0, **kwargs)
    built.setFormatter(RedactingJsonFormatter())
    clock = _Clock()
    built.clock = clock
    return built, clock, _detached("corollary.tests.healing", built)


def _block(path: Path) -> Path:
    """Put a regular file where ``path``'s directory should be."""
    path.parent.parent.mkdir(parents=True, exist_ok=True)
    path.parent.write_text("not a directory", encoding="utf-8")
    return path.parent


def _shape(lines: list[dict[str, Any]]) -> list[str]:
    """Each line as its event if it is the handler's own, else its message."""
    return [str(line.get("event") or line["message"]) for line in lines]


def _held_files(fallback: Path) -> list[Path]:
    return sorted(fallback.rglob("app.*.log*")) if fallback.is_dir() else []


def test_an_unwritable_log_holds_its_records_and_heals_itself_in_order(
    log_file: Path, fallback_dir: Path
) -> None:
    blocker = _block(log_file)
    built, clock, log = _healing(log_file, fallback_dir)
    try:
        log.info("one")
        log.info("two")
        assert built.degraded and not log_file.exists()
        blocker.unlink()  # whatever broke it is gone
        clock.now += 29
        log.info("three")  # inside the interval: not tried yet, still held
        assert built.degraded and not log_file.exists()
        clock.now += 2
        log.info("four")  # tried, works: everything held goes in first
        assert not built.degraded
    finally:
        built.close()
    lines = _lines(log_file)
    assert _shape(lines) == [
        "app_log_unwritable", "one", "two", "three", "app_log_recovered", "four",
    ]
    recovered = lines[4]
    assert recovered["records_held"] == 3 and recovered["records_dropped"] == 0
    assert recovered["error_type"] == lines[0]["error_type"]
    assert recovered["unwritable_since"] == lines[0]["ts"]
    assert _held_files(fallback_dir) == []


def test_the_live_file_is_tried_at_most_once_per_interval(
    log_file: Path, fallback_dir: Path
) -> None:
    log_file.mkdir(parents=True)  # the directory exists; the file cannot be opened
    built, clock, log = _healing(log_file, fallback_dir)
    opens = 0
    real_open = built._open

    def counting_open() -> Any:
        nonlocal opens
        opens += 1
        return real_open()

    built._open = counting_open  # type: ignore[method-assign]
    try:
        for i in range(50):
            log.info("record %d", i)
        assert opens == 1  # the failure itself; no retry per record
        clock.now += 31
        log.info("after the interval")
        assert opens == 2
    finally:
        built.close()
    assert len(_lines(next(iter(_held_files(fallback_dir))))) == 52  # marker + 51


def test_when_the_fallback_fails_too_records_wait_in_memory_and_still_heal(
    log_file: Path, fallback_dir: Path
) -> None:
    blocker = _block(log_file)
    fallback_dir.parent.mkdir(parents=True, exist_ok=True)
    fallback_dir.write_text("not a directory either", encoding="utf-8")
    built, clock, log = _healing(log_file, fallback_dir)
    try:
        log.info("one")
        log.info("two")
        assert built.degraded and not log_file.exists()
        blocker.unlink()
        clock.now += 31
        log.info("three")
    finally:
        built.close()
    lines = _lines(log_file)
    assert _shape(lines) == ["app_log_unwritable", "one", "two", "app_log_recovered", "three"]
    assert lines[3]["records_held"] == 2 and lines[3]["records_dropped"] == 0


def test_past_the_memory_bound_the_oldest_held_records_are_dropped_and_counted(
    log_file: Path, fallback_dir: Path
) -> None:
    blocker = _block(log_file)
    fallback_dir.parent.mkdir(parents=True, exist_ok=True)
    fallback_dir.write_text("not a directory either", encoding="utf-8")
    built, clock, log = _healing(log_file, fallback_dir, bufferMaxBytes=2000)
    try:
        for i in range(40):
            log.info("record %02d", i)
        blocker.unlink()
        clock.now += 31
        log.info("after")
    finally:
        built.close()
    lines = _lines(log_file)
    recovered = next(line for line in lines if line.get("event") == "app_log_recovered")
    kept = [line["message"] for line in lines if "event" not in line and line["message"] != "after"]
    assert recovered["records_held"] == 40
    # The newest are kept, contiguous, ending with the last one held.
    assert 0 < len(kept) < 40
    assert kept == [f"record {i:02d}" for i in range(40 - len(kept), 40)]
    # Every held line that did not survive is counted, the marker (oldest) included.
    marker_kept = "app_log_unwritable" in _shape(lines)
    assert recovered["records_dropped"] + len(kept) + marker_kept == 41
    assert lines[-1]["message"] == "after"


def test_a_fallback_left_by_an_earlier_run_is_merged_at_the_next_start(
    log_file: Path, fallback_dir: Path
) -> None:
    blocker = _block(log_file)
    earlier, _, log = _healing(log_file, fallback_dir)
    log.info("held by the earlier run")
    earlier.close()  # the process ends while degraded: its file stays
    [left] = _held_files(fallback_dir)
    left.rename(left.with_name("app.99999999.log"))  # another, ended, process
    blocker.unlink()

    later, _, log = _healing(log_file, fallback_dir)
    try:
        log.info("after the restart")
    finally:
        later.close()
    assert _shape(_lines(log_file)) == [
        "app_log_unwritable",
        "held by the earlier run",
        "app_log_recovered_from_earlier_run",
        "after the restart",
    ]
    assert _held_files(fallback_dir) == []


def test_held_records_only_merge_back_into_the_log_they_were_meant_for(
    tmp_path: Path, log_file: Path, fallback_dir: Path
) -> None:
    other = tmp_path / "elsewhere" / "logs" / "app.log"
    blocker = _block(other)
    theirs, _, log = _healing(other, fallback_dir)
    log.info("someone else's record")
    theirs.close()
    [left] = _held_files(fallback_dir)

    ours, _, log = _healing(log_file, fallback_dir)
    try:
        log.info("ours")
    finally:
        ours.close()
    assert _shape(_lines(log_file)) == ["ours"]
    assert left.exists()
    blocker.unlink()


# ---------------------------------------------------------------- rotation


def _rotating(
    path: Path, max_bytes: int = 400, backups: int = 2, retry_bytes: int = 1
) -> AppLogFileHandler:
    """``retry_bytes=1`` retries a failed rollover on every later record, which
    is what the tests of what a retry *does* want; the backoff is its own test."""
    built = AppLogFileHandler(
        path, maxBytes=max_bytes, backupCount=backups, retryBytes=retry_bytes
    )
    built.setFormatter(RedactingJsonFormatter())
    return built


def _slot(path: Path, index: int) -> Path:
    return path.with_name(f"{path.name}.{index}")


def _all_messages(path: Path, backups: int = 2) -> list[str]:
    found: list[str] = []
    for candidate in (*(_slot(path, i) for i in range(backups, 0, -1)), path):
        if candidate.exists():
            found.extend(line["message"] for line in _lines(candidate))
    return found


def test_the_default_destination_is_the_repo_logs_directory_not_the_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert logsetup.DEFAULT_LOG_FILE == REPO_ROOT / "logs" / "app.log"
    assert logsetup.DEFAULT_LOG_FILE.is_absolute()
    assert (logsetup.MAX_BYTES, logsetup.BACKUP_COUNT) == (10 * 1024 * 1024, 5)
    # Constructed with no filename, the handler uses the default and makes
    # its directory -- from anywhere.
    target = tmp_path / "elsewhere" / "logs" / "app.log"
    monkeypatch.setattr(logsetup, "DEFAULT_LOG_FILE", target)
    monkeypatch.chdir(tmp_path)
    built = AppLogFileHandler()
    try:
        assert Path(built.baseFilename) == target
        assert target.parent.is_dir()
        assert (built.maxBytes, built.backupCount) == (logsetup.MAX_BYTES, logsetup.BACKUP_COUNT)
        assert built.retryBytes == logsetup.ROLLOVER_RETRY_BYTES == 1024 * 1024
        assert built.encoding == "utf-8"
    finally:
        built.close()


def test_rotation_keeps_the_backups_it_is_configured_for(log_file: Path) -> None:
    built = _rotating(log_file)
    log = _detached("corollary.tests.rotation", built)
    try:
        for index in range(30):
            log.info("record %02d", index)
    finally:
        built.close()
    assert _slot(log_file, 1).exists() and _slot(log_file, 2).exists()
    assert not _slot(log_file, 3).exists()
    for path in (log_file, _slot(log_file, 1), _slot(log_file, 2)):
        assert path.stat().st_size <= 400
    messages = _all_messages(log_file)
    assert messages == sorted(messages)
    assert messages[-1] == "record 29"


def test_a_record_is_redacted_once_even_when_the_size_test_measures_it(
    log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stdlib's ``shouldRollover`` formats the record to measure it, then
    ``emit`` formats it again; on the event loop that was two full redactions
    per record. The handler reuses the first, and holds it no longer."""
    built = AppLogFileHandler(str(log_file))
    built.setFormatter(RedactingJsonFormatter())
    calls: list[str] = []
    real = RedactingJsonFormatter.format

    def counting(self: RedactingJsonFormatter, record: logging.LogRecord) -> str:
        calls.append(record.getMessage())
        return real(self, record)

    monkeypatch.setattr(RedactingJsonFormatter, "format", counting)
    try:
        for message in ("first", "second", "third"):  # the first finds an empty file
            built.handle(_record(msg=message))
        assert calls == ["first", "second", "third"]
        assert built._formatted is None
    finally:
        built.close()
    assert [line["message"] for line in _lines(log_file)] == ["first", "second", "third"]


def test_a_failed_rollover_keeps_appending_and_its_retries_eat_no_backup(
    log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses to rename a file another process holds open -- under
    ``--reload``, the reloader parent holds ``app.log`` all session -- so the
    rollover fails on every record from then on. Every record must still be
    written, and those retries must not shift the backups one place further
    each time: the stdlib's rollover does, and would leave one backup of five
    after four records."""
    built = _rotating(log_file, backups=3)
    log = _detached("corollary.tests.rotation", built)
    real_replace = os.replace
    refusing = {"on": False}

    def replace(src: Any, dst: Any) -> None:
        if refusing["on"] and os.fspath(src) == built.baseFilename:
            raise PermissionError(32, "The process cannot access the file")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    try:
        for index in range(20):
            log.info("before %02d", index)
        backups = {i: _slot(log_file, i).read_bytes() for i in (1, 2, 3)}
        refusing["on"] = True
        for index in range(20):
            log.info("held %02d", index)
        # Every record written, to the file that could not move.
        held = [line["message"] for line in _lines(log_file) if line["message"].startswith("held")]
        assert held == [f"held {index:02d}" for index in range(20)]
        assert log_file.stat().st_size > 400
        # The first attempt made room at .1, dropping the oldest exactly as a
        # successful rollover would; the nineteen retries after it moved
        # nothing.
        assert not _slot(log_file, 1).exists()
        assert _slot(log_file, 2).read_bytes() == backups[1]
        assert _slot(log_file, 3).read_bytes() == backups[2]
        # Released, the next record rotates.
        refusing["on"] = False
        log.info("after")
        assert [line["message"] for line in _lines(log_file)] == ["after"]
        assert _lines(_slot(log_file, 1))[-1]["message"] == "held 19"
        assert _slot(log_file, 2).read_bytes() == backups[1]
    finally:
        built.close()


def test_after_a_failed_rollover_the_next_attempt_waits_for_the_file_to_grow(
    log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reader tailing ``app.log`` without share-delete holds it for as long
    as it reads, so every record would retry -- and fail -- the rename. After
    a failure the handler waits until the file has grown by ``retryBytes``
    more, then tries once."""
    built = _rotating(log_file, max_bytes=400, backups=2, retry_bytes=1000)
    log = _detached("corollary.tests.rotation", built)
    real_replace = os.replace
    refusing = {"on": False}
    attempts: list[int] = []

    def replace(src: Any, dst: Any) -> None:
        if os.fspath(src) == built.baseFilename:
            attempts.append(os.path.getsize(built.baseFilename))
            if refusing["on"]:
                raise PermissionError(32, "The process cannot access the file")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    try:
        log.info("first")
        refusing["on"] = True
        for index in range(60):
            log.info("held %02d", index)
        held = [line["message"] for line in _lines(log_file) if line["message"].startswith("held")]
        assert held == [f"held {index:02d}" for index in range(60)]
        # One attempt at the bound, then one per further 1000 bytes -- never
        # one per record.
        assert len(attempts) >= 3
        assert attempts[0] < 400
        for earlier, later in zip(attempts, attempts[1:]):
            assert later >= earlier + 1000
        assert len(attempts) <= 1 + os.path.getsize(log_file) // 1000
        # Released, the next attempt rotates, and the attempts after a success
        # are back on the plain size bound.
        refusing["on"] = False
        before = len(attempts)
        for index in range(30):
            log.info("after %02d", index)
        assert len(attempts) > before
        assert _slot(log_file, 1).exists()
        assert os.path.getsize(log_file) <= 400
    finally:
        built.close()


def test_a_backup_that_cannot_move_keeps_writing_and_loses_nothing_more(
    log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A backup held open (an editor on ``app.log.2``): making room fails part
    way, and later attempts must not walk the chain again."""
    built = _rotating(log_file, backups=3)
    log = _detached("corollary.tests.rotation", built)
    real_replace = os.replace
    blocked = {"on": False}

    def replace(src: Any, dst: Any) -> None:
        if blocked["on"] and os.fspath(src) == os.fspath(_slot(log_file, 2)):
            raise PermissionError(32, "The process cannot access the file")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    try:
        for index in range(20):
            log.info("before %02d", index)
        backups = {i: _slot(log_file, i).read_bytes() for i in (1, 2, 3)}
        blocked["on"] = True
        for index in range(10):
            log.info("held %02d", index)
        held = [line["message"] for line in _lines(log_file) if line["message"].startswith("held")]
        assert held == [f"held {index:02d}" for index in range(10)]
        assert {i: _slot(log_file, i).read_bytes() for i in (1, 2, 3)} == backups
    finally:
        built.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file-sharing semantics")
def test_a_rollover_blocked_by_a_real_second_handle_keeps_writing(log_file: Path) -> None:
    """The same, with the real thing: a second open handle on Windows."""
    built = _rotating(log_file, max_bytes=300)
    log = _detached("corollary.tests.rotation", built)
    try:
        log.info("first")
        # Python's own open() takes no FILE_SHARE_DELETE: a reader like this
        # one defers the rename for as long as it holds the file.
        with open(log_file, "a", encoding="utf-8"):
            for index in range(10):
                log.info("held %02d", index)
            assert not _slot(log_file, 1).exists()
        messages = [line["message"] for line in _lines(log_file)]
        assert messages == ["first", *(f"held {index:02d}" for index in range(10))]
        log.info("after")
        assert _slot(log_file, 1).exists()
        assert [line["message"] for line in _lines(log_file)] == ["after"]
    finally:
        built.close()


# ------------------------------------------------------------ the dictConfig

_DICTCONFIG_PROBE = """
import json, logging, logging.config, sys
from pathlib import Path
import corollary.logsetup as logsetup

logsetup.DEFAULT_LOG_FILE = Path(sys.argv[2])
before = logging.getLogger("corollary.preexisting")
with open(sys.argv[1], encoding="utf-8") as config:
    logging.config.dictConfig(json.load(config))

def describe(handler):
    return {
        "class": type(handler).__name__,
        "level": logging.getLevelName(handler.level),
        "formatter": type(handler.formatter).__name__,
        "file": getattr(handler, "baseFilename", None),
        "to_stderr": getattr(handler, "stream", None) is sys.stderr,
        "max_bytes": getattr(handler, "maxBytes", None),
        "backups": getattr(handler, "backupCount", None),
    }

probe = logging.getLogger("corollary.probe")
probe.info("root info kept")
probe.debug("root debug dropped")
probe.warning("root warning kept")
logging.getLogger("uvicorn.error").info("uvicorn error info kept")
logging.getLogger("httpx").info("httpx info dropped")
logging.getLogger("httpx").warning("httpx warning kept")
logging.getLogger("httpcore").info("httpcore info dropped")
logging.getLogger("uvicorn.access").info("access info dropped")
root = logging.getLogger()
uvicorn_error = logging.getLogger("uvicorn.error")
uvicorn_access = logging.getLogger("uvicorn.access")
for handler in root.handlers:
    handler.flush()
print(json.dumps({
    "root_level": logging.getLevelName(root.level),
    "root_handlers": [describe(h) for h in root.handlers],
    "uvicorn_error_level": logging.getLevelName(uvicorn_error.level),
    "uvicorn_error_handlers": [describe(h) for h in uvicorn_error.handlers],
    "uvicorn_error_propagate": uvicorn_error.propagate,
    "uvicorn_access_level": logging.getLevelName(uvicorn_access.level),
    "uvicorn_access_handlers": [describe(h) for h in uvicorn_access.handlers],
    "uvicorn_access_propagate": uvicorn_access.propagate,
    "httpx_level": logging.getLevelName(logging.getLogger("httpx").level),
    "httpcore_level": logging.getLevelName(logging.getLogger("httpcore").level),
    "watchfiles_level": logging.getLevelName(logging.getLogger("watchfiles").level),
    "preexisting_disabled": before.disabled,
}))
"""


def test_the_shipped_config_is_what_the_spec_says() -> None:
    config = json.loads(LOG_CONFIG.read_text(encoding="utf-8"))
    assert config["disable_existing_loggers"] is False
    assert config["root"]["level"] == "INFO"
    # Access lines name every request URL, query string included. Pinned at
    # WARNING and kept off the root, so an interactive run without
    # --no-access-log does not write one per request. (--no-access-log also
    # empties its handlers after dictConfig.)
    assert config["loggers"]["uvicorn.access"] == {
        "level": "WARNING",
        "handlers": ["app_file", "stderr"],
        "propagate": False,
    }
    # The file handler carries no filename: the default is resolved from the
    # module, never from the launcher's cwd.
    # httpx logs every request URL at INFO; watchfiles logs every save under
    # --reload at INFO. Both are pinned at WARNING.
    for name in ("httpx", "httpcore", "watchfiles"):
        assert config["loggers"][name] == {"level": "WARNING"}, name
    file_handlers = [
        h for h in config["handlers"].values() if h["class"].endswith("AppLogFileHandler")
    ]
    assert len(file_handlers) == 1 and "filename" not in file_handlers[0]


def test_dictconfig_wires_the_file_and_stderr_handlers_and_the_pins(tmp_path: Path) -> None:
    target = tmp_path / "logs" / "app.log"
    result = subprocess.run(
        [sys.executable, "-c", _DICTCONFIG_PROBE, str(LOG_CONFIG), str(target)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS},
    )
    assert result.returncode == 0, result.stderr
    state = json.loads(result.stdout)
    file_handler = {
        "class": "AppLogFileHandler",
        "level": "INFO",
        "formatter": "RedactingJsonFormatter",
        "file": str(target),
        "to_stderr": False,
        "max_bytes": 10 * 1024 * 1024,
        "backups": 5,
    }
    stderr_handler = {
        "class": "RedactedStderrHandler",
        "level": "WARNING",
        "formatter": "RedactingJsonFormatter",
        "file": None,
        "to_stderr": True,
        "max_bytes": None,
        "backups": None,
    }
    assert state["root_level"] == "INFO"
    assert state["root_handlers"] == [file_handler, stderr_handler]
    assert state["uvicorn_error_level"] == "INFO"
    assert state["uvicorn_error_handlers"] == [file_handler, stderr_handler]
    assert state["uvicorn_error_propagate"] is False
    assert state["uvicorn_access_level"] == "WARNING"
    assert state["uvicorn_access_handlers"] == [file_handler, stderr_handler]
    assert state["uvicorn_access_propagate"] is False
    assert state["httpx_level"] == "WARNING"
    assert state["httpcore_level"] == "WARNING"
    assert state["watchfiles_level"] == "WARNING"
    assert state["preexisting_disabled"] is False

    written = [line["message"] for line in _lines(target)]
    # Once each -- uvicorn.error does not also propagate to the root.
    assert written == [
        "root info kept",
        "root warning kept",
        "uvicorn error info kept",
        "httpx warning kept",
    ]
    on_stderr = [json.loads(line)["message"] for line in result.stderr.splitlines()]
    assert on_stderr == ["root warning kept", "httpx warning kept"]


#: ``dictConfig`` the shipped file against a destination that cannot be
#: written, then emit. A raise from either is a non-zero exit, which is the
#: failure: under the launchers it would stop the unattended server starting.
_BAD_DESTINATION_PROBE = """
import json, logging, logging.config, sys
from pathlib import Path
import corollary.logsetup as logsetup

logsetup.DEFAULT_LOG_FILE = Path(sys.argv[2])
logsetup.DEFAULT_FALLBACK_DIR = Path(sys.argv[3])
with open(sys.argv[1], encoding="utf-8") as config:
    logging.config.dictConfig(json.load(config))
probe = logging.getLogger("corollary.probe")
probe.info("first record")
probe.warning("second record")
print(json.dumps({"configured": True}))
"""


def _run_bad_destination_probe(
    target: Path, fallback: Path
) -> tuple[list[dict[str, Any]], str]:
    result = subprocess.run(
        [
            sys.executable, "-c", _BAD_DESTINATION_PROBE,
            str(LOG_CONFIG), str(target), str(fallback),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS},
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {"configured": True}
    return [json.loads(line) for line in result.stderr.splitlines()], result.stderr


def _assert_held_not_lost(on_stderr: list[dict[str, Any]], raw: str, fallback: Path) -> None:
    """Neither record was lost or reported: both were held, through the
    shipped config, and the stderr handler kept working beside them."""
    assert [line for line in on_stderr if line.get("event") == "log_write_failed"] == []
    assert "first record" not in raw
    assert [line["message"] for line in on_stderr if "message" in line] == ["second record"]
    [held] = _held_files(fallback)
    assert _shape(_lines(held)) == ["app_log_unwritable", "first record", "second record"]


def _assert_healed_at_the_next_start(target: Path, fallback: Path) -> None:
    """Whatever broke the log is fixed; the next start writes the held
    records into it first, then its own, and leaves nothing held."""
    on_stderr, _ = _run_bad_destination_probe(target, fallback)
    assert [line["message"] for line in on_stderr if "message" in line] == ["second record"]
    assert _shape(_lines(target)) == [
        "app_log_unwritable",
        "first record",
        "second record",
        "app_log_recovered_from_earlier_run",
        "first record",
        "second record",
    ]
    assert _held_files(fallback) == []


def test_a_read_only_log_file_holds_its_records_and_heals_at_the_next_start(
    tmp_path: Path, fallback_dir: Path
) -> None:
    target = tmp_path / "logs" / "app.log"
    target.parent.mkdir()
    target.write_text("", encoding="utf-8")
    os.chmod(target, stat.S_IREAD)
    try:
        on_stderr, raw = _run_bad_destination_probe(target, fallback_dir)
    finally:
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
    _assert_held_not_lost(on_stderr, raw, fallback_dir)
    assert target.read_text(encoding="utf-8") == ""
    _assert_healed_at_the_next_start(target, fallback_dir)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows share modes")
def test_a_log_file_held_exclusively_holds_its_records_and_heals_at_the_next_start(
    tmp_path: Path, fallback_dir: Path
) -> None:
    """A handle opened with share mode 0 -- what an editor or a scanner that
    locks the file does -- makes every other open fail with a sharing
    violation, which Python raises as ``PermissionError``."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read_write, no_sharing, open_always, normal = 0xC0000000, 0, 4, 0x80
    target = tmp_path / "logs" / "app.log"
    target.parent.mkdir()
    handle = create(str(target), generic_read_write, no_sharing, None, open_always, normal, None)
    assert handle not in (None, ctypes.c_void_p(-1).value), ctypes.WinError(ctypes.get_last_error())
    try:
        with pytest.raises(PermissionError):
            open(target, "a", encoding="utf-8").close()
        on_stderr, raw = _run_bad_destination_probe(target, fallback_dir)
    finally:
        kernel32.CloseHandle(handle)
    _assert_held_not_lost(on_stderr, raw, fallback_dir)
    assert target.read_text(encoding="utf-8") == ""
    _assert_healed_at_the_next_start(target, fallback_dir)


def test_a_logs_path_that_is_a_regular_file_holds_its_records_and_heals_at_the_next_start(
    tmp_path: Path, fallback_dir: Path
) -> None:
    blocker = tmp_path / "logs"
    blocker.write_text("not a directory", encoding="utf-8")
    on_stderr, raw = _run_bad_destination_probe(blocker / "app.log", fallback_dir)
    _assert_held_not_lost(on_stderr, raw, fallback_dir)
    assert blocker.read_text(encoding="utf-8") == "not a directory"
    blocker.unlink()
    _assert_healed_at_the_next_start(blocker / "app.log", fallback_dir)


def test_importing_the_api_and_building_an_app_adds_no_root_handler() -> None:
    """D1: logging is the launcher's, never ``create_app()``'s. A fresh
    interpreter, because this one's root has pytest's handlers on it."""
    probe = (
        "import logging, json; "
        "import corollary.api; "
        "from corollary.api.app import create_app; "
        "create_app(); "
        "root = logging.getLogger(); "
        "print(json.dumps([len(root.handlers), root.level]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        env={k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS},
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [0, logging.WARNING]
