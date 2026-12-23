"""``AlpacaProvider`` — the Alpaca implementation of ``MarketDataProvider``.

This is one of exactly two files in the codebase allowed to hold the Alpaca
vendor surface (the other is ``engine/execution/alpaca.py``, for order
placement). See CLAUDE.md, "Working with market data". Nothing outside these
two files should know an endpoint path, a feed name, or a JSON field
abbreviation.

Why raw ``httpx`` and not the ``alpaca-py`` SDK
-----------------------------------------------

CLAUDE.md's import rule names the ``alpaca`` package, which reads as an
instruction to use the SDK. It was considered and rejected, on one decisive
technical ground and three supporting ones.

**The decisive one: ``alpaca-py`` parses money into ``float``.** Its market
data models are annotated ``bid_price: float``, ``ask_price: float``,
``open: float`` and so on. CLAUDE.md's first convention is *"Money as
``Decimal``, never ``float``. Currency arithmetic in floats is a real bug
source"* — and ``db/types.Money`` goes to the length of storing TEXT on SQLite
and **raising** on a float bind to keep that true at the database boundary. A
vendor client that converts every price to an IEEE double on ingest defeats
that at the *entry* boundary, where the loss is unrecoverable: by the time a
``Decimal`` is reconstructed from ``4.15``, the precision is already gone.

That is not avoidable by careful use, because of a fact worth recording
separately: **Alpaca's market data API returns prices as JSON numbers, not
strings.** The trading API returns strings (``"avg_entry_price": "8.21"``),
which is what the design spec observed and what makes *its* Decimal path easy.
The market data API does not — ``option_quote.ap`` is documented ``type:
number, format: double``. So the only way to reach an exact ``Decimal`` from a
quote is to control the JSON decoder, and ``json.loads(text,
parse_float=Decimal)`` does exactly that: ``4.15`` becomes ``Decimal('4.15')``
having never existed as a float. ``httpx``'s ``.json()`` offers no hook for
this and neither does ``alpaca-py``. :func:`corollary.wire.decode_json` is the
whole reason this argument matters, and it is four lines.

The coercions themselves moved to :mod:`corollary.wire` in step 4, when
``engine/execution/alpaca.py`` turned out to need exactly the same decode
path -- including the nanosecond truncation in
:func:`~corollary.wire.as_datetime`, which is thirty lines that must not exist
twice. They are re-bound below under the private names this file already used,
so nothing here changed but where the source sits.

The supporting three:

* The two-bucket rate limiter is ours regardless — ``alpaca-py`` has no
  concept of a per-host budget, and the ``data.``/``paper-api.`` split is not
  optional.
* Feed names must be configuration read from three environment variables and
  never a literal. The SDK wants enum members, so every value would be
  round-tripped through a string-to-enum map anyway.
* The responses this app needs are flat JSON with two-letter keys. The probe
  that produced the Phase 2 design reached all of them with plain HTTP.

The cost, stated: we now own the mapping, and a field Alpaca renames breaks
here rather than in a dependency's release notes. The recorded fixtures under
``tests/fixtures/alpaca/`` are the mitigation — they are real responses, and
re-recording them is how a rename gets caught.

What this file will not do
--------------------------

It does not read the ``data_feed`` table. Step 2 seeded that table with the
same three feed values, and **which of ``.env`` and the table wins at runtime
is an open step-7 decision**. Consulting both here would settle it by
accident, in the direction nobody chose. The environment is the input;
``tests/data/providers/test_feed_config.py`` asserts no database import
appears in this module.
"""

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Final

import httpx

from corollary.calendars import NYSE_TZ, nyse_close_at
from corollary.data.calendar_dividends import (
    CashDividend,
    CashDividendRead,
    SkippedDividend,
)
from corollary.data.news.article import (
    NewsAccessDenied,
    NewsArticle,
    NewsFeed,
    NewsProviderError,
)
from corollary.data.news.tradeability import adv_request_start, has_standard_contract
from corollary.data.providers.interface import (
    BAR_ADJUSTMENTS,
    AnalyticsSource,
    AssetDirectory,
    Bar,
    BarAdjustment,
    BarTimeframe,
    ContractStatus,
    CusipChange,
    EquityAsset,
    FeedAccessError,
    MarketDataProvider,
    OptionContract,
    OptionDeliverable,
    OptionSnapshot,
    OptionType,
    ProviderError,
    Quote,
    RateLimitedError,
    StockSnapshot,
    Trade,
)
from corollary.data.seeds import EQUITY_SYMBOL_RE, normalize_symbol
from corollary.engine.stream import (
    AcknowledgedSubscription,
    DropRule,
    Stream,
    SubscriptionPlan,
    not_streamed_message,
    reconcile_acknowledgement,
    replan_at_cap,
)
from corollary.instruments import is_adjusted_root, parse_occ_symbol
from corollary.pricing.blackscholes import (
    DEFAULT_DIVIDEND_YIELD,
    Analytics,
    AnalyticsUnavailable,
    CloseAt,
    derive_analytics,
    years_to_expiry,
)
from corollary.pricing.rates import RiskFreeRate, RiskFreeRateSource
from corollary.sockets import (
    JSON_CODEC,
    MSGPACK_CODEC,
    Codec,
    RepeatedWarning,
    SocketConnect,
    StreamActivityRecorder,
    VendorSocket,
    VendorStream,
    utcnow,
)
from corollary.ratelimit import (
    ALPACA_DATA_HOST,
    ALPACA_LIVE_TRADING_HOST,
    ALPACA_PAPER_TRADING_HOST,
    HostRateLimiter,
    default_limiter,
)
from corollary.wire import (
    MAX_ADJUSTED_EXPONENT,
    NumberPastBound,
    WireFormatError,
    as_date,
    as_datetime,
    as_decimal,
    as_int,
    clean_params,
    decimal_to_int,
    decode_json,
    epoch_second,
    require_aware,
    reset_text,
    rfc3339,
    translating,
    vendor_detail,
)

__all__ = [
    "ADV_MAX_SYMBOLS",
    "ALPACA_NEWS_MAX_PAGES",
    "ALPACA_NEWS_OVERRUN_FACTOR",
    "ALPACA_NEWS_PAGE_LIMIT",
    "ALPACA_OPTIONS_FEED_ENV",
    "AlpacaNews",
    "OPTION_STREAM_URL_TEMPLATE",
    "QUOTES_CHANNEL",
    "STOCK_STREAM_URL_TEMPLATE",
    "AlpacaQuoteStream",
    "PlanRevision",
    "StreamProtocolError",
    "option_quote_stream",
    "stock_quote_stream",
    "ALPACA_STOCK_FEED_HISTORICAL_ENV",
    "ALPACA_STOCK_FEED_REALTIME_ENV",
    "AlpacaCredentials",
    "AlpacaProvider",
    "CredentialsError",
    "DATA_BASE_URL",
    "FeedConfig",
    "FeedConfigError",
    "OPTION_FEEDS",
    "REALTIME_DELAY",
    "STOCK_HISTORICAL_FEEDS",
    "STOCK_REALTIME_FEEDS",
    "standard_root_params",
]

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

ALPACA_OPTIONS_FEED_ENV: Final = "ALPACA_OPTIONS_FEED"
ALPACA_STOCK_FEED_HISTORICAL_ENV: Final = "ALPACA_STOCK_FEED_HISTORICAL"
ALPACA_STOCK_FEED_REALTIME_ENV: Final = "ALPACA_STOCK_FEED_REALTIME"

ALPACA_PAPER_KEY_ENV: Final = "ALPACA_PAPER_API_KEY"
ALPACA_PAPER_SECRET_ENV: Final = "ALPACA_PAPER_SECRET_KEY"
ALPACA_LIVE_KEY_ENV: Final = "ALPACA_LIVE_API_KEY"
ALPACA_LIVE_SECRET_ENV: Final = "ALPACA_LIVE_SECRET_KEY"

DATA_BASE_URL: Final = f"https://{ALPACA_DATA_HOST}"
PAPER_TRADING_BASE_URL: Final = f"https://{ALPACA_PAPER_TRADING_HOST}"
LIVE_TRADING_BASE_URL: Final = f"https://{ALPACA_LIVE_TRADING_HOST}"

#: Valid values per endpoint family, taken from Alpaca's OpenAPI enums. These
#: are *validation*, not selection — the value still comes from the
#: environment. A typo caught here is a startup error; the same typo passed
#: through is an HTTP 400 in the middle of a poll, several layers from its
#: cause.
OPTION_FEEDS: Final = frozenset({"opra", "indicative"})
#: ``stock_historical_feed``. Note ``delayed_sip`` is **absent** — it is valid
#: on the latest/snapshot endpoints only.
STOCK_HISTORICAL_FEEDS: Final = frozenset({"iex", "otc", "sip", "boats"})
#: ``stock_latest_feed``, which is the wider set.
STOCK_REALTIME_FEEDS: Final = frozenset(
    {"delayed_sip", "iex", "otc", "sip", "boats", "overnight"}
)

#: The Basic plan's real-time embargo. Anything whose ``end`` is older than
#: this may be requested on SIP for free; anything newer may not.
REALTIME_DELAY: Final = timedelta(minutes=15)

#: Slack on top of the embargo. Fifteen minutes exactly is a boundary the
#: server evaluates against *its* clock, and a request landing a second inside
#: it fails with an auth error rather than returning less data.
_DELAY_MARGIN: Final = timedelta(seconds=60)

#: How many pages one call may follow before it gives up.
#:
#: **Deliberately well under the per-host minute ceiling.** It used to be 200,
#: which is exactly :data:`~corollary.ratelimit.DEFAULT_REQUESTS_PER_MINUTE` —
#: so a single runaway call consumed 100% of the ``data.`` budget, stalled
#: every concurrent poll for the best part of a minute, and only then raised.
#: A quarter of the budget leaves the 2s market poll and the account trio
#: running while a bulk download is in flight. At 10,000 bars a page this is
#: still half a million bars, or ~1,300 trading days of one symbol's minute
#: bars, before a caller is told to narrow the request.
_MAX_PAGES: Final = 50

_OPTION_CHAIN_PAGE_LIMIT: Final = 1000
_BARS_PAGE_LIMIT: Final = 10_000
_CONTRACTS_PAGE_LIMIT: Final = 10_000

#: ``/v1beta1/news``'s page ceiling: ``limit`` is documented ``maximum: 50``.
ALPACA_NEWS_PAGE_LIMIT: Final = 50

#: Pages one :meth:`AlpacaProvider.news` call reads before stopping with
#: ``complete=False``. 500 articles. Measured 2026-09-24: the untickered feed
#: carried 741 articles over the complete UTC day 2026-09-23 (15 pages at 50),
#: so a 60-second poll reads one page and only a cold start or an outage
#: reaches the cap -- and the ascending order makes stopping there safe.
ALPACA_NEWS_MAX_PAGES: Final = 10

#: How far past ``max_pages`` one call may read while its cursor cannot yet
#: advance past ``start`` -- a hard ceiling of ``max_pages x`` this many pages.
#: Stopping at the cap with the cursor still at ``start`` hands the next call
#: the same ``start``, which reads the same pages and stops in the same place:
#: a permanent stall behind which every later article goes unread. So the call
#: keeps following the keyset token (which orders ties by id) until the cursor
#: can move. Past this ceiling -- more than 1,500 articles (at the default
#: cap) sharing one second, or pages of nothing but malformed rows -- it stops
#: and logs
#: ``alpaca_news_cursor_stalled`` at ERROR rather than loop without bound.
#: 3, not more: during a vendor schema change every row is malformed and the
#: cursor never moves, and each poll then spends ``cap x factor`` pages of the
#: shared 200/min data bucket the Markets snapshots also draw on.
ALPACA_NEWS_OVERRUN_FACTOR: Final = 3

#: Symbols per ADV bars request. Decision 21's budget row was 200 symbols x
#: ~21 daily bars, one page; since Q10 a request spans 272 sessions (the
#: window plus the one-year listing lookback), so a full 200-symbol batch is
#: ~54,400 points, six 10,000-bar pages -- :meth:`AlpacaProvider.stock_bars`
#: follows the page token. The tradeability refresh sends at most 100 symbols
#: (27,200 points, three pages).
ADV_MAX_SYMBOLS: Final = 200

#: How far out the standard-root check looks for a contract. The contracts
#: endpoint's ``expiration_date_lte`` **defaults to the next weekend** (its
#: reference, and ``p4_contracts_root_default_window_xrx.json``: XRX, which
#: lists no weeklies, answered empty without this). LEAPS reach ~3 years.
_ROOT_CHECK_HORIZON: Final = timedelta(days=4 * 366)

#: Symbols quoted in the ``alpaca_asset_attributes_missing`` warning; the
#: count is always the full figure.
_ATTRIBUTES_SAMPLE: Final = 10


def standard_root_params(underlying: str, root: str, *, today: date) -> dict[str, Any]:
    """The query :meth:`AlpacaProvider.has_standard_root` sends -- the one source for it.

    ``tests/fixtures/record_alpaca_news.py`` builds its root checks from this
    too, so a fixture recorded from now on is the provider's own request.
    ``today`` is the New York date. ``underlying`` and ``root`` are equal in
    the provider; the recorder varies ``root`` (``GME``/``GME1``) to prove the
    two filters combine.
    """
    return {
        "underlying_symbols": underlying,
        "root_symbol": root,
        "status": ContractStatus.ACTIVE.value,
        "expiration_date_lte": (today + _ROOT_CHECK_HORIZON).isoformat(),
        "limit": 1,
    }


@dataclass(frozen=True, slots=True)
class AlpacaNews:
    """One :meth:`AlpacaProvider.news` call's articles and the cursor for the next.

    Mirrors :class:`~corollary.data.providers.massive.MassiveNews`, with one
    difference that follows from the vendor: Alpaca's ``start`` is
    **inclusive** and filters on ``updated_at``, so the cursor is an
    ``updated_at`` and the cursor re-reads the articles stamped
    with it (idempotent downstream, and it also catches a late tie that
    Massive's ``.gt`` cannot).
    """

    #: Newest ``published_at`` first, then by ``vendor_id``; unique by ``vendor_id``.
    articles: tuple[NewsArticle, ...]
    #: The next call's ``start``: the newest ``updated_at`` read, truncated to
    #: the second (no back-off -- ``start`` is inclusive), or the ``start``
    #: passed in when nothing was. Never below that ``start`` floored to the
    #: second (a sub-second ``start`` re-reads its own second), never above the
    #: request's ``end`` (or its clock when no ``end`` was given).
    cursor: datetime
    #: ``False`` when the call stopped with a page token pending: at the page
    #: cap once the cursor had advanced, or at the overrun ceiling when it
    #: could not (logged ``alpaca_news_cursor_stalled``).
    complete: bool
    pages: int
    #: Rows refused as malformed, each logged as ``alpaca_news_row_skipped``.
    skipped: int


class FeedConfigError(RuntimeError):
    """A feed environment variable is missing or not a value Alpaca accepts.

    Deliberately fatal. CLAUDE.md's reasoning is specific and worth repeating
    at the raise site: defaulting the historical equity feed to IEX measures
    ``min_avg_volume`` against ~2.5% of real volume, so a 5,000,000 threshold
    filters on a fortieth of what the strategy author wrote — and nothing
    errors, the scanner just quietly returns a different universe.
    """


class CredentialsError(RuntimeError):
    """No API key pair in the environment for the requested account."""


@dataclass(frozen=True, slots=True)
class FeedConfig:
    """The three feed names, resolved from the environment exactly once.

    Read **only** here. CLAUDE.md: *"Feed names are configuration, never
    literals. Three env vars, read only inside ``data/providers/alpaca.py``."*
    Upgrading to Algo Trader Plus sets all three to ``opra``/``sip``/``sip``
    and changes nothing else in the codebase.
    """

    options: str
    stock_historical: str
    stock_realtime: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "FeedConfig":
        import os

        source: Mapping[str, str] = os.environ if env is None else env
        return cls(
            options=_require_feed(
                source,
                ALPACA_OPTIONS_FEED_ENV,
                OPTION_FEEDS,
                "the options feed. `indicative` is the free 15-minute-delayed "
                "derivative of OPRA; `opra` needs a paid subscription and a "
                "signed agreement",
            ),
            stock_historical=_require_feed(
                source,
                ALPACA_STOCK_FEED_HISTORICAL_ENV,
                STOCK_HISTORICAL_FEEDS,
                "the historical equity feed. This must be `sip` even on the "
                "Basic plan: SIP is 100% of US volume and IEX is ~2.5%, and "
                "any request whose `end` is more than 15 minutes old may use "
                "SIP for free. Defaulting it to IEX would silently measure "
                "every strategy's min_avg_volume against a fortieth of real "
                "volume",
            ),
            stock_realtime=_require_feed(
                source,
                ALPACA_STOCK_FEED_REALTIME_ENV,
                STOCK_REALTIME_FEEDS,
                "the real-time equity feed, used for snapshots and latest "
                "quotes. `iex` on the Basic plan",
            ),
        )


def _require_feed(
    env: Mapping[str, str], name: str, allowed: frozenset[str], purpose: str
) -> str:
    """Read one feed variable, or raise. Never returns a default."""
    raw = env.get(name)
    if raw is None or not raw.strip():
        raise FeedConfigError(
            f"{name} is not set. It configures {purpose}. "
            f"Accepted values: {', '.join(sorted(allowed))}. "
            "This raises rather than defaulting because a wrong feed produces "
            "plausible numbers rather than an error — see CLAUDE.md, "
            "'Working with market data'. Add it to your .env; the name is "
            "already in .env.example."
        )
    value = raw.strip().lower()
    if value not in allowed:
        raise FeedConfigError(
            f"{name}={raw.strip()!r} is not a feed this endpoint accepts. "
            f"It configures {purpose}. "
            f"Accepted values: {', '.join(sorted(allowed))}."
        )
    return value


