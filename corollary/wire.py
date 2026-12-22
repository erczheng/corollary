"""The HTTP response boundary -- exact-``Decimal`` decoding, and what a failed
response may write to a log. Vendor-neutral.

Vendor-neutral on purpose, the same way :mod:`corollary.instruments` and
:mod:`corollary.calendars` are: RFC-3339 timestamps, money-as-a-string and
money-as-a-JSON-number are facts about HTTP APIs rather than about Alpaca, so
this sits outside ``data/providers/`` and the next provider gets it for free.

**Why this module exists at all.** Two files in this codebase talk to a vendor
over HTTP -- ``data/providers/alpaca.py`` for market data and
``engine/execution/alpaca.py`` for the trading API -- and both have to convert
the same three kinds of value:

* a price into an exact :class:`~decimal.Decimal`,
* an RFC-3339 stamp with **nanosecond** precision into an aware UTC
  ``datetime``, which is thirty lines of fiddly truncation that must not exist
  twice,
* a count into an ``int`` where absent stays absent rather than becoming 0.

The alternative was one of them importing the other's privates, which would
have made the market-data provider a dependency of the broker for no reason
either of them chose.

The decisive rule, restated here because this is where it is enforced
--------------------------------------------------------------------

CLAUDE.md: *"Money as ``Decimal``, never ``float``."* :func:`decode_json` is
the only sanctioned entry point for a response body, and ``json.loads(text,
parse_float=Decimal)`` is the whole reason: ``4.15`` becomes
``Decimal('4.15')`` having never existed as an IEEE double. ``httpx``'s
``response.json()`` offers no hook for this, so calling it anywhere on a money
path loses precision before any of our code sees the number.

That matters on **both** hosts, not only the market-data one. The trading API
returns money as strings (``"avg_entry_price": "8.21"``), which is the easy
case -- but ``GET /v2/account/portfolio/history`` returns bare JSON numbers
(``"base_value": 8413.04``, ``"equity": [8425.21, ...]``), so a trading-side
parser that skipped ``parse_float=Decimal`` on the grounds that "the trading
API sends strings" would put the entire equity curve through doubles.

:func:`as_decimal` **raises on a ``float``** rather than converting one. By the
time a ``Decimal`` could be reconstructed from ``4.15`` the precision is
already gone, so a bypassed decoder has to be loud. That raise is the tripwire
for the whole arrangement.

Error types
-----------

Malformed *data* raises :class:`WireFormatError`; a wrong Python *type* raises
``TypeError``, because that means the decoder was bypassed rather than that
the vendor sent something odd. Each caller re-labels the former as its own
vendor-boundary error through :func:`translating`, so ``ProviderError`` keeps
meaning what it means inside the data provider and ``BrokerError`` keeps
meaning what it means inside the broker.

The other half of the boundary: the body of a response that *failed*
---------------------------------------------------------------------

:func:`vendor_detail` is the same boundary seen from the error path. A 4xx
body is still a response body -- it simply does not decode into anything, so
it gets quoted into an exception message instead, and an exception message is
log output. Rule 6 says *"No keys in code, in tests, in fixtures, or in log
output"*, and both vendor files send ``APCA-API-KEY-ID`` and
``APCA-API-SECRET-KEY`` on every request, so anything in front of the vendor
that reflects request headers into an error page writes a credential into a
body one of them then interpolates verbatim.

It lives here rather than in either vendor file for the reason the coercions
do: the market-data provider and the broker need identical treatment, and the
alternative was one of them importing the other's privates. It was in
``engine/execution/alpaca.py`` first, where the provider could not reach it --
and the provider's ``_get`` correspondingly had no redaction and no bound at
all.

**One honest wrinkle in the "vendor-neutral" claim.** ``_ACCOUNT_NUMBER``
matches the shape of an *Alpaca paper* account number. Truncating and stripping
a caller-supplied secret are facts about logging; ``PA`` plus ten characters is
a fact about one vendor. It sits here anyway because both vendor files need
exactly it, and a third module holding one regex is worse than one stated
exception. A second provider widens ``_ACCOUNT_NUMBER`` -- today a single
``re.compile`` at the foot of this module, not a tuple -- into an alternation,
rather than forking the function.
"""

import functools
import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Final, TypeVar
from urllib.parse import urlsplit

import msgpack

__all__ = [
    "CREDENTIAL_SHAPES",
    "ERROR_BODY_MAX",
    "MAX_ADJUSTED_EXPONENT",
    "MAX_INT_DIGITS",
    "NumberPastBound",
    "QUOTED_VALUE_MAX",
    "REDACTED",
    "STORED_DETAIL_MAX",
    "WireFormatError",
    "as_date",
    "as_datetime",
    "as_decimal",
    "as_int",
    "bounded_decimal",
    "bounded_repr",
    "clean_params",
    "decimal_to_int",
    "decode_json",
    "decode_msgpack",
    "mask_account_number",
    "operator_text",
    "require_aware",
    "rfc3339",
    "secret_literals",
    "translating",
    "url_secrets",
    "vendor_detail",
]

T = TypeVar("T")


class WireFormatError(ValueError):
    """A wire value was present but is not what it claims to be.

    A ``ValueError`` rather than a ``RuntimeError`` because it describes the
    *value*, not the call. Callers wrap it in their own vendor-boundary error
    via :func:`translating`.
    """


class NumberPastBound(WireFormatError):
    """A finite number whose leading digit is past :data:`MAX_ADJUSTED_EXPONENT`.

    Raised by :func:`bounded_decimal`, and so by every reader that applies it
    (:func:`decode_json`'s ``parse_float``, :func:`as_decimal`, ``Money``'s
    read). Its own type so that a caller wording a refusal can tell *"a number,
    but out of range"* from *"not a number"* without reading the message. A
    subclass, so every existing ``except WireFormatError`` or
    ``except ValueError`` still catches it. Like the bound check, its message
    names the bound and never the value.
    """


