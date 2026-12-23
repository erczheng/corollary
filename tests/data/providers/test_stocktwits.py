"""The StockTwits provider: step 9 U1, decision S15.

Every response is served from a fixture under ``tests/fixtures/stocktwits/``
or built inline, through an ``httpx.MockTransport``, so **no test here makes a
network call**. The fixtures are redacted to ids, times, labels, symbols and
cursors (S15), and :func:`test_no_fixture_carries_a_body_or_a_user_key` walks
them to keep it that way.
"""

from __future__ import annotations

import ast
import json
import logging
import re
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from corollary.data.providers.stocktwits import (
    STOCKTWITS_STREAM_URL,
    Refused,
    Sentiment,
    ShapeError,
    StockTwitsError,
    StockTwitsProvider,
    StreamCursor,
    StreamMessage,
    TransportFailed,
    UnknownLabel,
    UnknownSymbol,
)
from corollary.ratelimit import (
    STOCKTWITS_HOST,
    STOCKTWITS_REQUESTS_PER_HOUR,
    HostRateLimiter,
    default_limiter,
)
from corollary.wire import CREDENTIAL_SHAPES

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "tests" / "fixtures" / "stocktwits"
MODULE = REPO / "corollary" / "data" / "providers" / "stocktwits.py"

#: Text no error message may ever contain: it stands for a response body.
BODY_SENTINEL = "SENTINEL-BODY-TEXT-must-never-reach-a-message"

Handler = Callable[[httpx.Request], httpx.Response]


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


class RecordingLimiter(HostRateLimiter):
    """The real limiter, the real table, plus a record of every host drawn on."""

    def __init__(self) -> None:
        clock = FakeClock()
        super().__init__(clock=clock, sleep=clock.sleep)
        self.hosts: list[str] = []

    async def acquire(self, host: str, tokens: int = 1) -> None:
        self.hosts.append(host)
        await super().acquire(host, tokens)


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def serve(name: str) -> Handler:
    """Answer every request with the fixture's status, content type and payload."""
    fixture = load(name)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            fixture["status_code"],
            content=json.dumps(fixture["payload"]).encode("utf-8"),
            headers={"content-type": fixture["content_type"]},
        )

    return handler


def raw(status: int, content: str, content_type: str | None) -> Handler:
    headers = {} if content_type is None else {"content-type": content_type}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=content.encode("utf-8"), headers=headers)

    return handler