@dataclass(frozen=True, slots=True)
class AlpacaCredentials:
    """An API key pair and the trading host it belongs to.

    ``__repr__`` is overridden and the class is not printable in full. Rule 6:
    *"No keys in code, in tests, in fixtures, or in log output."* A plain
    dataclass repr would put the secret into any exception traceback that
    happens to hold a provider — which is most of them.
    """

    key_id: str
    secret_key: str
    trading_base_url: str
    is_paper: bool

    def __repr__(self) -> str:
        masked = f"{self.key_id[:2]}…{self.key_id[-2:]}" if len(self.key_id) > 4 else "…"
        kind = "paper" if self.is_paper else "LIVE"
        return f"AlpacaCredentials({kind}, key_id={masked!r}, secret=<hidden>)"

    __str__ = __repr__

    def headers(self) -> dict[str, str]:
        return {
            "APCA-API-KEY-ID": self.key_id,
            "APCA-API-SECRET-KEY": self.secret_key,
            "Accept": "application/json",
        }

    @classmethod
    def paper_from_env(
        cls, env: Mapping[str, str] | None = None
    ) -> "AlpacaCredentials":
        """The paper pair. Rule 5: paper is the default, everywhere."""
        return cls._from_env(
            env, ALPACA_PAPER_KEY_ENV, ALPACA_PAPER_SECRET_ENV,
            PAPER_TRADING_BASE_URL, is_paper=True,
        )

    @classmethod
    def live_from_env(
        cls, env: Mapping[str, str] | None = None
    ) -> "AlpacaCredentials":
        """The live pair. Nothing in Phase 2 calls this — see rule 5.

        Present so the Settings page can report *presence* of live keys
        without a second code path, and so Phase 7 has one place to change.
        """
        return cls._from_env(
            env, ALPACA_LIVE_KEY_ENV, ALPACA_LIVE_SECRET_ENV,
            LIVE_TRADING_BASE_URL, is_paper=False,
        )

    @classmethod
    def _from_env(
        cls,
        env: Mapping[str, str] | None,
        key_name: str,
        secret_name: str,
        trading_base_url: str,
        *,
        is_paper: bool,
    ) -> "AlpacaCredentials":
        import os

        source: Mapping[str, str] = os.environ if env is None else env
        key_id = (source.get(key_name) or "").strip()
        secret_key = (source.get(secret_name) or "").strip()
        missing = [
            name
            for name, value in ((key_name, key_id), (secret_name, secret_key))
            if not value
        ]
        if missing:
            raise CredentialsError(
                f"{' and '.join(missing)} not set in the environment. "
                "The names are in .env.example; the values never appear in "
                "code, fixtures or logs."
            )
        return cls(
            key_id=key_id,
            secret_key=secret_key,
            trading_base_url=trading_base_url,
            is_paper=is_paper,
        )


# --------------------------------------------------------------------------
# Wire decoding
# --------------------------------------------------------------------------


#: The coercions themselves live in :mod:`corollary.wire`, vendor-neutral,
#: because ``engine/execution/alpaca.py`` needs the identical decode path and
#: ``as_datetime``'s nanosecond truncation must not exist twice. They are
#: re-bound here under the private names every call site below already uses,
#: and wrapped in :func:`corollary.wire.translating` so a malformed value
#: still surfaces as the ``ProviderError`` this module's callers handle. A
#: ``TypeError`` is deliberately not translated: a float reaching the money
#: path is a bug in this repository, not a vendor response. The two numeric
#: coercions are not wrapped here: :func:`_as_decimal` and :func:`_as_int`
#: below catch their failures themselves, because ``translating`` would both
#: miss ``as_int``'s bare ``ValueError`` and copy the vendor's string into the
#: message.
_decode = translating(ProviderError, decode_json)
_as_datetime = translating(ProviderError, as_datetime)
_as_date = translating(ProviderError, as_date)


# --------------------------------------------------------------------------
# The shape of a 200 body
# --------------------------------------------------------------------------
#
# A 200 whose body is not the shape the parsers walk -- a required field
# absent, an array where an object belongs, an object where a number does --
# used to escape as a bare ``KeyError``/``AttributeError``/``TypeError``, which
# no caller handles: ``/api/markets/stocks`` answered 500 and the Pulse card
# called the vendor's fault the terminal's. These helpers turn exactly those
# lookups into the ``ProviderError`` every caller already handles, and nothing
# wider. Their messages name *what* was malformed from our own vocabulary
# (the endpoint, the record kind, the field, JSON's type name) and quote no
# vendor value; the one vendor string they may carry is a symbol map key,
# which is why each still goes through ``vendor_detail`` for its bound.


