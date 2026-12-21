"""StockTwits symbol streams -- the entire StockTwits surface (step 9, S15).

One method, :meth:`StockTwitsProvider.stream`, issues one keyless
``GET /api/2/streams/symbol/{SYMBOL}.json`` and returns a typed page: each
message as ``(id, created_at, label)``, plus the cursor. Nothing else from the
response is kept. Message text and user fields are third-party users' content
and nothing downstream reads them (S2), so they are never parsed, stored,
logged or quoted in an error.

**The walk this serves (S2).** The caller stores one cursor per symbol and
asks for ``since=<cursor>``. The probe (spec *Constraints*, 2026-12-20) found
that ``since=X`` returns the 30 messages immediately *after* X, oldest of them
in id order, so advancing the stored cursor to the largest message id on
each page visits every message once. **This module decides nothing about the
cursor** (S2, U1): the store computes it from the messages and never reads
``cursor.since`` for it (U3). The page carries the vendor's ``cursor`` fields
only as served, each optional, for the store's mismatch log and its ``more``
reading. ``max`` pages backwards and is never sent from here; the walk has no
use for it. ``filter`` is not sent either: whether the default stream is
every message is the spec's *Not verified* 2, and U0's answer changes that one
parameter.

**Errors (S15, rule 8).** Every failure is a :class:`StockTwitsError` carrying
the HTTP status, the response's content type and the symbol, and its message
names all three. **It never quotes the body**:

- :class:`UnknownSymbol` -- a JSON 404 whose ``errors`` say *Symbol not
  found*, the probed answer for a symbol StockTwits does not list.
- :class:`Refused` -- a 429, a 403, or an HTML answer at any status (a
  Cloudflare challenge is HTML). The vendor declined to answer; slowing down
  is the caller's decision (S5).
- :class:`ShapeError` -- anything else: malformed JSON, a 200 that is neither
  JSON nor HTML, a 404 with any other error, a 5xx JSON, a redirect, a body
  with no ``messages`` array, a message whose id or time cannot be read, and
  a cursor field of the wrong type (``more`` not a boolean, ``since`` or
  ``max`` not an integer). A cursor field that is null or absent, or a
  ``cursor`` absent altogether, is not an error: it parses as ``None``.
- :class:`TransportFailed` -- no response at all. ``status`` and
  ``content_type`` are ``None``. Not named by S15, which only lists answers;
  without it a timeout would escape as a raw ``httpx`` error.

**Labels are reported, not fatal; ids and times are fatal.** The walk counts
by id and time and computes its cursor from the ids, so a page whose ids or
times cannot be read is refused whole and the stored cursor stays put. A label
it cannot read is S8's case: the message is counted as unlabelled, the page lists
it in :attr:`StreamPage.unknown_labels`, and the value is logged once per
provider as ``stocktwits_unknown_label``.

**Budget.** Every request draws one token from the shared limiter's
``api.stocktwits.com`` bucket (200 an hour, ``ratelimit.py``), before it is
sent. The user agent is ``httpx``'s default -- the one step 0 and the step 9
probe used -- and no other header, cookie or credential is set. This module
reads no environment variable.

Rule 9: a provider, not a job. It imports nothing from ``corollary.engine``
or ``corollary.api``.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

import httpx

from corollary.ratelimit import STOCKTWITS_HOST, HostRateLimiter, default_limiter
from corollary.wire import WireFormatError, as_datetime, decode_json

__all__ = [
    "STOCKTWITS_STREAM_URL",
    "Refused",
    "Sentiment",
    "ShapeError",
    "StockTwitsError",
    "StockTwitsProvider",
    "StreamCursor",
    "StreamMessage",
    "StreamPage",
    "TransportFailed",
    "UnknownLabel",
    "UnknownSymbol",
]

logger = logging.getLogger(__name__)

#: The symbol-stream endpoint, without the ``/{SYMBOL}.json`` tail.
STOCKTWITS_STREAM_URL: Final = f"https://{STOCKTWITS_HOST}/api/2/streams/symbol"

#: A ticker as it goes into the URL path: upper-case letters and digits, with
#: single dots or dashes between runs (``BRK.B`` resolves with its dot, per the
#: probe). Anything else -- a slash, a ``?``, ``..``, lower case -- could
#: reshape the request, so it is refused before a token is spent.
_SYMBOL: Final = re.compile(r"[A-Z0-9]+(?:[.\-][A-Z0-9]+)*")
_SYMBOL_MAX: Final = 20

#: The probed 404 message for a symbol StockTwits does not list.
_SYMBOL_NOT_FOUND: Final = "Symbol not found"

#: Bounds on vendor-supplied text that does reach a message or a log line: the
#: content-type header, and an unrecognised label value. Neither is a body.
_CONTENT_TYPE_MAX: Final = 100
_LABEL_VALUE_MAX: Final = 80

_TIMEOUT_SECONDS: Final = 15.0

#: Every way the JSON decoder refuses a body. ``decode_json`` converts only
#: ``JSONDecodeError`` (to ``WireFormatError``); an integer past Python's
#: 4,300-digit conversion limit raises a plain ``ValueError``, nesting past
#: the recursion limit a ``RecursionError``, and an exponent past ``Decimal``'s
#: range (every JSON float is parsed as a ``Decimal``) ``decimal.InvalidOperation``,
#: an ``ArithmeticError``. All of them are the vendor's malformed answer, so all
#: become :class:`ShapeError` and none escapes ``stream()`` untyped (pr-reviewer,
#: U1 gate round; the exponent, PR #66 review). ``WireFormatError`` is a
#: ``ValueError``; it is named for the reader.
_UNDECODABLE: Final = (WireFormatError, ValueError, RecursionError, ArithmeticError)


class Sentiment(StrEnum):
    """A message's self-applied label, ``entities.sentiment.basic``."""

    BULLISH = "Bullish"
    BEARISH = "Bearish"