def translating(
    error: type[Exception], coerce: Callable[[Any], T]
) -> Callable[[Any], T]:
    """Wrap a coercion so a :class:`WireFormatError` surfaces as ``error``.

    One line per coercion at each vendor boundary, instead of a ``try`` at
    every call site or a shared error type that would force the two vendor
    surfaces to agree on an exception hierarchy neither of them chose.

    ``TypeError`` is deliberately **not** translated: it means the decoder was
    bypassed and a float reached the money path, which is a programming error
    in this codebase rather than a vendor response worth reporting to a
    caller.
    """

    @functools.wraps(coerce)
    def wrapped(value: Any) -> T:
        try:
            return coerce(value)
        except WireFormatError as exc:
            raise error(str(exc)) from exc

    return wrapped


# --------------------------------------------------------------------------
# What a failed response may write into a log
# --------------------------------------------------------------------------

#: How much of a vendor error body reaches an exception message -- and through
#: it, the logs.
#:
#: Alpaca's GET error bodies are ``{"code": ..., "message": ...}`` and run to
#: tens of characters, so nobody debugging a real 4xx meets this cap: the whole
#: body is quoted, and a test pins that. What it bounds is a *surprising*
#: body -- a proxy's HTML error page, a stack trace, a redirect blob -- which
#: would otherwise be copied verbatim and unbounded into a log line.
#:
#: It is deliberately **not** the protection against a credential. A 40-
#: character secret fits inside this five times over; :func:`vendor_detail`'s
#: substitution pass is what removes one.
ERROR_BODY_MAX: Final = 300

#: The same scrubber's bound when the destination is a **stored row** rather
#: than a log line.
#:
#: One scrubber, two limits, and deliberately not two scrubbers: redaction and
#: truncation have to stay in that order at both bounds, and a second redactor
#: is how one of them ends up missing a pattern the other has.
#:
#: A log line quotes a *vendor* body, and 300 characters is generous for one.
#: A stored refusal is mostly **our own prose** -- ``engine/ingest.py`` writes
#: a sentence naming the contract, a sentence quoting the endpoint's failure,
#: and a closing sentence saying whether the position merely has no terms yet
#: or has ended with its P&L permanently missing. That last clause is the
#: severity qualifier, it is last, and at 300 it was cut *deterministically*
#: whenever a fetch failure was present: the detail measures 487 characters in
#: that case, of which 366 are ours.
#:
#: 1024 holds all of it with a vendor tail attached and still bounds a
#: surprising body, which is the thing a cap is for. It bounds the *content*;
#: :func:`vendor_detail` appends a truncation notice of at most 32 characters
#: on top, which is why ``ledger_rejection.detail`` is wider than this number.
STORED_DETAIL_MAX: Final = 1024

#: What replaces an identifier found in vendor free text.
REDACTED: Final = "<redacted>"

#: The shape of an Alpaca **paper account number**, blanked out of any vendor
#: string either vendor file quotes.
#:
#: No leak has been demonstrated through an error body; Alpaca's carry a code
#: and a message and no credential. This bounds a channel rather than patching
#: a known hole, and the channel is worth bounding because an account number
#: *was* found in this vendor's free text elsewhere on this host: a ``FEE``
#: activity's ``description`` reads *"CAT fee for proceed of N trades on
#: <date> by PA..."*, where a rule written about field names cannot see it. An
#: error ``message`` is free text from the same vendor.
#:
#: Anchored on the exact width -- ``PA`` and ten more characters -- rather than
#: left open-ended, because an OCC symbol can begin ``PA`` too and naming the
#: contract is the entire value of a 404 about one. ``PANW251219C00150000`` is
#: nineteen characters and the shortest possible OCC symbol is sixteen, so no
#: contract can be mistaken for a twelve-character account number.
#:
#: A **live** account number is bare digits and is deliberately not covered: no
#: digit-run rule can tell one from a quantity, a price or an epoch, and a
#: redaction that eats those leaves an error nobody can read, which is its own
#: failure. Rule 5 keeps both vendor surfaces on paper in any case.
_ACCOUNT_NUMBER: Final = re.compile(r"\bPA[0-9A-Z]{10}\b")


def vendor_detail(
    text: str,
    *,
    secrets: Sequence[str] = (),
    limit: int = ERROR_BODY_MAX,
    patterns: Sequence[re.Pattern[str]] = (),
) -> str:
    """A vendor error body, bounded and de-identified, for an exception message.

    Callers pass **both halves of the key pair** in ``secrets``, because both
    are sent: Alpaca's auth is ``APCA-API-KEY-ID`` plus ``APCA-API-SECRET-KEY``
    on every request, and of the two it is the secret that authenticates.

    Whitespace collapses first, so one response stays one log record and a cap
    counted in characters counts content rather than indentation. Redaction
    runs **before** truncation: the other order can cut an identifier in half
    and keep the half, which is worth no less to whoever reads the log. That
    ordering is why ``limit`` is a parameter rather than a second function --
    a longer cut is a *different* cut, and two redactors would be two places
    for a pattern to go missing from.

    ``limit`` defaults to :data:`ERROR_BODY_MAX`, which is the log's bound.
    The one other destination is a stored row, which passes
    :data:`STORED_DETAIL_MAX`; see that constant for why the two differ.

    An empty string in ``secrets`` is skipped rather than substituted --
    ``"".replace`` splices between every character, so a caller holding half a
    credential pair would otherwise turn a readable error into one
    ``<redacted>`` per character.

    Each secret's whitespace is collapsed the same way before it is looked
    for, or a secret holding a run of it (an ``SEC_USER_AGENT`` typed with a
    double space) could never match the collapsed text. One that is nothing
    but whitespace is skipped, as an empty one is.

    ``patterns`` are further shapes to blank out, applied after the literal
    secrets and the account number and -- like them -- before truncation.
    Vendor callers pass none; :func:`operator_text` passes
    :data:`CREDENTIAL_SHAPES`. A parameter rather than a second redactor for
    the reason ``limit`` is one: the ordering lives in exactly one place.
    """
    detail = " ".join(text.split())
    for secret in secrets:
        needle = " ".join(secret.split())
        if needle:
            detail = detail.replace(needle, REDACTED)
    detail = _ACCOUNT_NUMBER.sub(REDACTED, detail)
    for pattern in patterns:
        detail = pattern.sub(REDACTED, detail)
    if len(detail) <= limit:
        return detail
    return f"{detail[:limit]}… ({len(detail) - limit} characters truncated)"


