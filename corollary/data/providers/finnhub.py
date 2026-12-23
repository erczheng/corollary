"""Finnhub over REST -- the one field the Markets stock table cannot get from
Alpaca.

Phase 2 design, decision 7: *"One field from ``/stock/profile2``, cached
daily. ``FINNHUB_API_KEY`` is already in ``.env.example`` and Finnhub is
already section 7's source for calendar and consensus, so this is a planned
dependency arriving one phase early rather than a new one."* Decision 12
re-examined the vendor against yfinance, FMP, Alpha Vantage and Massive and
kept it.

**This is the entire Finnhub surface area**, the way
``data/providers/alpaca.py`` and ``engine/execution/alpaca.py`` are Alpaca's.
Everything else reaches it through
:class:`~corollary.data.providers.fundamentals.FundamentalsProvider`, so the
day SEC EDGAR's XBRL ``companyfacts`` replaces it -- decision 12's recorded
vendor-free alternative -- the change is this file and a constructor.

Four things this file is deliberate about
-----------------------------------------

**The unit is millions, and the conversion happens here.** Finnhub reports
``marketCapitalization`` as a JSON number *in millions of the reporting
currency*: the recorded AAPL profile carries ``4849208.193522442``, meaning
~$4.85 trillion, beside a ``shareOutstanding`` of ``14687.36`` -- millions
again, and the two multiply out to the quoted price. Recorded and
pinned in ``tests/data/providers/test_finnhub_provider.py``, which asserts the
answer lands inside a sane band for a mega cap -- a units error here is wrong
by a factor of a million and would sort the whole screener by nothing at all.
The interface hands callers whole USD so that no caller has to remember.

**No float touches it.** The body goes through
:func:`corollary.wire.decode_json`, so ``4849208.193522442`` is a ``Decimal``
before
any of our code sees it, and :func:`corollary.wire.as_decimal` *raises* on a
``float`` if the decoder is ever bypassed. Millions become units by
multiplying by an exact ``Decimal``, not by ``1e6``.

**A fund's market cap is null, and that is an answer.** An ETF files no share
count, and Finnhub returns a profile with no ``marketCapitalization`` -- the
same shape it returns for a symbol it does not cover. Both are
:attr:`~corollary.data.providers.fundamentals.MarketCapStatus.NOT_FILED`:
absent on purpose, never zero. CLAUDE.md: *"coerced to zero it would sort SPY
to the top of an ascending list and state, in a column of dollars, that a
fund is worth nothing."*

**A failure is never a fund.** Every per-symbol failure comes back as
:attr:`~corollary.data.providers.fundamentals.MarketCapStatus.UNAVAILABLE`
with its cause, and is logged as a warning naming the rule, the symbol and
the reason. The two absences are identical on the wire and must never be
identical in the log -- rule 8, and the difference between "SPY has no market
cap" and "nobody could ask".

*Every* failure, including a shape nobody predicted: :meth:`market_caps`
does not raise, and a symbol whose coroutine somehow does is still an
``UNAVAILABLE`` entry rather than the loss of the other twenty-five. Market
cap is a display-only column on a table of **prices**, and a display column
that can 500 the price path is the one outcome this file is arranged to make
impossible.

**A vendor sending nonsense and our decoder being bypassed are two different
events, and they stay two.** :func:`corollary.wire.as_decimal` raises
``TypeError`` -- untranslated, on purpose -- when it is handed a ``float``,
because a finite float can only reach it if :func:`corollary.wire.decode_json`
was skipped, which is *our* bug on the money path and is meant to be loud.
A vendor answering ``"marketCapitalization": true`` or ``[1, 2]`` is not that
event: it is untrusted input arriving in exactly the shape the decoder exists
to reject. So :func:`_vendor_number` refuses the untrusted shapes **before**
they reach ``as_decimal``, as a :class:`FundamentalsError` naming the type,
and the tripwire is left holding only the case it was written for. The one
subtlety is that ``json.loads`` accepts the ``NaN`` and ``Infinity``
extensions and ``parse_float`` does **not** intercept them, so a *non-finite*
float is a vendor shape while a finite one is our bug -- the two are split on
exactly that line.

The token
---------

Sent as the ``X-Finnhub-Token`` **header**. Finnhub also accepts ``?token=``,
and that form is not used here: a query string is the part of a request that
turns up in access logs, proxy logs and exception messages, and rule 6 covers
log output. :func:`corollary.wire.vendor_detail` scrubs the token out of any
error body this module quotes, for the same reason the Alpaca provider scrubs
its key pair.

The budget
----------

60 requests a minute on the free tier, metered by the **shared**
:class:`~corollary.ratelimit.HostRateLimiter` against ``finnhub.io``. Not a
private limiter: two limiters against one server-side ceiling over-spend by
double and look fine locally, which is the failure ``ratelimit`` is written
against. The per-host table there carries the 60.

At 26 symbols in the universe and one request per symbol per trading date, a
cold start costs 26 requests once a day, inside a bucket that starts full at
60. The caller's daily cache is what keeps it to once -- see
``api/routes/markets.py``.

News (Phase 3, step 4)
----------------------

Two more reads, returning the vendor-neutral
:class:`~corollary.data.news.article.NewsArticle`:
:meth:`FinnhubProvider.company_news` (``/company-news``, the watch tier, feed
``finnhub_company``) and :meth:`FinnhubProvider.market_news`
(``/news?category=general``, the discovery tier, feed ``finnhub_market``).
Measured against this project's key on 2026-09-24 and recorded under
``tests/fixtures/finnhub/p4_*``:

* **``from``/``to`` are UTC dates.** Every single-day NVDA response spanned
  00:0x -> 23:5x UTC. A caller computing "today" in New York asks for the
  previous UTC day for the four evening hours after 20:00 ET. A ``"Benzinga"``
  row is the exception: Finnhub stores its Eastern wall time as UTC (see
  :func:`correct_publisher_clock`), so the filter applies to that row's
  **ET** date. A yesterday+today UTC window still covers it, because the ET
  date of an instant is never later than its UTC date.
* **The cap truncates the oldest rows.** Rows come back newest first; NVDA
  over 2026-09-23 -> 24 returned 248 rows (123 + 125), where 2026-09-23 alone
  holds 200. So a capped two-day window still carries all of today up to the
  cap, and what it drops is the older day's tail.
* **One article, one id, across symbols.** An article matched to NVDA and to
  TSLA comes back under the same ``id`` and URL in both responses, so the
  store's ``(vendor, vendor_id)`` key collides across watch symbols by
  design -- the ingest must add the second symbol's tag, not skip the row.
* **Market news ids are a different space** (~8.5 million against company
  news's ~142 million), so they are namespaced with
  :data:`MARKET_NEWS_ID_PREFIX` rather than trusted never to meet.
* **``minId`` is exclusive** -- ``minId=N`` returned only ids above ``N`` --
  and the general page is ordered by time, not id, so the next cursor is the
  maximum id over the whole page.

Calendars (Phase 3, step 7)
---------------------------

Two more reads, :meth:`FinnhubProvider.earnings_calendar`
(``/calendar/earnings``, decision 7) and :meth:`FinnhubProvider.ipo_calendar`
(``/calendar/ipo``, Q15). Each is **one request for the window it is given**
on the shared ``finnhub.io`` bucket, every symbol at once -- the earnings
calendar is filtered to the watch universe after the fact. **A response is
silently capped at 1500 rows** (measured on ``/calendar/earnings`` in peak
season, keeping the latest dates), so the earnings job asks one day per
request: see ``calendar_finnhub.FINNHUB_EARNINGS_ROW_CAP``. Both return the vendor's rows decoded exactly
(:func:`corollary.wire.decode_json`) and otherwise untouched; mapping them
into ``calendar_event`` rows is :mod:`corollary.data.calendar_finnhub`'s
job. Recorded under ``tests/fixtures/finnhub/p3_calendar_earnings.json`` and
``p7_calendar_ipo*.json``; the IPO calendar answered 200 on the free key on
2026-10-10, though the swagger marks it neither free nor premium, so a 403
is :class:`CalendarAccessDenied` and goes back to the owner (Q15).

Consensus (Phase 3, step 9)
---------------------------

:meth:`FinnhubProvider.recommendations` (``/stock/recommendation``, S9-S10):
one symbol per request, every monthly period it returns, as
:class:`~corollary.data.consensus.RecommendationPeriod` -- integer counts and
a date-only first-of-month ``period``, recorded for AAPL in
``tests/fixtures/finnhub/p3_stock_recommendation_aapl.json``. The roll-up is
:mod:`corollary.data.consensus`'s, not this file's. The calendar, news and
consensus reads share one status rule (:meth:`FinnhubProvider._refuse_status`),
so the JSON-403 refusal reads the same on all three. U0 item 1's recording
(2026-12-21) settled three facts, each in one place: the ``BRK.B`` spelling
(:data:`FINNHUB_CLASS_SHARE_SEPARATOR`), the no-coverage shape
(:func:`is_no_coverage`), and the two share-class labels Finnhub answers
under (:data:`RECOMMENDATION_ECHO_ALIASES`).
"""