def _json_type(value: Any) -> str:
    """JSON's name for a decoded value's type -- a fixed vocabulary, never vendor text."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, Mapping):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (int, Decimal)):
        return "number"
    return type(value).__name__


def _malformed(text: str) -> ProviderError:
    return ProviderError(f"malformed response: {vendor_detail(text)}")


class _UnreadableNumber(ProviderError):
    """A string in a number's place that does not read as one, or a number past the bound.

    A ``ProviderError`` like any other malformed body, and its message is
    our words only. ``vendor_text`` is the coercion's own message, which
    quotes the vendor's string (cut by ``wire.bounded_repr``); it is ``None``
    for a bound refusal, whose message already names the bound and which has
    no value of the vendor's to show. It is kept for exactly one reader, the
    quote stream's unreadable-quote WARNING, through :meth:`log_text`, which
    the stream passes through its ``_detail`` bound and scrub so that a
    broken field's log still shows what arrived. Nothing else reads it, so
    the REST path's ``ProviderError`` -- the one a 502 body and the Pulse
    card carry -- quotes nothing.
    """

    def __init__(self, text: str, vendor_text: str | None) -> None:
        super().__init__(f"malformed response: {vendor_detail(text)}")
        self.vendor_text = vendor_text

    def log_text(self) -> str:
        """The stream log's text: the message, then the vendor's text if there is any."""
        if self.vendor_text is None:
            return str(self)
        return f"{self} ({self.vendor_text})"


def _object(value: Any, what: str) -> Mapping[str, Any]:
    """``value``, which the body must hold as a JSON object."""
    if not isinstance(value, Mapping):
        raise _malformed(f"{what} is a JSON {_json_type(value)}, not an object")
    return value


def _array(value: Any, what: str) -> list[Any]:
    """``value``, which the body must hold as a JSON array."""
    if not isinstance(value, list):
        raise _malformed(f"{what} is a JSON {_json_type(value)}, not an array")
    return value


def _required(row: Mapping[str, Any], key: str, what: str) -> Any:
    """``row[key]``, where the field's absence is the vendor's fault, not ours."""
    if key not in row:
        raise _malformed(f"{what} is missing required field {key!r}")
    return row[key]


def _refuse_container(value: Any) -> None:
    """A number's place holding a JSON array, object or boolean is a vendor shape.

    ``wire.as_decimal`` and ``wire.as_int`` raise ``TypeError`` for these, and
    that ``TypeError`` is deliberately left untranslated so that a *float*
    reaching the money path stays a loud error. These three are different:
    ``decode_json`` produces them, so they are what Alpaca sent, and they are
    refused here as a malformed body.

    **A float is not refused here and still raises ``TypeError`` -- and a
    200 body can produce one.** ``decode_json`` parses with
    ``parse_float=Decimal``, but ``json.loads`` routes the non-standard
    literals ``NaN``, ``Infinity`` and ``-Infinity`` through ``parse_constant``
    instead, which yields a ``float``. So ``{"p": NaN}`` from the vendor
    decodes cleanly and reaches the Decimal boundary as a ``TypeError``, not
    a ``ProviderError``. That predates this guard and is pinned as it stands
    by ``test_a_float_still_reaches_the_decimal_boundary_as_a_type_error``;
    whether to refuse it as a malformed body instead is an open decision,
    not settled here. (The *string* ``"NaN"`` is a different path:
    ``wire.as_decimal`` refuses it as non-finite, and :func:`_as_decimal`
    reports that as malformed.)
    """
    if isinstance(value, (bool, list, Mapping)):
        raise _malformed(f"expected a number, got a JSON {_json_type(value)}")


def _as_decimal(value: Any) -> Decimal | None:
    """A price or other exact amount, or ``None`` if absent.

    A string that is not a finite number -- ``"abc"``, ``"NaN"`` -- is a
    malformed body. ``wire.as_decimal``'s own message quotes the string, so
    it is replaced with ours, and the chain is cut (``from None``) so that a
    logged traceback does not print the vendor's text either; the quote
    stream's log gets it back, bounded, through :class:`_UnreadableNumber`.

    A number past :data:`~corollary.wire.MAX_ADJUSTED_EXPONENT` (``"1e5000"``)
    is a malformed body too, but it *is* a finite number, so it is told apart
    by type (:class:`~corollary.wire.NumberPastBound`) and worded as what it
    is. Like the bound check, it names the bound and never the value.
    """
    _refuse_container(value)
    try:
        return as_decimal(value)
    except NumberPastBound:
        raise _UnreadableNumber(
            "expected a number, got one whose leading digit sits more than "
            f"{MAX_ADJUSTED_EXPONENT:,} places from the decimal point",
            None,  # the bound refusal's own text is this sentence again
        ) from None
    except WireFormatError as exc:
        raise _UnreadableNumber(
            "expected a number, got a string that is not a finite number", str(exc)
        ) from None


def _as_int(value: Any) -> int | None:
    """A count (a size, a volume, open interest), or ``None`` if absent.

    ``wire.as_int`` reads a string with a bare ``int()``, so ``"abc"``,
    ``"1.5"``, ``"1e3"`` and a string past Python's 4,300-digit conversion
    limit all raise ``ValueError`` -- which ``translating`` would not have
    caught, and which quotes the string. Both are replaced with ours, chain
    cut, for the reason :func:`_as_decimal` gives. ``WireFormatError`` (a
    non-finite ``Decimal``) is a ``ValueError`` too, so one clause covers it.
    """
    _refuse_container(value)
    try:
        return as_int(value)
    except ValueError as exc:
        raise _UnreadableNumber(
            "expected a count, got a string that is not a whole number", str(exc)
        ) from None


def _price_or_none(value: Any) -> Decimal | None:
    """A quote side, where Alpaca documents ``0`` as *"no active bid/ask"*.

    The distinction is the difference between "this is worth nothing" and "no
    one is quoting it", and collapsing them puts an invented mid into the
    input of a derived implied volatility.

    **A non-finite value is neither, and is refused rather than read as
    either.** ``decode_msgpack`` converts a non-finite float64 to
    ``Decimal('NaN')`` or ``Decimal('Infinity')`` *successfully* -- the
    conversion is exact about a value that is not a number -- and ``<=`` on a
    NaN raises ``InvalidOperation``, an ``ArithmeticError`` that the stream's
    publish path does not catch, so one malformed price took the whole socket
    down. Returning ``None`` instead would be worse than raising: "nobody is
    quoting it" is a legitimate market state, and reporting a vendor fault as
    one hides it. Raising costs exactly the one quote, logged, via the catch
    the publish path already has.
    """
    parsed = _as_decimal(value)
    if parsed is None:
        return None
    if not parsed.is_finite():
        raise ProviderError(f"price is not a finite number: {parsed}")
    if parsed <= 0:
        return None
    return parsed


#: ``_quote``, ``_trade`` and ``_bar`` read a falsy record (``null``, ``{}``,
#: ``[]``) as *no record*, as they always have; a truthy one that is not an
#: object is malformed.


def _quote(symbol: str, payload: Any) -> Quote | None:
    if not payload:
        return None
    what = f"quote for {symbol}"
    row = _object(payload, what)
    return Quote(
        symbol=symbol,
        bid=_price_or_none(row.get("bp")),
        ask=_price_or_none(row.get("ap")),
        bid_size=_as_int(row.get("bs")) or 0,
        ask_size=_as_int(row.get("as")) or 0,
        at=_as_datetime(_required(row, "t", what)),
    )


def _trade(symbol: str, payload: Any) -> Trade | None:
    if not payload:
        return None
    what = f"trade for {symbol}"
    row = _object(payload, what)
    price = _as_decimal(row.get("p"))
    if price is None:
        return None
    return Trade(
        symbol=symbol,
        price=price,
        size=_as_int(row.get("s")) or 0,
        at=_as_datetime(_required(row, "t", what)),
    )


def _bar(symbol: str, payload: Any) -> Bar | None:
    if not payload:
        return None
    row = _object(payload, f"bar for {symbol}")

    def need(key: str) -> Decimal:
        value = _as_decimal(row.get(key))
        if value is None:
            # ``payload!r`` is unbounded and unredacted deliberately. This is
            # reached only after a 200 -- ``_get`` raises on >= 400 before
            # ``_decode`` -- so it is one decoded OHLCV row: no free text, no
            # credential, no account identifier. It is one of exactly two
            # interpolations on this vendor surface that do NOT pass through
            # ``wire.vendor_detail``. If a 200 payload ever gains free text,
            # that exemption stops holding and this must route through
            # ``_detail`` like the error branches already do.
            raise ProviderError(f"bar for {symbol} is missing {key!r}: {payload!r}")
        return value

    return Bar(
        symbol=symbol,
        at=_as_datetime(_required(row, "t", f"bar for {symbol}")),
        open=need("o"),
        high=need("h"),
        low=need("l"),
        close=need("c"),
        volume=_as_int(row.get("v")) or 0,
        trade_count=_as_int(row.get("n")) or 0,
        vwap=_as_decimal(row.get("vw")),
    )


def _latest_quotes(payload: Any, endpoint: str) -> dict[str, Quote]:
    """A latest-quotes body: ``{"quotes": {symbol: quote}}``, stocks or options."""
    quotes = _object(payload, f"{endpoint} body").get("quotes") or {}
    result: dict[str, Quote] = {}
    for symbol, raw in _object(quotes, f"{endpoint}'s 'quotes'").items():
        quote = _quote(symbol, raw)
        if quote is not None:
            result[symbol] = quote
    return result


def _option_contract(payload: Any) -> OptionContract:
    row = _object(payload, "option contract row")
    symbol = str(_required(row, "symbol", "option contract row"))
    what = f"option contract {symbol}"
    underlying = str(_required(row, "underlying_symbol", what))
    # `root_symbol` is NOT in the endpoint's `required` list, so it can be
    # absent even though every contract sampled carried it. Falling back to
    # the OCC root keeps adjusted-contract detection working rather than
    # defaulting it to the underlying, which would call every adjusted
    # contract standard — the failure direction that costs money.
    root = row.get("root_symbol")
    if root:
        root_symbol = str(root).strip()
    else:
        try:
            root_symbol = parse_occ_symbol(symbol).root
        except ValueError:
            raise _malformed(
                f"{what} has no root_symbol and its symbol is not OCC"
            ) from None
    expiration = _as_date(_required(row, "expiration_date", what))
    if expiration is None:
        raise ProviderError(f"contract {symbol} has no expiration date")
    strike = _as_decimal(_required(row, "strike_price", what))
    multiplier = _as_decimal(_required(row, "multiplier", what))
    size = _as_decimal(_required(row, "size", what))
    if strike is None or multiplier is None or size is None:
        # Unbounded ``payload!r`` on purpose -- the second of the two sites
        # noted in ``_bar``. Bounding costs more here than anywhere: an
        # adjusted contract's ``deliverables`` runs to ~986 characters, and
        # that field is exactly what distinguishes a ``GME1`` delivering
        # 100 GME + 10 GME.WS from a standard contract. Truncating it would
        # remove the diagnostic that ``ledger.RejectionRule.
        # UNVERIFIED_DELIVERABLE`` exists to make answerable.
        raise ProviderError(
            f"contract {symbol} is missing strike, multiplier or size: {payload!r}"
        )
    try:
        option_type = OptionType(str(_required(row, "type", what)).lower())
    except ValueError:
        raise _malformed(f"{what} has a 'type' that is neither call nor put") from None
    return OptionContract(
        symbol=symbol,
        underlying_symbol=underlying,
        root_symbol=root_symbol,
        expiration=expiration,
        option_type=option_type,
        strike=strike,
        style=str(row.get("style", "")),
        multiplier=multiplier,
        size=size,
        open_interest=_as_int(row.get("open_interest")),
        open_interest_date=_as_date(row.get("open_interest_date")),
        close_price=_as_decimal(row.get("close_price")),
        close_price_date=_as_date(row.get("close_price_date")),
        tradable=bool(row.get("tradable", False)),
        status=str(row.get("status", "")),
        name=str(row.get("name", "")),
        deliverables=tuple(
            _deliverable(item, what)
            for item in _array(row.get("deliverables") or [], f"{what} deliverables")
        ),
    )


def _deliverable(payload: Any, contract: str) -> OptionDeliverable:
    """One entry of a contract's deliverables array.

    ``amount`` is documented nullable -- *"can be null in case the deliverable
    settlement is delayed and the amount is yet to be determined"* -- so the
    ``None`` survives rather than becoming a zero.
    """
    row = _object(payload, f"a deliverable of {contract}")
    return OptionDeliverable(
        type=str(row.get("type", "")),
        symbol=str(row.get("symbol", "")),
        amount=_as_decimal(row.get("amount")),
        allocation_percentage=_as_decimal(row.get("allocation_percentage")),
        settlement_type=str(row.get("settlement_type", "")),
        settlement_method=str(row.get("settlement_method", "")),
        delayed_settlement=bool(row.get("delayed_settlement", False)),
    )


# --------------------------------------------------------------------------
# The provider
# --------------------------------------------------------------------------


class AlpacaProvider(MarketDataProvider):
    """Alpaca market data over REST, with a per-host request budget.

    Construct with :meth:`from_env` in production. The explicit constructor
    exists so tests can inject an ``httpx.MockTransport`` client, a frozen
    clock and a fake sleeper, and therefore make **no live calls at all**.
    """

    def __init__(
        self,
        *,
        credentials: AlpacaCredentials,
        feeds: FeedConfig,
        client: httpx.AsyncClient | None = None,
        limiter: HostRateLimiter | None = None,
        risk_free_rate: RiskFreeRateSource | None = None,
        dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
        now: Callable[[], datetime] | None = None,
        close_at: CloseAt | None = None,
    ) -> None:
        self._credentials = credentials
        self._feeds = feeds
        self._client = client if client is not None else httpx.AsyncClient(timeout=15.0)
        self._owns_client = client is None
        # Shared unless one is passed in. A private limiter per provider means
        # two providers in one process each believe they hold 200/min against
        # a single server-side ceiling — see `ratelimit.default_limiter`.
        self._limiter = limiter if limiter is not None else default_limiter()
        # Decision 19: the rate derived greeks are solved at is read from
        # here once per chain, and recorded on every derived snapshot. The
        # process's one source is shared with the FRED refresh job (see
        # ``api/deps.py``); a provider built without one prices at the
        # labelled default, never at an unlabelled constant.
        self._rates = risk_free_rate if risk_free_rate is not None else RiskFreeRateSource()
        self._dividend_yield = dividend_yield
        self._now = now if now is not None else lambda: datetime.now(timezone.utc)
        # The market calendar enters here and nowhere deeper. `blackscholes`
        # stays pure arithmetic; this is the composition point that gives it
        # the 13:00 ET close on the ~10 half-days a year.
        self._close_at: CloseAt = close_at if close_at is not None else nyse_close_at

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> "AlpacaProvider":
        """Build from the process environment. Paper credentials, per rule 5."""
        return cls(
            credentials=AlpacaCredentials.paper_from_env(env),
            feeds=FeedConfig.from_env(env),
            **kwargs,
        )

    @property
    def feeds(self) -> FeedConfig:
        return self._feeds

    @property
    def stock_snapshot_feed(self) -> str:
        """The real-time equity feed, which is what :meth:`stock_snapshots` requests."""
        return self._feeds.stock_realtime

    @property
    def limiter(self) -> HostRateLimiter:
        """The budget this provider spends against. Shared by default."""
        return self._limiter

    @property
    def rates(self) -> RiskFreeRateSource:
        """The risk-free rate source derived analytics are solved at (decision 19)."""
        return self._rates

    @property
    def risk_free_rates(self) -> RiskFreeRateSource:
        """:attr:`rates`, through the interface the registry checks it by."""
        return self._rates

    async def aclose(self) -> None:
        """Close the transport, but only if we opened it."""
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "AlpacaProvider":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ---------------------------------------------------------------- HTTP

    def _detail(self, response: httpx.Response) -> str:
        """This response's body, bounded and de-identified for an error message.

        **Both halves of the key pair** go in as literals, because both are
        sent: :meth:`AlpacaCredentials.headers` puts the key id in
        ``APCA-API-KEY-ID`` and the secret in ``APCA-API-SECRET-KEY`` on every
        request this provider makes. Alpaca echoes neither in an error body,
        and nothing about that is a guarantee — anything in front of it that
        reflects request headers into an error page (a WAF, a corporate proxy,
        a future error shape) writes a credential into a body this method then
        quotes into an exception message, and rule 6 covers log output.

        The 403 branch is the one that matters most. An entitlement or auth
        rejection is precisely the response most likely to quote back what it
        rejected, and this provider's 403 is not rare: ``feed=opra`` inside
        the 15-minute window answers with one on every call. A 40-character
        secret sits well inside :data:`ERROR_BODY_MAX`, so the bound is no
        protection here; the substitution is.
        """
        return vendor_detail(
            response.text,
            secrets=(self._credentials.key_id, self._credentials.secret_key),
        )

    async def _get(
        self,
        base_url: str,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        not_found_ok: bool = False,
    ) -> Any:
        """One GET, metered against the bucket for that host.

        The host is derived from ``base_url`` rather than passed in, so a new
        endpoint cannot accidentally be billed to the wrong budget.

        ``not_found_ok`` makes a 404 return :data:`_NOT_FOUND` instead of
        raising -- a sentinel, not ``None``, because a 200 whose body is JSON
        ``null`` also decodes to ``None`` and must not read as "not found".
        **Only a 404 whose body is Alpaca's own asset-not-found envelope**
        (:func:`_is_asset_not_found`) counts: a gateway, a moved route or a
        wrong URL prefix answering 404 to everything -- HTML, empty, or any
        other JSON -- falls through and raises like every other status, so
        it can never record every CUSIP as unresolvable. Only
        :meth:`asset_by_cusip` passes it; every other status still raises
        exactly as before.
        """
        url = f"{base_url}{path}"
        host = httpx.URL(base_url).host
        await self._limiter.acquire(host)

        try:
            response = await self._client.get(
                url, params=_clean_params(params), headers=self._credentials.headers()
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"GET {path} failed: {exc}") from exc

        if (
            not_found_ok
            and response.status_code == 404
            and _is_asset_not_found(response.text)
        ):
            return _NOT_FOUND
        if response.status_code == 403:
            raise FeedAccessError(
                f"GET {path} returned 403: {self._detail(response)}. This is an "
                "entitlement, not a bug — the Basic plan serves `indicative` "
                "options and IEX real-time equities, and `opra`/`sip` inside "
                "the last 15 minutes answers with an auth error rather than "
                "empty data. Check the plan before debugging the code."
            )
        if response.status_code == 429:
            # Neither the body nor any raw header is quoted here (rule 6):
            # the reset is quoted as *parsed*, an ISO instant or "absent",
            # because this message reaches the SPDR build's ERROR abort line
            # verbatim and a proxy may echo request headers into the
            # response. Anything added to this branch later goes through
            # `_detail` like the two above.
            reset_at = _rate_limit_reset(response)
            raise RateLimitedError(
                f"GET {path} returned 429 despite the local budget. The server "
                "window and the local bucket disagree — this process's own "
                "burst, or another process sharing this key. Server window "
                f"reset: {reset_text(reset_at)}",
                reset_at=reset_at,
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"GET {path} returned {response.status_code}: "
                f"{self._detail(response)}"
            )
        return _decode(response.text)

    async def _paginate_bars(
        self, path: str, params: Mapping[str, Any], *, limit: int | None
    ) -> list[Any]:
        """Follow the page token, but stop once ``limit`` bars are in hand.

        Alpaca's ``limit`` is **per page**. Passing a caller's cap straight
        through and then paginating to exhaustion gives a parameter that reads
        like a bound and bounds nothing: ``stock_bars(["NVDA"], MINUTE,
        start=a year ago, limit=200)`` — a caller deliberately narrowing the
        request — used to spend a page per 200 bars until it hit the page
        ceiling, then raise and tell them to narrow a request they had already
        narrowed.

        Here ``limit`` is a cap on the total bars returned, as the ABC now
        says, and the page size is derived from what is left of it. The number
        of requests is therefore at most ``ceil(limit / _BARS_PAGE_LIMIT)``.
        """
        if limit is not None and limit <= 0:
            raise ValueError(
                f"limit must be a positive number of bars when given, got "
                f"{limit!r}. Pass None for 'as many as the window holds'."
            )
        pages: list[Any] = []
        token: str | None = None
        remaining = limit
        for _ in range(_MAX_PAGES):
            page_size = (
                _BARS_PAGE_LIMIT
                if remaining is None
                else min(remaining, _BARS_PAGE_LIMIT)
            )
            page = await self._get(
                DATA_BASE_URL,
                path,
                {**params, "limit": page_size, "page_token": token},
            )
            pages.append(page)
            if remaining is not None:
                remaining -= _count_bars(page)
                if remaining <= 0:
                    return pages
            token = page.get("next_page_token") if isinstance(page, dict) else None
            if not token:
                return pages
        raise ProviderError(
            f"GET {path} did not terminate within {_MAX_PAGES} pages. Refusing "
            "to return a partial result — narrow the window, or pass a `limit`."
        )

    async def _paginate(
        self, base_url: str, path: str, params: Mapping[str, Any]
    ) -> list[Any]:
        """Follow ``next_page_token`` to exhaustion, returning every page.

        Raises rather than truncating at the cap. A silently short chain is a
        chain missing strikes, and a scanner filtering on a partial universe
        gives a deterministic wrong answer — the worst kind.
        """
        pages: list[Any] = []
        token: str | None = None
        for _ in range(_MAX_PAGES):
            page = await self._get(
                base_url, path, {**params, "page_token": token}
            )
            pages.append(page)
            token = page.get("next_page_token") if isinstance(page, dict) else None
            if not token:
                return pages
        raise ProviderError(
            f"GET {path} did not terminate within {_MAX_PAGES} pages. Refusing "
            "to return a partial result — narrow the request instead."
        )

    # ------------------------------------------------------------- feeds

    def _historical_cutoff(self) -> datetime:
        """The newest ``end`` the historical feed will serve.

        Fifteen minutes plus a minute of slack. The boundary is evaluated
        against Alpaca's clock, not ours, and a request landing a second
        inside it answers with an auth error rather than less data.
        """
        return self._now() - REALTIME_DELAY - _DELAY_MARGIN

    def _historical_end(
        self, start: datetime | None, end: datetime | None
    ) -> datetime:
        """The ``end`` a bars request may actually ask for, or a refusal.

        **Bars are the historical surface and always use the historical
        feed.** CLAUDE.md draws the line at the endpoint rather than at the
        timestamp: *"Only the latest/snapshot endpoints and the live stream
        are IEX-limited."* So ``stock_realtime`` has no call site here at all.

        The bug this replaces looked only at ``end``, and an *explicit* one
        was used verbatim. ``stock_bars(u, start=T-20d, end=datetime.now(tz))``
        therefore put the **entire twenty-day window** on IEX — ~2.5% of US
        volume — so the scanner's 20-day average volume came out at a fortieth
        of the real figure and a ``min_avg_volume`` of 5,000,000 filtered on
        125,000. Nothing errored and nothing logged.

        Splitting the request was considered and rejected as both too clever
        for the engine and wrong: on any timeframe coarser than the embargo
        the two halves overlap in the same bar, and merging them would print
        one bar whose volume came from IEX beside nineteen whose volume came
        from SIP. A series that disagrees with itself about what "volume"
        means is worse than a series that is sixteen minutes short.

        So the window is shortened, out loud. And when *nothing* of it
        survives the shortening, the request is refused rather than answered
        from the thin feed under the same name.
        """
        # Both bounds are checked for awareness *before* either is compared
        # against the cutoff. Comparing a naive datetime to an aware one is a
        # bare TypeError from deep inside a comparison, and the caller has no
        # way to tell which of the two arguments was at fault.
        _require_aware(start, "start")
        _require_aware(end, "end")
        cutoff = self._historical_cutoff()
        if start is not None and start >= cutoff:
            raise ProviderError(
                f"stock_bars: the whole window {_rfc3339(start)}.."
                f"{_rfc3339(end) if end else 'now'} lies inside the "
                f"{int(REALTIME_DELAY.total_seconds() // 60)}-minute real-time "
                f"embargo, so the historical feed "
                f"({self._feeds.stock_historical}) cannot serve any of it. "
                "Refusing rather than falling back to the real-time feed: it "
                "is IEX on this plan, ~2.5% of US volume, and a request that "
                "silently answers with a fortieth of the volume under the same "
                "name is the min_avg_volume failure CLAUDE.md is written "
                "against. For the live tail ask stock_snapshots() or "
                "latest_stock_quotes(), which are real-time by design and say "
                "so."
            )
        if end is None:
            # Not a clamp — nobody asked for anything beyond it. Defaulting to
            # "now" instead is the same failure in its likeliest disguise,
            # since nobody writes `end=` when they mean "up to the present".
            return cutoff
        if end <= cutoff:
            return end
        logger.warning(
            "stock_bars: end shortened from %s to %s — the last %s of the "
            "window is inside the real-time embargo and only the %s feed "
            "serves it, which is ~2.5%% of US volume. Mixing it into a %s "
            "series would make the final bar's volume a fortieth of the rest, "
            "so it is dropped instead.",
            _rfc3339(end),
            _rfc3339(cutoff),
            end - cutoff,
            self._feeds.stock_realtime,
            self._feeds.stock_historical,
            extra={
                "requested_end": _rfc3339(end),
                "effective_end": _rfc3339(cutoff),
                "feed": self._feeds.stock_historical,
            },
        )
        return cutoff

    # ------------------------------------------------------------- stocks

    async def latest_stock_quotes(
        self, symbols: Sequence[str]
    ) -> dict[str, Quote]:
        if not symbols:
            return {}
        payload = await self._get(
            DATA_BASE_URL,
            "/v2/stocks/quotes/latest",
            {"symbols": ",".join(symbols), "feed": self._feeds.stock_realtime},
        )
        return _latest_quotes(payload, "GET /v2/stocks/quotes/latest")

    async def stock_snapshots(
        self, symbols: Sequence[str]
    ) -> dict[str, StockSnapshot]:
        """Latest trade, quote and bars per symbol.

        Note the response shape asymmetry against the option chain: this
        endpoint returns a **bare map** of symbol to snapshot, while
        ``/v1beta1/options/snapshots/{underlying}`` wraps its map in a
        ``snapshots`` key alongside ``next_page_token``. Same word, two
        envelopes.
        """
        if not symbols:
            return {}
        payload = await self._get(
            DATA_BASE_URL,
            "/v2/stocks/snapshots",
            {"symbols": ",".join(symbols), "feed": self._feeds.stock_realtime},
        )
        return {
            symbol: StockSnapshot(
                symbol=symbol,
                latest_quote=_quote(symbol, raw.get("latestQuote")),
                latest_trade=_trade(symbol, raw.get("latestTrade")),
                minute_bar=_bar(symbol, raw.get("minuteBar")),
                daily_bar=_bar(symbol, raw.get("dailyBar")),
                previous_daily_bar=_bar(symbol, raw.get("prevDailyBar")),
            )
            for symbol, raw in _object(payload, "GET /v2/stocks/snapshots body").items()
            if isinstance(raw, dict)
        }

    async def stock_bars(
        self,
        symbols: Sequence[str],
        *,
        timeframe: BarTimeframe = BarTimeframe.DAY,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        adjustment: BarAdjustment = "split",
    ) -> dict[str, list[Bar]]:
        # Checked before anything else, the empty list included: `Literal` is
        # static only, and an unknown value sent anyway is either a 400 or --
        # worse -- the vendor's own default, which is `raw`.
        if adjustment not in BAR_ADJUSTMENTS:
            raise ValueError(
                f"stock_bars: adjustment {adjustment!r} is not one of "
                f"{sorted(BAR_ADJUSTMENTS)}"
            )
        if not symbols:
            return {}
        # Resolved first: `_historical_end` validates both bounds by name, and
        # a dict literal would otherwise evaluate `_rfc3339(start)` before it.
        resolved_end = self._historical_end(start, end)
        pages = await self._paginate_bars(
            "/v2/stocks/bars",
            {
                "symbols": ",".join(symbols),
                "timeframe": timeframe.value,
                "start": _rfc3339(start),
                "end": _rfc3339(resolved_end),
                # Always the historical feed. See `_historical_end`.
                "feed": self._feeds.stock_historical,
                # The caller's choice, defaulting to `split` (see
                # `MarketDataProvider.stock_bars`). Split adjustment is not
                # optional for anything that compares volume: a pre-split bar
                # reports a quarter of the share count at four times the
                # price, so an unadjusted average volume is wrong by the split
                # ratio across the boundary. Dividend adjustment is *not* the
                # default -- it rewrites historical prices so a chart
                # disagrees with what printed on the day -- but the sentiment
                # audit asks for `all`, because a return across an ex-date
                # must not read the dividend as a loss.
                "adjustment": adjustment,
                "sort": "asc",
            },
            limit=limit,
        )
        # Mapping to `Bar` builds Decimals for every price on every row, which
        # over a composite history load is ~100,000 bars a call: long enough
        # on the event loop to stall the socket readers the watchdog judges
        # (rule 9). It is pure, so it runs in a worker thread.
        return await asyncio.to_thread(_collect_bars, pages)

    # ------------------------------------------------------------ options

    async def latest_option_quotes(
        self, symbols: Sequence[str]
    ) -> dict[str, Quote]:
        if not symbols:
            return {}
        payload = await self._get(
            DATA_BASE_URL,
            "/v1beta1/options/quotes/latest",
            {"symbols": ",".join(symbols), "feed": self._feeds.options},
        )
        return _latest_quotes(payload, "GET /v1beta1/options/quotes/latest")

    async def option_bars(
        self,
        symbols: Sequence[str],
        *,
        timeframe: BarTimeframe = BarTimeframe.DAY,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
    ) -> dict[str, list[Bar]]:
        if not symbols:
            return {}
        _require_aware(start, "start")
        _require_aware(end, "end")
        pages = await self._paginate_bars(
            "/v1beta1/options/bars",
            {
                "symbols": ",".join(symbols),
                "timeframe": timeframe.value,
                "start": _rfc3339(start),
                # No clamp and no refusal here, unlike `stock_bars`: this
                # endpoint takes no `feed`, so there is no thin feed to be
                # silently downgraded to. An `end` inside the embargo simply
                # returns what the plan may serve.
                "end": _rfc3339(end if end is not None else self._historical_cutoff()),
                # No `feed` parameter. Verified against the live API on
                # 2026-09-10: this endpoint answers HTTP 400 "unexpected query
                # parameter(s): feed" -- unlike every other options endpoint,
                # which requires one. Historical option bars are the same on
                # either feed because everything older than 15 minutes is
                # available to every plan, so there is nothing to select.
                "sort": "asc",
            },
            limit=limit,
        )
        # Mapping to `Bar` builds Decimals for every price on every row, which
        # over a composite history load is ~100,000 bars a call: long enough
        # on the event loop to stall the socket readers the watchdog judges
        # (rule 9). It is pure, so it runs in a worker thread.
        return await asyncio.to_thread(_collect_bars, pages)

    async def option_snapshots(
        self,
        underlying: str,
        *,
        expiration_lte: date | None = None,
        expiration_gte: date | None = None,
        strike_gte: Decimal | None = None,
        strike_lte: Decimal | None = None,
        option_type: OptionType | None = None,
    ) -> dict[str, OptionSnapshot]:
        """The raw chain: quotes, trades and bars, no derived analytics.

        Kept separate from :meth:`option_chain` so the vendor mapping stays
        honest — what Alpaca sent, and nothing computed. Every snapshot here
        reports ``AnalyticsSource.UNAVAILABLE`` unless the feed itself
        supplied IV and greeks, which only OPRA does.
        """
        pages = await self._paginate(
            DATA_BASE_URL,
            f"/v1beta1/options/snapshots/{underlying}",
            {
                "feed": self._feeds.options,
                "limit": _OPTION_CHAIN_PAGE_LIMIT,
                "type": option_type.value if option_type is not None else None,
                "strike_price_gte": _plain(strike_gte),
                "strike_price_lte": _plain(strike_lte),
                "expiration_date_gte": expiration_gte,
                "expiration_date_lte": expiration_lte,
                # A server-side root filter is the cheap half of adjusted
                # rejection: it stops AAPL1 contracts being sent at all. The
                # symbol-level check in option_chain is the half that does not
                # depend on the vendor honouring it.
                "root_symbol": underlying,
            },
        )
        snapshots: dict[str, OptionSnapshot] = {}
        what = "GET /v1beta1/options/snapshots page"
        for page in pages:
            entries = _object(page, what).get("snapshots") or {}
            for symbol, raw in _object(entries, f"{what}'s 'snapshots'").items():
                if not isinstance(raw, dict):
                    continue
                snapshots[symbol] = _option_snapshot(symbol, raw)
        return snapshots

    async def option_chain(
        self,
        underlying: str,
        *,
        expiration_lte: date | None = None,
        expiration_gte: date | None = None,
        strike_gte: Decimal | None = None,
        strike_lte: Decimal | None = None,
        option_type: OptionType | None = None,
    ) -> dict[str, OptionSnapshot]:
        """The chain with IV and greeks derived per decision 10.

        One extra request, against the same ``data.`` bucket, to get the
        underlying's spot — Black-Scholes needs it and the chain endpoint does
        not carry it.
        """
        snapshots = await self.option_snapshots(
            underlying,
            expiration_lte=expiration_lte,
            expiration_gte=expiration_gte,
            strike_gte=strike_gte,
            strike_lte=strike_lte,
            option_type=option_type,
        )
        if not snapshots:
            return {}

        spot = (await self.stock_snapshots([underlying])).get(underlying)
        spot_price = spot.price if spot is not None else None
        now = self._now()
        # Once per chain, so every row of one response is solved at one rate
        # even if a refresh lands while it is being built.
        rate = self._rates.current()

        enriched: dict[str, OptionSnapshot] = {}
        dropped: list[str] = []
        for symbol, snapshot in snapshots.items():
            try:
                occ = parse_occ_symbol(symbol)
            except ValueError:
                dropped.append(symbol)
                continue
            if is_adjusted_root(occ.root, underlying):
                dropped.append(symbol)
                continue
            enriched[symbol] = self._with_analytics(snapshot, occ_strike=occ.strike,
                                                    expiration=occ.expiration,
                                                    is_call=occ.option_type is OptionType.CALL,
                                                    spot=spot_price, now=now,
                                                    rate=rate)
        if dropped:
            # Never silently. An adjusted contract vanishing without a word is
            # how a chain quietly stops matching the broker's position list.
            logger.warning(
                "dropped %d non-standard contract(s) from the %s chain: %s",
                len(dropped), underlying, ", ".join(sorted(dropped)),
                extra={"underlying": underlying, "dropped_symbols": sorted(dropped)},
            )
        return enriched

    def _with_analytics(
        self,
        snapshot: OptionSnapshot,
        *,
        occ_strike: Decimal,
        expiration: date,
        is_call: bool,
        spot: Decimal | None,
        now: datetime,
        rate: RiskFreeRate,
    ) -> OptionSnapshot:
        if snapshot.analytics_source is AnalyticsSource.VENDOR:
            return snapshot
        if spot is None:
            return _unavailable(snapshot, "no price for the underlying")
        mid = snapshot.latest_quote.mid if snapshot.latest_quote else None
        if mid is None:
            return _unavailable(
                snapshot, "no two-sided quote on the indicative feed"
            )
        result = derive_analytics(
            mid=mid,
            spot=spot,
            strike=occ_strike,
            years=years_to_expiry(expiration, now, close_at=self._close_at),
            is_call=is_call,
            rate=rate.rate,
            dividend_yield=self._dividend_yield,
        )
        if isinstance(result, AnalyticsUnavailable):
            return _unavailable(snapshot, result.reason)
        return _derived(snapshot, result, rate)

    async def option_contracts(
        self,
        underlying: str,
        *,
        expiration_lte: date | None = None,
        expiration_gte: date | None = None,
        strike_gte: Decimal | None = None,
        strike_lte: Decimal | None = None,
        option_type: OptionType | None = None,
        include_adjusted: bool = False,
        show_deliverables: bool = False,
        status: ContractStatus = ContractStatus.ACTIVE,
    ) -> list[OptionContract]:
        """Reference data — the only source of ``multiplier`` and open interest.

        **On the trading host, not the data host.** ``/v2/options/contracts``
        is part of the Trading API, so this request is metered against the
        ``paper-api.alpaca.markets`` bucket while the chain above is metered
        against ``data.alpaca.markets``. One logical operation, two budgets —
        which is why :class:`~corollary.ratelimit.HostRateLimiter` keys on the
        host rather than holding a single counter.

        ``status`` was a hardcoded ``"active"`` here, and that was a hole in
        the ledger rather than a tidiness issue: a contract drops off the
        active list when it expires, which is **exactly** when the matcher
        needs its multiplier to book the expiry. The value is sent rather than
        assumed now, and it still defaults to the vendor's own default so no
        existing caller moves. See :class:`ContractStatus` for the enum, which
        is read from Alpaca's schema and is ``active``/``inactive`` — not
        ``expired``.
        """
        pages = await self._paginate(
            self._credentials.trading_base_url,
            "/v2/options/contracts",
            {
                "underlying_symbols": underlying,
                "status": status.value,
                "limit": _CONTRACTS_PAGE_LIMIT,
                "type": option_type.value if option_type is not None else None,
                "strike_price_gte": _plain(strike_gte),
                "strike_price_lte": _plain(strike_lte),
                "expiration_date_gte": expiration_gte,
                "expiration_date_lte": expiration_lte,
                "show_deliverables": show_deliverables or None,
            },
        )
        contracts: list[OptionContract] = []
        adjusted: list[str] = []
        what = "GET /v2/options/contracts page"
        for page in pages:
            rows = _object(page, what).get("option_contracts") or []
            for raw in _array(rows, f"{what}'s 'option_contracts'"):
                contract = _option_contract(raw)
                if contract.is_adjusted and not include_adjusted:
                    adjusted.append(contract.symbol)
                    continue
                contracts.append(contract)
        if adjusted:
            logger.warning(
                "excluded %d adjusted contract(s) for %s (root_symbol differs "
                "from underlying_symbol; note these report multiplier=100 like "
                "any standard contract, so root_symbol is the only detector "
                "and the real deliverable is in `deliverables`): %s",
                len(adjusted), underlying, ", ".join(sorted(adjusted)),
                extra={"underlying": underlying, "adjusted_symbols": sorted(adjusted)},
            )
        return contracts

    # ------------------------------------------------------------- news

    def _scrub(self, text: str) -> str:
        """Vendor text, bounded and de-identified, for a log line."""
        return vendor_detail(
            text, secrets=(self._credentials.key_id, self._credentials.secret_key)
        )

    async def news(
        self,
        *,
        start: datetime,
        end: datetime | None = None,
        max_pages: int = ALPACA_NEWS_MAX_PAGES,
    ) -> AlpacaNews:
        """Every Benzinga article whose ``updated_at`` is in ``[start, end]``, ascending.

        Phase 3 decision 21's discovery tier: ``/v1beta1/news`` with **no**
        ``symbols`` parameter, which returns the whole feed -- measured on
        2026-09-24 at 741 articles for the UTC day 2026-09-23, 732 distinct
        tags of which 10 crypto pairs, 24 articles tagged to nothing.

        **What the window filters on.** Measured, not documented: ``start`` and
        ``end`` select on ``updated_at`` (over that day, one article created
        before the window was returned because it was updated inside it, and
        none was returned updated outside it), and ``sort=asc`` orders by
        ``updated_at`` -- the reference says *"Sort articles by updated
        date"*. So the returned :attr:`AlpacaNews.cursor` is an
        ``updated_at``, while each article's ``published_at`` is its
        ``created_at``: the first publication, which an edit does not move.
        Dating a story by its last edit would re-date old news as new.

        ``start`` must be aware and is sent floored to the second (it is
        inclusive, so flooring can only re-read). ``end`` is optional; absent,
        the vendor defaults it to now. Any aware ``start`` is accepted,
        including one behind the last cursor, so the poller can re-read an
        overlap for late arrivals -- the store keys on ``(vendor, vendor_id)``.

        **The cursor.** The newest ``updated_at`` read, truncated to the
        second, with no back-off: the reference documents ``start`` as *"The
        inclusive start of the interval"*, and the feed stamps whole seconds
        (every recorded ``updated_at``; the page tokens are
        ``<nanoseconds>|<id>`` keys with a zero fraction). So the next call
        re-reads the newest second in full, and any tie still unread behind a
        pending token is inside it. The cursor is clamped above to ``end``,
        or to this request's clock when no ``end`` is given -- a row stamped
        in the future would otherwise push it past every article not yet
        written -- and logged (``alpaca_news_cursor_clamped``) when that binds.

        **The cap cannot stall the cursor.** After ``max_pages`` pages with a
        token pending the call stops only if its cursor has moved past
        ``start``. If it has not (a page cap's worth of rows tied at the
        ``start`` second, or pages of malformed rows), stopping would hand the
        next call the same ``start``, the same pages, and the same stop,
        forever. So it keeps following the keyset token, which orders ties by
        id, logging ``alpaca_news_page_cap_overrun`` once; at
        ``max_pages x`` :data:`ALPACA_NEWS_OVERRUN_FACTOR` pages -- or at
        once, if the upper clamp sits at or below ``start`` so no page could
        help -- it stops with ``complete=False`` and logs
        ``alpaca_news_cursor_stalled`` at ERROR. Never an unbounded loop.

        An article read twice (edited between pages, so re-sorted later)
        keeps the copy with the newer ``updated_at``: the edit's headline and
        tags are the current ones.

        Crypto tags (``BTCUSD``) pass through: dropping tags that are not
        active US equities is the ingest's job, against
        :meth:`active_equities`. A malformed row is skipped, logged
        (scrubbed, bounded) and counted, never failing the batch. A failed
        page -- any page -- raises :class:`NewsProviderError`
        (:class:`NewsAccessDenied` on a 403), so a partial read is never
        returned as if it were whole.
        """
        _require_aware(start, "start")
        _require_aware(end, "end")
        if max_pages < 1:
            raise ValueError(f"max_pages must be at least 1, got {max_pages}")
        floor = start.astimezone(timezone.utc).replace(microsecond=0)
        params: dict[str, Any] = {
            "start": floor.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": _rfc3339(end),
            "limit": ALPACA_NEWS_PAGE_LIMIT,
            "sort": "asc",
        }

        # The cursor's upper bound: ``end`` if given, else this request's own
        # clock. Read once, before the first page, so every page of one call
        # is judged against the same instant.
        ceiling = (end if end is not None else self._now()).astimezone(timezone.utc).replace(
            microsecond=0
        )
        hard_ceiling = max_pages * ALPACA_NEWS_OVERRUN_FACTOR

        # vendor_id -> (article, its updated_at): an edited duplicate keeps
        # the copy with the newer updated_at, whichever page it came on.
        articles: dict[str, tuple[NewsArticle, datetime]] = {}
        newest: datetime | None = None
        skipped = 0
        pages = 0
        overran = False
        token: str | None = None
        while True:
            payload = await self._news_page({**params, "page_token": token})
            pages += 1
            for raw in payload["news"]:
                decoded = _news_row(raw, self._scrub)
                if decoded is None:
                    skipped += 1
                    continue
                article, updated_at = decoded
                held = articles.get(article.vendor_id)
                if held is None or updated_at > held[1]:
                    articles[article.vendor_id] = (article, updated_at)
                if newest is None or updated_at > newest:
                    newest = updated_at
            pending = payload.get("next_page_token")
            token = pending if isinstance(pending, str) and pending else None
            if token is None:
                break
            if pages < max_pages:
                continue
            # At or past the cap with a token pending. Stop only if the next
            # call would start somewhere new.
            advanced = _news_cursor(newest, floor, ceiling) > floor
            if advanced:
                logger.warning(
                    "alpaca news stopped after %d page(s) (cap %d) with more "
                    "pending; the next call resumes at the newest updated_at read",
                    pages,
                    max_pages,
                    extra={
                        "event": "alpaca_news_page_cap",
                        "rule": (
                            "a call reads at most max_pages pages once its cursor "
                            "has advanced; ascending order leaves no hole, and "
                            "the inclusive start re-reads the newest second"
                        ),
                        "pages": pages,
                        "max_pages": max_pages,
                        "articles": len(articles),
                        "feed": NewsFeed.ALPACA_NEWS.value,
                    },
                )
                break
            if ceiling <= floor or pages >= hard_ceiling:
                # ceiling <= floor: the cursor is clamped at or below start,
                # so no further page can move it -- reading on only spends
                # budget. Otherwise the hard ceiling is reached.
                logger.error(
                    "alpaca news cursor cannot advance past start %s after %d "
                    "page(s); stopping with more pending. The next call will "
                    "read the same pages -- articles after this point are not "
                    "being read",
                    floor.isoformat(),
                    pages,
                    extra={
                        "event": "alpaca_news_cursor_stalled",
                        "rule": (
                            "a capped call keeps paging until its cursor can "
                            "advance, up to max_pages x ALPACA_NEWS_OVERRUN_FACTOR "
                            "pages, and never past a ceiling at or below start"
                        ),
                        "cursor": floor.isoformat(),
                        "ceiling": ceiling.isoformat(),
                        "pages": pages,
                        "max_pages": max_pages,
                        "hard_ceiling": hard_ceiling,
                        "articles": len(articles),
                        "skipped": skipped,
                        "feed": NewsFeed.ALPACA_NEWS.value,
                    },
                )
                break
            if not overran:
                overran = True
                logger.warning(
                    "alpaca news reached the %d-page cap with its cursor still at "
                    "start %s; following the token past the cap until it can advance",
                    max_pages,
                    floor.isoformat(),
                    extra={
                        "event": "alpaca_news_page_cap_overrun",
                        "rule": (
                            "stopping with the cursor at start would stall every "
                            "later call on the same pages"
                        ),
                        "cursor": floor.isoformat(),
                        "pages": pages,
                        "max_pages": max_pages,
                        "hard_ceiling": hard_ceiling,
                        "feed": NewsFeed.ALPACA_NEWS.value,
                    },
                )

        cursor = _news_cursor(newest, floor, ceiling)
        if newest is not None and newest.replace(microsecond=0) > ceiling:
            logger.warning(
                "alpaca news cursor clamped from %s to %s: an updated_at later than %s",
                newest.isoformat(),
                ceiling.isoformat(),
                "the request's end" if end is not None else "now",
                extra={
                    "event": "alpaca_news_cursor_clamped",
                    "rule": (
                        "the cursor never passes the request's end, or its clock "
                        "when no end is given -- a future-stamped row would "
                        "otherwise skip every article before it"
                    ),
                    "newest": newest.isoformat(),
                    "ceiling": ceiling.isoformat(),
                    "bound": "end" if end is not None else "now",
                    "feed": NewsFeed.ALPACA_NEWS.value,
                },
            )
        return AlpacaNews(
            articles=tuple(
                sorted(
                    (article for article, _ in articles.values()),
                    key=lambda a: (-a.published_at.timestamp(), a.vendor_id),
                )
            ),
            cursor=cursor,
            complete=token is None,
            pages=pages,
            skipped=skipped,
        )

    async def _news_page(self, params: Mapping[str, Any]) -> Mapping[str, Any]:
        """One news page, with the provider's errors translated to the news ones.

        The poller catches one vendor-neutral type per feed, as it does for
        Finnhub and Massive. Messages were scrubbed by :meth:`_get` already.
        """
        try:
            payload = await self._get(DATA_BASE_URL, "/v1beta1/news", params)
        except FeedAccessError as exc:
            raise NewsAccessDenied(str(exc)) from exc
        except ProviderError as exc:
            raise NewsProviderError(str(exc)) from exc
        if not isinstance(payload, Mapping) or not isinstance(payload.get("news"), list):
            raise NewsProviderError(
                "GET /v1beta1/news answered without a news list: "
                f"{self._scrub(repr(payload))}"
            )
        return payload

    # ---------------------------------------------------- reference data

    async def active_equities(self) -> AssetDirectory:
        """Every active US equity, with its name and whether it has options.

        ``GET /v2/assets?status=active&asset_class=us_equity`` on the
        **trading** host, one request. Decision 21 budgets it as
        ``attributes=has_options``, and that filter is deliberately not sent:
        measured on 2026-09-24, the unfiltered list (14,379 assets) carries an
        ``attributes`` array on every row, and the 6,305 rows naming
        ``has_options`` are exactly the filtered response's rows. So one
        unfiltered request answers both questions -- *is this tag an active
        US equity at all* (the ingest's tag filter, and the watch routes'
        validation) and *does it have options* -- where the filtered request
        would leave every non-optionable equity looking like a non-equity.

        A row that is malformed, not ``active`` or not ``us_equity`` is
        skipped, logged and counted in :attr:`AssetDirectory.skipped`. A
        symbol listed twice keeps its first row, logged.
        """
        payload = await self._get(
            self._credentials.trading_base_url,
            "/v2/assets",
            {"status": "active", "asset_class": "us_equity"},
        )
        if not isinstance(payload, list):
            raise ProviderError(
                "GET /v2/assets answered without an asset list: "
                f"{self._scrub(repr(payload))}"
            )
        assets: dict[str, EquityAsset] = {}
        skipped = 0
        no_attributes: list[str] = []
        for raw in payload:
            asset = _equity_asset(raw, self._scrub)
            if asset is None:
                skipped += 1
                continue
            key = normalize_symbol(asset.symbol)
            if key in assets:
                skipped += 1
                _log_asset_skipped(
                    self._scrub(repr(asset.symbol)),
                    "the symbol is listed twice; the first row is kept",
                )
                continue
            assets[key] = asset
            # _equity_asset accepted it, so ``raw`` is a Mapping.
            if raw.get("attributes") is None:
                no_attributes.append(asset.symbol)
        if no_attributes:
            sample = [self._scrub(s) for s in no_attributes[:_ATTRIBUTES_SAMPLE]]
            logger.warning(
                "%d active equity row(s) carried no attributes array and read as "
                "has_options=False: %s",
                len(no_attributes),
                ", ".join(sample),
                extra={
                    "event": "alpaca_asset_attributes_missing",
                    "rule": (
                        "a row without attributes fails closed (no options), "
                        "counted and logged so a vendor change cannot empty the "
                        "optionable set silently"
                    ),
                    "count": len(no_attributes),
                    "sample": sample,
                },
            )
        return AssetDirectory(
            assets=tuple(assets.values()),
            skipped=skipped,
            missing_attributes=len(no_attributes),
        )

    async def asset_by_cusip(self, cusip: str) -> EquityAsset | None:
        """The active US equity a CUSIP names, or ``None`` if Alpaca knows none.

        ``GET /v2/assets/{cusip}`` on the **trading** host, one request per
        CUSIP -- the bulk list carries no ``cusip`` field, so there is no
        batch form. Phase 3 step 4 uses it to put tickers on SEC N-PORT
        holdings, which identify a security by CUSIP only.

        **Only a 404 carrying Alpaca's asset-not-found body answers
        ``None``** for "unknown CUSIP" (:func:`_is_asset_not_found`); a 404
        with any other body raises :class:`ProviderError`. Every other
        failure status raises (403 :class:`FeedAccessError`, 429
        :class:`RateLimitedError`, anything else :class:`ProviderError`), so
        an outage or a refused key is never recorded as "unresolvable".

        A 200 naming an asset that is not an active US equity (delisted, or
        another class) also answers ``None``, logged by the row reader with
        the reason. A 200 whose body is not a readable asset row -- missing
        ``class``/``status``, a non-boolean ``tradable`` -- raises instead:
        a vendor shape change is not an answer.

        The CUSIP is trimmed and upper-cased, then must be eight letters or
        digits followed by a digit (the check character is always one), and
        not all zeros (N-PORT's "none"), or ``ValueError`` before any
        request; the shape check is also what keeps a ``/`` or ``?`` out of
        the path. The check digit's value is not verified.
        """
        key = cusip.strip().upper()
        if not _CUSIP_RE.fullmatch(key) or set(key) == {"0"}:
            raise ValueError(
                f"{cusip!r} is not a CUSIP (eight letters or digits, then a check digit)"
            )
        path = f"/v2/assets/{key}"
        payload = await self._get(
            self._credentials.trading_base_url, path, not_found_ok=True
        )
        if payload is _NOT_FOUND:
            return None
        if not isinstance(payload, Mapping):
            raise ProviderError(
                f"GET {path} answered without an asset object: "
                f"{self._scrub(repr(payload))}"
            )
        asset = _equity_asset(payload, self._scrub)
        if asset is not None:
            return asset
        asset_class, status = payload.get("class"), payload.get("status")
        if (
            isinstance(asset_class, str)
            and isinstance(status, str)
            and (asset_class != "us_equity" or status != "active")
        ):
            # A readable answer: the CUSIP names something, just not an
            # active US equity. _equity_asset logged which.
            return None
        raise ProviderError(
            f"GET {path} answered with an asset row that cannot be read "
            f"(class {self._scrub(repr(asset_class))}, status "
            f"{self._scrub(repr(status))}, tradable "
            f"{self._scrub(repr(payload.get('tradable')))}); see the "
            "alpaca_asset_row_skipped log line for the field"
        )

    async def has_standard_root(self, ticker: str) -> bool:
        """Whether a live standard contract exists on ``ticker``: root and underlying both ``ticker``.

        Decision 21's second tradeability check. ``has_options`` alone does
        not answer it: AIFU carried ``has_options`` on 2026-09-24 while its
        only live contracts were ``AIFU1`` (adjusted), and this answers
        ``False`` for it (``p4_contracts_root_adjusted_only.json``).

        One request on the trading host: ``/v2/options/contracts`` with
        ``underlying_symbols`` = ``root_symbol`` = ``ticker`` and ``limit=1``.
        **That the two filters combine is verified** by
        ``p4_contracts_root_gme1.json``: ``underlying_symbols=GME&
        root_symbol=GME1`` returned a GME1 contract first, although GME's own
        earlier expiry would have sorted ahead of it had ``root_symbol`` been
        ignored. The answer is still decided by
        :func:`~corollary.data.news.tradeability.has_standard_contract` over
        what came back, so if the vendor ever stops honouring ``root_symbol``
        an adjusted contract answers ``False`` -- failing closed -- rather
        than passing.

        ``expiration_date_lte`` is sent on purpose: it **defaults to the next
        weekend**, and without it a name with no weekly expiry this week
        (XRX on 2026-09-24) reads as having no standard contract at all.

        A ticker that is not an equity symbol raises ``ValueError`` before any
        request -- a comma in it would widen ``underlying_symbols`` to several
        names. A class share (``BRK.B``) is asked about and answers ``False``,
        because OCC writes its root without the dot; ``has_standard_contract``
        documents that exclusion. A failed request raises, and so does a
        contract row that cannot be read -- as :class:`ProviderError`, never a
        bare ``KeyError``/``ValueError``: *unchecked* is not *no*, and the
        caller records it as ``None``. The query is
        :func:`standard_root_params`, which the fixture recorder shares.
        """
        symbol = normalize_symbol(ticker)
        if not EQUITY_SYMBOL_RE.fullmatch(symbol):
            raise ValueError(f"{ticker!r} is not an equity symbol of the form AAPL or BRK.B")
        payload = await self._get(
            self._credentials.trading_base_url,
            "/v2/options/contracts",
            standard_root_params(symbol, symbol, today=self._now().astimezone(NYSE_TZ).date()),
        )
        rows = payload.get("option_contracts") if isinstance(payload, Mapping) else None
        if not isinstance(rows, list):
            raise ProviderError(
                "GET /v2/options/contracts answered without a contract list: "
                f"{self._scrub(repr(payload))}"
            )
        try:
            contracts = [_option_contract(raw) for raw in rows]
        except (
            ProviderError, KeyError, ValueError, TypeError, ArithmeticError, AttributeError
        ) as exc:
            # A malformed row is *unchecked*, never *no*: raised as the
            # provider's own error so a caller catching ProviderError records
            # None instead of crashing. Scrubbed and bounded -- which also
            # truncates the unbounded payload repr _option_contract quotes;
            # that diagnostic matters for sizing, not for a yes/no root check.
            raise ProviderError(
                f"a contract row for {symbol} could not be read, so its standard "
                f"root is unchecked: {type(exc).__name__}: {self._scrub(str(exc))}"
            ) from None  # the cause's text is unscrubbed; this message carries it
        return has_standard_contract(symbol, contracts)

    async def adv_daily_bars(
        self, symbols: Sequence[str], *, session_date: date
    ) -> dict[str, list[Bar]]:
        """Daily bars covering the ADV window before ``session_date``, on the historical feed.

        Decision 21's volume and close inputs. The ADV window is the 20
        exchange sessions strictly before ``session_date`` from the market
        calendar, and since Q10 the request also covers the 252 sessions (one
        year) before that --
        :func:`~corollary.data.news.tradeability.adv_request_start` -- so the
        filter can tell a recent listing (first bar inside the window) from an
        established name with missing bars, including one suspended for
        anything up to a year. That is the
        :class:`~corollary.data.news.tradeability.TradeabilityInputs` contract:
        a request starting later would make such names read as listings. It runs from midnight New
        York on that first session to one second before midnight New York on
        ``session_date``. Alpaca stamps a daily bar at midnight New York, so
        the ``session_date`` bar (still forming during the day) is excluded by
        the request itself.

        **Always** :attr:`FeedConfig.stock_historical` (``sip`` on this plan),
        through :meth:`stock_bars`, never the realtime feed and never
        snapshot volume: an IEX-computed 1,000,000 would be filtering on a
        fortieth of real volume (CLAUDE.md, ``min_avg_volume``).

        At most :data:`ADV_MAX_SYMBOLS` symbols a call; more raises rather
        than splitting silently, because the caller owns the batching and
        its budget. Symbols are normalised; a non-equity symbol raises.
        """
        if len(symbols) > ADV_MAX_SYMBOLS:
            raise ValueError(
                f"{len(symbols)} symbols in one ADV request; the ceiling is "
                f"{ADV_MAX_SYMBOLS}. Batch them."
            )
        normalised = [normalize_symbol(s) for s in symbols]
        bad = [s for s in normalised if not EQUITY_SYMBOL_RE.fullmatch(s)]
        if bad:
            raise ValueError(f"not equity symbols: {bad!r}")
        if not normalised:
            return {}
        start = datetime.combine(adv_request_start(session_date), time(0), tzinfo=NYSE_TZ)
        end = datetime.combine(session_date, time(0), tzinfo=NYSE_TZ) - timedelta(seconds=1)
        return await self.stock_bars(
            list(dict.fromkeys(normalised)),
            timeframe=BarTimeframe.DAY,
            start=start.astimezone(timezone.utc),
            end=end.astimezone(timezone.utc),
        )

    # ------------------------------------------------------ corporate actions

    async def cash_dividends(
        self, *, symbols: Sequence[str], start: date, end: date
    ) -> CashDividendRead:
        """Announced cash dividends for ``symbols``, every page, with the rows it could not read.

        ``GET /v1/corporate-actions?types=cash_dividend`` on the **data** host
        (decision 15: its bucket in the shared limiter). Unit 7.2b-A; the
        window arithmetic and the ``ex_date`` filter are
        :mod:`corollary.data.calendar_dividends`'s, not this method's, because
        **Alpaca's ``start``/``end`` filter on process/payable date, not on
        ``ex_date``** (probed 2026-09-24 and 2026-10-10). This returns what the
        window returned.

        ``symbols`` is sent sorted, so the same universe is the same URL. It
        is the difference between one page for the watch universe and three
        for the whole market (2,156 rows over +365 days in the probe), and the
        feeds table budgets this read at two requests a day.

        **``rate`` is an unquoted JSON number**, and arrives here as the
        ``Decimal`` of its literal text via ``_decode``'s ``parse_float``. An
        integer rate (13 of 2,156 rows in the probe, e.g. ``1``) decodes as an
        ``int``, which :func:`~corollary.wire.as_decimal` turns into
        ``Decimal(1)`` -- exact, since an ``int`` is. No float exists on the
        path. A row whose rate (or id, symbol, ex-date, or ``special`` flag)
        is missing or unreadable is **skipped, not coerced**, and returned in
        :attr:`CashDividendRead.skipped` with what of it was readable.

        A page whose ``corporate_actions`` carries no ``cash_dividends`` key
        is read as no rows: asked for one type, an empty page may omit it.
        (Assumed, not recorded: the probe had no empty window to observe.) A
        body of any other shape raises :class:`ProviderError`, as does any
        HTTP failure.
        """
        normalised = sorted({normalize_symbol(s) for s in symbols})
        if not normalised:
            raise ValueError("cash_dividends needs at least one symbol")
        bad = [s for s in normalised if not EQUITY_SYMBOL_RE.fullmatch(s)]
        if bad:
            raise ValueError(f"not equity symbols: {bad!r}")
        if end < start:
            raise ValueError(f"end {end.isoformat()} is before start {start.isoformat()}")
        pages = await self._paginate(
            DATA_BASE_URL,
            _CORPORATE_ACTIONS_PATH,
            {
                "symbols": ",".join(normalised),
                "types": _CASH_DIVIDEND_TYPE,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "limit": _CORPORATE_ACTIONS_PAGE_LIMIT,
            },
        )
        dividends: list[CashDividend] = []
        skipped: list[SkippedDividend] = []
        for page in pages:
            for raw in self._cash_dividend_rows(page):
                parsed = _cash_dividend(raw, self._scrub)
                if isinstance(parsed, CashDividend):
                    dividends.append(parsed)
                else:
                    skipped.append(parsed)
        return CashDividendRead(dividends=tuple(dividends), skipped=tuple(skipped))

    def _cash_dividend_rows(self, page: Any) -> list[Any]:
        """One page's ``cash_dividends`` array, or a :class:`ProviderError` naming the shape."""
        actions = page.get("corporate_actions") if isinstance(page, Mapping) else None
        if not isinstance(actions, Mapping):
            raise ProviderError(
                f"GET {_CORPORATE_ACTIONS_PATH} answered without a corporate_actions "
                f"object: {self._scrub(repr(page))}"
            )
        rows = actions.get("cash_dividends", [])
        if not isinstance(rows, list):
            raise ProviderError(
                f"GET {_CORPORATE_ACTIONS_PATH} answered cash_dividends as a "
                f"{type(rows).__name__}, not a list: {self._scrub(repr(rows))}"
            )
        return rows

    async def cusip_name_changes(
        self, cusip: str, *, start: date, end: date
    ) -> tuple[CusipChange, ...]:
        """Every ``name_change`` corporate action naming ``cusip``, processed in ``[start, end]``.

        ``GET /v1/corporate-actions?cusips={cusip}&types=name_change`` on the
        **data** host, every page. The SPDR builder's fallback for a CUSIP
        whose asset record is inactive because the security was re-CUSIPed
        (2026-11-02, recorded in
        ``p4_corporate_actions_name_change_xom_oke.json``: XOM 30231G102 ->
        30233Q108, OKE 682680103 -> 30609A109). The filter matches a row on
        **any** of its CUSIPs, so a row may carry ``cusip`` as its
        ``new_cusip``; every row is returned in vendor order, and which one
        counts is the builder's rule
        (:func:`corollary.data.seeds.nport.name_change_successors`).

        ``start``/``end`` filter on ``process_date`` (the endpoint's
        documented behaviour). The CUSIP is trimmed and upper-cased and must
        have :data:`_CUSIP_RE`'s shape, not all zeros, else ``ValueError``
        before any request, as :meth:`asset_by_cusip` does.

        **A row that cannot be read raises :class:`ProviderError`**: a name
        change is an identity claim, and one half-read is a vendor shape
        change, never "no successor". "Read" includes shape (audit,
        2026-11-02, rule 6): the id must be UUID-shaped and each symbol an
        equity symbol, since all of them reach the builder's log line, and
        the refusal quotes the bad field only through :meth:`_scrub`. A blank
        or absent symbol is read as ``""``; the builder refuses a successor
        whose ticker disagrees, so it need not abort here. A page without a ``name_changes`` key is no rows.
        A 429 raises :class:`RateLimitedError`, any other failure
        :class:`ProviderError`.
        """
        key = cusip.strip().upper()
        if not _CUSIP_RE.fullmatch(key) or set(key) == {"0"}:
            raise ValueError(
                f"{cusip!r} is not a CUSIP (eight letters or digits, then a check digit)"
            )
        if end < start:
            raise ValueError(f"end {end.isoformat()} is before start {start.isoformat()}")
        pages = await self._paginate(
            DATA_BASE_URL,
            _CORPORATE_ACTIONS_PATH,
            {
                "cusips": key,
                "types": _NAME_CHANGE_TYPE,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "limit": _CORPORATE_ACTIONS_PAGE_LIMIT,
            },
        )
        changes: list[CusipChange] = []
        for page in pages:
            actions = page.get("corporate_actions") if isinstance(page, Mapping) else None
            if not isinstance(actions, Mapping):
                raise ProviderError(
                    f"GET {_CORPORATE_ACTIONS_PATH} answered without a corporate_actions "
                    f"object: {self._scrub(repr(page))}"
                )
            rows = actions.get("name_changes", [])
            if not isinstance(rows, list):
                raise ProviderError(
                    f"GET {_CORPORATE_ACTIONS_PATH} answered name_changes as a "
                    f"{type(rows).__name__}, not a list: {self._scrub(repr(rows))}"
                )
            for row in rows:
                try:
                    changes.append(_name_change(row))
                except ValueError as exc:
                    raise ProviderError(
                        f"GET {_CORPORATE_ACTIONS_PATH} answered a name_change row "
                        f"that cannot be read: {self._scrub(str(exc))}"
                    ) from None
        return tuple(changes)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _option_snapshot(symbol: str, raw: Mapping[str, Any]) -> OptionSnapshot:
    """Map one chain entry. Vendor analytics pass through; nothing is derived.

    ``impliedVolatility`` and ``greeks`` are both optional in Alpaca's schema
    — neither appears in any ``required`` list — and on ``feed=indicative``
    they arrive **per contract**, not per feed: 16 of the 100 snapshots in
    ``tests/fixtures/alpaca/option_chain_nvda_page1.json`` carry both, 28 of
    100 in ``page2``, and all 26 in ``option_chain_nvda_dated``. The design's
    "the feed serves none" came from a sample of the deep-ITM tail, which is
    where a vendor derivation has least to work with.

    That matters beyond accuracy of comment: :attr:`analytics_note` is what
    §8.5 renders as the reason an absence is an absence, so it is a sentence
    the user reads. It says what is true of *this* contract.
    """
    vendor_iv = _as_decimal(raw.get("impliedVolatility"))
    vendor_greeks_raw = raw.get("greeks")
    greeks_value = None
    source = AnalyticsSource.UNAVAILABLE
    note = "the feed supplied no implied volatility or greeks for this contract"

    if vendor_iv is not None and isinstance(vendor_greeks_raw, dict):
        from corollary.pricing.blackscholes import Greeks

        def leg(key: str) -> Decimal:
            value = _as_decimal(vendor_greeks_raw.get(key))
            if value is None:
                raise ProviderError(f"greeks for {symbol} are missing {key!r}")
            return value

        greeks_value = Greeks(
            delta=leg("delta"), gamma=leg("gamma"), theta=leg("theta"),
            vega=leg("vega"), rho=leg("rho"),
        )
        source = AnalyticsSource.VENDOR
        note = ""

    return OptionSnapshot(
        symbol=symbol,
        latest_quote=_quote(symbol, raw.get("latestQuote")),
        latest_trade=_trade(symbol, raw.get("latestTrade")),
        minute_bar=_bar(symbol, raw.get("minuteBar")),
        daily_bar=_bar(symbol, raw.get("dailyBar")),
        previous_daily_bar=_bar(symbol, raw.get("prevDailyBar")),
        implied_volatility=vendor_iv if source is AnalyticsSource.VENDOR else None,
        greeks=greeks_value,
        analytics_source=source,
        analytics_note=note,
    )


def _unavailable(snapshot: OptionSnapshot, reason: str) -> OptionSnapshot:
    from dataclasses import replace

    return replace(
        snapshot,
        implied_volatility=None,
        greeks=None,
        analytics_source=AnalyticsSource.UNAVAILABLE,
        analytics_note=reason,
        analytics_rate=None,
    )


def _derived(
    snapshot: OptionSnapshot, analytics: Analytics, rate: RiskFreeRate
) -> OptionSnapshot:
    from dataclasses import replace

    return replace(
        snapshot,
        implied_volatility=analytics.implied_volatility,
        greeks=analytics.greeks,
        analytics_source=AnalyticsSource.DERIVED,
        analytics_note="",
        analytics_rate=rate,
    )


def _bar_rows(page: Any) -> dict[str, list[Any]]:
    """One bars page as symbol -> its rows, refusing any other shape.

    A falsy ``bars`` or row list is *none*, as it always was; anything truthy
    that is not the documented object-of-arrays is malformed.
    """
    what = "bars page"
    bars = _object(page, what).get("bars") or {}
    return {
        symbol: _array(rows or [], f"bars for {symbol}")
        for symbol, rows in _object(bars, f"{what}'s 'bars'").items()
    }


def _count_bars(page: Any) -> int:
    """How many bar rows one page carried, across every symbol in it.

    Counted from the wire rather than from the parsed result so the page
    budget is spent against what Alpaca actually returned, including rows a
    later mapping step might drop.
    """
    return sum(len(rows) for rows in _bar_rows(page).values())


def _collect_bars(pages: Sequence[Any]) -> dict[str, list[Bar]]:
    collected: dict[str, list[Bar]] = {}
    for page in pages:
        for symbol, rows in _bar_rows(page).items():
            bucket = collected.setdefault(symbol, [])
            for row in rows:
                bar = _bar(symbol, row)
                if bar is not None:
                    bucket.append(bar)
    return collected


#: Request-side encoding, also from :mod:`corollary.wire` -- the trading host
#: builds the same ``after``/``until`` parameters from aware datetimes.
_require_aware = require_aware
_rfc3339 = rfc3339


def _plain(value: Decimal | None) -> str | None:
    """A ``Decimal`` as a query string without scientific notation.

    ``str(Decimal('1E+2'))`` is ``'1E+2'``, which a strike filter would read
    as anything but 100.
    """
    return None if value is None else format(value, "f")


_clean_params = clean_params


# --------------------------------------------------------------------------
# News and asset rows (Phase 3 step 4)
# --------------------------------------------------------------------------

_Scrub = Callable[[str], str]


def _row_text(row: Mapping[str, Any], name: str, *, required: bool) -> str | None:
    value = row.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} is a {type(value).__name__}, not a string")
    return value