#: The most characters of a vendor's *value* a refusal quotes, before
#: :func:`bounded_repr` cuts it. A real number, date or timestamp string is
#: well under this; what it bounds is a vendor string of any length arriving
#: where one of those belongs.
QUOTED_VALUE_MAX: Final = 64


def bounded_repr(value: str, limit: int = QUOTED_VALUE_MAX) -> str:
    """``repr(value)``, cut to its first ``limit`` characters with the length shown.

    For a refusal that quotes the vendor's value: enough to debug, and never
    the whole of a multi-megabyte string. The slice is taken **before**
    ``repr``, so the cost is O(``limit``) whatever the length -- this runs on
    the event loop rule 9's watchdog shares. ``repr`` of a ``str`` cannot
    raise, so neither can this.

    Not :func:`vendor_detail`: that collapses whitespace and redacts across
    the whole text, which is O(length), and reports the length after the
    collapse. A value quoted here is a number, date or timestamp field, not
    free text; where a caller's destination already redacts (a stream log's
    ``_detail``), that pass still runs over this bounded quote.
    """
    if len(value) <= limit:
        return repr(value)
    return f"{value[:limit]!r}… ({len(value):,} characters)"


#: The most characters :func:`vendor_detail`'s truncation notice adds past its
#: ``limit``: ``"… ("``, the count, ``" characters truncated)"`` -- 25 plus the
#: count's digits.
_TRUNCATION_NOTICE_MAX: Final = 32

#: Credential **shapes**, redacted from owner-typed free text whether or not
#: the credential is configured in this process. Literal substitution only
#: catches a key the environment holds; an owner pasting a key from another
#: machine, another project, or a rotated-out pair is caught only by shape.
#:
#: Tuned to over-redact, because the cost is asymmetric: a halt reason that
#: reads ``<redacted>`` where the owner typed a UUID is an inconvenience, and a
#: key in a Discord channel is an incident. Known over-redactions: a UUID or
#: any other unbroken 32+ character run (a correlation ID pasted into a
#: reason), and an uppercase 18+ character word beginning ``PK``/``AK``/``CK``.
#:
#: In order, each applied to what the one before it left:
#:
#: 1. **Any Discord webhook URL**, on every host Discord serves them from
#:    (``discord.com``, ``discordapp.com``, ``canary.``/``ptb.``), versioned
#:    API path or not. The whole URL to the next whitespace, so a short token
#:    goes with it rather than depending on the long-run shape below.
#: 2. **Anthropic-style keys**, ``sk-ant-`` and everything after it.
#: 3. **Alpaca key-id shape**: ``PK``/``AK``/``CK`` and 16+ uppercase
#:    alphanumerics. An **OCC symbol is excluded** by a negative lookahead:
#:    ``AKAM`` is an optionable root, and naming the contract is the whole
#:    point of a reason like "halting: AKAM... printed at zero". A key id
#:    happening to be OCC-shaped (letters, six digits, C/P, eight digits) is
#:    not a realistic risk.
#: 4. **Any unbroken run of 32+ base64/hex-ish characters** -- letters,
#:    digits, ``+ / = _ -``. Catches a secret key, a Discord token outside its
#:    URL, and any other bearer token. The ``<`` and ``>`` in
#:    :data:`REDACTED` are outside the class, so an earlier redaction never
#:    joins its neighbours into a longer run.
CREDENTIAL_SHAPES: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"https?://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\S*",
        re.IGNORECASE,
    ),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"\b(?![A-Z]{1,5}[0-9]?[0-9]{6}[CP][0-9]{8}\b)[PAC]K[A-Z0-9]{16,}\b"),
    re.compile(r"[A-Za-z0-9+/=_\-]{32,}"),
)


def url_secrets(url: str) -> tuple[str, ...]:
    """A secret URL and the parts of it that authenticate, for scrubbing.

    The whole URL, its path, and every path segment long enough to be an id or
    a token -- so a message that echoes only ``/api/webhooks/<id>/<token>``, or
    only the token, is still scrubbed. Longest first, so the whole URL is
    replaced before a part of it can leave the rest behind.

    **Never raises.** ``urlsplit`` raises ``ValueError`` on a malformed value
    (an unbalanced IPv6 bracket: ``https://[::1/...``), and the callers are
    the Discord sink's constructor and :func:`operator_text` -- a lifespan
    and a halt route, neither of which an optional setting may abort. A
    value ``urlsplit`` refuses still yields its whole literal, plus every
    16+ character run between ``/``, ``?`` and ``#`` in the raw string. That
    split has no notion of authority or path, so it can only over-redact:
    redaction never gets weaker because the value is broken.

    Written for the Discord webhook URL, whose token *is* its last path
    segment. Lives here rather than in ``engine/notify.py`` because two
    boundaries need the same derivation -- the Discord sink's own logging and
    :func:`operator_text` -- and two copies would drift.
    """
    if not url:
        return ()
    parts = {url}
    try:
        path = urlsplit(url).path
    except ValueError:
        segments = re.split(r"[/?#]", url)
    else:
        if path:
            parts.add(path)
        segments = path.split("/")
    for segment in segments:
        if len(segment) >= 16:
            parts.add(segment)
    return tuple(sorted(parts, key=len, reverse=True))