import asyncio
import logging
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Final

import httpx

from corollary.calendars import NYSE_TZ
from corollary.data.consensus import ConsensusOutcome, RecommendationPeriod
from corollary.data.news.article import (
    NewsAccessDenied,
    NewsArticle,
    NewsFeed,
    NewsProviderError,
)
from corollary.data.providers.fundamentals import (
    FundamentalsError,
    FundamentalsProvider,
    MarketCap,
)
from corollary.ratelimit import FINNHUB_HOST, HostRateLimiter, default_limiter
from corollary.sockets import utcnow
from corollary.wire import (
    WireFormatError,
    as_decimal,
    clean_params,
    decode_json,
    require_aware,
    translating,
    vendor_detail,
)

__all__ = [
    "COMPANY_NEWS_CAP",
    "COMPANY_NEWS_CAP_THRESHOLD",
    "CalendarAccessDenied",
    "CalendarProviderError",
    "CompanyNews",
    "ConsensusAccessDenied",
    "ConsensusProviderError",
    "FINNHUB_API_KEY_ENV",
    "FINNHUB_BASE_URL",
    "FINNHUB_CLASS_SHARE_SEPARATOR",
    "FINNHUB_TOKEN_HEADER",
    "FinnhubCredentials",
    "FinnhubCredentialsError",
    "FinnhubProvider",
    "MARKET_NEWS_ID_PREFIX",
    "MARKET_NEWS_PAGE_SIZE",
    "MILLION",
    "MarketNews",
    "PUBLISHER_CLOCK_FUTURE_TOLERANCE",
    "RECOMMENDATION_ECHO_ALIASES",
    "RECOMMENDATION_PATH",
    "Recommendations",
    "correct_publisher_clock",
    "finnhub_symbol",
    "ipo_date_from_profile",
    "is_no_coverage",
]

logger = logging.getLogger(__name__)

#: The REST root. ``finnhub.io`` is the host the rate limiter meters.
FINNHUB_BASE_URL: Final = "https://finnhub.io/api/v1"

#: The header the token travels in. Never the query string -- see the module
#: docstring.
FINNHUB_TOKEN_HEADER: Final = "X-Finnhub-Token"

#: Already present in ``.env.example``; decision 7 depends on that fact.
FINNHUB_API_KEY_ENV: Final = "FINNHUB_API_KEY"

#: The vendor's unit, as an exact ``Decimal``. Never ``1e6``: that is a float,
#: and multiplying a ``Decimal`` by one raises.
MILLION: Final = Decimal(1_000_000)

#: Currencies whose figures may be served as dollars -- one of them.
#:
#: Finnhub reports a foreign listing's market cap in its own currency, and
#: this column is headed in dollars. Converting would need an FX rate nobody
#: here has; serving the number anyway would state, in a dollar column, a
#: figure that is not dollars. So a non-USD profile is ``UNAVAILABLE`` with
#: the currency named, which is the honest third answer. Every symbol in the
#: current universe is a US listing, so nothing hits this today.
_USD: Final = "USD"

_decode = translating(FundamentalsError, decode_json)
_as_decimal = translating(FundamentalsError, as_decimal)

#: The row count at which ``/company-news`` truncates a response. Step 0 saw
#: 248-250 for five names over 14 days; step 4 saw 248 and 250 on two-day
#: NVDA windows -- never exactly 250 every time, hence the threshold below.
COMPANY_NEWS_CAP: Final = 250

#: A response with at least this many rows is **treated as capped**.
#:
#: Deliberately under :data:`COMPANY_NEWS_CAP`, because the two errors cost
#: different amounts. Reading an uncapped 240-row answer as capped costs one
#: extra request for today alone, out of a 60/min bucket. Reading a truncated
#: 248-row answer as complete loses rows silently -- the one outcome the rule
#: exists to prevent -- and 248 has been observed at the cap.
COMPANY_NEWS_CAP_THRESHOLD: Final = 240

#: Prefix on a market-news ``vendor_id``. ``/news`` and ``/company-news``
#: number their rows from different sequences (~8.5M against ~142M on
#: 2026-09-24) that share the ``finnhub`` vendor key, and nothing promises
#: they never meet. A collision would be an idempotent-insert *skip* of a
#: different article -- silent -- so the spaces are kept apart by name.
MARKET_NEWS_ID_PREFIX: Final = "general:"

#: Rows on a full ``/news?category=general`` page. Recorded on 2026-09-24:
#: the cold-start page (no ``minId``) held exactly 100. A page this full
#: *after* a ``minId`` may have left rows between the cursor and its oldest
#: row unread, and the endpoint has no second page to ask for.
MARKET_NEWS_PAGE_SIZE: Final = 100


@dataclass(frozen=True, slots=True)
class CompanyNews:
    """One symbol's ``/company-news`` answer, after the cap rule ran.

    ``retried_today``: the ``from``/``to`` window came back at the cap, so
    ``to`` was re-requested alone and the two answers merged.
    ``overflow_date``: that day, alone, was *still* at or above
    :data:`COMPANY_NEWS_CAP_THRESHOLD` -- a *possible* overflow, since the
    threshold sits under the cap -- and was logged as
    ``finnhub_company_news_overflow`` with the symbol, date and row count.
    Finnhub's dates cannot be split finer than a day, so it is not retried.
    """

    symbol: str
    from_date: date
    to_date: date
    #: Newest first, then by ``vendor_id``; unique by ``vendor_id``.
    articles: tuple[NewsArticle, ...]
    retried_today: bool
    overflow_date: date | None
    #: Rows refused as malformed, each logged as ``finnhub_news_row_skipped``.
    skipped: int


@dataclass(frozen=True, slots=True)
class MarketNews:
    """One ``/news?category=general`` page and the cursor for the next."""

    #: Newest first, then by ``vendor_id``.
    articles: tuple[NewsArticle, ...]
    #: The next ``minId``: the largest raw id seen, or the one passed in when
    #: the page was empty. ``None`` only if both were.
    min_id: int | None
    skipped: int


class CalendarProviderError(RuntimeError):
    """A Finnhub calendar could not be read: transport, status, or body shape."""


class CalendarAccessDenied(CalendarProviderError):
    """401/403: the key was refused, or the calendar is not on this plan (Q15)."""