def _row_instant(row: Mapping[str, Any], name: str) -> datetime:
    try:
        return as_datetime(row.get(name))
    except (WireFormatError, OverflowError) as exc:
        # OverflowError: an extreme offset (``0001-01-01T00:30:00+01:00``)
        # overflows the UTC conversion. Neither a ValueError nor a
        # WireFormatError, and escaping would fail every poll from the same
        # cursor -- a permanent silent outage. Same catch as ``massive.py``.
        raise ValueError(f"{name}: {exc}") from exc


def _news_cursor(newest: datetime | None, floor: datetime, ceiling: datetime) -> datetime:
    """The next call's ``start``: the newest ``updated_at`` read, bounded both ways.

    Truncated to the second, which loses nothing: the feed stamps whole
    seconds (every recorded ``updated_at``, and the page tokens' nanosecond
    keys, ``1790170717000000000|61945779``, have a zero fraction), and
    ``start`` is inclusive, so the next call re-reads that whole second.
    Clamped above to ``ceiling`` (the request's ``end``, else its clock) and
    below to ``floor`` (the ``start`` sent). Nothing read gives ``floor``.
    """
    candidate = floor if newest is None else newest.replace(microsecond=0)
    return max(min(candidate, ceiling), floor)


def _news_row(row: Any, scrub: _Scrub) -> tuple[NewsArticle, datetime] | None:
    """One news row as ``(article, updated_at)``, or ``None`` -- logged -- if malformed.

    ``published_at`` is ``created_at`` and the second element is
    ``updated_at``, the key the feed filters and sorts on (see
    :meth:`AlpacaProvider.news`). A row without ``updated_at`` falls back to
    ``created_at`` for the cursor -- an article is updated no earlier than it
    is created, so that can only hold the cursor back, never skip. The
    publisher is ``source`` (the outlet, ``benzinga``); ``author`` is a person
    at it and is not carried.
    """
    raw_id = row.get("id") if isinstance(row, Mapping) else None
    try:
        if not isinstance(row, Mapping):
            raise ValueError(f"row is a {type(row).__name__}, not an object")
        if isinstance(raw_id, bool) or not isinstance(raw_id, (int, str)):
            raise ValueError(f"id is a {type(raw_id).__name__}, not an integer or string")
        created_at = _row_instant(row, "created_at")
        updated_at = (
            _row_instant(row, "updated_at") if row.get("updated_at") is not None else created_at
        )
        symbols = row.get("symbols") or []
        if not isinstance(symbols, list) or not all(isinstance(t, str) for t in symbols):
            raise ValueError("symbols is not a list of strings")
        article = NewsArticle(
            vendor="alpaca",
            vendor_id=str(raw_id),
            feed=NewsFeed.ALPACA_NEWS,
            url=_row_text(row, "url", required=True) or "",
            headline=_row_text(row, "headline", required=True) or "",
            summary=_row_text(row, "summary", required=False),
            publisher=_row_text(row, "source", required=False),
            published_at=created_at,
            tickers=tuple(symbols),
        )
        return article, updated_at.astimezone(timezone.utc)
    except ValueError as exc:
        quoted_id = scrub(repr(raw_id))
        cause = scrub(str(exc))
        logger.warning(
            "alpaca news row skipped (id %s): %s",
            quoted_id,
            cause,
            extra={
                "event": "alpaca_news_row_skipped",
                "rule": "a news row that cannot be read is skipped and logged, never stored half-read",
                "feed": NewsFeed.ALPACA_NEWS.value,
                "vendor_id": quoted_id,
                "cause": cause,
            },
        )
        return None