def make(
    handler: Handler,
    *,
    seen: list[httpx.Request] | None = None,
    limiter: HostRateLimiter | None = None,
) -> StockTwitsProvider:
    def recording(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return handler(request)

    return StockTwitsProvider(
        transport=httpx.MockTransport(recording),
        limiter=limiter if limiter is not None else RecordingLimiter(),
    )


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------ parsing


@pytest.mark.asyncio
async def test_the_recorded_page_parses_to_ids_aware_utc_times_labels_and_the_cursor() -> None:
    async with make(serve("p3_streams_symbol_sample.json")) as provider:
        page = await provider.stream("AAPL")

    assert page.symbol == "AAPL"
    assert page.cursor == StreamCursor(more=True, since=664979539, max=664970030)
    assert page.messages == (
        StreamMessage(664979539, utc("2026-09-24T03:17:56"), Sentiment.BULLISH),
        StreamMessage(664979417, utc("2026-09-24T03:13:00"), Sentiment.BULLISH),
        StreamMessage(664978761, utc("2026-09-24T02:50:08"), None),
        StreamMessage(664978271, utc("2026-09-24T02:33:50"), None),
        StreamMessage(664978106, utc("2026-09-24T02:28:22"), None),
    )
    for message in page.messages:
        assert message.created_at.utcoffset() is not None
        assert message.created_at.tzinfo == timezone.utc
        assert type(message.id) is int
    assert page.unknown_labels == ()


@pytest.mark.asyncio
async def test_every_label_shape_parses_and_an_unknown_one_is_unlabelled_and_reported() -> None:
    """S8: Bullish and Bearish count; null or absent is unlabelled; anything else
    is unlabelled **and reported**, on the page and in the log."""
    async with make(serve("hand_u1_since_labels.json")) as provider:
        page = await provider.stream("AAPL", since=672036330)

    labels = {message.id: message.label for message in page.messages}
    assert labels == {
        672036910: None,  # the parent spec's reading: a string in entities.sentiment
        672036871: None,  # {"basic": "Neutral"}
        672036805: None,  # entities without a sentiment key
        672036744: None,  # no entities at all
        672036690: None,  # sentiment null
        672036631: Sentiment.BEARISH,
        672036572: Sentiment.BULLISH,
    }
    assert page.unknown_labels == (
        UnknownLabel(672036910, '"Bullish"'),
        UnknownLabel(672036871, '{"basic": "Neutral"}'),
    )
    assert page.cursor == StreamCursor(more=True, since=672036910, max=672036572)


@pytest.mark.asyncio
async def test_an_unknown_label_is_logged_once_per_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """S8: *"logged once per value as stocktwits_unknown_label"*, so a vendor
    change is loud on its first page and not a log flood on every one after."""
    caplog.set_level(logging.WARNING, logger="corollary.data.providers.stocktwits")
    async with make(serve("hand_u1_since_labels.json")) as provider:
        first = await provider.stream("AAPL", since=672036330)
        second = await provider.stream("AAPL", since=672036330)

    records = [r for r in caplog.records if getattr(r, "event", None) == "stocktwits_unknown_label"]
    assert sorted(getattr(r, "value") for r in records) == ['"Bullish"', '{"basic": "Neutral"}']
    for record in records:
        assert getattr(record, "symbol") == "AAPL"
        assert getattr(record, "vendor") == STOCKTWITS_HOST
    # The page still reports it every time: the log is deduplicated, the data is not.
    assert first.unknown_labels == second.unknown_labels
    assert len(second.unknown_labels) == 2


@pytest.mark.asyncio
async def test_a_caught_up_page_says_more_false() -> None:
    async with make(serve("hand_u1_since_caught_up.json")) as provider:
        page = await provider.stream("AAPL", since=672082300)
    assert page.cursor == StreamCursor(more=False, since=672082417, max=672082305)
    assert [m.id for m in page.messages] == [672082417, 672082362, 672082305]
    assert [m.label for m in page.messages] == [None, Sentiment.BULLISH, None]


#: Testing, U1: an empty page parses with its cursor fields as given. The
#: fixture's own cursor, then hand-made variants. What any of it means to the
#: walk is U3's (S2); nothing here asserts a meaning.
_EMPTY_PAGE_CURSORS: dict[str, tuple[Any, StreamCursor]] = {
    "since-null": ({"more": False, "since": None, "max": None}, StreamCursor(False, None, None)),
    "since-zero": ({"more": False, "since": 0, "max": 0}, StreamCursor(False, 0, 0)),
    "since-absent": ({"more": False, "max": None}, StreamCursor(False, None, None)),
    "since-a-number": ({"more": False, "since": 672082417}, StreamCursor(False, 672082417, None)),
    "more-absent": ({"since": None, "max": None}, StreamCursor(None, None, None)),
    "more-true": ({"more": True, "since": None, "max": None}, StreamCursor(True, None, None)),
    "cursor-null": (None, StreamCursor(None, None, None)),
}


#: U0 item 5's two recorded empty pages (2026-12-21): HD asked from its own
#: newest id, and from the newest id on SPY's stream (*Not verified* 10).
RECORDED_EMPTY_PAGES = ("p9_empty_page_hd_own_id.json", "p9_empty_page_hd_spy_id.json")


@pytest.mark.parametrize("fixture", RECORDED_EMPTY_PAGES)
@pytest.mark.asyncio
async def test_a_recorded_empty_page_parses_to_no_messages(fixture: str) -> None:
    async with make(serve(fixture)) as provider:
        page = await provider.stream("HD", since=672104275)
    assert page.messages == ()
    assert page.unknown_labels == ()
    assert page.cursor == StreamCursor(more=False, since=None, max=None)


@pytest.mark.parametrize("variant", [*_EMPTY_PAGE_CURSORS, "cursor-absent"])
@pytest.mark.asyncio
async def test_an_empty_page_parses_with_its_cursor_fields_as_given(variant: str) -> None:
    payload = load(RECORDED_EMPTY_PAGES[0])["payload"]
    if variant == "cursor-absent":
        del payload["cursor"]
        expected = StreamCursor(None, None, None)
    else:
        payload["cursor"], expected = _EMPTY_PAGE_CURSORS[variant]
    async with make(raw(200, json.dumps(payload), "application/json")) as provider:
        page = await provider.stream("HD", since=672082417)
    assert page.messages == ()
    assert page.cursor == expected


@pytest.mark.parametrize(
    ("cursor", "expected"),
    [
        ({"more": True, "since": 0, "max": None}, StreamCursor(True, 0, None)),
        ({"more": True, "max": 672036572}, StreamCursor(True, None, 672036572)),
        ({"since": 672036910, "max": 672036572}, StreamCursor(None, 672036910, 672036572)),
        ({"more": True, "since": 1, "max": 1}, StreamCursor(True, 1, 1)),
        (None, StreamCursor(None, None, None)),
    ],
    ids=["since-zero", "since-absent", "more-absent", "since-disagrees-with-the-ids", "cursor-null"],
)
@pytest.mark.asyncio
async def test_a_page_with_messages_carries_its_cursor_as_served_without_judging_it(
    cursor: Any, expected: StreamCursor
) -> None:
    """S2/U1: the provider decides nothing about the cursor. The store
    computes it from the largest message id and logs a disagreement (U3), so
    a ``since`` that is 0, absent or wrong is passed through, not refused."""
    payload = load("hand_u1_since_labels.json")["payload"]
    payload["cursor"] = cursor
    async with make(raw(200, json.dumps(payload), "application/json")) as provider:
        page = await provider.stream("AAPL", since=672036330)
    assert page.cursor == expected
    assert len(page.messages) == 7


# ----------------------------------------------------------------- requests


@pytest.mark.asyncio
async def test_since_is_sent_exactly_when_given_and_max_never() -> None:
    seen: list[httpx.Request] = []
    async with make(serve("hand_u1_since_caught_up.json"), seen=seen) as provider:
        await provider.stream("AAPL")
        await provider.stream("AAPL", since=672082300)

    assert [r.method for r in seen] == ["GET", "GET"]
    assert [dict(r.url.params) for r in seen] == [{}, {"since": "672082300"}]
    for request in seen:
        assert request.url.scheme == "https"
        assert request.url.host == STOCKTWITS_HOST
        assert request.url.path == "/api/2/streams/symbol/AAPL.json"
        assert "max" not in request.url.params
        assert "filter" not in request.url.params
    assert STOCKTWITS_STREAM_URL == "https://api.stocktwits.com/api/2/streams/symbol"


@pytest.mark.asyncio
async def test_a_class_share_is_requested_with_its_dot() -> None:
    """``BRK.B`` resolves on StockTwits spelled with the dot (Constraints)."""
    seen: list[httpx.Request] = []
    async with make(serve("hand_u1_since_caught_up.json"), seen=seen) as provider:
        await provider.stream("BRK.B")
    assert seen[0].url.path == "/api/2/streams/symbol/BRK.B.json"


@pytest.mark.parametrize(
    "symbol", ["", "aapl", "../AAPL", "AAPL/x", "AAPL?max=1", "BRK..B", ".AAPL", "A" * 21]
)
@pytest.mark.asyncio
async def test_a_symbol_that_could_reshape_the_url_is_refused_before_any_request(
    symbol: str,
) -> None:
    seen: list[httpx.Request] = []
    limiter = RecordingLimiter()
    async with make(serve("hand_u1_since_caught_up.json"), seen=seen, limiter=limiter) as provider:
        with pytest.raises(ValueError):
            await provider.stream(symbol)
    assert seen == []
    assert limiter.hosts == []


@pytest.mark.parametrize("since", [0, -1, True, "672082300", 672082300.0])
@pytest.mark.asyncio
async def test_a_since_that_is_not_a_positive_integer_is_refused(since: Any) -> None:
    seen: list[httpx.Request] = []
    async with make(serve("hand_u1_since_caught_up.json"), seen=seen) as provider:
        with pytest.raises((TypeError, ValueError)):
            await provider.stream("AAPL", since=since)
    assert seen == []


@pytest.mark.asyncio
async def test_the_request_carries_httpx_default_user_agent_and_nothing_identifying() -> None:
    """S15: the agent step 0 and the spec probed; no browser string, no owner,
    no cookie, no credential."""
    seen: list[httpx.Request] = []
    async with make(serve("hand_u1_since_caught_up.json"), seen=seen) as provider:
        await provider.stream("AAPL")
    headers = seen[0].headers
    assert headers["user-agent"] == f"python-httpx/{httpx.__version__}"
    assert set(headers.keys()) <= {"host", "accept", "accept-encoding", "connection", "user-agent"}


@pytest.mark.asyncio
async def test_the_stocktwits_bucket_is_the_one_drawn_on() -> None:
    limiter = RecordingLimiter()
    async with make(serve("hand_u1_since_caught_up.json"), limiter=limiter) as provider:
        await provider.stream("AAPL")
        await provider.stream("AAPL", since=672082300)
    assert limiter.hosts == [STOCKTWITS_HOST, STOCKTWITS_HOST]
    bucket = limiter.bucket_for(STOCKTWITS_HOST)
    assert bucket.window_seconds == 3600.0
    assert bucket.refill_per_window == STOCKTWITS_REQUESTS_PER_HOUR
    assert bucket.available == bucket.capacity - 2


def test_the_default_limiter_is_the_process_wide_one() -> None:
    provider = StockTwitsProvider(transport=httpx.MockTransport(serve("hand_u1_since_caught_up.json")))
    assert provider.limiter is default_limiter()


# ------------------------------------------------------------------- errors


@pytest.mark.asyncio
async def test_a_404_symbol_not_found_raises_unknown_symbol() -> None:
    async with make(serve("hand_u1_symbol_not_found.json")) as provider:
        with pytest.raises(UnknownSymbol) as caught:
            await provider.stream("ZZZZQ")
    assert caught.value.symbol == "ZZZZQ"
    assert caught.value.status == 404
    assert caught.value.content_type == "application/json; charset=utf-8"


@pytest.mark.parametrize(
    ("status", "content_type", "body"),
    [
        (429, "application/json", json.dumps({"errors": [{"message": BODY_SENTINEL}]})),
        (429, None, BODY_SENTINEL),
        (403, "application/json; charset=utf-8", json.dumps({"errors": [{"message": BODY_SENTINEL}]})),
        (200, "text/html; charset=UTF-8", f"<html><title>Just a moment...</title>{BODY_SENTINEL}</html>"),
        (403, "text/html", f"<html>{BODY_SENTINEL}</html>"),
        (503, "text/html", f"<html>{BODY_SENTINEL}</html>"),
        (404, "text/html", f"<html>{BODY_SENTINEL}</html>"),
    ],
    ids=["429-json", "429-bare", "403-json", "200-html", "403-html", "503-html", "404-html"],
)
@pytest.mark.asyncio
async def test_a_refusal_raises_refused(status: int, content_type: str | None, body: str) -> None:
    async with make(raw(status, body, content_type)) as provider:
        with pytest.raises(Refused) as caught:
            await provider.stream("NVDA")
    assert caught.value.status == status
    assert caught.value.content_type == content_type
    assert caught.value.symbol == "NVDA"


@pytest.mark.parametrize(
    ("status", "content_type", "body"),
    [
        (200, "application/json", '{"cursor": {"more": tr'),
        (200, "application/json", "[]"),
        (200, "application/json", json.dumps({"cursor": {"more": False, "since": None, "max": None}})),
        (200, "application/json", json.dumps({"cursor": {"more": False}, "messages": None})),
        (200, "application/json", json.dumps({"cursor": [], "messages": []})),
        (200, "application/json", json.dumps({"cursor": {"more": "yes"}, "messages": []})),
        (200, "application/json", json.dumps({"cursor": {"more": True, "since": 1.5, "max": 1}, "messages": []})),
        (200, "application/json", json.dumps({"cursor": {"more": False, "since": True, "max": None}, "messages": []})),
        (200, "application/json", json.dumps({"cursor": {"more": False, "since": "2", "max": None}, "messages": []})),
        (200, "application/json", json.dumps({"cursor": {"more": False, "since": 2, "max": 2}, "messages": {}})),
        (200, "application/json", json.dumps({"cursor": {"more": False, "since": 2, "max": 2}, "messages": [7]})),
        (
            200,
            "application/json",
            json.dumps({"cursor": {"more": False, "since": 2, "max": 2},
                        "messages": [{"id": "2", "created_at": "2026-12-18T18:21:04Z"}]}),
        ),
        (
            200,
            "application/json",
            json.dumps({"cursor": {"more": False, "since": 2, "max": 2},
                        "messages": [{"id": 0, "created_at": "2026-12-18T18:21:04Z"}]}),
        ),
        (
            200,
            "application/json",
            json.dumps({"cursor": {"more": False, "since": 2, "max": 2},
                        "messages": [{"id": 2, "created_at": BODY_SENTINEL}]}),
        ),
        (
            200,
            "application/json",
            json.dumps({"cursor": {"more": False, "since": 2, "max": 2},
                        "messages": [{"id": 2}]}),
        ),
        (200, "text/plain", json.dumps({"cursor": {"more": False}, "messages": []})),
        (200, None, json.dumps({"cursor": {"more": False}, "messages": []})),
        (404, "application/json", json.dumps({"errors": [{"message": BODY_SENTINEL}]})),
        (404, "application/json", BODY_SENTINEL),
        (500, "application/json", json.dumps({"errors": [{"message": BODY_SENTINEL}]})),
        (301, "application/json", "{}"),
    ],
    ids=[
        "malformed-json", "not-an-object", "no-messages-array", "messages-null",
        "cursor-not-object", "more-not-bool", "since-not-int", "since-bool", "since-string",
        "messages-not-list", "message-not-object", "id-not-int", "id-zero",
        "created-at-not-a-time", "created-at-missing", "200-text-plain",
        "200-no-content-type", "404-other-message", "404-not-json", "500", "redirect",
    ],
)
@pytest.mark.asyncio
async def test_anything_else_raises_the_shape_error(
    status: int, content_type: str | None, body: str
) -> None:
    async with make(raw(status, body, content_type)) as provider:
        with pytest.raises(ShapeError) as caught:
            await provider.stream("NVDA")
    assert caught.value.status == status
    assert caught.value.symbol == "NVDA"


#: Bodies the JSON decoder refuses with something other than
#: ``JSONDecodeError``; ``wire.decode_json`` converts these too. An
#: integer past Python's 4,300-digit conversion limit raises a plain
#: ``ValueError``; nesting past the recursion limit raises ``RecursionError``;
#: an exponent too large for ``Decimal`` (every JSON float is parsed as one)
#: raises ``decimal.InvalidOperation``, an ``ArithmeticError``.
#: Each must still surface as the typed shape error, or a per-symbol job that
#: catches ``StockTwitsError`` loses its whole run to one answer (pr-reviewer,
#: U1 gate round; the exponent, PR #66 review).
_UNDECODABLE_BODIES: dict[str, str] = {
    "huge-integer": '{"messages": [], "errors": [{"message": "Symbol not found"}], "n": '
    + "9" * 5000
    + "}",
    "deep-nesting": "[" * 200_000 + "]" * 200_000,
    "deep-nesting-100000": "[" * 100_000 + "]" * 100_000,
    "overflowing-exponent": '{"messages": [], "errors": [{"message": "Symbol not found"}], '
    '"n": 1e999999999999999999999}',
}


@pytest.mark.parametrize("status", [200, 404], ids=["200-page", "404-not-found"])
@pytest.mark.parametrize("kind", list(_UNDECODABLE_BODIES))
@pytest.mark.asyncio
async def test_a_body_the_decoder_refuses_outright_raises_the_shape_error(
    kind: str, status: int
) -> None:
    async with make(raw(status, _UNDECODABLE_BODIES[kind], "application/json")) as provider:
        with pytest.raises(ShapeError) as caught:
            await provider.stream("NVDA")
    assert caught.value.status == status
    assert caught.value.symbol == "NVDA"
    assert "9999" not in str(caught.value)
    assert "[[[[" not in str(caught.value)


@pytest.mark.parametrize("failure", [RecursionError, ValueError])
@pytest.mark.asyncio
async def test_an_unknown_label_that_cannot_be_re_encoded_is_still_reported_not_raised(
    failure: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sentiment nested just under the decoder's limit decodes, then
    overflows ``json.dumps`` in the label report (depth 16,864 on the probe
    machine; stack-dependent, so forced here). S8: still unlabelled, still
    reported, never an untyped escape from ``stream()``."""
    body = json.dumps({
        "cursor": {"more": False},
        "messages": [{"id": 5, "created_at": "2026-12-18T18:21:04Z",
                      "entities": {"sentiment": [[[]]]}}],
    })

    def overflow(*args: Any, **kwargs: Any) -> str:
        raise failure("forced")

    async with make(raw(200, body, "application/json")) as provider:
        monkeypatch.setattr(json, "dumps", overflow)
        page = await provider.stream("NVDA")
    assert page.messages[0].label is None
    assert page.unknown_labels == (
        UnknownLabel(5, "<unknown label too deeply nested to show>"),
    )


@pytest.mark.asyncio
async def test_a_transport_failure_raises_a_stocktwits_error_without_a_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(BODY_SENTINEL, request=request)

    async with make(handler) as provider:
        with pytest.raises(TransportFailed) as caught:
            await provider.stream("NVDA")
    assert isinstance(caught.value, StockTwitsError)
    assert caught.value.status is None
    assert caught.value.symbol == "NVDA"
    assert BODY_SENTINEL not in str(caught.value)


def _error_cases() -> Iterator[tuple[Handler, type[StockTwitsError]]]:
    sentinel_json = json.dumps({"errors": [{"message": BODY_SENTINEL}]})
    yield raw(429, sentinel_json, "application/json"), Refused
    yield raw(403, sentinel_json, "application/json"), Refused
    yield raw(200, f"<html>{BODY_SENTINEL}</html>", "text/html"), Refused
    yield raw(404, sentinel_json, "application/json"), ShapeError
    yield raw(500, sentinel_json, "application/json"), ShapeError
    yield raw(200, '{"x": "' + BODY_SENTINEL, "application/json"), ShapeError
    yield raw(
        200,
        json.dumps({"cursor": {"more": False, "since": 2, "max": 2},
                    "messages": [{"id": 2, "created_at": BODY_SENTINEL}]}),
        "application/json",
    ), ShapeError
    yield serve("hand_u1_symbol_not_found.json"), UnknownSymbol


@pytest.mark.asyncio
async def test_every_error_carries_status_content_type_and_symbol_and_never_a_body() -> None:
    """Rule 8, U1: the message names the status, the content type and the
    symbol, so a stalled walk is diagnosable from its log line alone; it never
    quotes the body, which is third-party users' content (S2)."""
    for handler, expected in _error_cases():
        async with make(handler) as provider:
            with pytest.raises(expected) as caught:
                await provider.stream("NVDA" if expected is not UnknownSymbol else "ZZZZQ")
        error = caught.value
        text = str(error)
        assert BODY_SENTINEL not in text
        assert all(BODY_SENTINEL not in str(arg) for arg in error.args)
        assert error.__cause__ is None or BODY_SENTINEL not in str(error.__cause__)
        assert error.symbol in text
        assert str(error.status) in text
        assert str(error.content_type) in text


# -------------------------------------------------------- module boundaries


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
    return names


def test_the_provider_imports_nothing_from_the_engine_or_the_api() -> None:
    """U1's rule 9 line: a provider, not a job; it cannot reach halt state."""
    for name in _imports(MODULE):
        assert not name.startswith(("corollary.engine", "corollary.api")), name


def test_the_provider_reads_no_environment_variable() -> None:
    """S15: keyless, so ``.env.example`` gains nothing and nothing reads one."""
    assert "os" not in _imports(MODULE)
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)
        assert name not in {"environ", "getenv", "environb"}, ast.dump(node)


# ------------------------------------------------------------------ fixtures


def _walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _walk_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_keys(item)


def _fixture_files() -> list[Path]:
    files = sorted(FIXTURES.glob("*.json"))
    assert files, "no StockTwits fixtures found"
    return files


def test_no_fixture_carries_a_body_or_a_user_key() -> None:
    """S15: redacted to ids, times, labels, symbols and cursors."""
    for path in _fixture_files():
        keys = set(_walk_keys(json.loads(path.read_text(encoding="utf-8"))))
        assert "body" not in keys, path.name
        assert "user" not in keys, path.name


def test_every_fixture_message_holds_only_the_redacted_fields() -> None:
    allowed = {"id", "created_at", "entities", "symbols"}
    for path in _fixture_files():
        payload = json.loads(path.read_text(encoding="utf-8")).get("payload")
        if not isinstance(payload, dict):
            continue
        messages = payload.get("messages", [])
        # U0 item 5 keeps an odd empty-page shape as served: ``null``, a
        # number, or a string (an object or array it redacts to a "<dict>" or
        # "<list>" tag). That scalar is the evidence, so it is skipped here.
        # Anything else under ``messages`` -- an object, a list of non-objects
        # -- is still refused. The key and credential scans above and below
        # walk the whole payload whatever it holds.
        if messages is None or isinstance(messages, (bool, int, float, str)):
            continue
        assert isinstance(messages, list), (path.name, type(messages).__name__)
        for message in messages:
            assert isinstance(message, dict), (path.name, type(message).__name__)
            assert set(message) <= allowed, (path.name, sorted(set(message) - allowed))
            for symbol in message.get("symbols", []):
                assert set(symbol) == {"symbol"}, path.name


_FULL_SHA = re.compile(r"\b[0-9a-f]{40}\b")

#: Exact strings the generic 32-character run in ``CREDENTIAL_SHAPES`` matches
#: and that are not credentials. One entry: a standard response-header name
#: that step 0's poll summary lists among the headers it saw.
_KNOWN_NOT_CREDENTIALS = frozenset({"x-permitted-cross-domain-policies"})


def test_no_fixture_carries_a_credential_shape_or_a_full_sha() -> None:
    for path in _fixture_files():
        text = path.read_text(encoding="utf-8")
        for pattern in CREDENTIAL_SHAPES:
            hits = {m.group() for m in pattern.finditer(text)} - _KNOWN_NOT_CREDENTIALS
            assert not hits, (path.name, pattern.pattern, sorted(hits))
        assert _FULL_SHA.search(text) is None, path.name