class ConsensusProviderError(RuntimeError):
    """``/stock/recommendation`` could not be read: transport, status, or body shape.

    S10 / Q12: **a failure is never recorded as a fetch**, so the job retries
    it on the next run. Never read as "no coverage".

    ``status`` is the HTTP code when a response carried one (set by
    :meth:`FinnhubProvider._refuse_status`), else ``None``: a transport
    failure or a 200 whose body did not parse. It is what the job logs, so
    a 401 (key) is told from a 403 (plan) and a 429 from a 5xx without
    logging the message, which quotes the body.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ConsensusAccessDenied(ConsensusProviderError):
    """401/403: the key was refused, or the endpoint is not on this plan.

    S9: logged by the job as ``consensus_refused`` with the status; the rows
    already stored stay.
    """


def _with_status(exc: Exception, status: int) -> Exception:
    """``exc``, carrying ``status`` when it is a consensus error.

    The calendar and news errors share :meth:`FinnhubProvider._refuse_status`
    but carry no status, so they pass through unchanged.
    """
    if isinstance(exc, ConsensusProviderError):
        exc.status = status
    return exc


#: The consensus endpoint, as recorded on 2026-09-24.
RECOMMENDATION_PATH: Final = "/stock/recommendation"

#: The class-share separator Finnhub accepts on :data:`RECOMMENDATION_PATH`.
#: The seed writes ``BRK.B`` (:func:`corollary.data.seeds.normalize_symbol`),
#: and U0 item 1 found the dot answered (2026-12-21: ``BRK.B`` and ``BRK-B``
#: returned the same rows, ``BRK/B`` none). Read by :func:`finnhub_symbol`
#: and nowhere else.
FINNHUB_CLASS_SHARE_SEPARATOR: str = "."

#: Owner, 2026-12-22. The only rows accepted that name a symbol other than
#: the one sent, keyed by this codebase's spelling (the seed's). U0 item 1
#: recorded Finnhub answering ``BRK.B`` with rows naming ``BRK.A`` and ``GOOG``
#: with rows naming ``GOOGL`` (the same counts as GOOGL's own answer): the
#: same company's other share class. Every other mismatch still fails the
#: whole symbol, ``TSM`` answered as ``2330.TW`` included, so a table, never
#: a rule that guesses. The periods are reported under the symbol asked for.
RECOMMENDATION_ECHO_ALIASES: Final[Mapping[str, str]] = MappingProxyType(
    {"BRK.B": "BRK.A", "GOOG": "GOOGL"}
)


def finnhub_symbol(symbol: str) -> str:
    """This codebase's spelling of ``symbol`` -> the one sent to Finnhub's consensus.

    The only rewrite is the class-share dot, to
    :data:`FINNHUB_CLASS_SHARE_SEPARATOR`.
    """
    return symbol.replace(".", FINNHUB_CLASS_SHARE_SEPARATOR)


def is_no_coverage(payload: Any) -> bool:
    """Whether a decoded 200 body is Finnhub's "no analyst coverage" answer.

    ``[]``, as U0 item 1 recorded for an unknown symbol (``ZZZZQ``) and a fund
    (``SPY``) on 2026-12-21. Any other shape that is not a list of periods is
    a :class:`ConsensusProviderError` -- a failure, retried on the next run
    (Q12) -- never a misread "no coverage", which is recorded as a fetch and
    so would not be re-asked until the next ET day.
    """
    return isinstance(payload, list) and not payload


@dataclass(frozen=True, slots=True)
class Recommendations:
    """One symbol's ``/stock/recommendation`` answer.

    ``symbol`` is the caller's spelling (the seed's), not the one sent.
    ``periods`` is newest first, one per month; it is empty exactly when
    ``outcome`` is :attr:`~corollary.data.consensus.ConsensusOutcome.NO_COVERAGE`.
    A period whose counts are all zero is still a period (S10).
    """

    symbol: str
    outcome: ConsensusOutcome
    periods: tuple[RecommendationPeriod, ...]

    def __post_init__(self) -> None:
        if (self.outcome is ConsensusOutcome.NO_COVERAGE) != (not self.periods):
            raise ValueError(
                f"{self.symbol}: outcome {self.outcome.value} with "
                f"{len(self.periods)} period(s)"
            )


class FinnhubCredentialsError(RuntimeError):
    """No Finnhub key in the environment.

    Parallel to ``alpaca.CredentialsError`` rather than shared with it: the
    two vendors have two keys and fail independently, and a caller that
    degrades one column on a missing Finnhub key must not swallow a missing
    Alpaca pair by accident.
    """


@dataclass(frozen=True, slots=True)
class FinnhubCredentials:
    """The API token.

    ``__repr__`` is overridden for the reason ``AlpacaCredentials``'s is. Rule
    6: *"No keys in code, in tests, in fixtures, or in log output."* A plain
    dataclass repr would put the token into any traceback holding a provider.
    """

    token: str

    def __repr__(self) -> str:
        return "FinnhubCredentials(token=<hidden>)"

    __str__ = __repr__

    def headers(self) -> dict[str, str]:
        return {FINNHUB_TOKEN_HEADER: self.token, "Accept": "application/json"}

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None
    ) -> "FinnhubCredentials":
        import os

        source: Mapping[str, str] = os.environ if env is None else env
        token = (source.get(FINNHUB_API_KEY_ENV) or "").strip()
        if not token:
            raise FinnhubCredentialsError(
                f"{FINNHUB_API_KEY_ENV} is not set in the environment. It is "
                "the market-cap column's only source; the name is already in "
                ".env.example and the value never appears in code, fixtures "
                "or logs."
            )
        return cls(token=token)


class FinnhubProvider(FundamentalsProvider):
    """Company reference data from Finnhub, with a per-host request budget.

    Construct with :meth:`from_env` in production. The explicit constructor
    exists so tests can inject an ``httpx.MockTransport`` client and therefore
    make **no live calls at all**.
    """

    def __init__(
        self,
        *,
        credentials: FinnhubCredentials,
        client: httpx.AsyncClient | None = None,
        limiter: HostRateLimiter | None = None,
        base_url: str = FINNHUB_BASE_URL,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._credentials = credentials
        self._client = client if client is not None else httpx.AsyncClient(timeout=15.0)
        self._owns_client = client is None
        self._limiter = limiter if limiter is not None else default_limiter()
        self._base_url = base_url.rstrip("/")
        # Read once per company_news response, to disbelieve a clock
        # correction that lands in the future. Injected so no test reads a
        # real clock.
        self._clock = clock

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None, **kwargs: Any
    ) -> "FinnhubProvider":
        """Build from the process environment."""
        return cls(credentials=FinnhubCredentials.from_env(env), **kwargs)

    @property
    def limiter(self) -> HostRateLimiter:
        """The budget this provider spends against. Shared by default."""
        return self._limiter

    async def aclose(self) -> None:
        """Close the transport, but only if we opened it."""
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "FinnhubProvider":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ---------------------------------------------------------------- HTTP

    def _scrub(self, text: str) -> str:
        """Third-party text, bounded and de-identified, for a message or a log.

        The token goes in as a literal because it is sent on every request:
        anything in front of the vendor that reflects a request header into
        an error page -- a WAF, a corporate proxy, a future error shape --
        writes the credential into text this module then quotes into an
        exception message, and from there into a log. Rule 6 covers log
        output.

        **Every quotation of text this process did not compose goes through
        here**, response bodies and exception messages alike. The exception
        reach is the exotic one -- an ``httpx``/``h11`` error that embeds a
        rejected header value, which is the token -- but it is one call, and
        closing the channel by construction is cheaper than re-arguing each
        new error shape's contents.
        """
        return vendor_detail(text, secrets=(self._credentials.token,))

    def _detail(self, response: httpx.Response) -> str:
        """This response's body, bounded and de-identified for a message."""
        return self._scrub(response.text)

    def _fault(self, symbol: str, exc: BaseException) -> MarketCap:
        """:func:`_log_internal_fault`, with this provider's scrub applied.

        Every residual catch reports through here rather than composing its
        own cause text. There are three of them and they were not equal: two
        passed the exception bare, so the function below re-derived
        ``str(exc)`` itself and the scrub was one arm wide. ``detail`` is a
        required argument there for that reason, and this is the only place
        in the module that holds the token, so a fourth catch either calls
        this or does not type-check.
        """
        return _log_internal_fault(
            symbol, exc, detail=self._scrub(f"unexpected {type(exc).__name__}: {exc}")
        )

    async def _send(
        self,
        path: str,
        params: Mapping[str, Any],
        *,
        error: type[Exception],
    ) -> httpx.Response:
        """One GET, metered against the ``finnhub.io`` bucket, any status.

        A transport failure raises ``error`` with a scrubbed message. Status
        handling is the caller's, because the market-cap path and the news
        path report failures as different types.
        """
        await self._limiter.acquire(FINNHUB_HOST)
        try:
            return await self._client.get(
                f"{self._base_url}{path}",
                params=clean_params(params),
                headers=self._credentials.headers(),
            )
        except httpx.HTTPError as exc:
            # Scrubbed for the reason a response body is: ``httpx`` builds
            # this message out of the request it could not send, so a header
            # it rejected can land inside it, and the message becomes one
            # symbol's ``note`` and a log line.
            raise error(f"GET {path} failed: {self._scrub(str(exc))}") from exc

    async def _get(self, path: str, params: Mapping[str, Any]) -> Any:
        """One GET, metered against the ``finnhub.io`` bucket.

        Raises :class:`FundamentalsError` on anything that is not a 2xx.
        Per-symbol callers catch it and turn it into an ``UNAVAILABLE``
        entry, so one failure never costs another symbol its answer.
        """
        response = await self._send(path, params, error=FundamentalsError)

        if response.status_code in (401, 403):
            raise FundamentalsError(
                f"GET {path} returned {response.status_code}: "
                f"{self._detail(response)}. The token was not accepted -- "
                f"check {FINNHUB_API_KEY_ENV}, not the code."
            )
        if response.status_code == 429:
            raise FundamentalsError(
                f"GET {path} returned 429 despite the local budget of "
                "60/min. The server window and the local bucket disagree -- "
                "another process may be sharing this key."
            )
        if response.status_code >= 400:
            raise FundamentalsError(
                f"GET {path} returned {response.status_code}: "
                f"{self._detail(response)}"
            )
        return _decode(response.text)

    def _refuse_status(
        self,
        path: str,
        response: httpx.Response,
        *,
        error: type[Exception],
        denied: type[Exception],
    ) -> None:
        """The one status rule for the calendar, news and consensus reads.

        401 and 403 raise ``denied``: on Finnhub a 403 is also the premium
        answer -- a JSON ``{"error": "You don't have access to this
        resource."}`` (step 0) -- so the message names both causes, and the
        caller can tell "not on this plan" from a transport failure. A 429 or
        any other 4xx/5xx raises ``error``. Bodies are scrubbed.

        The market-cap path keeps its own rule in :meth:`_get`: it reports
        every failure as one ``FundamentalsError``, and its wording blames the
        key alone.
        """
        if response.status_code in (401, 403):
            raise _with_status(
                denied(
                    f"GET {path} returned {response.status_code}: "
                    f"{self._detail(response)}. Either the key was refused -- check "
                    f"{FINNHUB_API_KEY_ENV} -- or the endpoint is not on this plan "
                    "(Finnhub answers a premium endpoint with a JSON 403)."
                ),
                response.status_code,
            )
        if response.status_code == 429:
            raise _with_status(
                error(
                    f"GET {path} returned 429 despite the local budget of 60/min. "
                    "Another process may be sharing this key."
                ),
                response.status_code,
            )
        if response.status_code >= 400:
            raise _with_status(
                error(
                    f"GET {path} returned {response.status_code}: "
                    f"{self._detail(response)}"
                ),
                response.status_code,
            )

    # ------------------------------------------------------------ the field

    async def market_caps(self, symbols: Sequence[str]) -> dict[str, MarketCap]:
        """Market capitalisation per symbol, in whole USD.

        One request per symbol -- ``/stock/profile2`` takes a single
        ``symbol`` and there is no batch form. They are issued concurrently
        and the shared rate limiter is what bounds them, so the wall time for
        the universe is one round trip rather than twenty-six.

        Every requested symbol appears in the result, including the ones that
        failed. Duplicates collapse to one request; blanks are dropped.
        """
        wanted = tuple(dict.fromkeys(s.strip() for s in symbols if s.strip()))
        if not wanted:
            return {}
        #: ``return_exceptions=True`` because the alternative discards
        #: twenty-five good answers to report one bad one: a bare ``gather``
        #: propagates the first exception and throws the rest of the results
        #: away. :meth:`_market_cap` already catches everything, so nothing
        #: should arrive here as an exception -- which is precisely why the
        #: day one does, it must not also cost the other symbols their
        #: figures.
        results = await asyncio.gather(
            *(self._market_cap(symbol) for symbol in wanted),
            return_exceptions=True,
        )
        return {
            symbol: (
                outcome
                if isinstance(outcome, MarketCap)
                else self._fault(symbol, outcome)
            )
            for symbol, outcome in zip(wanted, results)
        }

    async def _market_cap(self, symbol: str) -> MarketCap:
        """One symbol, with every failure turned into a stated absence."""
        try:
            payload = await self._get("/stock/profile2", {"symbol": symbol})
        except FundamentalsError as exc:
            return _log_unavailable(symbol, str(exc))
        except Exception as exc:  # noqa: BLE001 - one symbol must not sink 26
            # ``_log_internal_fault``, not ``_log_unavailable``, and the
            # sibling catch below already did this. Every *vendor* failure
            # from ``_get`` is a ``FundamentalsError`` or an
            # ``httpx.HTTPError`` it already translated, so what is left here
            # is dominated by faults in this repository: ``httpx`` raises a
            # bare ``RuntimeError`` if a lifecycle change closes the cached
            # provider's client while the app keeps serving, and
            # ``ratelimit`` raises ``ValueError`` on a misedited per-host
            # table. Reported as ``market_cap_unavailable`` those became 26
            # WARNINGs a poll, re-fired every ``MARKET_CAP_RETRY_TTL``, with
            # no traceback and the vendor named as the culprit.
            return self._fault(symbol, exc)
        if not isinstance(payload, Mapping):
            return _log_unavailable(
                symbol,
                f"/stock/profile2 answered with a {type(payload).__name__}, "
                "not an object",
            )
        try:
            return market_cap_from_profile(symbol, payload)
        except FundamentalsError as exc:
            return _log_unavailable(symbol, str(exc))
        except Exception as exc:  # noqa: BLE001 - see _log_internal_fault
            return self._fault(symbol, exc)

    # ------------------------------------------------------------ IPO date

    async def ipo_date(self, symbol: str) -> date | None:
        """The ``ipo`` field of ``/stock/profile2`` -- owner decision Q12.

        Asked only by the tradeability refresh, for a ticker whose history
        starts inside the ADV window, and at most once per ticker ever once
        a date comes back (the caller caches it). The same endpoint and the
        same shared ``finnhub.io`` bucket as :meth:`market_caps`; one request.

        Two outcomes that must never be confused:

        * ``None`` -- **the vendor answered, with no usable date**: no
          ``ipo`` field (a fund, an unknown symbol -- both recorded as
          ``{}``), an empty string, or anything that is not an ISO
          ``YYYY-MM-DD`` calendar date. Logged at WARNING with its rule.
        * :class:`FundamentalsError` -- **the vendor could not be asked**: a
          transport failure or timeout, any non-2xx (a 403 included), a body
          that does not decode, or one that is not a JSON object. Scrubbed
          like every other message from this module.

        Neither is ever read as an IPO. Raises ``ValueError`` for a blank
        symbol, before any request.
        """
        wanted = symbol.strip().upper()
        if not wanted:
            raise ValueError("an IPO date needs a symbol; got a blank one")
        payload = await self._get("/stock/profile2", {"symbol": wanted})
        if not isinstance(payload, Mapping):
            raise FundamentalsError(
                f"/stock/profile2 for {wanted} answered with a "
                f"{type(payload).__name__}, not an object"
            )
        return ipo_date_from_profile(wanted, payload)


    # ------------------------------------------------------------- calendars

    async def earnings_calendar(self, start: date, end: date) -> list[Any]:
        """``/calendar/earnings`` over ``[start, end]``: the vendor's rows, decoded exactly.

        Decision 7. Each row is ``{symbol, date, hour, year, quarter,
        epsEstimate, epsActual, revenueEstimate, revenueActual}``; ``hour`` is
        a session code, not a time. One request for the window, every symbol --
        and at most 1500 rows, the latest dates kept, with nothing in the
        response to say it was cut. Ask for one day at a time
        (``calendar_finnhub.read_earnings_by_day``).
        """
        return await self._get_calendar("/calendar/earnings", "earningsCalendar", start, end)

    async def ipo_calendar(self, start: date, end: date) -> list[Any]:
        """``/calendar/ipo`` over ``[start, end]``: the vendor's rows, decoded exactly.

        Q15. Each row is ``{date, exchange, name, numberOfShares, price,
        status, symbol, totalSharesValue}``; ``price`` is text
        (``"14.00-16.00"`` or ``"10.00"``) or null.
        """
        return await self._get_calendar("/calendar/ipo", "ipoCalendar", start, end)

    async def _get_calendar(self, path: str, key: str, start: date, end: date) -> list[Any]:
        """One calendar GET: the list under ``key``, or a :class:`CalendarProviderError`.

        A missing or null ``key`` is an error, not an empty calendar: every
        recorded response carries the key as a list, and reading any other
        shape as "nothing scheduled" would empty the panel silently. (An
        empty window has not been recorded; if Finnhub answers one with a
        null, this raises loudly and the rule is revisited with a recording.)
        """
        if end < start:
            raise ValueError(f"{path}: end {end.isoformat()} is before start {start.isoformat()}")
        response = await self._send(
            path, {"from": start.isoformat(), "to": end.isoformat()}, error=CalendarProviderError
        )
        self._refuse_status(
            path, response, error=CalendarProviderError, denied=CalendarAccessDenied
        )
        try:
            payload = decode_json(response.text)
        except WireFormatError as exc:
            raise CalendarProviderError(f"GET {path}: {self._scrub(str(exc))}") from exc
        if not isinstance(payload, Mapping):
            raise CalendarProviderError(
                f"GET {path} answered with a {type(payload).__name__}, not an object: "
                f"{self._detail(response)}"
            )
        rows = payload.get(key)
        if not isinstance(rows, list):
            raise CalendarProviderError(
                f"GET {path} carried no {key} list (got {type(rows).__name__}): "
                f"{self._detail(response)}"
            )
        return rows

    # ------------------------------------------------------------- consensus

    async def recommendations(self, symbol: str) -> Recommendations:
        """``/stock/recommendation`` for one symbol: every period it returns.

        Phase 3 step 9, U7 (S9, S10). One request on the shared ``finnhub.io``
        bucket. Three outcomes, never confused:

        * :class:`Recommendations` with ``OK`` -- the periods, newest first,
          all-zero ones included (the roll-up excludes those, not this).
        * :class:`Recommendations` with ``NO_COVERAGE`` and no periods -- the
          body :func:`is_no_coverage` accepts.
        * :class:`ConsensusAccessDenied` for a 401/403 (the JSON-403 premium
          refusal), or :class:`ConsensusProviderError` for anything else:
          transport, another status, a body that does not decode, or any row
          that is not the recorded shape. **The whole symbol fails** on one
          bad row; storing the rest would be a partial answer.

        Raises ``ValueError`` for a blank symbol, before any request.
        """
        wanted = symbol.strip().upper()
        if not wanted:
            raise ValueError("a recommendation needs a symbol; got a blank one")
        sent = finnhub_symbol(wanted)
        path = RECOMMENDATION_PATH
        response = await self._send(path, {"symbol": sent}, error=ConsensusProviderError)
        self._refuse_status(
            path, response, error=ConsensusProviderError, denied=ConsensusAccessDenied
        )
        try:
            payload = decode_json(response.text)
        except WireFormatError as exc:
            # decode_json raises it for every body it refuses: not JSON, an
            # integer past the digit limit, nesting past the recursion limit,
            # or an exponent past Decimal's range. Its message quotes no body.
            raise ConsensusProviderError(
                f"GET {path} for {sent}: {self._scrub(str(exc))}"
            ) from exc
        if is_no_coverage(payload):
            return Recommendations(symbol=wanted, outcome=ConsensusOutcome.NO_COVERAGE, periods=())
        if not isinstance(payload, list):
            raise ConsensusProviderError(
                f"GET {path} for {sent} answered with a {type(payload).__name__}, "
                f"not a list: {self._detail(response)}"
            )
        periods = [self._recommendation_period(row, wanted=wanted, sent=sent) for row in payload]
        seen: set[date] = set()
        for item in periods:
            if item.period in seen:
                raise ConsensusProviderError(
                    f"GET {path} for {sent} returned period "
                    f"{item.period.isoformat()} twice"
                )
            seen.add(item.period)
        periods.sort(key=lambda item: item.period, reverse=True)
        return Recommendations(symbol=wanted, outcome=ConsensusOutcome.OK, periods=tuple(periods))

    def _recommendation_period(self, row: Any, *, wanted: str, sent: str) -> RecommendationPeriod:
        """One recorded-shape row, or a :class:`ConsensusProviderError` naming the problem."""
        where = f"GET {RECOMMENDATION_PATH} for {sent}"
        if not isinstance(row, Mapping):
            raise ConsensusProviderError(f"{where}: a row is a {type(row).__name__}, not an object")
        echoed = row.get("symbol")
        alias = RECOMMENDATION_ECHO_ALIASES.get(wanted)
        if echoed != sent and (alias is None or echoed != alias):
            expected = sent if alias is None else f"{sent} or its alias {alias}"
            raise ConsensusProviderError(
                f"{where}: a row names symbol {self._scrub(repr(echoed))}, not {expected}"
            )
        raw_period = row.get("period")
        if not isinstance(raw_period, str) or _ISO_DATE.fullmatch(raw_period) is None:
            raise ConsensusProviderError(
                f"{where}: period {self._scrub(repr(raw_period))} is not a YYYY-MM-DD date"
            )
        try:
            month = date.fromisoformat(raw_period)
        except ValueError as exc:
            raise ConsensusProviderError(
                f"{where}: period {raw_period!r} is not a calendar date"
            ) from exc
        counts: dict[str, int] = {}
        for vendor_name, name in _RECOMMENDATION_COUNTS:
            value = row.get(vendor_name)
            # ``bool`` is an ``int``; a fractional count decodes as ``Decimal``.
            if type(value) is not int or value < 0:
                raise ConsensusProviderError(
                    f"{where} {raw_period}: {vendor_name} is "
                    f"{self._scrub(repr(value))}, not a non-negative integer"
                )
            counts[name] = value
        return RecommendationPeriod(symbol=wanted, period=month, **counts)

    # ----------------------------------------------------------------- news

    async def _get_news(self, path: str, params: Mapping[str, Any]) -> list[Any]:
        """One news GET: a JSON list, or a :class:`NewsProviderError`.

        401 and 403 are :class:`NewsAccessDenied`. On Finnhub a 403 is also
        the premium answer -- a JSON ``{"error": "You don't have access to
        this resource."}`` (step 0) -- so the message names both causes. Both
        news endpoints are free-tier today; a 403 here means that changed, or
        the key did.
        """
        response = await self._send(path, params, error=NewsProviderError)
        self._refuse_status(path, response, error=NewsProviderError, denied=NewsAccessDenied)
        try:
            payload = decode_json(response.text)
        except WireFormatError as exc:
            raise NewsProviderError(f"GET {path}: {self._scrub(str(exc))}") from exc
        if not isinstance(payload, list):
            raise NewsProviderError(
                f"GET {path} answered with a {type(payload).__name__}, not a "
                f"list: {self._detail(response)}"
            )
        return payload

    async def company_news(
        self, symbol: str, from_date: date, to_date: date
    ) -> CompanyNews:
        """One watch symbol's articles over ``from_date`` -> ``to_date``, inclusive.

        The dates are **UTC** days (see the module docstring). Every article
        is tagged with ``symbol`` itself -- decision 21: the tag of a
        ``finnhub_company`` row *"is the queried symbol, not the vendor's
        reading of the article"*.

        The cap rule, from decision 21: *"A response at the ~250-row cap is
        re-requested for today alone. If today alone is still at the cap, the
        overflow is lost for that symbol and day ... logged with the symbol
        and date rather than retried."* "Today" is ``to_date``. When the
        window is already one day there is nothing finer to ask for, so a
        capped answer is logged without a second request.

        Raises :class:`NewsProviderError` if a request fails -- including the
        today-alone re-request, rather than returning the capped window as if
        it were whole. ``ValueError`` for a blank symbol or a window that runs
        backwards, before any request is made.
        """
        wanted = symbol.strip().upper()
        if not wanted:
            raise ValueError("company_news needs a symbol")
        if from_date > to_date:
            raise ValueError(
                f"company_news window runs backwards: {from_date} > {to_date}"
            )

        rows = await self._company_rows(wanted, from_date, to_date)
        batches = [rows]
        retried = False
        overflow: date | None = None
        overflow_rows = 0
        if len(rows) >= COMPANY_NEWS_CAP_THRESHOLD:
            if from_date < to_date:
                retried = True
                today_rows = await self._company_rows(wanted, to_date, to_date)
                batches.append(today_rows)
                if len(today_rows) >= COMPANY_NEWS_CAP_THRESHOLD:
                    overflow, overflow_rows = to_date, len(today_rows)
            else:
                overflow, overflow_rows = to_date, len(rows)
        if overflow is not None:
            _log_company_overflow(wanted, overflow, retried, overflow_rows)

        # After the requests, so the time they took counts in the row's favour.
        now = self._clock()
        require_aware(now, "clock()")
        articles: dict[str, NewsArticle] = {}
        skipped = 0
        for batch in batches:
            for row in batch:
                article = _news_article(
                    row,
                    feed=NewsFeed.FINNHUB_COMPANY,
                    tickers=(wanted,),
                    id_prefix="",
                    scrub=self._scrub,
                )
                if article is None:
                    skipped += 1
                    continue
                article = self._disbelieve_future_correction(article, row, wanted, now)
                articles.setdefault(article.vendor_id, article)
        return CompanyNews(
            symbol=wanted,
            from_date=from_date,
            to_date=to_date,
            articles=_newest_first(articles.values()),
            retried_today=retried,
            overflow_date=overflow,
            skipped=skipped,
        )

    def _disbelieve_future_correction(
        self, article: NewsArticle, row: Any, symbol: str, now: datetime
    ) -> NewsArticle:
        """``article`` with its raw stamp back if the clock correction ran past now.

        :func:`correct_publisher_clock` assumes Finnhub still writes Benzinga's
        Eastern wall time as UTC. The day Finnhub fixes that upstream, every
        corrected stamp moves 4-5h into the future. A published story cannot
        postdate ``now`` by more than :data:`PUBLISHER_CLOCK_FUTURE_TOLERANCE`,
        so such a row keeps the raw stamp and is logged as
        ``finnhub_publisher_clock_future``.

        This only catches rows published within the last ~4h; older rows of a
        fixed feed still correct to a past instant and are shifted silently.
        The poll window always carries recent rows, so the warning is the
        signal to retire the correction, not a complete repair.

        ``row`` has already decoded, so its ``datetime`` is a positive int.
        """
        raw = datetime.fromtimestamp(row["datetime"], timezone.utc)
        corrected = article.published_at
        if corrected == raw or corrected <= now + PUBLISHER_CLOCK_FUTURE_TOLERANCE:
            return article
        vendor_id = self._scrub(article.vendor_id)
        logger.warning(
            "finnhub corrected stamp lands in the future (%s, id %s): %s > now %s; "
            "keeping the raw stamp %s",
            symbol,
            vendor_id,
            corrected.isoformat(),
            now.isoformat(),
            raw.isoformat(),
            extra={
                "event": "finnhub_publisher_clock_future",
                "rule": (
                    "a clock correction that lands past now plus the tolerance "
                    "is disbelieved: the row keeps its raw stamp"
                ),
                "feed": NewsFeed.FINNHUB_COMPANY.value,
                "symbol": symbol,
                "vendor_id": vendor_id,
                "publisher": article.publisher,
                "raw_published_at": raw.isoformat(),
                "corrected_published_at": corrected.isoformat(),
                "now": now.isoformat(),
                "tolerance_seconds": int(PUBLISHER_CLOCK_FUTURE_TOLERANCE.total_seconds()),
                "remedy": (
                    "Finnhub may have fixed its Benzinga clock upstream; re-measure "
                    "against Alpaca and retire correct_publisher_clock if so"
                ),
            },
        )
        return replace(article, published_at=raw)

    async def _company_rows(
        self, symbol: str, from_date: date, to_date: date
    ) -> list[Any]:
        return await self._get_news(
            "/company-news",
            {"symbol": symbol, "from": from_date, "to": to_date},
        )

    async def market_news(self, min_id: int | None) -> MarketNews:
        """One ``/news?category=general`` page, after ``min_id`` (exclusive).

        Tags come from ``related``, comma-separated and usually empty -- 0 of
        100 rows on the recorded page -- so most rows are ``MARKET`` items.
        Tags pass through untouched apart from case; dropping crypto and other
        non-equity tags is the ingest's job (decision 21).

        The returned ``min_id`` counts every row with an integer id, including
        a row that was then skipped as malformed: re-reading a row that can
        never be decoded would not make it decodable.

        A full page (:data:`MARKET_NEWS_PAGE_SIZE` rows) is logged as
        ``finnhub_market_news_full_page``: a **warning** after a ``min_id``,
        because rows between the cursor and the page's oldest row may never
        have been served; **info** on a cold start, whose page is always full
        and which has no cursor to have skipped past.
        """
        if min_id is not None and (
            isinstance(min_id, bool) or not isinstance(min_id, int) or min_id < 0
        ):
            raise ValueError(f"minId must be a non-negative int, got {min_id!r}")
        rows = await self._get_news("/news", {"category": "general", "minId": min_id})
        if len(rows) >= MARKET_NEWS_PAGE_SIZE:
            _log_market_full_page(len(rows), min_id)
        articles: dict[str, NewsArticle] = {}
        skipped = 0
        cursor = min_id
        for row in rows:
            related: Any = None
            if isinstance(row, Mapping):
                raw_id = row.get("id")
                if isinstance(raw_id, int) and not isinstance(raw_id, bool):
                    cursor = raw_id if cursor is None else max(cursor, raw_id)
                related = row.get("related")
            tickers = tuple(related.split(",")) if isinstance(related, str) else ()
            article = _news_article(
                row,
                feed=NewsFeed.FINNHUB_MARKET,
                tickers=tickers,
                id_prefix=MARKET_NEWS_ID_PREFIX,
                scrub=self._scrub,
            )
            if article is None:
                skipped += 1
                continue
            articles.setdefault(article.vendor_id, article)
        return MarketNews(
            articles=_newest_first(articles.values()),
            min_id=cursor,
            skipped=skipped,
        )