@dataclass(frozen=True, slots=True)
class StreamMessage:
    """One message: what the walk counts by, and nothing else."""

    id: int
    #: Aware UTC, through ``wire.as_datetime``.
    created_at: datetime
    #: ``None`` is unlabelled: a null or absent sentiment, or an unknown one.
    label: Sentiment | None


@dataclass(frozen=True, slots=True)
class StreamCursor:
    """The vendor's ``cursor``, each field exactly as served, or ``None``.

    The probe found ``since`` is the page's newest id and ``max`` its oldest,
    but nothing here relies on it: the walk's cursor is the largest message id
    on the page, computed by the store (S2, U3), which also decides what an
    empty page or an absent ``more`` means. A field that is null or absent --
    or a ``cursor`` missing altogether -- is ``None``. An empty page's
    ``since`` was not probed (*Not verified* 10), so ``0`` is kept as ``0``.
    """

    more: bool | None
    since: int | None
    max: int | None


@dataclass(frozen=True, slots=True)
class UnknownLabel:
    """A label this module does not recognise, reported rather than dropped.

    ``value`` is the sentiment object (or, if ``entities`` itself is not an
    object, ``entities``) as compact JSON, cut to 80 characters.
    """

    message_id: int
    value: str


@dataclass(frozen=True, slots=True)
class StreamPage:
    """One answer from the stream, in the vendor's order (newest first)."""

    symbol: str
    messages: tuple[StreamMessage, ...]
    cursor: StreamCursor
    unknown_labels: tuple[UnknownLabel, ...]


# ---------------------------------------------------------------- errors


class StockTwitsError(RuntimeError):
    """Every StockTwits failure. Carries status, content type and symbol; never a body."""

    def __init__(
        self,
        reason: str,
        *,
        symbol: str,
        status: int | None,
        content_type: str | None,
    ) -> None:
        super().__init__(
            f"StockTwits stream {symbol}: {reason} "
            f"(status {status}, content type {content_type!r})"
        )
        self.symbol = symbol
        self.status = status
        self.content_type = content_type


class UnknownSymbol(StockTwitsError):
    """A JSON 404 *Symbol not found*: StockTwits does not list this symbol."""


class Refused(StockTwitsError):
    """A 429, a 403, or an HTML (challenge) answer: the vendor declined."""


class ShapeError(StockTwitsError):
    """An answer this module cannot read as a page, unknown symbol or refusal."""


class TransportFailed(StockTwitsError):
    """No response at all: a timeout, a refused connection, a TLS failure."""


# -------------------------------------------------------------- provider