def _is_http_url(value: str) -> bool:
    """Whether a configured secret is an ``http(s)`` URL, without ever raising.

    ``urlsplit`` decides when it can. When it raises on a malformed value the
    raw prefix decides instead, so a broken webhook URL is still expanded
    through :func:`url_secrets` and its token redacted on its own -- the
    answer errs toward expanding, which can only over-redact.
    """
    try:
        return urlsplit(value).scheme.lower() in ("http", "https")
    except ValueError:
        return value.strip().lower().startswith(("http://", "https://"))


def secret_literals(secrets: Sequence[str]) -> tuple[str, ...]:
    """The literal strings :func:`operator_text` substitutes for ``secrets``.

    Each non-empty value, and for an ``http(s)`` URL its
    :func:`url_secrets` parts too, longest first. Exposed so a boundary that
    lifts the *shapes* for a field it has proven safe -- the log formatter's
    UUID and snake_case exemptions -- still runs the literal pass with the
    same expansion, rather than a copy of it.
    """
    expanded: set[str] = set()
    for secret in secrets:
        if not secret:
            continue
        # The literal value is redacted whatever happens next. Neither helper
        # below can raise -- both absorb urlsplit's ValueError on a malformed
        # value (``https://[bad``) -- because the caller is the halt route,
        # and a halt that 500s and records nothing over a scrubbing detail is
        # worse than any line this protects.
        expanded.add(secret)
        if _is_http_url(secret):
            expanded.update(url_secrets(secret))
    return tuple(sorted(expanded, key=len, reverse=True))


def operator_text(
    text: str,
    *,
    secrets: Sequence[str] = (),
    limit: int = ERROR_BODY_MAX,
    patterns: Sequence[re.Pattern[str]] = (),
) -> str:
    """Owner-typed free text, de-identified and bounded, before anything keeps it.

    The boundary for text a *person* typed -- a halt reason today, any future
    free-text field tomorrow -- as :func:`vendor_detail` is for text a vendor
    sent. Rule 6: a key pasted by mistake must not reach a stored row, a log
    line, the bell or Discord. Apply it **once, where the text enters**, and
    hand every sink the result; a per-sink scrub is one a new sink forgets.

    ``secrets`` are the configured credential values (``app.state
    .secret_values()``). Any that is an ``http(s)`` URL is expanded through
    :func:`url_secrets`, so a configured webhook's token is redacted on its
    own, not only as part of the full URL. :data:`CREDENTIAL_SHAPES` then
    catches credentials this process was never configured with.

    ``limit`` is the destination's width, and the result **never exceeds
    it** -- unlike :func:`vendor_detail`, whose truncation notice rides on
    top. Redaction can lengthen text (a short secret becomes the ten
    characters of :data:`REDACTED`), so a reason the schema admitted at the
    column's width can come out wider than the column. Text that fits is
    returned whole; text that does not is cut short enough for the notice.

    ``patterns`` are further shapes for a boundary that needs more than
    :data:`CREDENTIAL_SHAPES`, applied **before** them, through
    :func:`vendor_detail`'s own ``patterns`` so the ordering still lives in
    one place. Empty by default, which is every caller but the log
    formatter: ``corollary.logsetup`` passes its URL query-parameter shape.
    """
    shapes = (*patterns, *CREDENTIAL_SHAPES)
    ordered = secret_literals(secrets)
    detail = vendor_detail(text, secrets=ordered, patterns=shapes, limit=limit)
    if len(detail) <= limit:
        return detail
    return vendor_detail(
        text,
        secrets=ordered,
        patterns=shapes,
        limit=max(limit - _TRUNCATION_NOTICE_MAX, 0),
    )


# --------------------------------------------------------------------------
# Responses
# --------------------------------------------------------------------------


def decode_json(text: str) -> Any:
    """Parse a response body with every JSON number as an exact ``Decimal``.

    The whole Decimal argument for both vendor files rests on these lines.
    ``json.loads`` builds a ``float`` for ``4.15`` by default and the precision
    is gone before any of our code sees it; ``parse_float=Decimal`` hands back
    ``Decimal('4.15')``, constructed from the literal text.

    Integers keep their ``int`` type -- ``parse_int`` is left alone
    deliberately, because volume, trade counts and epoch stamps are counts,
    not money.

    **Every way the decoder refuses a body raises :class:`WireFormatError`**,
    so a caller that catches it has caught them all. ``json.loads`` raises
    ``JSONDecodeError`` for text that is not JSON, and three other exceptions
    for JSON it cannot hold:

    * a plain ``ValueError`` for an integer past Python's 4,300-digit
      conversion limit;
    * ``RecursionError`` for nesting past the recursion limit;
    * ``decimal.InvalidOperation``, an ``ArithmeticError``, for an exponent
      past what a ``Decimal`` can hold (every JSON float is parsed as one).

    All four are the sender's malformed body. Before they were converted here,
    the last three escaped every caller untyped (PR #66 review). Their message
    names only the exception class, never its text, because the message
    reaches logs and rule 6 lets no part of a body through unbounded. The
    original stays chained as ``__cause__``.

    **A fifth refusal is this module's own**: every float literal is held to
    :data:`MAX_ADJUSTED_EXPONENT` by :func:`bounded_decimal` inside
    ``parse_float``, so ``1e99999999`` -- a number ``Decimal`` holds happily
    and ``int()`` hangs on -- never leaves the decoder. That ``WireFormatError``
    propagates as raised; it already says what it refused and quotes nothing.
    """
    try:
        return json.loads(text, parse_float=_json_decimal)
    except WireFormatError:
        raise
    except json.JSONDecodeError as exc:
        raise WireFormatError(f"response body is not JSON: {exc}") from exc
    except (ValueError, RecursionError, ArithmeticError) as exc:
        raise WireFormatError(
            f"response body is JSON the decoder cannot hold: {type(exc).__name__}"
        ) from exc