#: The recorded count fields, and :class:`RecommendationPeriod`'s names for them.
_RECOMMENDATION_COUNTS: Final = (
    ("strongBuy", "strong_buy"),
    ("buy", "buy"),
    ("hold", "hold"),
    ("sell", "sell"),
    ("strongSell", "strong_sell"),
)

#: ``period`` as recorded: ``"2026-09-01"``. Strict, because
#: ``date.fromisoformat`` also accepts ``"20260901"`` and week dates.
_ISO_DATE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")


def _newest_first(articles: Iterable[NewsArticle]) -> tuple[NewsArticle, ...]:
    """Newest first, ties by ``vendor_id``: the same body, the same order."""
    return tuple(sorted(articles, key=lambda a: (-a.published_at.timestamp(), a.vendor_id)))


#: The one ``source`` value whose ``datetime`` Finnhub gets wrong. Exact
#: match: case variants were never observed, so they are not guessed at.
_EASTERN_CLOCK_PUBLISHER: Final = "Benzinga"

#: How far past ``now`` a corrected stamp may land before it is disbelieved.
#: A published story cannot be from the future; a few minutes covers clock
#: drift between Finnhub, Benzinga and this machine. Past it, the correction
#: is what is wrong -- the signature of Finnhub having fixed the bug upstream.
PUBLISHER_CLOCK_FUTURE_TOLERANCE: Final = timedelta(minutes=5)