class StockTwitsProvider:
    """Keyless StockTwits symbol streams, metered on the shared limiter.

    ``transport`` exists so tests can serve fixtures through an
    ``httpx.MockTransport`` and make no live call. The provider always builds
    its own client, so the headers on the wire are the ones tested.
    """

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        limiter: HostRateLimiter | None = None,
    ) -> None:
        # No headers, no cookies, no redirects followed: httpx's defaults.
        self._client = httpx.AsyncClient(
            transport=transport, timeout=_TIMEOUT_SECONDS, follow_redirects=False
        )
        self._limiter = limiter if limiter is not None else default_limiter()
        #: Unknown label values already logged by this provider (S8: once per value).
        self._logged_labels: set[str] = set()

    @property
    def limiter(self) -> HostRateLimiter:
        """The budget this provider spends against. Shared by default."""
        return self._limiter

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> StockTwitsProvider:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def stream(self, symbol: str, *, since: int | None = None) -> StreamPage:
        """One page of ``symbol``'s stream; ``since`` is sent exactly when given.

        Raises ``ValueError``/``TypeError`` for an argument that is not a
        ticker or a positive integer id, before any token is spent, and a
        :class:`StockTwitsError` subclass for every vendor-side failure.
        """
        _check_symbol(symbol)
        params: dict[str, str] = {}
        if since is not None:
            _check_since(since)
            params["since"] = str(since)

        await self._limiter.acquire(STOCKTWITS_HOST)
        try:
            response = await self._client.get(
                f"{STOCKTWITS_STREAM_URL}/{symbol}.json", params=params
            )
        except httpx.HTTPError as exc:
            # The exception's own text is not quoted: it is built from the
            # request and the transport, and the type is what a reader needs.
            raise TransportFailed(
                f"transport failure ({type(exc).__name__})",
                symbol=symbol,
                status=None,
                content_type=None,
            ) from None

        page = _read_response(symbol, response)
        for unknown in page.unknown_labels:
            self._report_unknown_label(symbol, unknown)
        return page

    def _report_unknown_label(self, symbol: str, unknown: UnknownLabel) -> None:
        if unknown.value in self._logged_labels:
            return
        self._logged_labels.add(unknown.value)
        logger.warning(
            "stocktwits label %s on %s message %d is not Bullish or Bearish; "
            "counted as unlabelled. Logged once per value per provider",
            unknown.value,
            symbol,
            unknown.message_id,
            extra={
                "event": "stocktwits_unknown_label",
                "rule": (
                    "S8: entities.sentiment.basic of Bullish or Bearish counts; "
                    "null or absent is unlabelled; any other value is unlabelled "
                    "and logged once per value"
                ),
                "symbol": symbol,
                "message_id": unknown.message_id,
                "value": unknown.value,
                "vendor": STOCKTWITS_HOST,
            },
        )


# --------------------------------------------------------------- reading


def _check_symbol(symbol: object) -> None:
    if not isinstance(symbol, str):
        raise TypeError(f"symbol must be a str, got {type(symbol).__name__}")
    if len(symbol) > _SYMBOL_MAX or _SYMBOL.fullmatch(symbol) is None:
        raise ValueError(
            f"{symbol!r} is not an upper-case ticker (letters and digits, single "
            f"dots or dashes between them, at most {_SYMBOL_MAX} characters)"
        )


def _check_since(since: object) -> None:
    # bool is an int subclass; a True cursor is a bug upstream, not id 1.
    if isinstance(since, bool) or not isinstance(since, int):
        raise TypeError(f"since must be an int message id, got {type(since).__name__}")
    if since < 1:
        raise ValueError(f"since must be a positive message id, got {since}")


def _media_type(content_type: str | None) -> str:
    if content_type is None:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def _bounded_content_type(response: httpx.Response) -> str | None:
    raw = response.headers.get("content-type")
    if raw is None:
        return None
    return " ".join(raw.split())[:_CONTENT_TYPE_MAX]


def _read_response(symbol: str, response: httpx.Response) -> StreamPage:
    status = response.status_code
    content_type = _bounded_content_type(response)
    media = _media_type(content_type)
    is_html = media in ("text/html", "application/xhtml+xml")
    is_json = media == "application/json" or media.endswith("+json")

    def fail(error: type[StockTwitsError], reason: str) -> StockTwitsError:
        return error(reason, symbol=symbol, status=status, content_type=content_type)

    if is_html:
        raise fail(Refused, "an HTML answer, not JSON (a challenge or an error page)")
    if status == 429:
        raise fail(Refused, "rate limited")
    if status == 403:
        raise fail(Refused, "forbidden")
    if status == 404:
        if is_json and _says_symbol_not_found(response.text):
            raise fail(UnknownSymbol, "symbol not found")
        raise fail(ShapeError, "a 404 that is not the JSON 'Symbol not found' answer")
    if status != 200:
        raise fail(ShapeError, "an unexpected status")
    if not is_json:
        raise fail(ShapeError, "a 200 whose content type is not JSON")

    try:
        payload = decode_json(response.text)
    except _UNDECODABLE:
        # The decoder's message is not quoted: a JSON error can carry a
        # fragment of the document around the fault.
        raise fail(ShapeError, "the body is not valid JSON") from None
    try:
        return _parse_page(symbol, payload)
    except _Malformed as exc:
        raise fail(ShapeError, str(exc)) from None


def _says_symbol_not_found(text: str) -> bool:
    try:
        payload = decode_json(text)
    except _UNDECODABLE:
        return False
    if not isinstance(payload, Mapping):
        return False
    errors = payload.get("errors")
    if not isinstance(errors, list):
        return False
    return any(
        isinstance(error, Mapping) and error.get("message") == _SYMBOL_NOT_FOUND
        for error in errors
    )