def decode_msgpack(frame: bytes) -> Any:
    """Parse a msgpack frame, converting every float to an exact ``Decimal``.

    Alpaca's **option** stream is msgpack only -- *"unlike the stock and crypto
    stream, the option stream is only available in msgpack format"* -- so this
    is the one place in the codebase where a price arrives as an IEEE binary
    float64 and there is no text to parse. :func:`decode_json` can ask for
    ``parse_float=Decimal`` because JSON carries ``4.15`` as the four
    characters ``4.15``; msgpack carries it as eight bytes that are *already*
    the nearest double, and msgpack's unpacker offers no float hook.

    So the conversion happens here, immediately, on the whole decoded
    structure, and nothing downstream ever holds the float: ``Decimal(str(f))``
    recovers the **shortest** decimal that round-trips to that double, which is
    the literal the vendor serialised. ``Decimal(f)`` would be the same number
    and the wrong answer -- ``Decimal(1.24)`` is
    ``1.2399999999999999911182158029987476766109466552734375``, which no
    comparison, log line or screen wants.

    Integers are left alone, for :func:`decode_json`'s reason: a size, a volume
    and an epoch stamp are counts, not money.

    **A non-finite float is refused here rather than converted**, which makes
    this the one boundary a ``Decimal('NaN')`` or ``Decimal('Infinity')``
    cannot get past -- see :func:`_decimalise`. The refusal costs the frame,
    logged by each client's ``_messages``, and never the socket.

    ``strict_map_key=False`` is not set: Alpaca's keys are all strings, and
    accepting non-string keys would only widen what a vendor can hand us.
    """
    try:
        decoded = msgpack.unpackb(frame, raw=False)
    except Exception as exc:  # msgpack raises several unrelated types
        raise WireFormatError(f"frame is not msgpack: {exc}") from exc
    return _decimalise(decoded)


def _decimalise(value: Any, path: str = "") -> Any:
    """Every ``float`` in a decoded msgpack structure, as a finite ``Decimal``.

    Recursive and explicit rather than clever: a stream message is a short
    array of small maps, so walking it costs nothing, and the alternative --
    converting at each field read -- is a conversion somebody eventually
    forgets on the one field that is a price.

    ``bool`` is checked before ``int`` only in the sense that it is not
    touched: a bool is not a float and passes through unchanged.

    **A non-finite float64 is refused instead of converted, and this is the
    place that has to do it.** ``Decimal(str(float("inf")))`` is
    ``Decimal('Infinity')``: a *successful* conversion of a value that is not
    a number, after which every reader of that field is a fresh chance to meet
    an ``ArithmeticError`` from a different corner of the family. The two that
    mattered diverged -- ``int(Decimal('NaN'))`` raises ``ValueError``, which
    every catch on the stream path already contained, and
    ``int(Decimal('Infinity'))`` raises ``OverflowError``, which none of them
    did. One ``{"bs": inf}`` frame therefore escaped ``_publish``,
    ``_handle``, ``run_session`` and ``run`` -- all of which catch only
    ``SocketClosed`` -- so the option feed was gone permanently with rule 9's
    close condition never recorded and no reconnect attempted.

    ``_price_or_none`` in ``data/providers/alpaca.py`` had been taught this
    same lesson once already, for prices only, which is the argument for
    refusing *here* instead: a per-field guard protects the fields somebody
    remembered, and the next new field arrives unguarded. Nothing downstream
    can hold a non-finite ``Decimal`` if none is ever built.

    The whole frame is refused, not the field. A field quietly dropped to
    ``None`` would report a vendor fault as *"nobody is quoting it"*, which is
    a legitimate market state and the one answer worse than losing the frame.
    ``path`` names where it was, because rule 8 asks a refusal for its inputs
    and *"a non-finite number somewhere in a frame"* is not a debuggable
    sentence.

    **JSON is not affected and does not need to be.** ``json.loads`` routes
    ``NaN`` and ``Infinity`` through ``parse_constant`` rather than
    ``parse_float``, so :func:`decode_json` hands back a ``float`` -- and a
    ``float`` at the money boundary is :func:`as_decimal`'s untranslated
    ``TypeError``, which both stream clients catch. The binary path is the
    only one that can manufacture a non-finite ``Decimal`` from a wire
    *number*; the other way in is a numeric *string*, refused in
    :func:`as_decimal`.

    **No exponent check is needed here.** A finite float64's leading digit
    sits at most 308 places above the point and 324 below it (the smallest
    denormal, ``5e-324``), hundreds of places inside
    :data:`MAX_ADJUSTED_EXPONENT`; a numeric *string* in a frame stays a
    string and meets :func:`bounded_decimal` in :func:`as_decimal`.
    """
    if isinstance(value, float):
        if not math.isfinite(value):
            raise WireFormatError(
                f"{path or 'the frame'} is not a finite number: {value!r}"
            )
        return Decimal(str(value))
    if isinstance(value, list):
        return [
            _decimalise(item, f"{path}[{index}]") for index, item in enumerate(value)
        ]
    if isinstance(value, tuple):
        return tuple(
            _decimalise(item, f"{path}[{index}]") for index, item in enumerate(value)
        )
    if isinstance(value, dict):
        return {
            key: _decimalise(item, f"{path}[{key!r}]") for key, item in value.items()
        }
    return value