def correct_publisher_clock(published_at: datetime, publisher: str | None) -> datetime:
    """Undo Finnhub's clock error for a publisher it stamps in Eastern wall time.

    ``published_at`` is the instant Finnhub's epoch decodes to. It must be
    aware -- a naive value raises ``ValueError``, since there is no instant to
    correct -- and any zone is accepted: it is normalised to UTC before its
    wall-clock fields are read, and the result is always aware UTC.
    Measured 2026-09-25 -> 2026-10-09: of 1398 true twins of an Alpaca story
    (Alpaca's feed is Benzinga's own), 1390 Finnhub rows with ``source``
    exactly ``"Benzinga"`` sat exactly 240 minutes early, the other 8 were
    templated repeats also -240 modulo whole days, and ``"Yahoo"`` rows
    matched Alpaca and Massive at 0, except Motley Fool stories (see below).
    An ET hour-of-day histogram put the skew
    on Finnhub's side. So Finnhub writes Benzinga's ``America/New_York`` wall
    time as if it were UTC, and the fix reads those wall-clock fields back as
    Eastern local time. Every other publisher, ``None`` included, is returned
    as the same instant, in UTC.

    **Measured on ``/company-news`` only.** :func:`_news_article` applies this
    to the ``finnhub_company`` feed and deliberately not to ``finnhub_market``
    (``/news?category=general``), where no twin was measured: a correctly
    stamped Benzinga row there would be pushed hours into the future. Extend
    it to the general feed only once that feed has been measured too.

    The EDT offset (-240) is measured. The EST offset (-300) is *predicted* by
    the same reading and unverified until November's data exists. At the DST
    edges the reading uses ``fold=0``: the repeated fall-back hour resolves to
    its first, EDT occurrence (2026-11-01 01:59 -> 05:59Z, then 02:00 ->
    07:00Z), so a story really published in the *second* 01:xx hour comes out
    one hour early -- unavoidable, because the stamp Finnhub writes for the
    two hours is identical. A spring-forward gap time (which never happens in
    New York) takes the pre-transition EST offset, landing an hour later on
    the wall clock -- deterministic, and no measured story sat there.

    There is no data migration: rows already stored keep the old stamp and
    age out under retention. A correction that lands in the future is caught
    one level up, in :meth:`FinnhubProvider.company_news`, which has a clock.

    **Not corrected here: Motley Fool via Yahoo.** Those rows arrive 20
    minutes after the time fool.com states (575 measured twins, exactly
    +1200 s). Finnhub labels them ``"Yahoo"``, the same as its Zacks and
    GlobeNewswire copies, which are stamped correctly. No field in the row
    tells them apart, so a correction keyed on ``source`` would mis-stamp
    the correct rows. The lag is absorbed in the ingest's headline match
    instead: ``corollary.data.news.ingest.SYNDICATION_SKEWS``.
    """
    require_aware(published_at, "published_at")
    as_utc = published_at.astimezone(timezone.utc)
    if publisher != _EASTERN_CLOCK_PUBLISHER:
        return as_utc
    wall = as_utc.replace(tzinfo=None, fold=0)
    return wall.replace(tzinfo=NYSE_TZ).astimezone(timezone.utc)