class _Malformed(Exception):
    """A page-shape fault, worded by this module: field paths, never values."""


def _parse_page(symbol: str, payload: Any) -> StreamPage:
    if not isinstance(payload, Mapping):
        raise _Malformed("the body is not a JSON object")
    rows = payload.get("messages")
    if not isinstance(rows, list):
        raise _Malformed("messages is not a list")

    messages: list[StreamMessage] = []
    unknown: list[UnknownLabel] = []
    for index, row in enumerate(rows):
        message, odd_label = _parse_message(index, row)
        messages.append(message)
        if odd_label is not None:
            unknown.append(odd_label)

    cursor = _parse_cursor(payload.get("cursor"))
    return StreamPage(
        symbol=symbol,
        messages=tuple(messages),
        cursor=cursor,
        unknown_labels=tuple(unknown),
    )


def _parse_cursor(raw: Any) -> StreamCursor:
    """The cursor as served; only a field of the wrong *type* is refused.

    No value rule: ``since`` may be ``0``, below the page's ids, or disagree
    with them, and it parses all the same. What that means is U3's call.
    """
    if raw is None:
        return StreamCursor(more=None, since=None, max=None)
    if not isinstance(raw, Mapping):
        raise _Malformed("cursor is not an object")
    more = raw.get("more")
    if more is not None and not isinstance(more, bool):
        raise _Malformed("cursor.more is not a boolean")
    return StreamCursor(
        more=more,
        since=_served_int(raw.get("since"), "cursor.since"),
        max=_served_int(raw.get("max"), "cursor.max"),
    )


def _served_int(raw: Any, where: str) -> int | None:
    """An integer or null, as served, with no range check."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise _Malformed(f"{where} is not an integer")
    return raw


def _id(raw: Any, where: str) -> int:
    """A message id: a positive integer, because the walk counts by it."""
    # decode_json leaves JSON integers as int; 1.0 arrives as Decimal and is refused.
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise _Malformed(f"{where} is not an integer id")
    if raw < 1:
        raise _Malformed(f"{where} is not a positive id")
    return raw


def _parse_message(index: int, row: Any) -> tuple[StreamMessage, UnknownLabel | None]:
    where = f"messages[{index}]"
    if not isinstance(row, Mapping):
        raise _Malformed(f"{where} is not an object")
    message_id = _id(row.get("id"), f"{where}.id")
    try:
        created_at = as_datetime(row.get("created_at"))
    except WireFormatError:
        raise _Malformed(f"{where}.created_at is not an RFC-3339 time") from None
    label, odd = _parse_label(row)
    return (
        StreamMessage(id=message_id, created_at=created_at, label=label),
        None if odd is None else UnknownLabel(message_id=message_id, value=odd),
    )


def _parse_label(row: Mapping[str, Any]) -> tuple[Sentiment | None, str | None]:
    """The label, and the unrecognised value to report if there is one.

    ``entities`` absent or null, and ``entities.sentiment`` absent or null,
    are unlabelled and unremarkable: 532 of 810 probed messages. Anything
    else that is not ``{"basic": "Bullish" | "Bearish"}`` is unlabelled and
    reported -- including the parent spec's reading, a bare string in
    ``entities.sentiment``, which the probe showed is not the shape.
    """
    entities = row.get("entities")
    if entities is None:
        return None, None
    if not isinstance(entities, Mapping):
        return None, _label_text(entities)
    sentiment = entities.get("sentiment")
    if sentiment is None:
        return None, None
    if isinstance(sentiment, Mapping):
        basic = sentiment.get("basic")
        if basic == Sentiment.BULLISH.value:
            return Sentiment.BULLISH, None
        if basic == Sentiment.BEARISH.value:
            return Sentiment.BEARISH, None
    return None, _label_text(sentiment)


#: The reported value for a label that cannot be re-encoded at all.
_UNSHOWABLE_LABEL: Final = "<unknown label too deeply nested to show>"


def _label_text(value: Any) -> str:
    """The unknown label as compact JSON, cut to 80 characters.

    A sentiment nested just under the decoder's depth limit decodes, then
    overflows the encoder here, which runs a few frames deeper (found probing
    the pr-reviewer's U1 finding: depth 16,864 escaped as ``RecursionError``).
    The label stays what S8 says it is, unlabelled and reported, under a fixed
    placeholder, rather than escaping ``stream()`` untyped.
    """
    try:
        text = json.dumps(value, sort_keys=True, default=str)
    except (ValueError, RecursionError):
        return _UNSHOWABLE_LABEL
    return text[:_LABEL_VALUE_MAX]