#: A CUSIP as ``asset_by_cusip`` accepts it, after trimming and upper-casing:
#: eight letters or digits, then the check character, which is always a digit.
_CUSIP_RE: Final = re.compile(r"[A-Z0-9]{8}[0-9]")

#: What ``_get(..., not_found_ok=True)`` returns for a 404. Compared by identity.
_NOT_FOUND: Final = object()

#: Alpaca's error codes are eight digits, the HTTP status then a five-digit
#: sub-code (``40410000``). The asset endpoint's reference page documents its
#: 404 only as "Not Found" with no body schema, so what is pinned here is the
#: envelope every Alpaca error uses plus the wording of its asset miss.
_ALPACA_NOT_FOUND_CODES: Final = range(40400000, 40500000)
_ASSET_NOT_FOUND_RE: Final = re.compile(r"\basset\b.*\bnot found\b", re.IGNORECASE)


def _rate_limit_reset(response: httpx.Response) -> datetime | None:
    """The 429's ``X-RateLimit-Reset`` as aware UTC, or ``None`` if absent or unreadable.

    ``None`` is never a guess: a caller that waits falls back to a stated
    default rather than to a number this function invented.
    """
    return epoch_second(response.headers.get("X-RateLimit-Reset"))


def _is_asset_not_found(body: str) -> bool:
    """Whether a 404 body is Alpaca saying "no such asset", not some other 404.

    Pinned: a JSON object whose ``code`` is an integer (not a bool) in the
    ``404xxxxx`` family and whose ``message`` is a string saying the *asset*
    was *not found* -- ``{"code": 40410000, "message": "asset not found for
    X"}``. Anything else -- an HTML page, an empty body, a proxy's JSON, an
    Alpaca 404 about something other than an asset -- is ``False``, and the
    caller raises. Nothing here is returned or logged, so the body needs no
    scrubbing.

    Decoded with :func:`~corollary.wire.decode_json`, whose one refusal type
    covers every way a body fails to parse -- a bare ``json.loads`` raised
    ``RecursionError`` for deep nesting straight out of this yes/no check.
    That a JSON float becomes a ``Decimal`` there changes no answer: ``code``
    must be an ``int`` either way, and a float-spelled code was never one.
    """
    try:
        payload = decode_json(body)
    except WireFormatError:
        return False
    if not isinstance(payload, dict):
        return False
    code, message = payload.get("code"), payload.get("message")
    return (
        isinstance(code, int)
        and not isinstance(code, bool)
        and code in _ALPACA_NOT_FOUND_CODES
        and isinstance(message, str)
        and _ASSET_NOT_FOUND_RE.search(message) is not None
    )