def as_decimal(value: Any) -> Decimal | None:
    """A wire value as an exact ``Decimal``, or ``None`` if absent.

    Handles all three shapes a JSON API uses for money: a JSON number already
    decoded to ``Decimal`` by :func:`decode_json`, an integer, and a string.
    **A ``float`` raises** rather than being converted -- reaching this with
    one means the decoder was bypassed, which is the exact silent
    precision-loss this module is arranged to prevent.

    **Every shape is held to :data:`MAX_ADJUSTED_EXPONENT`** by
    :func:`bounded_decimal`, the ``Decimal`` included: one decoded here is
    already bounded, but a caller may hold one from anywhere, and a vendor's
    money *strings* never pass through ``parse_float`` at all -- ``"1e99999999"``
    is refused here or nowhere.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return bounded_decimal(value)
    if isinstance(value, bool):  # bool is an int subclass; never money
        raise TypeError(f"expected a number, got a bool: {value!r}")
    if isinstance(value, int):
        return bounded_decimal(Decimal(value))
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            parsed = Decimal(stripped)
        except ArithmeticError as exc:
            # Chained safely, unlike the date readers: the C implementation's
            # InvalidOperation quotes nothing of the string (pinned in
            # tests/test_wire.py).
            raise WireFormatError(f"{bounded_repr(value)} is not a number") from exc
        # The REST half of the hazard `_decimalise` refuses on the socket:
        # this vendor sends money as strings, and `Decimal('NaN')` parses out
        # of `"NaN"` as happily as out of a float64. Refused here so that no
        # wire value of any shape builds a non-finite Decimal.
        if not parsed.is_finite():
            raise WireFormatError(f"{bounded_repr(value)} is not a finite number")
        return bounded_decimal(parsed)
    if isinstance(value, float):
        raise TypeError(
            f"a float ({value!r}) reached the Decimal boundary. Responses must "
            "be parsed with decode_json(), which uses parse_float=Decimal -- "
            "see corollary.wire's module docstring."
        )
    raise TypeError(f"cannot read {type(value).__name__} ({value!r}) as a number")


#: The most digits an ``int`` read from a decoded number may have: Python's own
#: limit on converting decimal text to an ``int``, which is what already
#: refuses a JSON integer literal past it inside :func:`decode_json`. The same
#: number spelled with an exponent -- ``1e5000`` for a ``1`` and 5,000 zeros --
#: decodes, because every JSON float becomes a ``Decimal`` and a ``Decimal``
#: holds an exponent near ``10**18``; the ceiling lands on it here instead, at
#: the conversion. Fixed at the default rather than read from
#: ``sys.get_int_max_str_digits()``, which a process may raise or switch off.
#: The longest real value read through it, an epoch in nanoseconds, has 19.
MAX_INT_DIGITS: Final = 4_300

#: How far from the decimal point any number entering Corollary may put its
#: leading digit, in either direction: ``|value.adjusted()|`` at most this.
#:
#: **Why a bound at all.** A ``Decimal`` holds an exponent near ``10**18``, so
#: ``1e99999999`` is a valid number to ``json.loads`` and to ``Decimal`` -- and
#: ``int()`` of it runs for many seconds, while ``format(d, "f")``, the way
#: ``Money`` and the API write a value, builds a hundred-megabyte string for
#: ``1e-99999999`` or for ``0E-99999999``. Both would run on the one event loop
#: the API, the engine and rule 9's watchdog share. Refusing the exponent where
#: a number *enters* makes every downstream ``int()`` and ``format()`` safe at
#: once, instead of guarding each one and missing the next.
#:
#: **Why this number.** ``MAX_INT_DIGITS - 1`` is the ``adjusted()`` of a
#: 4,300-digit integer: the largest :func:`decimal_to_int` converts and the
#: largest JSON integer literal Python decodes, so the three ceilings agree and
#: a number that entered is always one ``decimal_to_int`` will convert. The
#: negative side mirrors it. Every real value sits hundreds of places inside:
#: a float64 reaches ``adjusted()`` 308 at its largest and -324 at its smallest
#: denormal, an epoch in nanoseconds is 18, a rate of ``1e-12`` is -12.
#:
#: **Zero is held to it too.** A zero has no leading digit, and its
#: ``adjusted()`` is simply its exponent -- which is exactly what
#: ``format(d, "f")`` spends memory on (``0E-99999999`` is a ``0.`` and a
#: hundred million zeros). ``0E+n`` formats harmlessly as ``0``, but no vendor
#: writes a zero four thousand places up, and one rule without an exception is
#: easier to trust than two.
MAX_ADJUSTED_EXPONENT: Final = MAX_INT_DIGITS - 1


def bounded_decimal(value: Decimal) -> Decimal:
    """``value`` if it is finite and inside :data:`MAX_ADJUSTED_EXPONENT`, else
    :class:`WireFormatError` -- :class:`NumberPastBound` for the second.

    **The one check every number entering Corollary passes**: the decoder's
    ``parse_float``, :func:`as_decimal` for each shape it reads, and the
    entry points that build a ``Decimal`` from vendor or stored text without
    going through either. Both tests are constant-time -- ``adjusted()`` reads
    the exponent and the digit count, never the digits -- so it is safe to run
    on a value before anything else touches it.

    Finiteness is tested first because ``adjusted()`` of a NaN or an infinity
    is ``0``: a value that is not a number must never read as "inside".

    The message gives the bound, never the value or its exponent: the value is
    the sender's, and rule 6 lets no part of a body through unbounded.
    """
    if not value.is_finite():
        raise WireFormatError("a number that is not finite reached the decimal boundary")
    if abs(value.adjusted()) > MAX_ADJUSTED_EXPONENT:
        raise NumberPastBound(
            "a number whose leading digit sits more than "
            f"{MAX_ADJUSTED_EXPONENT:,} places from the decimal point is past "
            "the bound every number entering Corollary is held to"
        )
    return value


def _json_decimal(literal: str) -> Decimal:
    """:func:`decode_json`'s ``parse_float``: the literal's exact ``Decimal``,
    bounded before ``json.loads`` hands it to anyone."""
    return bounded_decimal(Decimal(literal))


def decimal_to_int(value: Decimal) -> int:
    """``int(value)`` for a decoded ``Decimal``, or :class:`WireFormatError`.

    **The one conversion of a decoded number to an ``int``**, because the bare
    ``int()`` fails three different ways on input that decoded cleanly:

    * ``int(Decimal('Infinity'))`` is an ``OverflowError`` and
      ``int(Decimal('NaN'))`` a ``ValueError`` -- two members of one family,
      one of which every stream catch contained and one of which took a
      socket down with it;
    * ``int(Decimal('1e999999999999'))`` is a raw ``MemoryError``;
    * ``int(Decimal('1e99999999'))`` is worse: it does not fail at all, and
      had run past 20 s without finishing when measured, on whichever loop
      the value arrived on.

    The refusal is exact: it fires when, and only when, the ``int`` would have
    more than :data:`MAX_INT_DIGITS` digits -- ``value.adjusted()`` is the
    power of ten of its leading digit, so an integer part of ``n`` digits has
    ``adjusted() == n - 1``. Zero has no leading digit and converts at any
    exponent, as does any value below one. Every value inside the bound
    converts exactly as ``int()`` did, truncating toward zero.

    The message gives the digit count, never the digits: the value is the
    sender's, and rule 6 lets no part of a body through unbounded.

    **The second line of defence, since the exponent bound.** A number that
    entered through :func:`decode_json`, :func:`as_decimal` or
    :func:`bounded_decimal` cannot fail here -- :data:`MAX_ADJUSTED_EXPONENT`
    is this ceiling -- so this check now catches only a ``Decimal`` built
    some other way. Keep it: that is exactly the case it is for.
    """
    if not value.is_finite():
        raise WireFormatError(f"{value} is not a finite number")
    if not value.is_zero() and value.adjusted() >= MAX_INT_DIGITS:
        raise WireFormatError(
            f"a number with {value.adjusted() + 1} integer digits is past the "
            f"{MAX_INT_DIGITS}-digit limit an int is read to"
        )
    return int(value)


def as_int(value: Any) -> int | None:
    """A count, or ``None``. Absent stays absent -- never coerced to zero.

    Open interest is the caller that matters: some contracts genuinely have
    none, and a zero there would be a claim about the *market* -- that nobody
    holds the contract -- where a null is a claim about the *data*.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"expected a count, got a bool: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        # Neither a non-finite Decimal (see `_decimalise`) nor one too large
        # to convert (see `MAX_ADJUSTED_EXPONENT`) can arrive from a decode
        # any more. `decimal_to_int` refuses both anyway -- the second line
        # of defence -- so a caller holding a Decimal from anywhere gets the
        # refusal rather than the raw arithmetic error or a conversion that
        # hangs.
        return decimal_to_int(value)
    if isinstance(value, str):
        stripped = value.strip()
        return int(stripped) if stripped else None
    raise TypeError(f"cannot read {type(value).__name__} ({value!r}) as a count")