def _news_article(
    row: Any,
    *,
    feed: NewsFeed,
    tickers: tuple[str, ...],
    id_prefix: str,
    scrub: Callable[[str], str],
) -> NewsArticle | None:
    """One Finnhub news row as a :class:`NewsArticle`, or ``None`` if malformed.

    A malformed row is logged and skipped, so one bad row never costs the
    batch and a row the pipeline never saw still says why. The log quotes
    vendor text -- the row's id, and a bad value inside the cause -- so both
    go through ``scrub``, the provider's redactor: bounded, token blanked.
    """
    raw_id = row.get("id") if isinstance(row, Mapping) else None
    try:
        if not isinstance(row, Mapping):
            raise ValueError(f"row is a {type(row).__name__}, not an object")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            raise ValueError(f"id is {raw_id!r}, not an integer")
        stamp = row.get("datetime")
        if isinstance(stamp, bool) or not isinstance(stamp, int) or stamp <= 0:
            raise ValueError(f"datetime is {stamp!r}, not a positive epoch second")
        headline = row.get("headline")
        url = row.get("url")
        if not isinstance(headline, str):
            raise ValueError(f"headline is a {type(headline).__name__}, not a string")
        if not isinstance(url, str):
            raise ValueError(f"url is a {type(url).__name__}, not a string")
        summary = _optional_text(row, "summary")
        source = _optional_text(row, "source")
        published_at = datetime.fromtimestamp(stamp, timezone.utc)
        if feed is NewsFeed.FINNHUB_COMPANY:
            # Only where the skew was measured; see correct_publisher_clock.
            published_at = correct_publisher_clock(published_at, source)
        return NewsArticle(
            vendor="finnhub",
            vendor_id=f"{id_prefix}{raw_id}",
            feed=feed,
            url=url,
            headline=headline,
            summary=summary,
            publisher=source,
            published_at=published_at,
            tickers=tickers,
        )
    except (ValueError, OverflowError, OSError) as exc:
        quoted_id = scrub(repr(raw_id))
        cause = scrub(str(exc))
        logger.warning(
            "finnhub news row skipped (%s, id %s): %s",
            feed.value,
            quoted_id,
            cause,
            extra={
                "event": "finnhub_news_row_skipped",
                "rule": (
                    "a news row that cannot be read is skipped and logged, "
                    "never stored half-read"
                ),
                "feed": feed.value,
                "vendor_id": quoted_id,
                "cause": cause,
                "vendor": FINNHUB_HOST,
            },
        )
        return None