def _equity_asset(row: Any, scrub: _Scrub) -> EquityAsset | None:
    """One ``/v2/assets`` row, or ``None`` -- logged -- if malformed or not an active US equity."""
    raw_symbol = row.get("symbol") if isinstance(row, Mapping) else None
    try:
        if not isinstance(row, Mapping):
            raise ValueError(f"row is a {type(row).__name__}, not an object")
        symbol = normalize_symbol(_row_text(row, "symbol", required=True) or "")
        if not symbol:
            raise ValueError("symbol is blank")
        if row.get("class") != "us_equity":
            raise ValueError(f"class is {row.get('class')!r}, not 'us_equity'")
        if row.get("status") != "active":
            raise ValueError(f"status is {row.get('status')!r}, not 'active'")
        tradable = row.get("tradable")
        if not isinstance(tradable, bool):
            raise ValueError(f"tradable is a {type(tradable).__name__}, not a boolean")
        attributes = row.get("attributes") or []
        if not isinstance(attributes, list) or not all(isinstance(a, str) for a in attributes):
            raise ValueError("attributes is not a list of strings")
        return EquityAsset(
            symbol=symbol,
            name=(_row_text(row, "name", required=False) or "").strip(),
            tradable=tradable,
            has_options="has_options" in attributes,
            exchange=(_row_text(row, "exchange", required=False) or "").strip(),
        )
    except ValueError as exc:
        _log_asset_skipped(scrub(repr(raw_symbol)), scrub(str(exc)))
        return None


def _log_asset_skipped(symbol: str, cause: str) -> None:
    """Both arguments arrive already scrubbed by the caller."""
    logger.warning(
        "alpaca asset row skipped (symbol %s): %s",
        symbol,
        cause,
        extra={
            "event": "alpaca_asset_row_skipped",
            "rule": "an asset row that is malformed or not an active US equity is skipped and logged",
            "symbol": symbol,
            "cause": cause,
        },
    )


# --------------------------------------------------------------------------
# Corporate-action rows (Phase 3 step 7, unit 7.2b-A)
# --------------------------------------------------------------------------

_CORPORATE_ACTIONS_PATH: Final = "/v1/corporate-actions"
_CASH_DIVIDEND_TYPE: Final = "cash_dividend"
#: The reference's maximum; the watch universe fits one page.
_CORPORATE_ACTIONS_PAGE_LIMIT: Final = 1000
#: Alpaca documents ``interest`` and ``return_of_capital``; anything shaped
#: like an identifier is carried, anything else is an unreadable row.
_SUB_TYPE_RE: Final = re.compile(r"[a-z][a-z_]{0,39}")


_NAME_CHANGE_TYPE: Final = "name_change"

#: A corporate action's ``id``: a UUID, hyphenated, either case (every
#: recorded id is lower-case v4). Shape-checked because the id is quoted on
#: the SPDR builder's ``spdr_cusip_successor`` log line, which takes no
#: free vendor text (rule 6). Surrounding whitespace is stripped before the
#: match, and the stripped id is what is stored and logged.
_ACTION_ID_RE: Final = re.compile(
    r"\A[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\Z"
)


def _name_change(row: Any) -> CusipChange:
    """One ``name_changes`` row, or ``ValueError`` naming the field. The caller scrubs.

    Every field the row is read into is shape-checked, because every one of
    them reaches a log line (audit, 2026-11-02, rule 6): the id must be
    UUID-shaped (:data:`_ACTION_ID_RE`), both CUSIPs CUSIP-shaped, and each
    symbol, when present, an equity symbol once normalised
    (:data:`~corollary.data.seeds.EQUITY_SYMBOL_RE`). A blank or absent
    symbol is read as ``""`` -- an absence, not text -- and the builder
    refuses a successor whose ticker disagrees.
    """
    if not isinstance(row, Mapping):
        raise ValueError(f"row is a {type(row).__name__}, not an object")
    raw_id = row.get("id")
    action_id = raw_id.strip() if isinstance(raw_id, str) else None
    if action_id is None or not _ACTION_ID_RE.fullmatch(action_id):
        raise ValueError(f"id is {raw_id!r}, not a UUID-shaped action id")
    cusips: dict[str, str] = {}
    for name in ("old_cusip", "new_cusip"):
        value = row.get(name)
        text = value.strip().upper() if isinstance(value, str) else None
        if text is None or not _CUSIP_RE.fullmatch(text) or set(text) == {"0"}:
            raise ValueError(f"{name} is {value!r}, not a CUSIP")
        cusips[name] = text
    symbols: dict[str, str] = {}
    for name in ("old_symbol", "new_symbol"):
        value = row.get(name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} is a {type(value).__name__}, not a string")
        symbol = normalize_symbol(value) if value and value.strip() else ""
        if symbol and not EQUITY_SYMBOL_RE.fullmatch(symbol):
            raise ValueError(f"{name} is {value!r}, not an equity symbol")
        symbols[name] = symbol
    try:
        process_date = as_date(row.get("process_date"))
    except WireFormatError as exc:
        raise ValueError(f"process_date: {exc}") from exc
    if process_date is None:
        raise ValueError("process_date is missing")
    return CusipChange(
        action_id=action_id,
        old_cusip=cusips["old_cusip"],
        new_cusip=cusips["new_cusip"],
        old_symbol=symbols["old_symbol"],
        new_symbol=symbols["new_symbol"],
        process_date=process_date,
    )


def _cash_dividend(row: Any, scrub: _Scrub) -> CashDividend | SkippedDividend:
    """One ``cash_dividends`` row, or the reason it was refused and what of it was readable.

    Identity first (id, symbol, ex-date), so a row refused for its rate
    still says which dividend it was.
    """
    vendor_id: str | None = None
    symbol: str | None = None
    ex_date: date | None = None
    try:
        if not isinstance(row, Mapping):
            raise ValueError(f"row is a {type(row).__name__}, not an object")
        raw_id = row.get("id")
        if isinstance(raw_id, str) and raw_id.strip():
            vendor_id = raw_id.strip()
        raw_symbol = row.get("symbol")
        if isinstance(raw_symbol, str) and raw_symbol.strip():
            symbol = normalize_symbol(raw_symbol)
        with suppress(WireFormatError):
            ex_date = as_date(row.get("ex_date"))
        if vendor_id is None:
            raise ValueError(f"id is {raw_id!r}, not a non-blank string")
        if symbol is None or not EQUITY_SYMBOL_RE.fullmatch(symbol):
            raise ValueError(f"symbol is {raw_symbol!r}, not an equity symbol")
        if ex_date is None:
            raise ValueError(f"ex_date is {row.get('ex_date')!r}, not a YYYY-MM-DD date")
        if row.get("rate") is None:
            raise ValueError("rate is missing")
        try:
            rate = as_decimal(row["rate"])
        except (TypeError, WireFormatError) as exc:
            raise ValueError(f"rate is unreadable: {exc}") from exc
        if rate is None:
            raise ValueError("rate is missing")
        if rate <= 0:
            raise ValueError(f"rate {rate} is not positive")
        special = row.get("special")
        if not isinstance(special, bool):
            raise ValueError(f"special is {special!r}, not a boolean")
        sub_type = row.get("sub_type")
        if sub_type is not None and not (
            isinstance(sub_type, str) and _SUB_TYPE_RE.fullmatch(sub_type)
        ):
            raise ValueError(f"sub_type is {sub_type!r}, not an identifier")
        foreign = row.get("foreign")
        return CashDividend(
            vendor_id=vendor_id,
            symbol=symbol,
            ex_date=ex_date,
            rate=rate,
            special=special,
            sub_type=sub_type,
            foreign=foreign if isinstance(foreign, bool) else None,
        )
    except ValueError as exc:
        return SkippedDividend(
            vendor_id=None if vendor_id is None else scrub(vendor_id),
            symbol=None if symbol is None else scrub(symbol),
            ex_date=ex_date,
            reason=scrub(str(exc)),
        )


# --------------------------------------------------------------------------
# The market-data websockets
# --------------------------------------------------------------------------
#
# Two sockets live here and a third lives in `engine/execution/alpaca.py`.
# The split is not filing: CLAUDE.md permits the vendor import in exactly
# those two files, and `trade_updates` is an order-lifecycle feed on the
# trading host rather than market data. Everything transport-shaped that all
# three share is in `corollary/sockets.py`, which knows nothing about Alpaca.
#
# What this client does, in order: connect, authenticate, subscribe **from a
# plan**, reconcile the server's acknowledgement against that plan, translate
# each quote into a domain `Quote`, and hand it to a synchronous sink. What it
# refuses to do is decide anything: the budget is `engine/stream.py`'s, the
# halt is `EngineRuntime`'s, and the frame is `api/fanout.py`'s.

#: The option stream. ``v1beta1`` and a feed name -- ``indicative`` on Basic,
#: a 15-minute-delayed derivative of OPRA rather than OPRA itself.
OPTION_STREAM_URL_TEMPLATE: Final = "wss://stream.data.alpaca.markets/v1beta1/{feed}"

#: The stock stream. ``v2``, and ``iex`` on Basic -- the real-time equity feed
#: is IEX-limited on the free plan even though *historical* equity data is
#: SIP. Both templates take the feed from :class:`FeedConfig` and never a
#: literal.
STOCK_STREAM_URL_TEMPLATE: Final = "wss://stream.data.alpaca.markets/v2/{feed}"

#: The one channel either socket subscribes. Quotes are what a mark is made
#: of; trades and bars would each spend the same budget again.
#:
#: **Never ``"*"``.** Alpaca refuses a star subscription for option quotes --
#: *"you cannot subscribe to ``*`` for option quotes (there are simply too
#: many of them)"* -- and on equities it would blow the 30-symbol budget the
#: moment it was accepted.
QUOTES_CHANNEL: Final = "quotes"

#: Alpaca's error code for *"this subscription request would put you over the
#: limit"*. Not a failure to retry: it is the server stating a cap, which is
#: more authoritative than the one we planned against.
CAP_EXCEEDED_CODE: Final = 405

#: Error codes that end the session rather than being retried. 400 is our own
#: malformed request, 401-404 are authentication, 406 is the account's
#: concurrent-connection limit, 407 is this client reading too slowly, 409 is
#: a plan that does not include this feed and 410 is an invalid subscribe
#: action. Every one of them recurs identically on reconnect, so a backoff
#: loop would turn a stated problem into a silent one -- and a wrong key
#: would look exactly like a flaky network.
#:
#: **406 and 407 were the two omissions worth naming**, because both are
#: reachable and neither is transient: 406 is what a second process on the
#: same key gets, and looping on it forever is indistinguishable from a flaky
#: network while the *other* process holds the slot. 405 is deliberately
#: absent -- it is the server stating a cap, which is answered by re-planning
#: rather than by ending the session. A 500 is absent for the opposite
#: reason: a vendor's internal error is exactly what a reconnect is for.
FATAL_STREAM_CODES: Final = frozenset({400, 401, 402, 403, 404, 406, 407, 409, 410})

#: How many outstanding ``subscription`` replies ``AlpacaQuoteStream`` will
#: model at once. Two per revision, and a revision is at most one per
#: supervisor tick, so sixteen is eight ticks of a server that has stopped
#: answering -- well past the point where the watchdog has halted on silence.
#: The bound exists so that a server which answers nothing cannot grow the
#: list without limit; overflowing drops the *oldest* expectations, whose
#: replies then reconcile loudly rather than being suppressed.
PENDING_REPLIES_MAX: Final = 16


class StreamProtocolError(ProviderError):
    """The vendor refused the stream in a way reconnecting cannot fix.

    Carries the code so a caller can branch without parsing prose. The
    message is already through :func:`~corollary.wire.vendor_detail`: rule 6,
    and this is the one place in the provider that interpolates text the
    vendor wrote about a request that carried a credential.
    """

    def __init__(self, detail: str, *, code: int | None = None) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True, slots=True)
class PlanRevision:
    """What :meth:`AlpacaQuoteStream.apply_plan` did. Counts, never symbols.

    The counts are what a log record may carry: the lowest subscription tier
    is a browser's viewport hint, its symbols are admitted by a shape filter
    rather than a redactor, and a shape filter admits the account-number
    pattern ``wire.vendor_detail`` exists to redact. What went on the wire is
    on the socket; what reaches the log is how many.

    :attr:`dispatched` is False when the revision landed while no connection
    was up -- mid-backoff, or mid-handshake. Nothing is sent then and nothing
    is lost: the plan in force is the new one, so the next handshake
    subscribes it whole.
    """

    added: int
    removed: int
    dispatched: bool

    @property
    def changed(self) -> bool:
        """Did the subscription set move at all?"""
        return bool(self.added or self.removed)