#: The msgpack Timestamp extension counts from here. Aware, so every result of
#: :func:`_from_msgpack_timestamp` is aware UTC by construction.
_UNIX_EPOCH: Final = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _from_msgpack_timestamp(stamp: msgpack.Timestamp) -> datetime:
    """A msgpack Timestamp ext as an aware UTC ``datetime``, exactly.

    **The conversion rule:** ``epoch + timedelta(seconds=stamp.seconds,
    microseconds=stamp.nanoseconds // 1000)`` -- integer arithmetic only, no
    float anywhere (``Timestamp.to_unix()`` would be one). The nanosecond
    tail is **truncated** (floor) to microseconds, never rounded: 999ns is
    0us and 999,999,999ns is 999,999us, never the next second. That is the
    same truncation the RFC-3339 path applies to Alpaca's nine digits, so one
    instant reads the same whichever encoding carried it.

    ``nanoseconds`` is always in ``[0, 10**9)`` -- ``msgpack.Timestamp``
    enforces that on construction -- so for an instant before the epoch the
    floor is still toward the past, which is what truncation of a positive
    fraction means. An instant outside ``datetime``'s range is the vendor's
    fault, not ours, and is refused as one.
    """
    try:
        return _UNIX_EPOCH + timedelta(
            seconds=stamp.seconds, microseconds=stamp.nanoseconds // 1000
        )
    except OverflowError as exc:
        raise WireFormatError(
            f"{stamp!r} is outside the representable datetime range"
        ) from exc