def _optional_text(row: Mapping[str, Any], name: str) -> str | None:
    value = row.get(name)
    if value is None or isinstance(value, str):
        return value
    raise ValueError(f"{name} is a {type(value).__name__}, not a string")


def _log_company_overflow(symbol: str, day: date, retried: bool, rows: int) -> None:
    """Decision 21's overflow: logged with the symbol and date, not retried.

    Worded as *possible*, with the row count: the threshold sits under the
    cap on purpose (see :data:`COMPANY_NEWS_CAP_THRESHOLD`), so 240-249 rows
    may be a whole day, while 250 is certainly truncated. The count is what
    lets a reader tell the two apart.
    """
    logger.warning(
        "finnhub company news for %s on %s returned %d rows, at or above the "
        "%d-row threshold under the ~%d-row cap; a possible overflow for that "
        "day, not retried",
        symbol,
        day.isoformat(),
        rows,
        COMPANY_NEWS_CAP_THRESHOLD,
        COMPANY_NEWS_CAP,
        extra={
            "event": "finnhub_company_news_overflow",
            "rule": (
                "a response at the ~250-row cap is re-requested for today "
                "alone; if today alone is still at the cap the overflow is "
                "lost for that symbol and day, logged rather than retried"
            ),
            "symbol": symbol,
            "date": day.isoformat(),
            "rows": rows,
            "retried_today_alone": retried,
            "threshold": COMPANY_NEWS_CAP_THRESHOLD,
            "vendor": FINNHUB_HOST,
        },
    )


def _log_market_full_page(rows: int, min_id: int | None) -> None:
    """A full general-news page: a possible gap after a cursor, expected without one."""
    if min_id is None:
        level = logging.INFO
        message = (
            "finnhub market news cold start returned a full page of %d rows; "
            "expected with no minId"
        )
    else:
        level = logging.WARNING
        message = (
            "finnhub market news returned a full page of %d rows after minId "
            "%s; rows between the cursor and the page's oldest row may be lost"
        )
    logger.log(
        level,
        message,
        rows,
        *(() if min_id is None else (min_id,)),
        extra={
            "event": "finnhub_market_news_full_page",
            "rule": (
                "a full /news page after a minId may have skipped rows the "
                "endpoint has no second page for; logged, never silent"
            ),
            "rows": rows,
            "min_id": min_id,
            "page_size": MARKET_NEWS_PAGE_SIZE,
            "vendor": FINNHUB_HOST,
        },
    )


def market_cap_from_profile(symbol: str, payload: Mapping[str, Any]) -> MarketCap:
    """Read one ``/stock/profile2`` body into a :class:`MarketCap`.

    Module-level and public so the unit conversion can be tested against a
    recorded body without a transport, which is where a factor-of-a-million
    error would be caught.

    Raises :class:`FundamentalsError` for a body that cannot be read as a USD
    figure; the caller turns that into an ``UNAVAILABLE`` entry. A body that
    simply has no market cap is **not** an error -- it is the fund answer.
    """
    raw = payload.get("marketCapitalization")
    if raw is None:
        return _log_not_filed(
            symbol,
            "/stock/profile2 carries no marketCapitalization. A fund files no "
            "share count, and a symbol the vendor does not cover answers the "
            "same way -- both recorded as an empty object, HTTP 200",
        )

    # Before the number, because a number in the wrong currency is worse than
    # no number: it renders, it sorts, and it is wrong by an FX rate.
    #
    # An **absent** currency is read as USD, and that premise is stated rather
    # than demonstrated: all three recorded bodies that carry a market cap
    # carry a currency beside it, and the one body with no `currency` field --
    # the unknown symbol -- has no `marketCapitalization` either and returns
    # above. So "a figure with no currency" is unconstructable from anything
    # observed. The fallback is the safe direction anyway for the universe as
    # it stands, which is US listings only; the day a foreign listing appears
    # with a bare figure, this is the line that decided to trust it.
    currency = str(payload.get("currency") or "").strip().upper()
    if currency and currency != _USD:
        raise FundamentalsError(
            f"marketCapitalization is reported in {currency}, not {_USD}. "
            "This column is dollars and there is no FX rate in this process, "
            "so the figure is withheld rather than relabelled."
        )

    millions = _as_decimal(_vendor_number("marketCapitalization", raw))
    if millions is not None and not millions.is_finite():
        # ``Decimal("NaN")`` and ``Decimal("Infinity")`` both construct
        # happily out of a quoted vendor value, and the comparison below
        # would then raise ``InvalidOperation`` rather than answering.
        raise FundamentalsError(
            f"marketCapitalization is {millions}, which is not a finite number"
        )
    if millions is None or millions <= 0:
        # Zero is the vendor's other way of saying nothing. Serving it would
        # put a live company at the bottom of a dollar column and claim it is
        # worth nothing -- the fund error, one row lower down.
        return _log_not_filed(
            symbol, f"marketCapitalization is {millions}, which is not a value"
        )
    try:
        # Exact: ``MILLION`` is a ``Decimal``, so the product carries every
        # digit the vendor sent. ``MarketCap.reported`` then rounds it to
        # whole dollars -- Finnhub computes this in a double and emits up to
        # seventeen significant digits, which the API boundary's
        # ``money_serialization_lossy`` alarm would fire on every single
        # response. The rounding lives on the constructor rather than here so
        # a second fundamentals vendor cannot reintroduce the problem by
        # forgetting; see that docstring for why it is the right answer
        # semantically and not a way around the check.
        return MarketCap.reported(symbol, millions * MILLION)
    except ArithmeticError as exc:
        # A finite but absurd exponent -- ``1E+999999999`` is a legal JSON
        # number and a legal ``Decimal`` -- overflows the multiply or the
        # rounding to whole dollars. Both are trapped by the default context
        # and both are ``ArithmeticError``; neither is worth a 500 on a table
        # of prices.
        raise FundamentalsError(
            f"marketCapitalization {millions} million does not scale to a "
            f"whole-dollar figure: {type(exc).__name__}"
        ) from exc