class AlpacaQuoteStream(VendorStream):
    """One market-data websocket: the option stream or the stock stream.

    One class for both, because the protocol is identical and only three
    things differ -- the URL's version and feed, the codec, and which budget
    the plan came out of. Two classes would be two copies of the handshake,
    the acknowledgement reconciliation and the 405 path, and the 405 path is
    the one nobody would remember to change twice.

    Constructed by :func:`option_quote_stream` and :func:`stock_quote_stream`,
    which read the feed names from the environment. Everything else is
    injected: the connection factory, the delay, and the clock, so the tests
    neither bind a port nor wait.

    **It arms rule 9 and it never disarms it.** A frame on the wire is
    ``record_message``; a vendor close is ``record_stream_closed``; a
    reconnect is ``record_stream_open``, which leaves ``engine_state.halted``
    exactly where it was. Reconnecting into an unverified position state is
    how a bot doubles a position it already holds, so recovery stays a
    human's act.

    **The reconnect does not take the close away, and that correction is the
    point.** This said the reopen *"stops the watchdog complaining about the
    socket"*, which it did -- it stopped a complaint nothing had heard. The
    supervisor evaluates every ``WATCHDOG_INTERVAL_SECONDS`` and
    ``reconnect_delay(1)`` is one second, so the ordinary 1006 closed and
    reopened inside a single period and the condition was gone before any
    tick asked: no halt, no notification, no resume, for a connection that
    was genuinely lost. ``Watchdog.record_stream_open`` now holds a close no
    ``evaluate`` has seen, so this client's job is unchanged and unchanged on
    purpose -- it reports what happened and never when it is judged.
    """

    def __init__(
        self,
        *,
        credentials: AlpacaCredentials,
        url: str,
        codec: Codec,
        stream: Stream,
        plan: SubscriptionPlan,
        activity: StreamActivityRecorder,
        on_quote: Callable[[Quote], None],
        channel: str = QUOTES_CHANNEL,
        connect: SocketConnect | None = None,
        sleep: Callable[[float], Any] | None = None,
        now: Callable[[], datetime] = utcnow,
        correlation_ids: Callable[[], str] | None = None,
    ) -> None:
        if plan.stream_kind is not stream:
            raise ValueError(
                f"a {stream.label} stream was handed a {plan.stream_kind.label} "
                "plan. The plan carries its own stream so that this cannot be "
                "inferred from a cap, and a plan on the wrong socket is "
                "admitted, subscribed and never quoted"
            )
        super().__init__(
            # `option_quotes` / `equity_quotes`. Derived from the stream
            # rather than passed in, so the two sockets cannot be constructed
            # under one name and share a liveness clock -- and stable, because
            # a halt reason and a log query both read it.
            name=f"{stream.label}_quotes",
            url=url,
            codec=codec,
            activity=activity,
            connect=connect,
            sleep=sleep,
            now=now,
            secrets=(credentials.key_id, credentials.secret_key),
        )
        self._credentials = credentials
        self._stream = stream
        self._plan = plan
        self._on_quote = on_quote
        self._channel = channel
        self._correlation_ids = correlation_ids
        #: The first plan's correlation id, kept because `self._plan` is
        #: replaced by a 405 correction. See `_next_correlation_id`.
        self._correlation_root = plan.correlation_id
        self._replans = 0
        self._acknowledgement: AcknowledgedSubscription | None = None
        #: Has the plan in force been put on *this* connection's wire? Per
        #: connection, not per client, and cleared by :meth:`run_session` for
        #: the same reason ``AlpacaTradeUpdateStream.listening`` is: a
        #: revision that sends a subscribe before the auth frame is answered
        #: is a 401, and 401 is fatal -- a browser scrolling would take the
        #: feed down for the session.
        self._subscribed = False
        #: What this connection should be holding on :attr:`_channel` after
        #: each frame we have put on the wire whose reply has not been read
        #: yet, oldest first. One entry per frame, because Alpaca answers
        #: **each** frame with the connection's whole current set: only the
        #: reply to the *last* outstanding frame is news about the plan in
        #: force, and the ones before it describe states we have already
        #: moved on from. Matched by **content**, never counted -- see
        #: :meth:`_reconcile`. Per connection, like ``_subscribed``.
        self._pending_replies: tuple[frozenset[str], ...] = ()
        #: How many frames we have sent and not had an answer to. A *count*
        #: and deliberately not an expectation: it names no symbol, so it can
        #: never match a reply and mute it. All it decides is whether a claim
        #: about a symbol is answerable yet -- see :meth:`_answer_one_frame`.
        self._unanswered_frames = 0
        #: Symbols a revision **added** whose ``subscribe`` frame is still
        #: unanswered. A reply that predates the frame carrying a symbol is
        #: not evidence about that symbol, so these are held out of the
        #: refusal record and counted into *"N symbols not streamed"*
        #: instead. Emptied the moment every frame is answered, and pruned by
        #: each reply that acknowledges one of them. Per connection.
        self._unanswered_additions: frozenset[str] = frozenset()
        #: The two per-frame warnings, loud once per rule and then counted.
        #: 2026-09-29: the option stream's msgpack Timestamp ``t`` was refused
        #: on every quote and logged 632 identical lines in ~25 minutes. See
        #: :class:`corollary.sockets.RepeatedWarning`. The quote bucket is
        #: keyed on the field that failed (:meth:`_unreadable_field`), the
        #: frame bucket on the failure's class chain (:meth:`_undecodable_kind`)
        #: -- never on one class every fault shares. Due counts are reported
        #: on every frame (:meth:`_messages`) and flushed when a session
        #: ends, so a count is never left unsaid. Logging only -- neither
        #: touches rule 9's inputs, which ``VendorStream`` records before a
        #: frame is decoded.
        self._unreadable_quotes = RepeatedWarning(
            logger,
            event="stream_quote_unreadable",
            summary=f"unreadable quote on the {stream.label} stream",
            now=now,
        )
        self._undecodable_frames = RepeatedWarning(
            logger,
            event="stream_frame_undecodable",
            summary=f"undecodable frame on the {stream.label} stream",
            now=now,
        )

    # -- what a caller can read -------------------------------------------

    @property
    def stream(self) -> Stream:
        return self._stream

    @property
    def channel(self) -> str:
        return self._channel

    @property
    def plan(self) -> SubscriptionPlan:
        """The plan in force. Replaced -- never edited -- by a 405 correction."""
        return self._plan

    @property
    def acknowledgement(self) -> AcknowledgedSubscription | None:
        """The server's last ``subscription`` message, reconciled. ``None`` until one arrives."""
        return self._acknowledgement

    @property
    def not_streamed(self) -> int:
        """*"N symbols not streamed"*, counting our drops and the server's.

        Falls back to the plan's own figure before the first acknowledgement:
        until the server has answered, what we asked for is the best available
        claim about what is streaming. It is never *lower* than the plan's
        figure, which is what stops a stale acknowledgement flattering a
        re-plan.
        """
        if self._acknowledgement is None:
            return self._plan.not_streamed
        return self._acknowledgement.not_streamed

    @property
    def message(self) -> str | None:
        return not_streamed_message(self.not_streamed)

    # -- the protocol ------------------------------------------------------

    def _handshake_headers(self) -> dict[str, str]:
        """What the handshake carries. The codec, and nothing else.

        The data streams authenticate with a *message*, not a header, so no
        credential rides the handshake here -- and the option stream needs
        ``Content-Type: application/msgpack`` to negotiate the only format it
        speaks.
        """
        if self._codec.binary:
            return {"Content-Type": "application/msgpack"}
        return {}

    def _auth_message(self) -> dict[str, str]:
        """The auth frame. **Never logged**, by rule 6, anywhere in this class."""
        return {
            "action": "auth",
            "key": self._credentials.key_id,
            "secret": self._credentials.secret_key,
        }

    def _messages(self, frame: str | bytes) -> list[Mapping[str, Any]]:
        """One received frame as a list of vendor messages.

        Alpaca's data streams send an **array** of messages per frame. A bare
        object is accepted too rather than refused: an error emitted before
        the stream is fully up has arrived that way, and turning the vendor's
        explanation into a parse failure loses exactly the thing worth
        reading.
        """
        # Any frame, readable or not, is the clock that reports a burst's
        # tail: a fault that stopped is still counted within about one
        # interval, not whenever it next recurs. Logging only -- the frame was
        # already recorded as activity by `VendorStream`, before this.
        self._unreadable_quotes.report_due()
        self._undecodable_frames.report_due()
        try:
            decoded = self._codec.decode(frame)
        except Exception as exc:  # WireFormatError, and whatever msgpack raises
            self._undecodable_frames.warn(
                self._undecodable_kind(exc),
                "undecodable frame on the %s stream: %s",
                self._stream.label,
                self._detail(str(exc)),
                extra={
                    "stream": self._stream.label,
                    "codec": self._codec.name,
                    "detail": self._detail(str(exc)),
                    "at": self._now().isoformat(),
                },
            )
            return []
        if isinstance(decoded, Mapping):
            return [decoded]
        if isinstance(decoded, list):
            return [item for item in decoded if isinstance(item, Mapping)]
        return []

    async def _handle(self, socket: VendorSocket, message: Mapping[str, Any]) -> None:
        kind = message.get("T")
        if kind == "q":
            self._publish(message)
        elif kind == "subscription":
            self._reconcile(message)
        elif kind == "error":
            await self._error(socket, message)
        elif kind == "success":
            if message.get("msg") == "authenticated":
                # Only now. An open socket that has not authenticated carries
                # nothing, and `record_stream_open` is what stops the watchdog
                # complaining about a closed one.
                self._record_stream_open(self._now())
                await self._subscribe(socket)
        # Anything else -- a trade, a bar, a status -- is not subscribed here
        # and is ignored. It already counted as a message, which is all rule 9
        # wanted from it.

    def _publish(self, message: Mapping[str, Any]) -> None:
        """Translate one quote and hand it to the sink.

        A message this fails on is logged and skipped rather than fatal: a
        vendor field change must not cost every *other* symbol its mark. The
        catch is scoped to the translation for that reason -- a protocol error
        or a closed socket is not swallowed here.

        **The sink is inside the containment too**, in a second block with its
        own message. It used to be called after the ``try``, so anything it
        raised propagated out of ``run()``: the socket died with **no**
        ``record_stream_closed``, so rule 9's condition was lost rather than
        fired and no reconnect was attempted either. Today's sink cannot
        raise, but ``api/fanout.py``'s ``wire_action`` is a ``dict`` lookup
        with no exhaustiveness checking and the composition root is where a
        sink grows a body. Two blocks rather than one because the two
        failures are different news: an unreadable quote is the vendor's
        shape changing, and a failing sink is ours.

        **The catch names the ``ArithmeticError`` family, not a member of
        it.** A non-finite ``Decimal`` can no longer be built out of a wire
        value -- ``corollary.wire._decimalise`` refuses one at the decode
        boundary -- and this is the second line of defence, because this path
        has now been broken twice by the same family arriving from different
        corners: ``InvalidOperation`` out of a comparison, then
        ``OverflowError`` out of ``int(Decimal('Infinity'))``, which was *not*
        in this tuple and so escaped every frame above it -- all of which
        catch only ``SocketClosed`` -- and killed the socket permanently with
        rule 9's close condition never recorded. ``ValueError`` covered its
        sibling ``int(Decimal('NaN'))``, which is exactly what made the path
        look covered.
        """
        symbol = message.get("S")
        try:
            if not isinstance(symbol, str) or not symbol:
                # Bounded *and* redacted before it is interpolated: rule 6
                # applies to an exception message, and `{message!r}` on a
                # whole vendor frame is exactly the unbounded text
                # `ERROR_BODY_MAX` exists to cut.
                raise ProviderError(
                    f"quote message has no symbol: {self._detail(repr(message))}"
                )
            quote = _quote(symbol, message)
        except (ProviderError, ArithmeticError, KeyError, TypeError, ValueError) as exc:
            # A number that would not read carries the vendor's text apart
            # from its message (see `_UnreadableNumber`); the sample is what
            # makes a newly broken field diagnosable, and `_detail` bounds it.
            text = exc.log_text() if isinstance(exc, _UnreadableNumber) else str(exc)
            detail = self._detail(text)
            # Loud once per field, then counted: see `_unreadable_quotes`.
            self._unreadable_quotes.warn(
                self._unreadable_field(message),
                "unreadable quote on the %s stream: %s",
                self._stream.label,
                detail,
                extra={
                    "stream": self._stream.label,
                    "symbol": symbol if isinstance(symbol, str) else None,
                    "detail": detail,
                    "at": self._now().isoformat(),
                },
            )
            return
        if quote is None:
            return
        try:
            # Synchronous by contract: `Fanout.publish` never awaits, so a
            # slow browser tab cannot stall this socket.
            self._on_quote(quote)
        except Exception as exc:  # the sink is the composition root's code
            detail = self._detail(str(exc))
            logger.error(
                "the %s stream's quote sink raised: %s",
                self._stream.label,
                detail,
                extra={
                    "event": "stream_sink_failed",
                    "rule": "sink_raised",
                    "stream": self._stream.label,
                    "symbol": quote.symbol,
                    "detail": detail,
                    "at": self._now().isoformat(),
                },
                exc_info=True,
            )

    #: The fields `_quote` reads, in the order it reads them, each with the
    #: reader it uses. Only :meth:`_unreadable_field` consults this.
    _QUOTE_FIELD_READERS: Final[tuple[tuple[str, Callable[[Any], object]], ...]] = (
        ("bp", _price_or_none),
        ("ap", _price_or_none),
        ("bs", _as_int),
        ("as", _as_int),
        ("t", _as_datetime),
    )

    @classmethod
    def _unreadable_field(cls, message: Mapping[str, Any]) -> str:
        """Which field an unreadable quote failed on -- a fixed vocabulary.

        ``symbol``, ``bp``, ``ap``, ``bs``, ``as``, ``t``, or ``other``: the
        :class:`~corollary.sockets.RepeatedWarning` key, so a *second* field
        breaking is loud on arrival instead of folded into the first one's
        count. Nearly every fault in the translation is a ``ProviderError``
        (via ``translating``), so the exception class could not tell them
        apart. Derived by re-reading each field with `_quote`'s own reader,
        in `_quote`'s order -- never from the error text, which is the
        vendor's. Runs only on the failure path. ``other`` is the honest
        answer when no single field fails alone (a sink-side or constructor
        fault, or a field `_quote` gains before this list does).
        """
        symbol = message.get("S")
        if not isinstance(symbol, str) or not symbol:
            return "symbol"
        for field, read in cls._QUOTE_FIELD_READERS:
            if field not in message and field == "t":
                return "t"  # `_quote` requires ``t``; the others default
            try:
                read(message.get(field))
            except Exception:  # classification only: any failure names the field
                return field
        return "other"

    @staticmethod
    def _undecodable_kind(exc: BaseException) -> str:
        """An undecodable frame's key: its class, and its cause's if it has one.

        ``WireFormatError`` alone covers not-UTF-8, not-msgpack, not-JSON,
        JSON the decoder cannot hold, and a non-finite number; the cause is
        what differs (``UnicodeDecodeError``, msgpack's own class,
        ``JSONDecodeError``; for JSON it cannot hold, ``ValueError`` past the
        4,300-digit integer limit, ``RecursionError`` for nesting too deep or
        ``InvalidOperation`` for an exponent no ``Decimal`` holds; none for a
        non-finite number). Class names are ours or a library's -- a bounded
        set, never vendor text.
        """
        name = type(exc).__name__
        cause = exc.__cause__
        if cause is None:
            return name
        return f"{name}<-{type(cause).__name__}"

    async def run_session(self) -> None:
        """One connection, and one thing to forget before it: what was subscribed.

        The flag is per connection. Left set across a reconnect it would let
        :meth:`apply_plan` send a subscribe into a socket that has not
        authenticated yet, which Alpaca answers with a fatal code.
        """
        self._subscribed = False
        # Nothing is outstanding on a socket that does not exist yet, and a
        # reply owed by the connection that just died will never arrive: the
        # handshake subscribes the plan in force, whole.
        self._pending_replies = ()
        self._unanswered_frames = 0
        self._unanswered_additions = frozenset()
        try:
            await super().run_session()
        finally:
            # A count still pending when the connection ends is reported now,
            # not whenever the next bad frame happens to arrive -- which, if
            # the fault or the socket is gone, would be never.
            self._unreadable_quotes.flush()
            self._undecodable_frames.flush()

    async def apply_plan(self, plan: SubscriptionPlan) -> PlanRevision:
        """Take a new plan mid-session and converge on it. The difference only.

        The caller is :class:`~corollary.engine.sockets.SocketSupervisor`,
        re-planning because the Markets viewport hint moved. What it asks for
        is convergence with the least possible disturbance, because the
        symbols this socket already carries are position underlyings: every
        resubscribe is a gap in the marks, and re-sending the whole list to
        add one Markets row would cost a mark on something held to gain
        freshness on something polled anyway.

        So what goes on the wire is the difference -- an ``unsubscribe`` for
        what left, a ``subscribe`` for what arrived, in that order and under
        one lock so nothing interleaves between them -- and a plan whose
        symbol set is unchanged sends nothing at all and leaves the plan in
        force exactly where it was.

        The plan is **replaced, never edited**, the same as the 405
        correction's, and the acknowledgement is dropped with it: until the
        server answers the new subscribe, what we asked for is the honest
        claim about what is streaming.

        A plan for the other socket raises rather than being sent: the
        constructor refuses one for the same reason, since a list of OCC
        symbols fits inside thirty equity slots, is admitted, and is never
        quoted.
        """
        if plan.stream_kind is not self._stream:
            raise ValueError(
                f"a {self._stream.label} stream was handed a "
                f"{plan.stream_kind.label} plan to revise. The plan carries its "
                "own stream so that this cannot be inferred from a cap, and a "
                "plan on the wrong socket is admitted, subscribed and never "
                "quoted"
            )
        if plan.cap > self._plan.cap:
            # Before the difference is computed, so an identical symbol set
            # under a wider cap cannot widen it silently either.
            raise ValueError(
                f"a revision may not widen the cap in force: got {plan.cap} "
                f"against the {self._plan.cap} the {self._stream.label} "
                "stream is holding. A 405 is the server's own figure for how "
                "many symbols this connection may carry, and the supervisor "
                "builds every viewport re-plan from the *account's* budget -- "
                "taken at face value here, a scroll would put the symbols the "
                "correction dropped straight back on the wire, be refused "
                "again, and ratchet by halving instead of holding at the "
                "figure the server stated. `replan_at_cap` refuses the same "
                "widening on the correction path; this is the same guard at "
                "the re-plan door"
            )
        was = self._plan.subscribed_set
        now = plan.subscribed_set
        added = tuple(symbol for symbol in plan.subscribed if symbol not in was)
        removed = tuple(symbol for symbol in self._plan.subscribed if symbol not in now)
        if not added and not removed:
            # Nothing to converge on. The plan in force is kept rather than
            # swapped for an equivalent one, so the correlation id on the
            # records this socket goes on to emit still names the decision
            # that actually reached the vendor.
            return PlanRevision(added=0, removed=0, dispatched=False)

        # What the connection is holding *now*, taken before the plan is
        # swapped: the state the last unanswered frame asked for, else the
        # server's own last word, else the plan being replaced. The
        # expectations recorded below are states of the wire and not of the
        # plan -- a symbol the server refused is not on this socket however
        # the plan reads, and an unsubscribe cannot remove it again.
        held = self._held_symbols(was)

        self._plan = plan
        self._acknowledgement = None
        socket = self._socket
        if socket is None or not self._subscribed or self.closing:
            # Mid-connect, mid-backoff or on the way down. The next handshake
            # subscribes the plan in force, which is this one.
            return PlanRevision(added=len(added), removed=len(removed), dispatched=False)

        messages: list[Mapping[str, Any]] = []
        expected: list[frozenset[str]] = []
        if removed:
            messages.append({"action": "unsubscribe", self._channel: list(removed)})
            held = held - frozenset(removed)
            expected.append(held)
        if added:
            messages.append({"action": "subscribe", self._channel: list(added)})
            held = held | frozenset(added)
            expected.append(held)
        # What this revision *adds* is the part of the plan no reply can yet
        # speak to: until the subscribe below is answered, a ``subscription``
        # message omitting one of these has not refused it. Unioned rather
        # than replaced -- a second revision inside one round trip leaves the
        # first one's additions outstanding too -- and intersected with the
        # plan, so a symbol that has since left it stops being tracked.
        self._unanswered_additions = (
            self._unanswered_additions | frozenset(added)
        ) & plan.subscribed_set
        # One expectation per frame, **appended** rather than replacing what
        # is already outstanding: a second revision inside one round trip
        # leaves four replies owed, and each of the first three answers a
        # frame this one has superseded. Recorded *before* the send, because
        # the replies are read by the session task and a state recorded
        # afterwards could be recorded behind one that had already arrived.
        self._expect_replies(expected)
        await self._transmit(socket, *messages)
        return PlanRevision(added=len(added), removed=len(removed), dispatched=True)

    async def _subscribe(self, socket: VendorSocket) -> None:
        """Send the plan's symbols, and nothing that is not in the plan."""
        symbols = list(self._plan.subscribed)
        # A new subscribe invalidates the old acknowledgement: until the
        # server answers this one, the plan's own figure is the honest claim.
        self._acknowledgement = None
        # A whole-list subscribe -- the handshake's, or the one `_correct_cap`
        # sends after a 405 -- supersedes every frame still outstanding: what
        # this connection holds afterwards is this list whatever was asked
        # for before it. The one expectation recorded below is this frame's
        # own reply, which *is* news and is reconciled when it matches.
        self._pending_replies = ()
        # The frame **count** is a different question and is not reset with
        # them. At the handshake it is already zero: this frame is the oldest
        # on the connection, so every reply that follows describes a state
        # the server reached after reading the whole list, every symbol in it
        # is answerable, and an omission from any reply is a real omission.
        # Mid-connection -- the 405 correction's resubscribe, sent behind the
        # same lock as a revision whose reply is still owed -- it is not, and
        # the reply that predates this list has been asked about none of it.
        if self._unanswered_frames:
            self._unanswered_additions = frozenset(symbols)
        else:
            self._unanswered_additions = frozenset()
        # Before the send rather than after it: the flag says this connection
        # has reached the point where a subscribe is legal, which the empty
        # plan reaches too.
        self._subscribed = True
        if not symbols:
            logger.info(
                "nothing to subscribe on the %s stream",
                self._stream.label,
                extra={
                    "event": "stream_subscribe_empty",
                    "stream": self._stream.label,
                    "channel": self._channel,
                    "correlation_id": self._plan.correlation_id,
                    "cap": self._plan.cap,
                    "not_streamed": self._plan.not_streamed,
                    "detail": (
                        "an empty book is an ordinary state; an empty "
                        "subscribe is a 400 and a star subscribe is refused "
                        "for option quotes"
                    ),
                    "at": self._now().isoformat(),
                },
            )
            return
        self._expect_replies([frozenset(symbols)])
        await self._transmit(socket, {"action": "subscribe", self._channel: symbols})

    def _held_symbols(self, fallback: frozenset[str]) -> frozenset[str]:
        """The best available claim about what this connection holds, right now.

        In order of authority: the state the last frame we have not had an
        answer to asked for, then the server's own last acknowledgement, then
        ``fallback`` -- the plan. The plan is last on purpose: a symbol the
        server refused is in the plan and not on the socket, so an
        unsubscribe will not remove it and the reply will not list it.
        """
        if self._pending_replies:
            return self._pending_replies[-1]
        if self._acknowledgement is not None:
            return frozenset(self._acknowledgement.acknowledged)
        return fallback

    def _expect_replies(self, states: Sequence[frozenset[str]]) -> None:
        """Record one expected reply per frame sent, oldest first, bounded."""
        pending = self._pending_replies + tuple(states)
        self._pending_replies = pending[-PENDING_REPLIES_MAX:]
        self._unanswered_frames = min(
            self._unanswered_frames + len(states), PENDING_REPLIES_MAX
        )

    def _answer_one_frame(self, answered: frozenset[str]) -> None:
        """Book one frame as answered, whatever this reply turns out to say.

        Called for **every** reply, including the ones
        :meth:`_is_superseded` goes on to suppress: the question here is not
        *"what does this say"* but *"how much of the wire is still in the
        air"*, and a suppressed reply is still an answer to a frame.

        When the count reaches zero every frame we sent has been answered,
        so every symbol in the plan is answerable again and the additions are
        forgotten whole. Below zero it cannot go -- a coalesced answer to two
        frames leaves the count one ahead, which costs one reply's worth of
        scope and is corrected by the next handshake.
        """
        self._unanswered_frames = max(0, self._unanswered_frames - 1)
        if self._unanswered_frames == 0:
            self._unanswered_additions = frozenset()
        else:
            # Acknowledged is answered: the server has spoken about these
            # whatever frame this reply belongs to.
            self._unanswered_additions -= answered

    def _is_superseded(self, acknowledged: frozenset[str]) -> bool:
        """Is this reply the answer to a frame a later one has replaced?

        The whole suppression rule, and it turns on the reply's **content**:
        a reply is skipped only when it is exactly the state some outstanding
        frame asked for *and* a later frame is still owed an answer. Anything
        else -- a set matching nothing we sent, the answer to the last frame,
        a coalesced answer whose content is neither interim state -- clears
        the expectations and is read as news.

        Spending the expectations on a match is what bounds this: each frame
        can mute at most its own reply, the match is on the exact symbol set,
        and a mismatch throws the whole list away rather than carrying a
        stale entry forward. A counter could not tell a coalesced reply from
        an interim one, and neither could a bare flag.

        **One case is genuinely ambiguous and is resolved as a mute.** A
        coalesced answer to two frames whose content *equals* the interim
        state is indistinguishable, from content alone, from the answer to
        the first frame alone -- *"TSLA dropped as asked, and NVDA refused"*
        and *"TSLA dropped as asked, NVDA not read yet"* are the same bytes.
        This reads it as the second and suppresses it, because the first
        reading would put a false refusal record on every ordinary revision.
        What that costs is bounded by the match itself: equalling the interim
        state means every symbol that survived the revision **is**
        acknowledged, so the only thing a mute here can hide is a symbol the
        revision itself added, and only until the next reply or revision.
        ``test_a_coalesced_reply_equal_to_the_interim_state_is_the_surviving_mute``
        pins it so it stays a decided property.
        """
        pending = self._pending_replies
        if pending and pending[0] == acknowledged:
            self._pending_replies = pending[1:]
            # Still owed a later answer, so this one describes a state we
            # have already moved on from.
            return bool(self._pending_replies)
        self._pending_replies = ()
        return False

    def _reconcile(self, message: Mapping[str, Any]) -> None:
        """Compare the server's list against the plan, per channel.

        **A reply that answers a frame we have superseded is skipped, and
        skipped on its content.** :meth:`apply_plan` converges by difference
        -- an ``unsubscribe`` for what left, then a ``subscribe`` for what
        arrived -- and Alpaca answers *each* frame with the connection's
        whole current set. The reply to that unsubscribe therefore lists
        neither what just left nor what has not been asked for yet, which
        against the plan already in force reads as *"the server refused
        everything we added"*: a rule-8 WARNING whose ``absent`` list carries
        the viewport hint's symbols verbatim -- browser strings admitted by a
        shape filter, which is not a redactor (rule 6) -- and client-tier rows
        counted into the *"N symbols not streamed"* banner that
        ``client_not_streamed`` exists to keep them out of. Once per viewport
        scroll, which is a rare anomaly path turned hot path.

        The same is true of **any** reply still in flight when a revision
        goes out: a handshake subscribe's, or the first revision's when a
        second lands inside one round trip. So the test is not *"is one reply
        outstanding"* -- a flag or a counter, either of which the reply
        already in flight steals -- but *"is this the state some frame I have
        since superseded asked for"*. :meth:`_expect_replies` records one
        state per frame sent and :meth:`_is_superseded` spends them in order,
        by exact symbol set.

        A skipped reply records **nothing**, because rule 8 is about
        rejections and the answer to a frame we have moved past is not one.
        It is never a mute button, which is the property that matters here:
        an ``error`` frame answering the unsubscribe clears the expectations
        (see :meth:`_error`), a coalesced reply whose content is neither
        interim state is read as news, and a server that answers the
        *subscribe* without a symbol we added has genuinely refused it and
        still gets its record. The one reply this does suppress that a
        different reading would not is the coalesced answer that *equals* the
        interim state, which :meth:`_is_superseded` states in full and a test
        pins. Rule 8's failure mode is silence, and silence is the one thing
        this must not buy.

        **A reply that matches nothing is news about the wire, not about
        every symbol in the plan.** The same window produces it: the
        handshake's reply arrives after a revision has gone out and says
        ``{AAPL}`` because the server refused TSLA, while the subscribe
        carrying NVDA is still unanswered. Read against the plan in force
        that is *"the server refused NVDA"* -- loud, wrong, and carrying the
        viewport hint's symbols into ``absent``. So the claim is scoped by
        :attr:`_unanswered_additions`: symbols a revision added whose frame
        is still owed an answer are held out of the refusal record and
        reported as a counts-only ``stream_subscription_out_of_step``
        instead. Not a mute -- a record that says what is actually known,
        which is that our model of the wire and the server's have diverged.
        The scope lifts the moment the last frame is answered, and a symbol
        genuinely never added is named then.
        """
        acknowledged = message.get(self._channel)
        symbols = (
            [str(symbol) for symbol in acknowledged]
            if isinstance(acknowledged, list)
            else []
        )
        answered = frozenset(symbols)
        self._answer_one_frame(answered)
        if self._is_superseded(answered):
            return
        self._acknowledgement = reconcile_acknowledgement(
            self._plan,
            channel=self._channel,
            acknowledged=symbols,
            at=self._now(),
            in_flight=self._unanswered_additions & self._plan.subscribed_set,
            unanswered_frames=self._unanswered_frames,
        )

    @staticmethod
    def _error_code(raw: object) -> int | None:
        """An error frame's ``code`` as an ``int``, or ``None`` for no known code.

        The stock stream decodes JSON, so a code can arrive as any
        ``Decimal``, including one too large for an ``int`` (``1e999999999999``
        raised a raw ``MemoryError`` here, and a smaller exponent hung).
        That is read as *no known code*, the answer a text code gets, rather
        than raised: ``run_session`` contains only ``SocketClosed``, so a
        raise here ends the feed without rule 9's close ever recorded.
        """
        if isinstance(raw, Decimal):
            try:
                return decimal_to_int(raw)
            except WireFormatError:
                return None
        if isinstance(raw, int):
            return int(raw)
        return None

    async def _error(self, socket: VendorSocket, message: Mapping[str, Any]) -> None:
        # The vendor has answered *something* with a refusal instead of a
        # `subscription` message, so the replies we are still owed no longer
        # describe the wire and the frame each expectation belongs to can no
        # longer be told. Dropped rather than carried: an expectation that
        # outlives the frame it describes is a mute button pointed at the
        # next genuine refusal, and rule 8's failure mode is silence.
        self._pending_replies = ()
        # Booked as one frame's answer all the same, because the vendor
        # answered *something* with this. The two ways to be wrong here are
        # not symmetrical: leave the count where it is and an unrelated error
        # frame keeps the last real reply scoped, so a genuine refusal goes
        # unnamed for the rest of the connection; take one off it and, if the
        # error answered no frame, the scope lifts one reply early -- which
        # is at worst the behaviour that held before the scope existed.
        self._answer_one_frame(frozenset())
        code = self._error_code(message.get("code"))
        detail = self._detail(str(message.get("msg", "")))
        if code == CAP_EXCEEDED_CODE:
            await self._correct_cap(socket, detail=detail)
            return
        if code in FATAL_STREAM_CODES:
            logger.error(
                "the %s stream was refused (%s): %s",
                self._stream.label,
                code,
                detail,
                extra={
                    "event": "stream_refused",
                    "stream": self._stream.label,
                    "rule": "vendor_refused",
                    "code": code,
                    "detail": detail,
                    "channel": self._channel,
                    "correlation_id": self._plan.correlation_id,
                    "at": self._now().isoformat(),
                },
            )
            # The feed is gone and reconnecting will not bring it back, but it
            # is gone all the same: rule 9's condition is recorded either way,
            # so the engine halts rather than trading on blind.
            self._record_stream_closed(self._now(), detail)
            raise StreamProtocolError(
                f"the {self._stream.label} stream was refused ({code}): {detail}",
                code=code,
            )
        logger.warning(
            "the %s stream reported an error (%s): %s",
            self._stream.label,
            code,
            detail,
            extra={
                "event": "stream_vendor_error",
                "stream": self._stream.label,
                "code": code,
                "detail": detail,
                "at": self._now().isoformat(),
            },
        )

    async def _correct_cap(self, socket: VendorSocket, *, detail: str) -> None:
        """Take the server's word for the cap, re-plan, and re-subscribe.

        The corrected cap is the count of symbols the server has actually
        acknowledged on this channel **and that we asked for**, because that
        is its own figure rather than our guess. With nothing acknowledged yet
        there is no figure to take, so the cap halves -- bounded, logged, and
        always strictly below what was just refused, so the correction cannot
        loop.

        The surplus is subtracted for a reason worth stating: a symbol the
        server acknowledged that is not in our plan is not room we have, so
        counting it overstates the cap by the surplus count. The old figure
        still converged and could never widen, which is why this was a
        wrinkle rather than a fault -- but ``AcknowledgedSubscription.surplus``
        exists precisely to name that case, so it is used.
        """
        previous = self._plan.cap
        acknowledged = (
            len(self._acknowledgement.acknowledged)
            - len(self._acknowledgement.surplus)
            if self._acknowledgement is not None
            else 0
        )
        cap = _corrected_cap(previous, acknowledged)
        logger.warning(
            "the %s stream capped us at %d symbols (was %d): %s",
            self._stream.label,
            cap,
            previous,
            detail,
            extra={
                "event": "stream_cap_corrected",
                "stream": self._stream.label,
                "rule": DropRule.NOT_ACKNOWLEDGED.value,
                "code": CAP_EXCEEDED_CODE,
                "cap": cap,
                "previous_cap": previous,
                "acknowledged_count": acknowledged,
                "channel": self._channel,
                "correlation_id": self._plan.correlation_id,
                "detail": detail,
                "at": self._now().isoformat(),
            },
        )
        self._plan = replan_at_cap(
            self._plan,
            cap=cap,
            at=self._now(),
            correlation_id=self._next_correlation_id(),
        )
        await self._subscribe(socket)

    def _next_correlation_id(self) -> str:
        """A fresh handle for a re-planned subscription.

        With a generator injected, that generator. Without one -- which is the
        **production** path, since ``correlation_ids`` defaults to ``None`` in
        both factories -- this used to return the original plan's id, so the
        pre-405 and post-405 ``not_streamed`` summaries sat under one handle,
        saying different things, with nothing to order them by. The fallback
        keeps the original as a prefix so a scan is still findable by it, and
        numbers the re-plans from the *root* rather than from the plan in
        force, so a second correction does not nest a suffix inside a suffix.
        """
        if self._correlation_ids is not None:
            return self._correlation_ids()
        self._replans += 1
        return f"{self._correlation_root}#replan-{self._replans}"