def as_datetime(value: Any) -> datetime:
    """An RFC-3339 timestamp, or a msgpack Timestamp ext, as an aware UTC ``datetime``.

    Alpaca stamps to nanoseconds; Python resolves to microseconds, so the tail
    is truncated rather than rounded. That is lossless for every use here --
    nothing sequences trades by sub-microsecond ties -- and stated so nobody
    later assumes the value round-trips exactly.

    **Two shapes, and only two.** JSON carries a stamp as an RFC-3339 string.
    The **option stream** is msgpack, and it carries ``t`` as the msgpack
    Timestamp extension (type -1), which :func:`decode_msgpack` hands back as
    a ``msgpack.Timestamp``. That second shape went unhandled until
    2026-09-29, when every live option quote was refused with *"expected an
    RFC-3339 timestamp, got Timestamp(...)"*: the test frames had packed
    ``t`` as a string, so nothing had ever shown the decoder the real shape.

    Accepting the ext here is scoped to msgpack **structurally**, not by a
    flag: nothing but ``msgpack.unpackb`` constructs a ``Timestamp``, and
    :func:`decode_json` cannot, so a JSON path can no more reach this branch
    than it could before. Everything else is still refused: an epoch number
    (``int``/``float``/``Decimal`` -- seconds? milliseconds? nanoseconds?),
    any other ext type, bytes, and a ready-made ``datetime``, which is not a
    wire value at all and would only widen the boundary. See
    :func:`_from_msgpack_timestamp` for the exact conversion.
    """
    if isinstance(value, msgpack.Timestamp):
        return _from_msgpack_timestamp(value)
    if not isinstance(value, str):
        raise WireFormatError(f"expected an RFC-3339 timestamp, got {value!r}")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    # fromisoformat accepts at most 6 fractional digits; Alpaca sends 9.
    if "." in text:
        head, _, tail = text.partition(".")
        digits = ""
        rest = tail
        for index, char in enumerate(tail):
            if not char.isdigit():
                digits, rest = tail[:index], tail[index:]
                break
        else:
            digits, rest = tail, ""
        text = f"{head}.{digits[:6]:0<6}{rest}"
    # Raised after the ``except``, not inside it: ``fromisoformat``'s own
    # ``ValueError`` quotes the whole string, and chained as ``__cause__``, or
    # left on ``__context__`` as ``from None`` would, it carries all of it
    # into any logged traceback. The quote below is the only one, and bounded.
    parsed: datetime | None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = None
    if parsed is None:
        raise WireFormatError(f"{bounded_repr(value)} is not an RFC-3339 timestamp")
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def as_date(value: Any) -> date | None:
    """A ``YYYY-MM-DD`` date, or ``None`` if absent.

    A **date**, not an instant. CLAUDE.md's frontend note applies to the
    backend too: an option expiry and an activity's settlement date are dates,
    and turning one into a local-midnight datetime puts it a day out on any
    afternoon in New York.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        raise WireFormatError(f"expected a YYYY-MM-DD date, got {value!r}")
    # Raised after the ``except``, for the reason ``as_datetime`` gives.
    parsed: date | None
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError:
        parsed = None
    if parsed is None:
        raise WireFormatError(f"{bounded_repr(value)} is not a YYYY-MM-DD date")
    return parsed


# --------------------------------------------------------------------------
# Requests
# --------------------------------------------------------------------------


#: A rate-limit reset header: "Unix timestamp (in seconds) when the current
#: window resets" (Alpaca's rate-limit page; the same convention elsewhere).
#: Digits only, so a sign, a fraction or prose is not read as an instant.
_EPOCH_SECOND_RE: Final = re.compile(r"[0-9]{1,12}")


def epoch_second(raw: str | None) -> datetime | None:
    """A header's Unix epoch second as aware UTC, or ``None`` if absent or unreadable.

    ``None`` is never a guess: a caller that waits falls back to a stated
    default rather than to a number this function invented.
    """
    if raw is None or not _EPOCH_SECOND_RE.fullmatch(raw.strip()):
        return None
    try:
        return datetime.fromtimestamp(int(raw.strip()), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def reset_text(reset_at: datetime | None) -> str:
    """What a 429 message says about the reset: the parsed instant, or ``absent``.

    Rule 6. A 429 message is logged verbatim (the SPDR build's ERROR abort
    line carries it), so it quotes the reset *as parsed* and never the raw
    header: a proxy or WAF that copies request headers back into its
    response would otherwise put whatever it copied into the log.
    """
    return "absent" if reset_at is None else reset_at.isoformat()


def require_aware(moment: datetime | None, name: str) -> None:
    """Refuse a naive datetime, naming which argument it was.

    Same reason ``db.types.UtcDateTime`` refuses one at the database boundary:
    market data is Eastern, the server clock is whatever the machine says, and
    guessing between them is a silent multi-hour window error that returns
    plausible data.
    """
    if moment is None:
        return
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(
            f"{name} must be timezone-aware; got a naive datetime {moment!r}"
        )


def rfc3339(moment: datetime | None) -> str | None:
    """A UTC RFC-3339 string, or ``None`` to let the vendor default it."""
    if moment is None:
        return None
    require_aware(moment, "start/end")
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def clean_params(params: Mapping[str, Any] | None) -> dict[str, str]:
    """Drop ``None`` values and render the rest as strings.

    ``httpx`` would happily send ``feed=None``; Alpaca would answer 400.
    """
    if not params:
        return {}
    cleaned: dict[str, str] = {}
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, bool):
            cleaned[key] = "true" if value else "false"
        elif isinstance(value, (date, datetime)):
            cleaned[key] = value.isoformat()
        else:
            cleaned[key] = str(value)
    return cleaned


#: The mask's visible tail. Four characters: enough for a human to tell two
#: accounts apart in a confirm dialog, too few to be the number.
_ACCOUNT_TAIL = 4
#: ASCII letters and digits only, which is every Alpaca account number. A
#: tail of anything else is not a shape this codebase has seen, and is refused
#: rather than shown.
_ACCOUNT_TAIL_SHAPE = re.compile(r"^[A-Za-z0-9]{4}$")


def mask_account_number(raw: object) -> str | None:
    """``••••1234`` -- the last four characters of an account number, or ``None``.

    The one place a full account number is turned into something a response
    or a log line may carry (rule 6). The vendor decode calls it and keeps
    only the result, so no model downstream ever holds the full number.

    ``None`` when there is nothing safe to show: absent, not a string, blank,
    or so short that its last four characters *are* the number. A caller that
    needs to name the account -- the Cash confirm -- refuses on ``None``
    rather than inventing a label.
    """
    if not isinstance(raw, str):
        return None
    number = raw.strip()
    tail = number[-_ACCOUNT_TAIL:]
    if len(number) <= _ACCOUNT_TAIL or not _ACCOUNT_TAIL_SHAPE.match(tail):
        return None
    return "•" * _ACCOUNT_TAIL + tail