def _vendor_number(field: str, raw: object) -> Any:
    """``raw`` if it is a shape a JSON number arrives in, refused otherwise.

    The guard that keeps a vendor type change out of
    :func:`corollary.wire.as_decimal`, and it runs *before* that function
    rather than catching after it, because the two failures it separates are
    not the same event and must not share a catch site:

    * **The vendor sent something that is not a number.** ``true``,
      ``[1, 2]``, ``{"value": 1}``, ``NaN``, ``Infinity``. Untrusted input in
      exactly the shape the decoder exists to reject. It becomes a
      :class:`FundamentalsError` naming the type, which the caller records as
      one symbol's ``UNAVAILABLE`` -- not a 500 on a table of prices.
    * **Our decoder was bypassed.** A *finite* ``float`` is unreachable
      through :func:`corollary.wire.decode_json`, which parses every JSON
      number with ``parse_float=Decimal``; getting one here means somebody
      called ``json.loads`` directly and put an IEEE double on the money
      path. That is a programming error, ``as_decimal`` raises ``TypeError``
      for it, :func:`corollary.wire.translating` deliberately does not
      translate it, and this function deliberately does not intercept it.

    ``NaN`` and ``Infinity`` are the line between the two, and they are why
    "a float means our bug" is not quite the whole rule: ``json.loads``
    accepts both as an extension, ``parse_float`` does not intercept either,
    so a non-finite float *can* come off the wire. Non-finite is the vendor;
    finite is us.
    """
    if isinstance(raw, bool):
        # Before the ``int`` branch: ``bool`` is a subclass of ``int``.
        raise FundamentalsError(
            f"{field} is a bool ({raw!r}), not a number. The vendor changed a "
            "field's type, or something in front of it rewrote the body."
        )
    if isinstance(raw, float):
        if math.isfinite(raw):
            return raw  # the tripwire's case; as_decimal raises TypeError
        raise FundamentalsError(
            f"{field} is {raw!r}. JSON has no such literal in the standard, "
            "and no arithmetic here can use it."
        )
    if isinstance(raw, (Decimal, int, str)):
        return raw
    raise FundamentalsError(
        f"{field} is a {type(raw).__name__}, not a number. The vendor changed "
        "a field's type, or something in front of it rewrote the body."
    )


#: The one shape an ``ipo`` value is read in: ``YYYY-MM-DD``, as recorded
#: (``"1980-12-12"`` for AAPL). Checked before ``date.fromisoformat``, which
#: since Python 3.11 also accepts ``19801212`` and ISO week dates -- shapes the
#: vendor has never been seen to send, so one arriving is a change to report,
#: not a date to trust.
_IPO_DATE_RE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # ASCII only: \d matches any Unicode digit


def ipo_date_from_profile(symbol: str, payload: Mapping[str, Any]) -> date | None:
    """Read one ``/stock/profile2`` body's ``ipo`` field -- or ``None``, logged.

    ``None`` for a missing field, a non-string, an empty string, or text that
    is not a real ``YYYY-MM-DD`` calendar date (``2026-02-30`` is refused).
    Each is logged at WARNING with the rule, because the refresh fails that
    ticker closed on it. Never raises for a body that merely lacks a date:
    that is the vendor's answer, not a fault.
    """
    cause = _ipo_problem(payload)
    if cause is not None:
        _log_no_ipo_date(symbol, cause)
        return None
    return date.fromisoformat(str(payload["ipo"]).strip())


def _ipo_problem(payload: Mapping[str, Any]) -> str | None:
    """Why ``payload`` has no usable ``ipo`` date, or ``None`` when it has one."""
    if "ipo" not in payload:
        return "/stock/profile2 carries no ipo field"
    raw = payload["ipo"]
    if not isinstance(raw, str):
        return f"/stock/profile2's ipo is a {type(raw).__name__}, not a date string"
    text = raw.strip()
    if not text:
        return "/stock/profile2's ipo is empty"
    if not _IPO_DATE_RE.fullmatch(text):
        # Not quoted: it is vendor text that failed the only shape this module
        # trusts, so it is described rather than echoed into a log.
        return f"/stock/profile2's ipo is not YYYY-MM-DD ({len(text)} characters)"
    try:
        date.fromisoformat(text)
    except ValueError:
        # ASCII digits and dashes only (the regex above), so quoting it cannot
        # carry anything else.
        return f"/stock/profile2's ipo {text!r} is not a calendar date"
    return None


def _log_no_ipo_date(symbol: str, cause: str) -> None:
    """Rule 8 for Q12: the vendor answered without a usable IPO date."""
    logger.warning(
        "no usable IPO date for %s: %s",
        symbol,
        cause,
        extra={
            "event": "ipo_date_unavailable",
            "rule": (
                "owner decision Q12: a partial ADV window is a recent listing "
                "only on a real IPO date; an IPO is never assumed, so this "
                "ticker fails closed this session and is asked again next session"
            ),
            "symbol": symbol,
            "cause": cause,
            "vendor": FINNHUB_HOST,
        },
    )


def _log_unavailable(symbol: str, cause: str) -> MarketCap:
    """Record a failure as a failure. Rule 8: the rule, the inputs, the time.

    The warning level is the point. A fund with no market cap is not logged
    at this level at all, so a log reader can tell "nobody could ask" from
    "there is nothing to ask for" -- the distinction the wire's single
    ``null`` cannot carry.
    """
    logger.warning(
        "market cap unavailable for %s: %s",
        symbol,
        cause,
        extra={
            "event": "market_cap_unavailable",
            "rule": (
                "a market cap that could not be fetched is served as null and "
                "logged as a failure; a symbol that genuinely has none is "
                "served as the same null and is not"
            ),
            "symbol": symbol,
            "cause": cause,
            "vendor": FINNHUB_HOST,
        },
    )
    return MarketCap.unavailable(symbol, cause)


def _log_not_filed(symbol: str, note: str) -> MarketCap:
    """A legitimate absence. Debug, because it is not a fault."""
    logger.debug(
        "no market cap filed for %s: %s",
        symbol,
        note,
        extra={
            "event": "market_cap_not_filed",
            "symbol": symbol,
            "cause": note,
            "vendor": FINNHUB_HOST,
        },
    )
    return MarketCap.not_filed(symbol, note)


def _log_internal_fault(
    symbol: str, exc: BaseException, *, detail: str
) -> MarketCap:
    """A fault that is *ours*, recorded as ours, without taking prices down.

    The residual catch, and the two halves of its job pull in opposite
    directions. A display-only column may never 500 a table of prices, so
    this degrades rather than propagates. But the thing most likely to arrive
    here is ``as_decimal``'s ``TypeError`` tripwire -- "a float reached the
    Decimal boundary" -- and that tripwire is what protects *money is*
    ``Decimal``, *never* ``float`` at the vendor boundary. Swallowing it
    silently would destroy it.

    So the two stay distinguishable, at two levels and under two event names:
    a vendor's bad shape is ``market_cap_unavailable`` at WARNING with a
    stated cause, and this is ``market_cap_internal_fault`` at ERROR with the
    traceback attached and the word *bug* in the message. The loudness moved
    from the HTTP status into the log, which is the only place it can live
    once "a display column cannot fail the table" is an invariant.

    Nothing *should* reach here: every vendor shape is refused as a
    :class:`FundamentalsError` upstream, and every transport failure as an
    ``httpx.HTTPError`` translated into one. If something does, the line to
    read is the one in the traceback, not this one.

    ``detail`` is the cause text, and it is **required** rather than
    defaulting to ``str(exc)``: an exception's message is third-party text
    like any other, and rule 6 makes no exception for the path that reports
    a bug. The default was the hole -- two of the three residual catches took
    it, so the scrub covered the arm somebody remembered and no other. Every
    caller now goes through :meth:`FinnhubProvider._fault`, which holds the
    token and composes this. One honest
    residual: a formatter rendering ``exc_info`` re-derives the exception's
    own ``str``, which no call here can rewrite, so the scrub covers the
    fields this module composes and not the traceback. Withholding the
    traceback conditionally would take it away from exactly the faults that
    are hardest to diagnose, which is the worse trade.
    """
    cause = detail
    logger.error(
        "market cap for %s hit a fault in our own code: %s",
        symbol,
        cause,
        exc_info=exc if isinstance(exc, Exception) else None,
        extra={
            "event": "market_cap_internal_fault",
            "rule": (
                "a display-only column never fails the price table, so an "
                "unexpected exception degrades one cell -- but it is a bug, "
                "not a vendor outage, and is recorded at error level with "
                "its traceback so the two are never read as the same event"
            ),
            "symbol": symbol,
            "cause": cause,
            "vendor": FINNHUB_HOST,
        },
    )
    # The note carries the type and not the text: it is served to a caller
    # and stored in a cache, where "internal fault: RuntimeError" is the
    # whole of what a reader can act on. The text is in the log.
    return MarketCap.unavailable(symbol, f"internal fault: {type(exc).__name__}")