def _corrected_cap(previous: int, acknowledged: int) -> int:
    """The effective cap after a 405, always strictly below ``previous``.

    Pure, so the two branches are testable without a socket: the server's own
    acknowledged count where there is one, a halving where there is not, and
    never above ``previous - 1`` so that a correction cannot be a no-op and
    the re-subscribe cannot loop. Zero is a legitimate answer -- it means the
    socket streams nothing and every symbol counts into *"N symbols not
    streamed"*, which is loud, whereas a subscribe the server keeps refusing
    is not.
    """
    candidate = acknowledged if acknowledged > 0 else previous // 2
    return max(0, min(candidate, previous - 1))


def option_quote_stream(
    *,
    plan: SubscriptionPlan,
    activity: StreamActivityRecorder,
    on_quote: Callable[[Quote], None],
    env: Mapping[str, str] | None = None,
    credentials: AlpacaCredentials | None = None,
    feeds: FeedConfig | None = None,
    connect: SocketConnect | None = None,
    sleep: Callable[[float], Any] | None = None,
    now: Callable[[], datetime] = utcnow,
    correlation_ids: Callable[[], str] | None = None,
) -> AlpacaQuoteStream:
    """The option quote stream, on the feed the environment names.

    msgpack, because the option stream has no other format. ``indicative`` on
    Basic, which is a 15-minute-delayed derivative of OPRA -- the delay is a
    property of the plan and not of this code, and it is why a Phase 4 chain
    view is polled rather than streamed.
    """
    config = feeds or FeedConfig.from_env(env)
    return AlpacaQuoteStream(
        credentials=credentials or AlpacaCredentials.paper_from_env(env),
        url=OPTION_STREAM_URL_TEMPLATE.format(feed=config.options),
        codec=MSGPACK_CODEC,
        stream=Stream.OPTION,
        plan=plan,
        activity=activity,
        on_quote=on_quote,
        connect=connect,
        sleep=sleep,
        now=now,
        correlation_ids=correlation_ids,
    )


def stock_quote_stream(
    *,
    plan: SubscriptionPlan,
    activity: StreamActivityRecorder,
    on_quote: Callable[[Quote], None],
    env: Mapping[str, str] | None = None,
    credentials: AlpacaCredentials | None = None,
    feeds: FeedConfig | None = None,
    connect: SocketConnect | None = None,
    sleep: Callable[[float], Any] | None = None,
    now: Callable[[], datetime] = utcnow,
    correlation_ids: Callable[[], str] | None = None,
) -> AlpacaQuoteStream:
    """The stock quote stream, on the **real-time** feed the environment names.

    ``ALPACA_STOCK_FEED_REALTIME`` -- ``iex`` on Basic -- and deliberately not
    the historical one. Historical equity data is SIP even on Basic and this
    is the one place where that does *not* apply: the live stream is
    IEX-limited, so the two variables exist and this socket reads the second.
    """
    config = feeds or FeedConfig.from_env(env)
    return AlpacaQuoteStream(
        credentials=credentials or AlpacaCredentials.paper_from_env(env),
        url=STOCK_STREAM_URL_TEMPLATE.format(feed=config.stock_realtime),
        codec=JSON_CODEC,
        stream=Stream.EQUITY,
        plan=plan,
        activity=activity,
        on_quote=on_quote,
        connect=connect,
        sleep=sleep,
        now=now,
        correlation_ids=correlation_ids,
    )
