"""The API contract: every response shape the step-7 routes serve.

This module is the Python half of a contract whose other half is
``web/src/lib/types.ts``. The two are checked against each other by
``tests/api/test_schema_contract.py``, which parses the TypeScript and
compares field names -- because the failure mode otherwise is a renamed field
that typechecks on both sides and renders an empty column.

Models for routes this dispatch does not implement are here anyway. The
account, positions, activity, markets and settings routes are separate
dispatches; the *contract* is one document, and splitting it across five
files is how two routes end up disagreeing about what a ``Position`` is.

Three conventions, all of which are load-bearing
------------------------------------------------

**The wire is camelCase, generated rather than hand-written.**
:class:`ApiModel` sets ``alias_generator=to_camel``, so ``pnl_pct`` goes out
as ``pnlPct`` with nothing to keep in sync. There is exactly **one**
hand-written alias in this file -- :attr:`AccountSnapshot.volume24h` -- and it
is there because ``to_camel`` provably cannot produce the name the frontend
uses. It carries a comment saying so.

**Money is :data:`JsonMoney`, and that is the only float in the codebase.**
See its docstring.

**A date-only value is :data:`CalendarDate`, never a datetime.** An option
expiry is a property of a day, and the frontend parses these as UTC midnight
on purpose: ``formatExpiry`` documents that rendering a bare ``YYYY-MM-DD``
in Eastern shows the *previous* day, because ET is behind UTC. Sending an
instant where a date belongs re-opens that off-by-one on the server side,
where nothing on the page can see it.

What is deliberately absent
---------------------------

Corollary's own five ``Position`` fields have no Alpaca source in Phase 2 and
are typed to say so rather than filled in: ``strategyId``, ``managedExit`` and
``attachedExit`` are ``None`` because nothing Corollary opened exists yet, and
every position is legitimately detached. ``openedByStrategyId`` is typed
non-nullable in ``types.ts`` and has no source either; it is ``str | None``
here, and that mismatch is real rather than an oversight -- see the field.
"""

import logging
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Final, Generic, Literal, TypeAlias, TypeVar

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

from corollary.data.calendar_event import TITLE_MAX

#: A calendar date written as one: four-digit year, two-digit month and day.
#: ASCII digits only: ``\d`` would also match other scripts' digits.
_ISO_DATE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
#: An ISO 8601 instant written out: a ``YYYY-MM-DD`` date, ``T``, ``HH:MM``
#: with optional seconds and fraction, and a ``Z`` or ``+HH:MM`` offset. What
#: a manual entry's ``at`` must match *before* Pydantic parses it -- its lax
#: mode would otherwise read ``"1792155600"`` as a Unix timestamp.
_ISO_INSTANT: Final = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?"
    r"(Z|[+-][0-9]{2}:[0-9]{2})"
)

__all__ = [
    "AccountMode",
    "AccountResponse",
    "AccountSnapshot",
    "ActivityAction",
    "ActivityItem",
    "ActivityStatus",
    "ActivityStats",
    "AnalyticsSource",
    "RateProvenance",
    "ApiErrorBody",
    "ApiErrorResponse",
    "ApiKeyPresence",
    "ApiModel",
    "AttachedExit",
    "AuditCategory",
    "AuditLogEntry",
    "CalendarDate",
    "CashSessionConfirm",
    "CashSessionState",
    "CalendarDay",
    "CalendarEventItem",
    "CalendarEventKind",
    "CalendarJobName",
    "CalendarJobNotice",
    "CalendarJobState",
    "CalendarNotices",
    "CalendarRange",
    "CalendarSeedGapKind",
    "CalendarSeedGapNotice",
    "CalendarValueState",
    "DecimalString",
    "ManualCalendarEventRequest",
    "ChainSpec",
    "Composite",
    "CompositeComponent",
    "CompositeExclusion",
    "CompositeOrientation",
    "CompositePrevious",
    "CompositeSummary",
    "CompositeUnavailableCode",
    "ConsensusExcludedReason",
    "ConsensusLeader",
    "ConsensusSector",
    "ConsensusSeed",
    "MarketPulse",
    "PulseTopSector",
    "PulseUnavailable",
    "PulseVix",
    "DataFeed",
    "DataSourceStatus",
    "Direction",
    "EngineStateResponse",
    "EquityCurvePoint",
    "ExitHolder",
    "FeedKey",
    "HaltRequest",
    "IntradayPoint",
    "JsonMoney",
    "LedgerRefusal",
    "LedgerRefusalGroup",
    "LedgerRefusals",
    "ManagedExit",
    "ManualWatch",
    "MarginClassName",
    "MarginSummary",
    "NewsFeed",
    "NewsItem",
    "NewsLookback",
    "NewsScope",
    "NewsSentiment",
    "NewsSentimentTier",
    "NewsSort",
    "NotificationEvent",
    "NotificationItem",
    "NotificationRoute",
    "NotificationSeverity",
    "OptionContract",
    "OptionRight",
    "OrderSide",
    "Page",
    "PortfolioHistoryResponse",
    "Position",
    "PositionLeg",
    "PricePoint",
    "RejectionSource",
    "RiskLimit",
    "RiskLimitKey",
    "SectorConsensus",
    "SessionState",
    "SocialAttention",
    "SocialBaseline",
    "SocialIncompleteReason",
    "SocialOvernight",
    "SocialReason",
    "SocialRow",
    "SocialToday",
    "SocialWindow",
    "SocialWindowStatus",
    "SocialWindowUnit",
    "StockQuote",
    "TimeInForce",
    "Trend",
    "UnderlyingQuote",
    "WatchList",
    "WorkingOrder",
    "WorkingOrderType",
    "WsClientFrame",
    "WsErrorFrame",
    "WsMarketsVisibleRequest",
    "WsQuote",
    "WsQuoteFrame",
    "WsServerFrame",
    "WsSubscribeRequest",
    "WsTradeUpdate",
    "WsTradeUpdateFrame",
    "AuditRunStatus",
    "AuditRunSummary",
    "AuditRunTrigger",
    "SentimentAccuracyBasis",
    "SentimentAuditStarted",
    "SentimentAuditStatus",
    "SentimentCounts",
    "SentimentEligibility",
    "SentimentEligibilityKind",
    "SentimentSourceAudit",
    "SentimentWindow",
    "SentimentWindowAccuracy",
    "SentimentWindowProgress",
    "VoidedAuditRun",
]

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Money at the display boundary
# --------------------------------------------------------------------------


def _money_to_json(value: Decimal) -> float:
    """Render an exact decimal as a JSON number, and say so if it cannot.

    The check is not ceremony. ``float`` carries 15--17 significant digits and
    every figure this app serves is far inside that -- the largest on this
    account is ``99728.08``, eight digits with the point -- so a lossy
    conversion here means something upstream is not a money figure at all. It
    logs rather than raising: rule 8's standard is that a refusal leaves a
    record, and a response that dies in its serializer leaves the page blank
    with no more information than a wrong last digit would.
    """
    as_float = float(value)
    if Decimal(repr(as_float)) != value:
        logger.warning(
            "money lost precision at the API boundary: %s serialized as %r",
            value,
            as_float,
            extra={
                "event": "money_serialization_lossy",
                "rule": "a JSON number must round-trip the Decimal it came from",
                "value": str(value),
                "serialized": as_float,
                "at": datetime.now(timezone.utc).isoformat(),
            },
        )
    return as_float


JsonMoney: TypeAlias = Annotated[
    Decimal,
    PlainSerializer(_money_to_json, return_type=float, when_used="json"),
]
"""An exact ``Decimal`` that serializes as a JSON **number**.

Sanctioned by the Phase 2 design spec, *Three rule reinterpretations,
approved* -> *``Decimal`` serializes as a JSON number*:

    Money is ``Decimal`` everywhere it is *computed* -- Alpaca's strings parse
    straight to ``Decimal`` on ingest, money DB columns are ``Money``, the
    matcher and engine are ``Decimal`` throughout. **The API boundary is a
    display boundary and serializes to a JSON number.**

**This is the single sanctioned float in the codebase, and it exists only
inside serialization.** CLAUDE.md's rule is otherwise absolute: money is
``Decimal``, never ``float``, and SQLite money columns are
``corollary.db.types.Money`` precisely so that no IEEE double touches the
path. Nothing reads this float back. There is no deserializer here, no
request model takes one, and no arithmetic anywhere in ``corollary/`` may
consume one -- the value is produced at the last possible moment, handed to
``json``, and forgotten.

The constraint the spec attaches, restated because it is the half people
drop: **client-side money arithmetic is display-only.** ``account.ts`` sums
position value and equity in the browser; the server computes both
authoritatively and the client's version is the live estimate between
refreshes.

``when_used="json"`` is deliberate. ``model_dump()`` in Python mode still
yields the ``Decimal``, so a test, a log line or any server-side consumer
reading a response model gets the exact value; only the bytes on the wire are
a number.
"""

CalendarDate: TypeAlias = date
"""A day, not an instant -- an option expiry, a bar's session, a settle date.

Aliased rather than written as ``date`` so that a field can be *named* ``date``
without shadowing the type in the class body, and so the intent survives a
skim. The frontend parses every one of these as UTC midnight; see the module
docstring.
"""


# --------------------------------------------------------------------------
# The base model
# --------------------------------------------------------------------------


class ApiModel(BaseModel):
    """camelCase on the wire, snake_case in Python, nothing hand-maintained.

    ``populate_by_name`` keeps construction in Python spelling, which is what
    every route does. ``serialize_by_alias`` means a bare
    ``model_dump_json()`` produces the wire form too, so a test does not have
    to remember ``by_alias=True`` -- forgetting it is how a test passes while
    the browser receives snake_case.

    ``extra="forbid"`` matters on the request models: a halt whose body
    misspells ``reason`` should be a 422, not a halt with no reason.
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
    )


# --------------------------------------------------------------------------
# The small unions, spelled exactly as ``types.ts`` spells them
# --------------------------------------------------------------------------


class AccountMode(StrEnum):
    """Which book. Matches ``db.models.ACCOUNT_MODES`` and the TS union.

    An enum rather than a ``Literal`` because it is also a query parameter
    and a dictionary key on the server, and ``AccountMode.PAPER`` reads
    better at a call site than a bare string that a typo would turn into a
    silent miss.
    """

    PAPER = "paper"
    CASH = "cash"


Direction: TypeAlias = Literal["long", "short"]
OptionRight: TypeAlias = Literal["call", "put"]
ExitHolder: TypeAlias = Literal["broker", "corollary"]
TimeInForce: TypeAlias = Literal["day", "gtc"]
OrderSide: TypeAlias = Literal["BTO", "STC", "STO", "BTC"]

#: A market order fills; it does not sit and work. ``types.ts`` says
#: ``Exclude<OrderType, 'market'>`` and this is that exclusion written out.
WorkingOrderType: TypeAlias = Literal["limit", "stop", "stop_limit"]

ActivityAction: TypeAlias = Literal[
    "BTO", "STC", "STO", "BTC", "DEPOSIT", "WITHDRAWAL"
]
ActivityStatus: TypeAlias = Literal["filled", "rejected", "pending", "canceled"]

RiskLimitKey: TypeAlias = Literal[
    "max_risk_per_trade_pct",
    "max_daily_loss_pct",
    "max_concurrent_positions",
    "max_exposure_per_underlying",
    "max_net_directional_pct",
]
RiskLimitUnit: TypeAlias = Literal["%", "count"]
#: ``db.models.AUDIT_CATEGORIES`` value for value -- every category
#: ``ck_audit_log_category`` admits, or the first row of a new one fails
#: validation and 500s every audit page holding it. ``watchlist`` is Phase 3
#: decision 21's (migration 0008); ``sentiment`` is decision 13's, a source's
#: audit status changing (migration 0014); ``account`` is a Cash session
#: confirmed or ended (rule 5, migration 0016). ``test_settings_routes.py``
#: pins the two.
AuditCategory: TypeAlias = Literal[
    "risk", "feed", "notification", "watchlist", "sentiment", "account"
]

#: Exactly the events ``db.seed.NOTIFICATION_ROUTE_DEFAULTS`` routes. An event
#: seeded there but missing here is dropped from the Settings matrix with a
#: warning, so the owner cannot see or toggle a route that is live;
#: ``test_settings_routes.py`` pins the two sets equal.
NotificationEvent: TypeAlias = Literal[
    "order_filled",
    "order_rejected",
    "stop_loss_hit",
    "daily_loss_halt",
    "engine_error",
    # The owner's own actions (2026-09-24), emitted by the routes that
    # perform them -- see ``corollary/api/operator.py``. None is critical.
    "operator_halt",
    "operator_resume",
    "price_alert",
    "recommendations_ready",
    "strategy_promotion",
    "risk_limits_changed",
    "data_feeds_changed",
    "notification_routes_changed",
    # A manual watch added or removed (Phase 3 decision 20, migration 0008).
    "watchlist_changed",
    # An adopted NPORT-P/A for a loaded SPDR quarter (owner decision
    # 2026-09-30, migration 0011), emitted by the ``spdr_holdings`` job.
    "spdr_seed_amended",
    # The self-audit's transitions (Phase 3 decisions 13 and 14, migration
    # 0014): a source demoted (``warning`` -- the audit working as designed,
    # not a failure) or re-promoted (``info``). Emitted by an audit run,
    # scheduled or manual, through the scheduler's notice sink.
    "sentiment_demoted",
    "sentiment_repromoted",
    # A sentiment audit run voided by the owner (R4, migration 0018):
    # ``info``, emitted by ``scripts/void_audit_run.py``.
    "sentiment_audit_voided",
    # A manual sentiment audit run started (step 6, migration 0014): ``info``,
    # emitted by ``POST /api/settings/sentiment/audit`` (decision 20).
    "sentiment_audit_requested",
    # A manual calendar entry added, edited or removed (Phase 3 decisions 9
    # and 20, migration 0015), emitted by the calendar's manual routes.
    "calendar_changed",
    # A Cash session confirmed or ended (rule 5, migration 0016): ``info``,
    # emitted by ``POST``/``DELETE /api/account/cash-session``.
    "cash_session_confirmed",
    "cash_session_ended",
]

FeedKey: TypeAlias = Literal["options", "stockHistorical", "stockRealtime"]
DataSourceState: TypeAlias = Literal["connected", "degraded", "disconnected"]

MarginClassName: TypeAlias = Literal["cash", "reg_t", "pdt", "unknown"]
"""What the account's ``multiplier`` says about its buying power.

Mirrors :class:`~corollary.engine.execution.interface.MarginClass` value for
value. Spelled as a ``Literal`` here rather than re-exporting the enum so the
wire contract stays readable in one file, and
``test_account_routes.py`` pins the two together.

``unknown`` is a member on purpose: an unexpected multiplier must not be
silently read as one of the other three, because a wrong margin class is a
wrong sizing ceiling.
"""

SessionState: TypeAlias = Literal["in_progress", "completed"]
"""Whether a trading session had finished when a figure was measured over it.

The Volume column means two things and has to say which. During a session it
is *traded so far today*; outside one it is *traded last session*, because a
blank column at the weekend answers nobody -- and a reader who cannot tell
them apart compares a partial day against a full one and concludes a stock is
quiet when it is mid-morning.

``completed`` is decided by the **market calendar**, not by a clock reading of
16:00: NYSE closes at 13:00 ET on the Friday after Thanksgiving and on a
handful of other half-days, and it does not open at all on ~115 days a year.
"""

AnalyticsSource: TypeAlias = Literal["vendor", "derived"]
"""Where an implied volatility or a greek came from.

Design spec, decision 10: Alpaca serves ``impliedVolatility`` and ``greeks``
on the indicative feed for the contracts where its own solve succeeds -- 19 of
100 on NVDA -- and not at all for the rest, so the provider *"passes vendor
analytics through where they exist and derives only where they do not, and
must record which of the two a number came from, because a chain silently
mixing measured and derived values is worse than either alone."*
"""


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class ApiErrorBody(ApiModel):
    """The stated condition. One shape, so ``api.ts`` has one thing to parse."""

    #: Stable and machine-readable. The client branches on this, never on the
    #: prose.
    code: str
    #: One sentence a human can act on. **Never carries key material or the
    #: account number** -- see ``api/app.py``, which scrubs before it renders.
    message: str


class ApiErrorResponse(ApiModel):
    """Every non-2xx this API produces, including FastAPI's own 404 and 422."""

    error: ApiErrorBody


# --------------------------------------------------------------------------
# Pagination
# --------------------------------------------------------------------------

ItemT = TypeVar("ItemT")


class Page(ApiModel, Generic[ItemT]):
    """One page of a long list. Used by the activity table.

    Design spec, decision 11: the Activity header cards fold **every** trade,
    because ``Money`` refuses ``SUM`` and ``AVG`` and a capped window makes
    four figures labelled "lifetime" mean something narrower than the word.
    The *table* is what pages. So ``total`` here is the real total and not a
    window size, and a caller must not compute a lifetime figure from
    :attr:`items`.
    """

    items: list[ItemT]
    #: Rows matching the query, not rows on this page.
    total: int
    #: Zero-based.
    page: int
    page_size: int
    has_more: bool


# --------------------------------------------------------------------------
# Prices and positions
# --------------------------------------------------------------------------


class PricePoint(ApiModel):
    """One point on an equity or position-value series."""

    date: CalendarDate
    value: JsonMoney


class IntradayPoint(ApiModel):
    """One point on a price series finer than a day.

    A second point type rather than a nullable field on :class:`PricePoint`,
    for the same reason :class:`PortfolioPoint` is one: ``PricePoint.date`` is
    a **day**, and a day cannot carry a ``5Min`` or ``1H`` stamp at all.
    Seventy-eight five-minute points would share one ``date``, so a chart
    keyed on it would draw them all at the same x -- which looks like working
    code and is not.

    ``at`` is an instant in UTC, stamped at the interval's **open**, which is
    the vendor's convention and the one the no-look-ahead rule depends on.
    Render it in ``America/New_York``; unlike a bare ``YYYY-MM-DD`` it carries
    its own offset, so the date-only trap in ``format.ts#formatExpiry`` does
    not apply.
    """

    at: datetime
    value: JsonMoney


class PositionLeg(ApiModel):
    """One contract inside a logical position."""

    #: OCC: underlying + YYMMDD + C/P + 8-digit strike x1000.
    symbol: str
    strike: JsonMoney
    right: OptionRight
    side: Direction
    #: Alpaca requires leg ratios in simplest form -- the GCD across a
    #: multi-leg order's ratios is 1, or the order is rejected.
    ratio: int


class AttachedExit(ApiModel):
    """A broker-side or Corollary-managed OCO on a position.

    No source in Phase 2: nothing attaches exits because there is no execution
    path. Modelled so the shape is fixed before Phase 6 writes one.
    """

    take_profit: JsonMoney
    stop_price: JsonMoney
    stop_limit_price: JsonMoney | None
    time_in_force: TimeInForce
    held_by: ExitHolder


class ManagedExit(ApiModel):
    """The exits a strategy manages on its own positions (PRD §5.1)."""

    profit_target_pct: JsonMoney
    stop_loss_pct: JsonMoney
    time_stop_dte: int


class Position(ApiModel):
    """One *logical* position -- a single contract, or a grouped structure.

    Not the broker's row. ``/v2/positions`` keys on the OCC symbol and carries
    no leg grouping, so a four-leg iron condor is four broker rows and one of
    these. The assembly is ``engine/grouping.py``, and it matters beyond
    tidiness: a short leg rendered alone reports as an *undefined-risk* naked
    short where the truth is a defined-risk credit spread, which is the exact
    failure CLAUDE.md rule 4 exists to prevent.
    """

    id: str
    symbol: str
    contract: str
    #: The **contract's** last price, between :attr:`bid` and :attr:`ask`.
    last: JsonMoney
    #: The **underlying's** price. Read by the payoff curve and nothing else.
    #: Two instruments, two fields -- one row carrying both under one name was
    #: a bug waiting for a chart.
    underlying: JsonMoney
    #: Signed. Negative on a short, because a credit is a liability.
    cost_basis: JsonMoney
    value: JsonMoney
    #: Contracts held, as a count. ``engine/grouping.py`` calls this ``units``:
    #: a 1:1 vertical held two deep is 2, with both leg ratios still 1.
    quantity: int
    pnl: JsonMoney
    pnl_pct: JsonMoney
    bid: JsonMoney
    ask: JsonMoney
    #: How the position closes -- a long is sold at the bid, a short bought at
    #: the ask -- so nothing can generate a correct exit without it.
    direction: Direction
    legs: list[PositionLeg]
    expiry: CalendarDate
    #: **No Alpaca source this phase.** Nothing Corollary opened exists, so
    #: every position is legitimately detached and this is ``None`` rather
    #: than invented.
    strategy_id: str | None
    #: **Typed ``string`` -- non-nullable -- in ``types.ts``, and it has no
    #: source either.** Modelled nullable here because the alternative is to
    #: put a made-up strategy id on every broker position, and an id that
    #: resolves to nothing is worse than an admitted absence. The frontend
    #: type needs widening to ``string | null``; flagged rather than fixed,
    #: because ``types.ts`` belongs to the frontend dispatch.
    opened_by_strategy_id: str | None
    #: No source this phase. See :attr:`strategy_id`.
    managed_exit: ManagedExit | None
    #: No source this phase. See :attr:`strategy_id`.
    attached_exit: AttachedExit | None
    #: Derived from the contract's daily bars between the opening fill's date
    #: and today. The entry date comes from ``fill``, not from the position --
    #: a broker position carries no open date at all.
    value_history: list[PricePoint]


class WorkingOrder(ApiModel):
    """A placed order that has not filled.

    Attached exits are deliberately not modelled here: they live on the
    position, which is where they are edited and cancelled, and a second home
    is a second thing to disagree with.
    """

    id: str
    #: The position this acts on, or ``None`` for an order that opens a new
    #: one. Exactly one of this and :attr:`contract_key` is set.
    position_id: str | None
    #: The contract an *opening* order rests against, ``None`` once it belongs
    #: to a position.
    contract_key: str | None
    #: Denormalised for display, so the list renders without resolving a
    #: position that may have been closed out from under it.
    contract: str
    side: OrderSide
    order_type: WorkingOrderType
    quantity: int
    limit_price: JsonMoney | None
    stop_price: JsonMoney | None
    time_in_force: TimeInForce
    placed_at: datetime
    #: The pending row this order wrote to the activity feed. Cancelling flips
    #: that row rather than appending a second one.
    activity_id: str


# --------------------------------------------------------------------------
# Activity
# --------------------------------------------------------------------------


class ActivityItem(ApiModel):
    """One row of the ledger.

    ``pnl`` and ``pnlPct`` are **Corollary's arithmetic, not Alpaca's.** There
    is no realized-P&L field on any activity the broker sends; the FIFO
    matcher in ``engine/ledger.py`` produces these.
    """

    id: str
    time: datetime
    contract: str
    action: ActivityAction
    price: JsonMoney | None
    quantity: int | None
    #: Realized P&L on a closing row. ``None`` on an opening fill, which has
    #: realized nothing, and on a rejection, which never will.
    pnl: JsonMoney | None
    #: Return on cost basis. ``None`` wherever :attr:`pnl` is. Carried beside
    #: it rather than derived: how much and how well are different questions,
    #: and the header averages both separately.
    pnl_pct: JsonMoney | None
    #: Signed cash movement for a deposit or withdrawal. ``None`` on trades.
    #: Money moved into the account is not money the account made, and summing
    #: the two would overstate performance.
    amount: JsonMoney | None
    status: ActivityStatus
    #: **``types.ts`` declares this optional (``rejectionReason?: string``) and
    #: this model always emits the key, as ``null``.** Flagged rather than
    #: worked around: ``string | undefined`` and ``string | null`` are
    #: different types under ``strict``, and the frontend dispatch owns which
    #: one it wants.
    rejection_reason: str | None = None


class ActivityStats(ApiModel):
    """The Activity header cards. A Python fold over every realized trade.

    ``None`` where the account has no trade of that kind yet: an average over
    zero trades is unknown, not zero, and ``$0.00`` would claim a result that
    does not exist.

    Design spec, decision 11: every figure here folds **all** the account's
    ``realized_trade`` rows, never a page of them and never a SQL aggregate.
    ``pnl`` is a :class:`~corollary.db.types.Money` column, which raises
    ``MoneyComparisonError`` on ``SUM``, ``AVG``, ``MIN``, ``MAX`` and
    ``ORDER BY`` rather than answering lexicographically.
    """

    avg_win: JsonMoney | None
    avg_win_pct: JsonMoney | None
    avg_loss: JsonMoney | None
    avg_loss_pct: JsonMoney | None
    lifetime_pnl: JsonMoney
    wins: int
    losses: int
    #: **How many closings above are missing from the four figures above.**
    #: ``0`` on a complete ledger.
    #:
    #: Design spec, open question 4, resolved 2026-09-12: an adjusted root
    #: reaching an ``OPEXC``/``OPASN`` branch is **refused** -- a real
    #: ``GME1`` delivers 100 GME *plus* 10 GME.WS while ``multiplier`` and
    #: ``size`` both report ``100``, so there is no honest dollar figure to
    #: book and inventing one suppresses a Phase 6 ``max_daily_loss_pct``
    #: halt that should have fired. The contracts still left the book, so the
    #: lifetime figure is genuinely incomplete and the page says so beside
    #: the cards: *"N trades not booked"*.
    #:
    #: **Not in ``types.ts`` yet.** The field is new with the activity route;
    #: the frontend half is a separate dispatch's to land.
    #:
    #: What this counts is exactly *"closings that produced no realized
    #: trade"* -- an arithmetic fact about the two tables. It deliberately
    #: does **not** claim each one's *cause*: ``RejectionRule`` is logged by
    #: ``engine/ledger.py`` and no Phase 2 table stores it, and an
    #: unverified-deliverable refusal is the case this exists for rather
    #: than provably the only one that can produce it.
    not_booked: int = 0
    #: The contracts behind :attr:`not_booked`, OCC-spelled and sorted. A
    #: bare count cannot be reconciled by hand; a symbol can be looked up in
    #: the log and in the broker's own history.
    not_booked_symbols: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Why the ledger is incomplete -- decision 14's reporting half
# --------------------------------------------------------------------------


#: Which vocabulary a refusal's ``rule`` is drawn from. Matches
#: ``db.models.REJECTION_SOURCES``, and the two are deliberately not merged:
#: a refusal to *fetch* and a refusal to *book* are different failures with
#: different remedies, so ``(source, rule)`` is the pair that names a cause
#: and ``rule`` alone is not.
RejectionSource: TypeAlias = Literal["ledger", "ingest"]


class LedgerRefusal(ApiModel):
    """One thing ingestion would not book, with rule 8's three parts intact.

    Rule 8: *"A rejected order records the rule that rejected it, the inputs,
    and the timestamp."* All three are columns on ``ledger_rejection`` and all
    three are fields here -- :attr:`rule`, :attr:`inputs` and :attr:`at`. A
    read surface that dropped any one of them would leave the row in the
    database and the reader no better off than with the bare
    :attr:`ActivityStats.not_booked` count, which is the state decision 14
    exists to end.

    **Two columns are deliberately not carried.** The row's integer primary
    key is absent because it is not a handle: the writer reconciles rather
    than appends, so an id is stable only for as long as the refusal keeps
    being re-derived, and a primary key on the wire invites a client to ask
    for an endpoint that does not exist. :attr:`fingerprint` is the identity
    instead -- stable across passes by construction, since it is what the
    upsert matches on -- and is what a client should key a list row by.
    """

    source: RejectionSource = Field(
        description=(
            "Which vocabulary `rule` is drawn from. `(source, rule)` names a "
            "cause; `rule` alone does not, because the two enums are allowed "
            "to spell a member the same way."
        )
    )
    rule: str = Field(
        description=(
            "The rule's `value`, never a sentence: a rule is a thing you can "
            "count, filter and alert on. Not an enum in this schema, because "
            "the two vocabularies are the engine's and listing today's "
            "members here would make adding one a change in three files. "
            "Treat it as an opaque string and render the ones you do not "
            "recognise rather than dropping them."
        )
    )
    fingerprint: str = Field(
        description=(
            "The row's identity, and the stable key for a client list. A "
            "digest of the source, the rule and the subjects -- every part "
            "of it is in the fields beside it, so it reveals nothing the "
            "response does not already say. The row's primary key is "
            "deliberately absent: the writer reconciles rather than appends, "
            "so an id is stable only while the refusal keeps being "
            "re-derived."
        )
    )
    symbol: str | None = Field(
        description=(
            "The contract, when the refusal is about one. Null for a refusal "
            "about an order, or about an activity that carried no symbol at "
            "all -- so a group's `symbols` can be shorter than its `count`."
        )
    )
    order_id: str | None = Field(
        description=(
            "The parent order, for the `mleg` refusals, which name an order "
            "and no activities."
        )
    )
    activity_ids: list[str] = Field(
        description="Every activity this refusal concerns, sorted."
    )
    detail: str = Field(
        description=(
            "Why, in prose. Bounded and de-identified when it was stored, "
            "and de-identified again on the way out against this process's "
            "own credentials. May end in a truncation notice."
        )
    )
    inputs: dict[str, str] = Field(
        description=(
            "Rule 8's 'the inputs' -- the values the rule was applied to. "
            "KEYS ARE THE RULE'S OWN SPELLING AND ARE NOT CAMEL-CASED: an "
            "input's name is data, not a field name, and renaming "
            "`root_symbol` to `rootSymbol` would misreport what the rule was "
            "applied to. VALUES ARE STRINGS, INCLUDING THE NUMERIC ONES -- "
            "the map is untyped, so one key's value is a price (`strike`, "
            "`net_amount`, `paired_price`) or a count (`multiplier`, `qty`) "
            "and the next is a symbol or a date. Anything listed in "
            "`numericInputs` must be parsed as an exact decimal before it is "
            "compared or sorted; sorted as text, '100' < '9.5' and a filter "
            "for strikes above $10 keeps the $9.50 one."
        )
    )
    numeric_inputs: list[str] = Field(
        description=(
            "Which keys of `inputs` hold a number, sorted. Derived from each "
            "served value -- a key is listed when its value parses as a "
            "finite decimal -- rather than from a list of known money keys, "
            "so a rule that starts emitting a new price is covered with no "
            "vocabulary to update. This is the marker that stops a table "
            "header sorting `inputs.strike` as text, which is the one place "
            "neither the `Money` column type nor the engine's SQL guards can "
            "see the value."
        )
    )
    at: datetime = Field(
        description=(
            "Rule 8's 'the timestamp': when the refusal was recorded, "
            "refreshed by every pass that re-derives it. NOT the activity's "
            "-- an activity with no usable timestamp is itself something the "
            "matcher refuses."
        )
    )
    first_seen: datetime = Field(
        description=(
            "When this refusal was first recorded, and never updated after. "
            "What separates a gap that opened this morning from one that has "
            "been unexplained for a month."
        )
    )
    activity_at: datetime | None = Field(
        description=(
            "The vendor's stamp for the activity, when it gave one. `at` "
            "answers when did we notice; this answers when did it happen."
        )
    )
    correlation_id: str = Field(
        description=(
            "The ingestion pass that last asserted this refusal -- the same "
            "id on every log line that pass emitted, so a gap on screen "
            "traces back to the run that found it."
        )
    )


class LedgerRefusalGroup(ApiModel):
    """Every refusal one rule made, with the contracts it affected.

    **Grouped by ``(source, rule)`` rather than served as a flat list**,
    because the page's question is *"why is my P&L incomplete?"* and the
    answer to that is a cause with a size -- decision 14's own example render
    is *"1 trade not booked -- adjusted deliverable"*, a rule and a count with
    the symbol beneath it. A flat row dump would make the page group the rows
    itself, and every client that ever reads this would group them again,
    possibly differently.
    """

    source: RejectionSource = Field(
        description="Which vocabulary `rule` is drawn from."
    )
    rule: str = Field(
        description=(
            "The rule every refusal in this group was made under. An opaque "
            "string; see `LedgerRefusal.rule`."
        )
    )
    count: int = Field(
        description=(
            "HOW MANY REFUSALS THIS RULE MADE. A count of refusals, not of "
            "closings, and therefore NOT THE SAME NUMBER as "
            "`ActivityStats.notBooked` -- that counts closings the "
            "realized-trade table does not account for, computed from "
            "different tables, and one refused symbol can produce several "
            "closings or none at all. DO NOT ADD THEM and do not add this to "
            "`LedgerRefusals.total`, which is already their sum. The two "
            "figures join on the SYMBOL: see "
            "`LedgerRefusals.unexplainedSymbols`."
        )
    )
    symbols: list[str] = Field(
        description=(
            "The contracts this rule refused, once each, OCC-spelled and "
            "sorted as text -- which is right for a symbol and would be "
            "wrong for a number. A refusal naming no contract contributes "
            "nothing here, so this list can be shorter than `count`, or "
            "empty. This is the side of the join against "
            "`ActivityStats.notBookedSymbols`."
        )
    )
    latest_at: datetime = Field(
        description="The most recent `LedgerRefusal.at` in the group."
    )
    first_seen: datetime = Field(
        description=(
            "The earliest `LedgerRefusal.firstSeen` in the group -- how long "
            "this cause has gone unexplained."
        )
    )
    refusals: list[LedgerRefusal] = Field(
        description=(
            "The individual refusals, newest first. Rule 8's inputs and "
            "timestamps live here: the group states the cause and its size, "
            "and this is what the reader expands to reconcile one contract "
            "by hand. Nested in full rather than paged -- the table holds "
            "the refusals still true as of the last ingestion pass, not a "
            "history of every one ever made."
        )
    )


class LedgerRefusals(ApiModel):
    """The causes behind :attr:`ActivityStats.not_booked`, for one book.

    Empty is the ordinary answer, not an error: ``not_booked`` is 0 on the
    live account today, and a refusal that named no subject is logged rather
    than stored, so a gap can exist with no row to explain it. The page says
    the cause was not recorded; it must never infer one.

    Not folded into ``/stats`` deliberately. The two answer different
    questions over different tables -- *how much is missing* against
    ``realized_trade``, *why* against ``ledger_rejection`` -- and the cards
    are polled while this is read when somebody asks.

    **The one figure a client must not compute for itself.**
    :attr:`unexplained_symbols` is the set difference between the gap and the
    causes, stated rather than derived. It used to be prose in this
    docstring's neighbours and prose does not reach a generated client; the
    audit of step 8c-2 found every field description here empty, and the
    consumer of this response is a dispatch whose entire input is the
    response and its schema.
    """

    total: int = Field(
        description=(
            "Refusals stored for this book, across every rule -- the sum of "
            "every group's `count`. A count of REFUSALS, not of closings: it "
            "is not comparable with `ActivityStats.notBooked` and adding the "
            "two double-counts. One closing refused under two rules "
            "contributes 2 here and 1 there."
        )
    )
    groups: list[LedgerRefusalGroup] = Field(
        description=(
            "Most-affected first, then by source and rule so the order is "
            "total. Empty is the ordinary answer, not an error."
        )
    )
    unexplained_symbols: list[str] = Field(
        description=(
            "CONTRACTS WITH A GAP WHOSE CAUSE WAS NOT RECORDED: a symbol "
            "behind `ActivityStats.notBooked` that appears in no group's "
            "`symbols`. Computed here rather than left as a set difference "
            "for the client, because the join between the two figures is by "
            "symbol and getting it wrong is how a page ends up naming the "
            "wrong contract. A non-empty list means say the cause was not "
            "recorded -- never infer one, and never show it as zero causes."
        )
    )


# --------------------------------------------------------------------------
# Account
# --------------------------------------------------------------------------


class Trend(ApiModel):
    change_pct: JsonMoney
    compared_to: str


class AccountSnapshot(ApiModel):
    """Everything that belongs to the account rather than to a strategy.

    Account-scoped in full, because Paper and Cash hold different money:
    rendering paper's positions while Cash is live misreports real money
    exactly the way rendering paper's balance would.
    """

    portfolio_history: list[PricePoint]
    #: The one field whose wire name ``to_camel`` cannot generate. It maps
    #: ``volume_24h`` -- and ``volume24h``, and every other snake spelling --
    #: to ``volume24H``, because it uppercases the letter after a digit.
    #: ``types.ts`` says ``volume24h``. The explicit alias wins over the
    #: generator (pydantic gives an explicitly-set alias the higher priority),
    #: and ``test_schema_contract.py`` is what catches it if this is ever
    #: removed.
    volume24h: JsonMoney = Field(alias="volume24h")
    balance_trend: Trend
    volume_trend: Trend
    positions: list[Position]
    activity: list[ActivityItem]
    working_orders: list[WorkingOrder]
    #: Total cash, whatever its settlement state. There is **no settled /
    #: unsettled split**: the account endpoint publishes no settlement
    #: breakdown, confirmed on the live object. See PRD §8.6.
    cash: JsonMoney
    buying_power: JsonMoney
    #: Always <= :attr:`buying_power`, because options are not marginable.
    #: This is the figure that actually binds an options trader, and it is
    #: supplied on both paper and cash accounts -- which is what makes it the
    #: right thing to size against on both.
    options_buying_power: JsonMoney


class MarginSummary(ApiModel):
    """What ``multiplier`` says, in the words the Account card renders.

    This exists because the sentence on screen was **wrong**. PRD §8.6
    asserted *"Paper is a margin account at 2× cash"* and the Account page
    hard-coded ``'Margin account — 2× cash'``; the live paper account reports
    ``multiplier: '4'``, a pattern day-trader margin account. At 4× that
    sentence is wrong in the direction that **overstates capacity**, which is
    the direction that costs money.

    So :attr:`label` and :attr:`note` are **built from** :attr:`multiplier` on
    the server and rendered verbatim. The page must not compose this sentence
    itself, because composing it is how a constant gets into it again.
    """

    #: Read from the account object, never assumed. 1 cash, 2 Reg T, 4 PDT.
    multiplier: JsonMoney
    margin_class: MarginClassName
    #: One noun phrase: "Pattern day-trader margin account".
    label: str
    #: One or two sentences quoting the real multiplier, and naming
    #: ``optionsBuyingPower`` as the figure that binds an options trader --
    #: because options are not marginable and the margin figure never does.
    note: str


class AccountResponse(ApiModel):
    """``GET /api/account``: the account-level half of the Account page.

    **Not** :class:`AccountSnapshot`, deliberately. That model is the
    *frontend store's* composite shape -- it carries ``positions``,
    ``activity`` and ``workingOrders``, which are the positions and activity
    dispatches' surfaces, served at their own routes. Filling those three with
    empty lists from here would state an absence that is not true, which is
    the one thing this codebase will not do with a number. The client
    assembles the snapshot from several queries; this route answers for
    ``GET /v2/account`` and nothing else.

    Where this model and :class:`AccountSnapshot` name the same figure they
    type it the same way, and ``test_account_routes.py`` asserts that field by
    field so the two cannot drift into meaning different things.
    """

    #: Which book this response is about. Echoed rather than assumed, so a
    #: cached response cannot be rendered under the other account's heading.
    account: AccountMode
    status: str
    currency: str

    #: Total cash, whatever its settlement state. **No settled/unsettled
    #: split** -- decision 9, confirmed on the live object. See PRD §8.6.
    cash: JsonMoney
    #: The broker's own equity figure, and the authoritative one.
    equity: JsonMoney
    #: Equity at the previous close -- a day change for free.
    last_equity: JsonMoney
    #: :attr:`equity` less :attr:`last_equity`.
    day_change: JsonMoney
    #: The same move as a percentage, in the shape the page's trend pill
    #: already takes. ``None`` when :attr:`last_equity` is zero: a percentage
    #: change from nothing is undefined, and 0% would claim a flat day.
    balance_trend: Trend | None

    buying_power: JsonMoney
    #: **Nullable here, non-nullable on :class:`AccountSnapshot`.** The
    #: broker's account object makes it optional, and it is the figure an
    #: options trader is actually bound by, so a substituted number would
    #: overstate capacity exactly the way the 2× sentence did. Absent stays
    #: absent, and :attr:`MarginSummary.note` says so in words.
    options_buying_power: JsonMoney | None

    long_market_value: JsonMoney
    #: Negative when shorts are held. A credit is a liability.
    short_market_value: JsonMoney
    #: ``long + short``. **This is §8.6's "market value of open positions"**,
    #: and the term that reconciles against :attr:`equity`.
    net_position_value: JsonMoney
    #: The broker's own ``position_market_value``, which is the **gross**
    #: exposure -- ``|long| + |short|`` -- and **not** the equity term.
    #: Measured on this account: ``11833 + 8991 = 20824``, while the term that
    #: reconciles is ``11833 + (-8991) = 2842``. Substituting it overstates
    #: equity by twice the short market value, and on a book holding no shorts
    #: the error is exactly zero, so nothing surfaces it until the first
    #: credit spread. Carried because gross exposure is worth showing; named
    #: so it cannot be mistaken for the other thing.
    gross_position_value: JsonMoney | None
    #: ``cash + net_position_value`` -- §8.6's definition, computed here.
    derived_equity: JsonMoney
    #: Whether :attr:`derived_equity` equals :attr:`equity`. Two sources for
    #: one figure, and the page says whether they agree rather than picking
    #: one silently.
    equity_reconciles: bool
    #: ``derived_equity - equity``. Zero when they agree.
    equity_difference: JsonMoney

    margin: MarginSummary
    #: ``None`` means the account object reported no level, which is **not**
    #: level 0. These two arrive as JSON *integers* while every money field on
    #: the same object is a string.
    options_approved_level: int | None
    options_trading_level: int | None

    trading_blocked: bool
    account_blocked: bool
    transfers_blocked: bool

    #: Rule 5: Cash requires an explicit confirmation naming the account and
    #: its balance, and there is no balance to name while the live keys are
    #: absent. The server computes this because only the server can see the
    #: environment.
    cash_account_available: bool
    #: One sentence the toggle's tooltip renders. ``None`` when Cash is
    #: available.
    cash_account_unavailable_reason: str | None
    #: Variable **names**, never values. Rule 6: the UI shows masked presence
    #: only, and a name is not a mask of anything.
    missing_live_credential_env_vars: list[str]
    #: ``••••1234``: the last four characters of *this* account's number, and
    #: the only form of it the server ever sends (rule 6). ``None`` when the
    #: broker reported no number long enough to mask. Rule 5's Cash confirm
    #: shows it, and ``POST /api/account/cash-session`` takes it back as
    #: ``accountNumber`` and refuses unless it matches the live account.
    account_number_masked: str | None = None


class EquityCurvePoint(ApiModel):
    """One point of the broker's equity curve.

    Richer than :class:`PricePoint` for two reasons, both load-bearing.
    ``PricePoint.value`` is non-nullable, and **a gap in this curve is a
    gap**: coerced to zero it draws a line to the x-axis and asserts the
    account was worth nothing that day. And ``PricePoint.date`` is a day,
    which cannot carry a ``5Min`` or ``1H`` timeframe at all.
    """

    at: datetime
    equity: JsonMoney | None
    profit_loss: JsonMoney | None
    profit_loss_pct: JsonMoney | None


class PortfolioHistoryResponse(ApiModel):
    """``GET /api/account/history``: Alpaca's equity curve, with t₀ marked.

    Design spec decision 6. Reading the broker's own record is not
    reconstruction -- nothing is simulated, and §8.6's principle is that
    Alpaca is the source of truth. The marker is what preserves §8.1's *"no
    pre-Corollary reconstruction"*: this chart sits beside a strategy win rate
    and must not claim credit for manual trading that predates the engine.

    There is no ``equity_snapshot`` table and there must not be one.
    """

    account: AccountMode
    period: str
    timeframe: str
    #: The baseline the broker measured ``profitLoss`` from.
    base_value: JsonMoney | None
    #: The trading date :attr:`base_value` closes. Absent when the baseline is
    #: the first returned point instead -- a new account, or a ``1D`` query.
    base_value_asof: CalendarDate | None
    points: list[EquityCurvePoint]
    #: When Corollary first ran. Written once, never rewritten, and ``None``
    #: if the engine has never started.
    t0: datetime | None
    #: How many points predate :attr:`t0` -- the part of this chart Corollary
    #: had no hand in. ``None`` when :attr:`t0` is ``None``, because *unknown*
    #: and *zero* are different claims and zero would say the whole curve is
    #: Corollary's.
    points_before_t0: int | None


# --------------------------------------------------------------------------
# Markets
# --------------------------------------------------------------------------


class UnderlyingQuote(ApiModel):
    """One underlying's price, its daily change, and the chart series.

    :attr:`price` is non-nullable and the three fields after it are not, which
    is the rule the whole Markets surface follows: **a symbol with no price is
    omitted from the response entirely** -- there is no row to draw and the
    empty state is already designed -- while every other column says ``null``
    when the feed had nothing. Nulls, never zeros. See
    ``api/routes/markets.py``.

    **The daily change is not on the wire, and that is decision 18's rule
    4.** Everything derived is derived at read time, from :attr:`price` and
    :attr:`previous_close` in a client selector -- two writers storing a
    price and a change independently is how a row reports +1.2% beside a
    price that is down. The basis is served; the result is not.
    """

    symbol: str
    price: JsonMoney
    #: The **vendor's** observation timestamp for :attr:`price`: the quote,
    #: the print or the daily bar that supplied it, whichever of the three
    #: the snapshot had. Never the server's receive time and never the
    #: browser's clock.
    #:
    #: Decision 18's rule 1. This response and the websocket both write one
    #: quote map in the browser, and the merge decides which of two prices is
    #: newer by comparing this against :attr:`WsQuote.at`. A receive-time
    #: stamp would make that resolution depend on which hop was slower; a
    #: synthesised one would win every comparison forever.
    #:
    #: **Aware UTC, like :attr:`WsQuote.at`** -- the comparison is meaningless
    #: unless the two are the same kind of instant. ``America/New_York`` is a
    #: display concern and belongs in the client.
    #:
    #: Non-null, and it costs nothing to be so: a row exists only where there
    #: is a price, and every source a price can come from carries a vendor
    #: timestamp. The two are read together, in ``markets._spot``, so the
    #: stamp cannot end up describing a different observation than the price.
    at: datetime
    #: Yesterday's close. The daily change is measured from here, never from
    #: the first point of the series -- a 60-session chart's left edge is two
    #: months ago, and "today" measured against it is not today.
    #:
    #: **Nullable, against ``types.ts``'s ``number``.** A snapshot carries no
    #: ``prevDailyBar`` for a name that had no prior session; asserting a
    #: previous close there would anchor a change to a number nobody measured.
    previous_close: JsonMoney | None
    #: Daily closes, oldest first, ending at today's live price. Served when
    #: ``?timeframe=1D`` -- the default -- and **empty at every other
    #: timeframe**, where :attr:`intraday` carries the series instead.
    history: list[PricePoint]
    #: The same series at a resolution finer than a day: served when
    #: ``?timeframe=`` is one of ``1Min``, ``5Min``, ``15Min`` or ``1H``, and
    #: empty at ``1D``.
    #:
    #: **Two fields rather than one, and never both populated.** A day cannot
    #: carry a five-minute stamp, so a single field would have meant a
    #: nullable ``at`` on :class:`PricePoint` -- and a client that kept
    #: reading ``date`` would then draw an entire session's points on one x
    #: and look like it worked. Two fields make the resolution a thing the
    #: response *states*: whichever is non-empty is the answer. Both are empty
    #: when the window holds no session at all, which is honest rather than
    #: ambiguous -- there is nothing to draw.
    intraday: list[IntradayPoint]


class StockQuote(ApiModel):
    """One row of the stock table.

    Same rule as :class:`UnderlyingQuote`: no price, no row; every other
    column is nullable and absence is served as ``null``.

    **This is the payload the browser's shared quote map is polled from** --
    the Markets poll reads ``/stocks``, the websocket pushes the same
    symbols, and decision 18 is about the two of them writing one map. Hence
    :attr:`at`, and hence :attr:`previous_close`: rule 4's selector needs the
    *basis*, because a streamed price arriving a moment later has to be
    measurable against something, and a change computed here is a fact about
    the poll's price rather than the stream's.
    """

    symbol: str
    name: str
    price: JsonMoney
    #: The **vendor's** observation timestamp for :attr:`price`, exactly as
    #: on :attr:`UnderlyingQuote.at` and from the same helper: aware UTC,
    #: naming the quote, print or daily bar the price came from, never a
    #: clock on this side of the wire. Decision 18's rule 1.
    at: datetime
    #: Yesterday's close, the basis the client's change selector measures
    #: from. Exactly the figure this route already subtracts from
    #: :attr:`price`, served rather than spent: recovered on the client as
    #: ``price - change`` it is three IEEE roundings deep, which flips the
    #: rendered cent whenever the true move lands on a half-cent -- and a
    #: penny-wide quote's mid puts it there routinely.
    #:
    #: **Nullable, and null means no previous daily bar**, which is a
    #: newly listed name or one that did not trade the prior session.
    #: Never 0: anchoring a move to a close nobody measured invents the
    #: whole move.
    previous_close: JsonMoney | None
    #: Session volume so far, from today's **partial daily bar on the
    #: historical feed** -- the same feed, and the same request family, as
    #: :attr:`avg_volume` below.
    #:
    #: That sameness is the field, not a detail of how it is fetched. These
    #: two are divided by each other, and the snapshot endpoint that serves
    #: every other figure on this row is *latest*, which is IEX-only on the
    #: Basic plan while historical bars are SIP. IEX is ~2.5% of US equity
    #: volume, so a numerator read from the snapshot against this denominator
    #: put NVDA at 0.018 and SPY at 0.023 on the recorded fixtures -- measured
    #: numbers, and every name on the screen read as near-dead.
    #:
    #: **Nullable, and much less often than it was**: a market that is closed
    #: -- a weekend, a holiday, the hours either side of a session -- serves
    #: the last completed session rather than nothing, so what remains null is
    #: a symbol with no daily bar anywhere in the window. A zero would claim
    #: the symbol did not trade.
    volume: int | None
    #: Which of the two things :attr:`volume` means, so the column can be
    #: labelled without the client re-deriving the session from its own clock
    #: -- which is a browser-local clock, where every session boundary in this
    #: app is a New York one.
    #:
    #: Null exactly when :attr:`volume` is null: a session state beside an
    #: absent measurement is a claim about something nobody measured.
    volume_session: SessionState | None
    #: The trading date :attr:`volume` covers, so the column can name the day
    #: rather than say "last session". Per row rather than per response: in
    #: the first minutes of a session one symbol can have today's bar while
    #: another has not printed yet, and they are then reporting different
    #: days.
    volume_date: CalendarDate | None
    #: The denominator of relative volume, which is what "trending" means --
    #: a different question from "most active", where raw volume finds the
    #: same mega caps every session. Completed sessions only, from the same
    #: historical feed as :attr:`volume`.
    #:
    #: **Nullable, against ``types.ts``'s ``number``, and this one is the
    #: load-bearing null of the four.** A zero here is a division by zero in
    #: the relative-volume ranking, so a symbol whose history could not be
    #: fetched would sort *first* on the screen built to find unusual
    #: activity. Absent is not zero.
    avg_volume: int | None
    #: **``None`` for a fund, never 0.** An ETF has no market capitalisation;
    #: coerced to zero it would sort SPY to the top of an ascending list and
    #: state, in a column of dollars, that a fund is worth nothing.
    market_cap: JsonMoney | None
    #: Whether the symbol is an exchange-traded fund, from the curated
    #: universe -- never inferred from :attr:`market_cap`, whose null also
    #: means "vendor outage" and "not fetched yet". The table labels a fund's
    #: empty cell "ETF" and leaves any other null an unlabelled dash.
    is_fund: bool


RateProvenance: TypeAlias = Literal["fred_dgs3mo", "default"]
"""Where the risk-free rate behind a derived IV came from.

Phase 3 decision 19: ``fred_dgs3mo`` is the latest stored FRED ``DGS3MO``
observation (its date travels beside it); ``default`` is the stated 4.25%
fallback, used only while no observation has ever been obtained. Either way
the rate served is continuous, converted from the quoted yield (Q16). Mirrors
:class:`corollary.pricing.rates.RateProvenance`.
"""


class OptionContract(ApiModel):
    """One row of a chain.

    **Only the contract's terms are guaranteed.** Symbol, strike, expiration
    and type come from the OCC symbol and are always present; every market
    figure below is nullable, and on a real chain a great many of them are
    null. Measured against the recorded NVDA page in
    ``tests/fixtures/alpaca/``: **49 of 100 contracts have no bid at all**
    (``bp: 0``, which Alpaca documents as *"the security has no active bid"*),
    40 of 100 on the second page have no previous daily bar, and 26 have never
    traded. Serving those as ``0.00`` would invent a price on half the ladder,
    and a mid taken from an invented bid is half the ask -- which would then
    be the input to a derived implied volatility. An invented number built on
    an invented number, printed under the word "IV".

    ``types.ts`` declares most of these non-nullable. That mismatch is real
    and is flagged rather than fixed here, matching how
    :attr:`Position.opened_by_strategy_id` is handled: the frontend type
    belongs to the frontend dispatch.
    """

    symbol: str
    strike: JsonMoney
    expiration: CalendarDate
    type: OptionRight
    #: The last print, else the session's close, else the quote mid. **Not
    #: guaranteed to sit between** :attr:`bid` **and** :attr:`ask`: a print is
    #: a fact about the past and a spread is a fact about now, and on an
    #: illiquid contract they are hours apart. (A *position's* ``last`` is a
    #: different number with a different invariant.)
    last: JsonMoney | None
    #: Yesterday's settle. Carried rather than derived, so :attr:`change`
    #: stays anchored while :attr:`last` moves.
    previous_close: JsonMoney | None
    change: JsonMoney | None
    change_pct: JsonMoney | None
    #: **Nullable, and the null is the point.** No bid is not a zero bid.
    bid: JsonMoney | None
    ask: JsonMoney | None
    #: Contracts traded this session. ``None`` before the first print.
    volume: int | None
    #: **Nullable, against ``types.ts``'s ``number``.** Populated on most
    #: contracts (98 of 100 NVDA, 79 of 100 AAPL) and genuinely absent on
    #: newly-listed ones with no settled interest yet. Decision 10: *"A null
    #: still means absent and must survive as null"* -- and the "highest open
    #: interest" screen must not rank on one.
    open_interest: int | None
    #: **Nullable, against ``types.ts``'s ``number``.** Alpaca serves an
    #: implied volatility on the indicative feed only where its own
    #: Black-Scholes solve succeeds; Corollary derives the rest. A contract
    #: where neither is available has no IV, and inventing one is the failure
    #: PRD §8.5 names.
    iv: JsonMoney | None
    #: **Not in ``types.ts`` at all**, and required by decision 10: a chain
    #: silently mixing vendor and derived analytics is worse than either
    #: alone. ``None`` where :attr:`iv` is.
    iv_source: AnalyticsSource | None = None
    #: **Not in ``types.ts``.** The annual risk-free rate a ``derived``
    #: :attr:`iv` was solved at, as a fraction, and **continuously
    #: compounded** -- the ``r`` pricing actually used, not FRED's quoted
    #: yield (owner decision Q16). A quoted ``DGS3MO`` of 4.16% is served as
    #: ``0.0413857528``, ``ln(1 + 0.0416 * 91/365) / (91/365)``; the
    #: fallback's 4.25% as ``0.0422764153``. See
    #: :mod:`corollary.pricing.rates`. Decision 19: derived greeks state which
    #: rate they used. ``None`` unless :attr:`iv_source` is ``derived`` -- a
    #: vendor IV used no rate of ours.
    risk_free_rate: JsonMoney | None = None
    #: Where :attr:`risk_free_rate` came from. ``None`` exactly when it is.
    risk_free_rate_source: RateProvenance | None = None
    #: The FRED observation's date -- the session it records, not when it was
    #: fetched -- so a stale rate reads as stale. ``None`` for ``default``.
    risk_free_rate_date: CalendarDate | None = None


class ChainSpec(ApiModel):
    """The display parameters of one underlying's chain.

    Mirrored from ``types.ts`` for contract completeness. :attr:`seed` is a
    Phase 1 fixture concept -- the seeded PRNG that generates a mock chain --
    and has **no server-side meaning**; a real chain comes from
    :class:`OptionContract` rows. Carried so the frontend type does not have
    to fork while the Markets page migrates.
    """

    symbol: str
    base_iv: JsonMoney
    #: Scales volume and open interest in the fixture generator.
    liquidity: JsonMoney
    seed: int


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------


class RiskLimit(ApiModel):
    """One of the five ceilings in CLAUDE.md rule 4.

    :attr:`min` and :attr:`max` are the **editable** range, not the enforced
    one. The engine enforces (rule 4); this range only stops the field
    accepting a value no ceiling could sensibly take.
    """

    key: RiskLimitKey
    label: str
    #: **Nullable, against ``types.ts``'s ``number``** -- and the nullability
    #: is the point rather than an oversight. ``None`` means **no ceiling is
    #: configured**: not zero, not the shipped default, and not an omitted row
    #: (the key is still served, because a page cannot say "no ceiling
    #: configured" about a row it never received).
    #:
    #: ``riskLimitFor`` already returns ``number | null`` for this reason, and
    #: the reason is not hypothetical: the two order tickets once did this
    #: lookup themselves with different fallbacks, ``?? 7`` in one and ``?? 0``
    #: in the other, so one reported a ceiling nobody had set and the other
    #: reported every trade as over-limit. The server must not be the third
    #: guesser. ``types.ts`` needs widening to ``number | null``; flagged
    #: rather than fixed, because it belongs to the frontend dispatch.
    value: JsonMoney | None
    unit: RiskLimitUnit
    min: JsonMoney
    max: JsonMoney
    #: What this ceiling constrains, in one line. "25%" says nothing about
    #: whether it is measured against equity or against the position.
    help: str


class AuditLogEntry(ApiModel):
    """One row of PRD §8.7's single log across risk, feed, notification and
    (Phase 3) watch-list changes.

    One log rather than three, because on a bad day the question is whether
    *anything* changed first.
    """

    id: str
    time: datetime
    category: AuditCategory
    #: The stored key -- ``max_risk_per_trade_pct``, not "Max risk per trade".
    #: The log stays a record of what changed rather than of how it was worded
    #: on the day.
    field: str
    previous_value: str
    new_value: str


class NotificationRoute(ApiModel):
    event: NotificationEvent
    bell: bool
    discord: bool


#: ``NotificationSeverity`` in ``web/src/lib/notifications.ts``, and
#: ``db.models.NOTIFICATION_SEVERITIES`` value for value.
NotificationSeverity: TypeAlias = Literal["critical", "warning", "info"]


class NotificationItem(ApiModel):
    """One bell entry -- ``Notification`` in ``types.ts``.

    ``detail`` is the stored ``body``, named for the TS field it fills. Three
    fields arrived with Phase 3's notifications, beyond the Phase 1 fixture
    shape, and ``types.ts`` declares them:

    * ``title`` -- the engine's own heading, which is **not** always the event
      label: a halt recorded after its fault cleared is titled so, and the
      label alone would read as a fault happening now.
    * ``severity`` -- stored as raised, so a later change to the frontend's
      severity map cannot recolour history.
    * ``correlation_id`` -- the decision's id, so a bell entry traces to the
      halt record and the log lines of the same event.
    """

    id: str
    time: datetime
    event: NotificationEvent
    severity: NotificationSeverity
    title: str
    detail: str
    #: The book it happened in, or ``None`` for an engine event that belongs
    #: to neither and shows in both.
    account: AccountMode | None
    read: bool
    correlation_id: str


class DataFeed(ApiModel):
    """One feed setting, mirroring one env var read only inside the provider.

    Feed names are configuration and never literals, which is exactly why they
    are selectable: upgrading the plan sets all three and changes nothing else
    in the code.
    """

    key: FeedKey
    env_var: str
    label: str
    value: str
    help: str


class DataSourceStatus(ApiModel):
    name: str
    status: DataSourceState
    detail: str


class ApiKeyPresence(ApiModel):
    """Presence of one credential, and nothing else about it.

    No value, no mask, no last-four. Rule 6: the UI never renders a key, and
    ``PK****4F2A`` renders four characters of one. Presence is the entire
    answer the server is allowed to give -- and the only one worth having,
    since a wrong key cannot be diagnosed by squinting at its suffix.
    """

    env_var: str
    purpose: str
    present: bool
    #: The live keys are *meant* to be absent until Phase 7, so their absence
    #: renders as a fact rather than a warning.
    optional: bool


# --------------------------------------------------------------------------
# News (Phase 3 step 4)
# --------------------------------------------------------------------------

#: ``Sentiment`` in ``types.ts``, value for value -- lower case on the wire;
#: ``SENTIMENT_LABEL`` is where the client capitalises it.
NewsSentiment: TypeAlias = Literal["bullish", "bearish", "neutral", "unclassified"]
#: ``SentimentTier`` in ``types.ts`` -- decision 17: the two Phase 3 sources,
#: and no ``llm`` member until Phase 4 builds a producer for it.
NewsSentimentTier: TypeAlias = Literal["rules", "vendor"]
#: ``Lookback`` in ``web/src/lib/news.ts`` (``LOOKBACKS``).
NewsLookback: TypeAlias = Literal["today", "3d", "1w", "2w", "all"]
#: ``watch`` (the default): watch-universe tickers plus ``MARKET``. ``all``:
#: everything retained (decision 21's narrowed default scope).
NewsScope: TypeAlias = Literal["watch", "all"]
#: ``NewsSort`` in ``web/src/lib/news.ts`` (``NEWS_SORT_LABEL``'s keys).
NewsSort: TypeAlias = Literal["newest", "oldest"]
#: ``sentiment_label.direction``: a stored label's direction. ``unclassified``
#: is the *absence* of a label, never a stored value.
NewsDirection: TypeAlias = Literal["bullish", "bearish", "neutral"]
#: ``sentiment_label.source`` (decision 13's demotion unit).
NewsLabelSource: TypeAlias = Literal["rules", "massive"]
#: A labelling source's audit status: its ``sentiment_source_status`` row
#: (decision 13), which only the audit run writes. ``unaudited`` until a run
#: has moved it -- never "not demoted": a source no run has judged has not
#: been passed. The client's *display only* suffix keys on ``demoted``.
NewsSourceStatus: TypeAlias = Literal["unaudited", "active", "demoted"]
#: The three discovery feeds (decision 21) whose freshness ``/movers`` reports.
DiscoveryFeedName: TypeAlias = Literal["alpaca_news", "finnhub_market", "massive_news"]
#: ``rules``: at least one rules reason. ``massive_only``: none. Rules rows
#: rank first (decision 21, confirmed by the owner as written in Q22).
MoverRankGroup: TypeAlias = Literal["rules", "massive_only"]
#: A discovery reason's direction: ``neutral`` never qualifies (decision 21).
MoverDirection: TypeAlias = Literal["bullish", "bearish"]
#: Why a feed item is filed under its ticker: ``tag`` -- a vendor tag on some
#: copy of the story; ``headline`` -- no copy is tagged to it, and a label is
#: (the rules tier names a company the headline mentions).
NewsAttribution: TypeAlias = Literal["tag", "headline"]


class NewsLabel(ApiModel):
    """One stored label on one (duplicate group, ticker), as ``GET /api/news`` serves it."""

    sentiment: NewsDirection
    tier: NewsSentimentTier
    source: NewsLabelSource
    #: The source's ``sentiment_source_status`` row, read once per request.
    source_status: NewsSourceStatus
    #: The pattern that fired, for a rules label; ``None`` for Massive.
    rule_id: str | None
    #: The rules tier's matched phrase, or Massive's own text verbatim.
    reasoning: str | None


class NewsItem(ApiModel):
    """One (canonical article, ticker) row -- ``NewsItem`` in ``types.ts``.

    The canonical row of a cross-vendor duplicate group is served once per
    ticker the group is tagged to **or labelled for**, naming the canonical
    row's publisher (decision 3). Beyond the TS shape, per the spec's *API*
    section -- *"the tier and source that produced it, and whether that source
    is demoted"* -- plus ``url`` and ``attributedBy``.

    **``attributedBy``.** ``tag`` when any copy of the story carries the
    ticker as a tag; ``headline`` when none does and a label does -- the rules
    tier attaches a label to any company the headline names, and decision 21
    expects most Finnhub market news to be untagged. A ``headline`` item is
    always labelled (it exists only because of its label), so the client can
    say the ticker came from the headline rather than the vendor. The story's
    tag rows are unchanged by it: a story tagged only ``MARKET`` keeps its
    ``MARKET`` item beside the ``headline`` one.

    **The displayed label (decision 4): rules, then vendor.** The labels for
    this ticker are read across every member of the duplicate group (a
    Massive insight sits on the Massive copy, a rules label on whichever
    copies carried the headline). When one source labelled several copies,
    the canonical row's label is used, else the lowest member id's --
    deterministic, never input order. ``sentiment`` is the rules label's
    direction if there is one, else Massive's, else ``unclassified``, and
    **``tier``, ``source`` and ``sourceStatus`` are ``None`` exactly when
    ``sentiment`` is ``unclassified``** (decision 17): no source labelled the
    item for that ticker, so none is named.

    ``otherLabel`` is the label that did **not** win display, when both
    sources labelled the item, and ``None`` otherwise. It is served so the
    client may show a disagreement; it never changes ``sentiment``.

    ``demoted`` is gone (Q22, *rejected: a boolean ``demoted: false`` in step
    5*): it would claim a source passed an audit that has never run.
    ``sourceStatus`` replaces it, ``unaudited`` until an audit run first
    moves it (a void can restore it).
    """

    #: ``"{canonical article id}:{ticker}"`` -- unique per row served.
    id: str
    #: The canonical row's publication time, aware UTC.
    time: datetime
    #: A ticker, or ``MARKET`` for a story tagged to no single name.
    ticker: str
    headline: str
    sentiment: NewsSentiment
    #: The canonical row's publisher. ``None`` when the vendor named none:
    #: the vendor is provenance, not a publisher, and is not substituted.
    publisher: str | None
    #: From the SPDR seed; ``Other`` outside it or with no seed; ``MARKET``
    #: files under ``Macro``.
    sector: str
    tier: NewsSentimentTier | None
    url: str
    #: The labelling source that produced ``sentiment``; ``None`` with no label.
    source: NewsLabelSource | None
    #: That source's audit status (Q22); ``None`` with no label.
    source_status: NewsSourceStatus | None
    #: The non-displayed label, when both sources labelled this item.
    other_label: NewsLabel | None
    #: ``tag`` or ``headline`` -- see the class docstring.
    attributed_by: NewsAttribution

    @model_validator(mode="after")
    def _labelled_exactly_when_classified(self) -> "NewsItem":
        """Decision 17: no tier, source or status exactly when ``unclassified``."""
        unlabelled = self.sentiment == "unclassified"
        if unlabelled and self.attributed_by == "headline":
            raise ValueError("a headline-attributed item exists only because it is labelled")
        named = (self.tier, self.source, self.source_status)
        if unlabelled and any(part is not None for part in named):
            raise ValueError("an unclassified item names no tier, source or source status")
        if not unlabelled and any(part is None for part in named):
            raise ValueError("a labelled item names its tier, source and source status")
        if unlabelled and self.other_label is not None:
            raise ValueError("an unclassified item has no other label")
        return self


class NewsFeed(ApiModel):
    """One page of ``GET /api/news``. Offset pagination.

    Offset rather than a cursor: the feed is newest-first and grows at the
    top, so a row arriving between two page requests shifts the second page
    by one -- a repeated row, never a lost one, and never a wrong one. That is
    cosmetic on a news feed, and the ``Page`` convention the activity table
    already uses is offset-shaped too.
    """

    items: list[NewsItem]
    #: Rows matching the query, not rows on this page.
    total: int
    limit: int
    offset: int
    has_more: bool
    lookback: NewsLookback
    scope: NewsScope
    sort: NewsSort
    #: The lookback's lower bound -- the start of an ET calendar date, as an
    #: aware UTC instant -- or ``None`` for ``all``.
    since: datetime | None
    #: ``False`` when the SPDR seed has not been built: every ticker files
    #: under ``Other`` (``MARKET`` still under ``Macro``), and the UI says why.
    sectors_available: bool
    seed_as_of: date | None


class NewsMoverEvidence(ApiModel):
    """One article a discovery reason rests on, with that label's own text."""

    article_id: int
    #: The canonical article's publication time, aware UTC.
    time: datetime
    #: The rules tier's matched phrase, or Massive's ``sentiment_reasoning``
    #: verbatim (decision 17: published as-is).
    reasoning: str | None


class NewsMoverReason(ApiModel):
    """One (source, rule, direction) a mover was flagged by (decision 21).

    Conflicting directions are separate reasons, side by side, never netted.
    """

    source: NewsLabelSource
    tier: NewsSentimentTier
    #: The source's audit status (Q22), served per reason so the Movers panel
    #: states its own sources' status rather than borrowing the feed's.
    #: ``unaudited`` until an audit run first moves it (a void can restore it).
    source_status: NewsSourceStatus
    #: The pattern that fired, for a rules reason; ``None`` for Massive.
    rule_id: str | None
    #: The pattern's family (``earnings``, ``guidance``, ...); ``None`` for Massive.
    family: str | None
    direction: MoverDirection
    #: Canonical article ids, newest first. Never empty.
    article_ids: list[int]
    #: The same articles, each with its label's reasoning, in the same order.
    evidence: list[NewsMoverEvidence]
    latest_at: datetime


class NewsMoverArticle(ApiModel):
    """A canonical article behind at least one of a mover's reasons."""

    id: int
    time: datetime
    headline: str
    url: str
    #: ``None`` when the vendor named none; never substituted.
    publisher: str | None


class NewsMover(ApiModel):
    """One *Movers in the news* row, in the server's rank order.

    The ADV and last close are the cached tradeability verdict's, exactly as
    stored. **``lastClose`` is a decimal string**, not a JSON number: it is
    displayed, never computed with, and a string carries the exact
    ``Decimal`` with no float on the path at all.
    """

    ticker: str
    #: From the SPDR seed; ``Other`` outside it or with no seed.
    sector: str
    rank_group: MoverRankGroup
    #: Rules first, then Massive; newest first within a source.
    reasons: list[NewsMoverReason]
    #: The distinct directions among the reasons, sorted. Two means the
    #: reasons disagree: shown side by side, never netted.
    directions: list[MoverDirection]
    #: Newest first.
    articles: list[NewsMoverArticle]
    article_count: int
    #: The newest qualifying article's time -- the within-group rank key.
    latest_at: datetime
    #: Average daily volume, shares, over ``advSessions`` completed sessions
    #: (20 for an established name; 1-20 for a recent listing, Q10/Q12).
    avg_volume: int
    adv_sessions: int
    #: The last completed session's close, a decimal string (``"41.20"``).
    last_close: str
    #: The session date the tradeability verdict is for (decision 21's cache
    #: is per ticker per session date), and when it was checked.
    tradeability_session_date: CalendarDate
    tradeability_checked_at: datetime


class DiscoveryFeedFreshness(ApiModel):
    """One discovery feed's freshness (decision 21's three firehoses).

    ``stale`` is true when the feed is not known to be delivering. Any one
    of these makes it so:

    * there is no running scheduler, or the scheduler has no such job;
    * the job's most recent completed outcome was a **failure**, or a
      **skip** (a run that completed without fault and fetched nothing -- no
      key configured, say -- so the feed is not being read);
    * the job has **stopped**: its task died, or its calendar ran out
      (``context_job_unscheduled``), so it has no next run and never will in
      this process;
    * **three of the job's own scheduled slots** (``STALE_AFTER_SLOTS`` in
      ``routes/news.py``, read from the job definition's schedule) have
      passed since the feed last delivered -- the later of ``lastSuccess``
      and ``lastIngestedAt`` -- or, when it has never delivered, since its
      current run started. That is what catches a run that hangs, a task that
      stopped without saying so, and a restart into a feed whose newest row
      is days old.

    A job that has not run yet in this process, with nothing stored or a
    recent row, is **not** stale -- there is no evidence of a fault -- and
    reads ``lastSuccess: null``.

    ``staleSince`` is the last time the feed's data was known good: the later
    of the job's ``lastSuccess`` and the newest stored row's ``ingestedAt``
    (the durable answer that survives a restart). ``None`` when not stale,
    and ``None`` for a stale feed that has **never delivered** anything.
    """

    feed: DiscoveryFeedName
    #: The scheduler job that polls it.
    job: str
    #: Whether a running scheduler carries this job.
    scheduled: bool
    last_success: datetime | None
    last_failure: datetime | None
    failing: bool
    #: When the newest stored row from this feed was written, UTC.
    last_ingested_at: datetime | None
    stale: bool
    stale_since: datetime | None


class DiscoveryEvaluation(ApiModel):
    """When discovery's inputs were last evaluated -- the tradeability cache."""

    #: The tradeability refresh job's name.
    job: str
    scheduled: bool
    last_success: datetime | None
    last_failure: datetime | None
    failing: bool
    #: The newest ``ticker_tradeability.checked_at`` stored, UTC: the last
    #: time any off-watch ticker was judged.
    last_checked_at: datetime | None


class NewsMovers(ApiModel):
    """``GET /api/news/movers``: decision 21's discovery candidates, ranked.

    **Two empty states, distinguishable from this body alone** (the spec's
    *Frontend -> News -- discovery*):

    * ``feedsStale`` true -- *"discovery feeds stale since {staleSince}"*:
      at least one of the three firehoses is not known to be polling, so an
      empty (or short) list may be missing names.
    * ``feedsStale`` false and ``items`` empty -- *"no off-watch-list name
      passed the filter since {since}"* (``since`` is the lookback's first
      instant; ``null`` for ``all``). ``signalled``, ``failedTradeability``
      and ``awaitingCheck`` say *why* it is empty: nothing signalled, every
      signalled name failed, or some are still awaiting their first check.

    ``evaluatedAt`` is when this list was derived (candidates are never
    stored), and ``evaluation`` is when the tradeability cache last judged a
    ticker. Every instant is aware UTC; the client formats it in
    ``America/New_York``, as ``NewsFeed.since`` already is.
    """

    items: list[NewsMover]
    lookback: NewsLookback
    since: datetime | None
    evaluated_at: datetime
    #: Off-watch tickers with a qualifying signal in the lookback.
    signalled: int
    #: Watched tickers that carried one, and are therefore not movers.
    watched_excluded: int
    failed_tradeability: int
    #: Signalled tickers with no cached tradeability verdict yet.
    awaiting_check: int
    feeds: list[DiscoveryFeedFreshness]
    feeds_stale: bool
    #: The earliest ``staleSince`` among the stale feeds **that have
    #: delivered** -- a stale feed that never delivered has no such instant
    #: and is left out here, reported in ``feeds`` with ``staleSince: null``.
    #: ``None`` when no feed is stale, or when every stale feed never
    #: delivered (``feedsStale`` is then still true).
    stale_since: datetime | None
    evaluation: DiscoveryEvaluation
    sectors_available: bool


class ManualWatch(ApiModel):
    """One active manual watch (``watch_symbol`` with no ``removed_at``)."""

    ticker: str
    added_at: datetime


class WatchList(ApiModel):
    """``GET /api/news/watch``: the manual watches and the universe they sit in."""

    #: Sorted by ticker.
    manual: list[ManualWatch]
    #: Every symbol the watch tier polls -- the universe less ``MARKET``.
    symbols: int
    #: What the cap counts (Q13): active manual watches, and nothing else --
    #: never the seed's leaders, the Markets list or positions.
    manual_count: int
    #: The manual-watch cap. Inclusive: the ``cap``-th manual watch is
    #: permitted, one more is a 409.
    cap: int
    #: Manual watches still addable: ``cap - manualCount``, floored at zero.
    remaining: int
    #: The last-known open-position underlyings, as the scheduler last set
    #: them; zero (and ``positionsAsOf`` null) before it ever has.
    position_underlyings: int
    positions_as_of: datetime | None
    #: True when the SPDR seed has not been built: no sector leaders are in
    #: the universe, so ``symbols`` is smaller than it will be. The cap and
    #: ``remaining`` are unaffected (Q13).
    seed_missing: bool
    #: False until the daily asset list has been fetched once; until then an
    #: add is refused with a 503 rather than accepted unvalidated.
    asset_list_available: bool
    asset_list_fetched_at: datetime | None


# --------------------------------------------------------------------------
# The News calendar (Phase 3 step 7)
# --------------------------------------------------------------------------


def _decimal_to_text(value: Decimal) -> str:
    """``format(value, "f")``: the exact digits, never an exponent, never a float."""
    return format(value, "f")


DecimalString: TypeAlias = Annotated[
    Decimal,
    PlainSerializer(_decimal_to_text, return_type=str, when_used="json"),
]
"""An exact ``Decimal`` that serializes as a JSON **string**.

Not :data:`JsonMoney`. That one is a display-boundary float for the money
figures Phase 2 sanctioned; a calendar figure (an EPS estimate of
``1.2350``, a CPI print, an IPO's offer range) is a reported number whose
digits are the fact, and a client that wants arithmetic on it parses the
string itself. ``format(value, "f")`` writes ``1E+2`` as ``100`` and keeps
trailing zeros, so the text is exactly what the store holds. Python mode
still yields the ``Decimal``.
"""

CalendarEventKind: TypeAlias = Literal[
    "earnings", "economic", "central-bank", "dividend", "geopolitical", "ipo"
]
"""``types.ts``'s ``CalendarEventType`` spellings, plus ``ipo`` (Q15)."""

CalendarSourceName: TypeAlias = Literal["finnhub", "alpaca", "fred", "seed", "manual"]
EarningsSessionName: TypeAlias = Literal["bmo", "amc", "dmh"]
IpoStatusName: TypeAlias = Literal["expected", "filed", "priced", "withdrawn"]

CalendarJobName: TypeAlias = Literal[
    "calendar_earnings",
    "calendar_ipo",
    "calendar_dividends",
    "calendar_releases",
    "calendar_central_banks",
]

CalendarJobState: TypeAlias = Literal[
    "scheduler_not_running",
    "not_scheduled",
    "never_run",
    "ok",
    "fresh_at_start",
    "skipped",
    "failing",
    "access_denied",
]
"""What a calendar job's last outcome was, from the scheduler's record.

* ``scheduler_not_running`` -- this app runs no context scheduler (a test
  app, or a scheduler that could not start); every row is as last written.
* ``not_scheduled`` -- a scheduler runs but has no such job.
* ``never_run`` -- scheduled, and no run has completed in this process yet.
* ``ok`` -- the newest outcome is a success.
* ``fresh_at_start`` -- the newest outcome is the start-up catch-up
  declining to fetch because the stored rows were written less than a day
  ago (by an earlier process). Calm, not a fault: ``freshAsOf`` is the
  newest row's write instant and the daily slot fetches as usual.
  ``lastSkipReason`` is ``None`` -- the scheduler's text is for its log.
* ``skipped`` -- the newest outcome is a skip (no key, nothing to fetch);
  ``lastSkipReason`` says why. Never a success: nothing was fetched.
* ``failing`` -- the newest outcome is a failure; ``lastErrorType`` names it.
* ``access_denied`` -- a failure whose type is ``CalendarAccessDenied``: a
  Finnhub 401/403, the premium refusal Q15 sends back to the owner rather
  than retrying around. Separate from ``failing`` so the panel can say
  *"not on this plan"* rather than *"try again"*.
"""

CalendarSeedGapKind: TypeAlias = Literal["no_file", "unpublished", "partial", "unreadable"]

CalendarValueState: TypeAlias = Literal["upcoming", "awaiting", "filled", "unavailable"]
"""An economic row's first-print state (spec R8), derived on every read, never stored.

``econ_values.VALUE_STATES``, member for member -- written out rather than
imported so this module keeps its one data-layer import, and
``tests/api/test_calendar_routes.py`` pins the two equal.

* ``upcoming`` -- before the release instant.
* ``awaiting`` -- released, no value stored yet, within seven calendar days.
* ``filled`` -- a first print is stored; ``prior``/``actual`` carry it.
* ``unavailable`` -- no value seven days on, or at once when FRED refuses the
  series' vintages; ``valueNote`` says which.
"""


class CalendarEventItem(ApiModel):
    """One live ``calendar_event`` row.

    ``types.ts``'s ``CalendarEvent`` plus what step 7 adds. ``date`` is the
    **Eastern** session the event falls on and is what grouping keys on;
    ``at`` is the instant (aware UTC) or ``None`` for an event that is a
    property of a day -- an ex-date, a BoJ decision, an earnings report the
    vendor gives only a session for.

    **Consensus.** ``consensus`` is ``"unavailable"`` on every ``economic``
    row and ``None`` on every other kind (Q3: no free source sells a release
    consensus, and the panel renders the string as *"not available"*). On an
    earnings row the consensus *is* ``estimate``, Finnhub's figure.

    **An economic row's figures** (U6f; spec R6, R7, R8) are the release's
    stored first print, never ``calendar_event.prior``/``.actual``, which
    the daily release-dates refresh nulls. ``prior`` and ``actual`` are
    rounded server-side in ``Decimal`` to the seed's ``decimals``
    (``ROUND_HALF_UP``, a negative zero written as zero), and are ``None``
    unless ``value_state`` is ``filled``. ``unit`` is the seed's
    ``unit_label`` (R6's "unitLabel" -- reused because the panel already
    renders ``prior``/``actual`` beside ``unit``). ``value_state`` and
    ``value_note`` are derived at the request's instant; both are ``None``
    on every other kind.
    """

    #: The integer row id, as a string -- ``types.ts`` keys rows by string.
    id: str
    date: CalendarDate
    at: datetime | None
    type: CalendarEventKind
    title: str
    ticker: str | None
    source: CalendarSourceName
    #: True only for ``source == "manual"`` rows (decision 9): the only rows
    #: ``PUT``/``DELETE /api/calendar/manual/{id}`` accept.
    editable: bool
    #: Earnings only: ``bmo``/``amc``/``dmh`` (decision 7), rendered as a
    #: session label and never as a time. ``None`` when the vendor gave none.
    session: EarningsSessionName | None
    estimate: DecimalString | None
    prior: DecimalString | None
    actual: DecimalString | None
    #: Economic rows only (R8); ``None`` on every other kind.
    value_state: CalendarValueState | None
    #: Economic rows: ``computed from FRED's levels: <SERIES>`` when
    #: ``filled``, the reason when ``unavailable``, ``None`` while
    #: ``upcoming`` or ``awaiting``. ``None`` on every other kind.
    value_note: str | None
    consensus: Literal["unavailable"] | None
    unit: str | None
    #: IPO only (Q15). Each may be ``None`` -- Finnhub leaves most of them
    #: null on a ``filed`` row.
    exchange: str | None
    shares: int | None
    price_low: DecimalString | None
    price_high: DecimalString | None
    ipo_status: IpoStatusName | None


class CalendarDay(ApiModel):
    """The events of one Eastern date, in display order (all-day rows first)."""

    date: CalendarDate
    events: list[CalendarEventItem]


class CalendarSeedGapNotice(ApiModel):
    """Something the panel must say about one central bank in one year (decision 8).

    ``unreadable`` is a committed seed file that failed validation: no bank
    is named (``bank`` is ``None``) because the whole year is unreadable.
    """

    bank: str | None
    year: int
    kind: CalendarSeedGapKind
    reason: str
    #: ``partial`` only: the first date the seed covers.
    covers_from: CalendarDate | None


class CalendarJobNotice(ApiModel):
    """One calendar job's freshness, for *"stale since HH:MM"* and *"absent because"*.

    All instants aware UTC; ``None`` is "never, in this process". The
    scheduler's records are in memory, so a restart resets them -- the rows
    themselves persist, and ``rowsInRange`` counts what is stored.
    """

    job: CalendarJobName
    #: The ``type`` values this job writes.
    kinds: list[CalendarEventKind]
    state: CalendarJobState
    #: ``state == "access_denied"``, stated on its own so a client need not
    #: know which error type means a premium refusal.
    access_denied: bool
    last_success: datetime | None
    last_failure: datetime | None
    #: The exception's class name only -- never its text.
    last_error_type: str | None
    last_skipped: datetime | None
    #: Why the newest skip fetched nothing; ``None`` unless ``state`` is
    #: ``skipped`` or the skip predates a later outcome.
    last_skip_reason: str | None
    #: ``fresh_at_start`` only: the newest stored row's write instant.
    fresh_as_of: datetime | None
    next_run: datetime | None
    #: The last Eastern date the newest known fetch asked its vendor about:
    #: the fetch's own date plus the job's horizon. ``None`` when nothing is
    #: known to have been fetched. Dates after it have not been asked about,
    #: so an empty range there is "not covered", never "none".
    covered_through: CalendarDate | None
    #: Rows of ``kinds`` in the requested range, after soft deletes.
    rows_in_range: int
    #: One sentence for the panel, times in ``America/New_York``.
    message: str


class CalendarNotices(ApiModel):
    """Everything the panel must say aloud beside the rows.

    An economic row's missing figure is said on the row itself
    (``valueState``/``valueNote``), so there is no range-wide notice for it.
    """

    seed_gaps: list[CalendarSeedGapNotice]
    jobs: list[CalendarJobNotice]


class CalendarRange(ApiModel):
    """``GET /api/calendar?from&to``: the live rows of an Eastern date range."""

    #: The requested range, inclusive on both ends, as Eastern dates.
    start: CalendarDate
    end: CalendarDate
    #: The widest range the route serves, in dates counted inclusively.
    max_span_days: int
    #: Only dates with at least one event, ascending.
    days: list[CalendarDay]
    total: int
    notices: CalendarNotices


class ManualCalendarEventRequest(ApiModel):
    """The body of ``POST``/``PUT /api/calendar/manual``: a geopolitical note.

    ``PUT`` replaces all three fields -- an omitted ``at`` makes the row
    date-only. Every field is validated again by the store
    (:func:`corollary.data.calendar_event.check_title` and ``check_when``):
    ``at`` must carry an offset, and its Eastern date must be ``date``.
    ``extra="forbid"`` (the base model) refuses a ``kind``, ``source`` or
    ``ticker`` the client tried to set -- the server assigns those.
    """

    title: str
    date: CalendarDate
    at: AwareDatetime | None = None

    @field_validator("date", mode="before")
    @classmethod
    def _date_text(cls, value: object) -> object:
        """``YYYY-MM-DD`` text only: never a timestamp number or a datetime string.

        Pydantic's lax ``date`` would take ``1760400000`` or
        ``2026-10-14T00:00:00`` and pick a day for the client; a calendar
        date is written as one, or refused.
        """
        if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
            raise ValueError("date must be a YYYY-MM-DD calendar date")
        return value

    @field_validator("at", mode="before")
    @classmethod
    def _at_text(cls, value: object) -> object:
        """An ISO 8601 instant with a date, a time and an offset, or null.

        Never a number, and never a numeric string: Pydantic's lax datetime
        reads ``"1792155600"`` as a Unix timestamp and would pick the
        instant for the client. A date with no time, or a time with no
        offset, is refused here too rather than guessed.
        """
        if value is None:
            return value
        if not isinstance(value, str) or not _ISO_INSTANT.fullmatch(value):
            raise ValueError(
                "at must be an ISO 8601 timestamp with a date, a time and an "
                "offset (YYYY-MM-DDTHH:MM[:SS]Z or +HH:MM), or null"
            )
        return value

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        """Trimmed, non-blank, at most ``TITLE_MAX``, and one line of printable text.

        Rule 4's spirit: the title is client text that lands in a stored row
        and in a Discord message, so a control character (a newline that
        forges a second line, an escape) is refused rather than kept.
        Messages never quote the value back.
        """
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("a calendar entry needs a non-blank title")
        if len(trimmed) > TITLE_MAX:
            raise ValueError(f"the title is longer than {TITLE_MAX} characters")
        if any(not character.isprintable() for character in trimmed):
            raise ValueError("the title must be one line of printable text")
        return trimmed


# --------------------------------------------------------------------------
# Engine state
# --------------------------------------------------------------------------


class EngineStateResponse(ApiModel):
    """The engine's halt state and its start marker.

    ``halted`` is the cold-start default: the engine comes up halted until the
    opening snapshot succeeds, and rule 9 requires an explicit human resume
    out of any halt -- never an automatic one on reconnect.
    """

    halted: bool
    halted_reason: str | None
    halted_at: datetime | None
    #: First-ever-start marker, written once and never rewritten. The equity
    #: curve is Alpaca's; this is where Corollary starts being responsible for
    #: it, so the chart cannot claim credit for pre-Corollary trading.
    t0: datetime | None


class HaltRequest(ApiModel):
    """Why the engine is being halted.

    Required and non-empty. Rule 8's standard -- record the rule, the inputs
    and the timestamp -- has nothing to record if a halt may be reasonless,
    and "the engine is halted and nobody knows why" is the state this field
    exists to prevent.
    """

    #: Bounded at the width of ``engine_state.halted_reason``. A longer reason
    #: is a 422 rather than a value the database silently reshapes.
    #:
    #: The route then scrubs it (``corollary.wire.operator_text``) before it
    #: is stored, logged or notified -- this bound is on what was *typed*, and
    #: the scrub re-bounds what is *kept*.
    reason: str = Field(min_length=1, max_length=256)

    @field_validator("reason")
    @classmethod
    def _reason_has_words(cls, value: str) -> str:
        """Refuse a reason that is only whitespace.

        ``min_length=1`` admits ``"   "``, which records a halt nobody can
        explain -- the exact state this field exists to prevent. Stripped
        with ``str.strip()``, so Unicode whitespace (a no-break space) counts
        as empty too. The value itself is returned untouched.
        """
        if not value.strip():
            raise ValueError("a halt reason must contain more than whitespace")
        return value


# --------------------------------------------------------------------------
# Websocket frames
# --------------------------------------------------------------------------
#
# The browser socket's contract, decided 2026-09-13 and recorded in the Phase
# 2 design spec under step 8d: **the socket carries quotes and
# ``trade_updates`` only.** Engine state and notifications are polled at 15s
# and must never ride it. Two reasons, both load-bearing:
#
# * Rule 9 halts *because* the socket closed, so a halt notification cannot
#   arrive on the thing that just died.
# * A broken **client** socket has to stay distinguishable from a **halted
#   engine**, or a human presses Resume on an engine that was never halted.
#
# So a third server frame kind is a decision, not an addition. ``error`` is
# the only one here beyond the two, and it is not engine state: it reports
# what *this connection* did wrong, which is what an HTTP 4xx reports and it
# carries the same :class:`ApiErrorBody`.
#
# Every frame is tagged with ``type`` and nests its payload under a key named
# after the tag, so reading the wrong payload is a missing key rather than a
# plausible object with absent fields. ``tests/api/test_ws.py`` pins the set
# of kinds.


class WsQuote(ApiModel):
    """A best bid and offer, as it leaves the vendor stream.

    Mirrors :class:`~corollary.data.providers.interface.Quote` field for
    field, because the vendor half's job is to hand this layer a domain
    ``Quote`` and nothing else. One symbol, one price, one source -- the
    invariant CLAUDE.md states for the frontend's ``underlyings`` map, held
    here by the fan-out rather than by convention.

    **No ``mid``.** The midpoint is a derivation the client can make from the
    two sides it already has, and the judgement worth keeping -- a crossed
    quote has *no* midpoint, because a bid above an ask is a data error rather
    than a tradeable market -- lives on ``Quote.mid``, where the vendor half
    reads it. A second copy on the wire is a second thing to disagree with the
    first.
    """

    #: OCC for a contract, a plain ticker for an underlying. This socket
    #: carries both; which of the two vendor sockets it arrived on is not the
    #: browser's business.
    symbol: str
    #: ``None`` when that side of the book is empty. Alpaca sends ``0``, which
    #: it documents as *"the security has no active bid"* -- a zero here would
    #: claim someone is bidding nothing.
    bid: JsonMoney | None
    ask: JsonMoney | None
    bid_size: int
    ask_size: int
    #: The **vendor's** observation timestamp, never the client's clock and
    #: never the server's receive time. Design spec decision 18: the browser
    #: resolves two writers into one quote map by comparing this, and a
    #: receive-time stamp would make the resolution depend on which hop was
    #: slower.
    at: datetime


class WsTradeUpdate(ApiModel):
    """One ``trade_updates`` event: what happened to an order.

    Alpaca's ``trade_updates`` stream, flattened. Every field below maps to
    something the vendor sends -- the event, its timestamp, and the order it
    concerns -- so the vendor half has nothing to invent.

    Not a notification and not engine state. This is the broker telling us
    about an order we placed; a *halt* is Corollary telling the human about
    itself, and that goes out on the 15s poll for the reason in this section's
    header.
    """

    #: The vendor's event name: ``new``, ``fill``, ``partial_fill``,
    #: ``canceled``, ``rejected``, ``expired`` and a dozen more.
    #:
    #: **A free string, deliberately**, on the same reasoning as
    #: :attr:`~corollary.engine.execution.interface.Order.status`: the vendor's
    #: set is open, and a ``Literal`` that has not heard of ``calculated``
    #: turns a real fill notice into a validation error on the way through.
    event: str
    #: The vendor's timestamp for the event, not our receive time.
    at: datetime
    order_id: str
    #: Empty on an ``mleg`` parent, where the parent is the *structure* and
    #: the legs are the instruments.
    symbol: str
    #: The order's status *after* this event. Free string, same reasoning as
    #: :attr:`event`.
    status: str
    #: Corollary's four-way action, resolved server-side from the vendor's
    #: ``position_intent``. ``None`` on an ``mleg`` parent, which carries no
    #: intent at all -- guessing one there is how a buy-to-close gets booked
    #: as a new lot and doubles a position the account already holds.
    action: OrderSide | None
    #: The order's total quantity in contracts. ``None`` where the vendor
    #: sends none, which an ``mleg`` parent does.
    quantity: int | None
    #: Cumulative filled quantity, which is the figure that says whether a
    #: partial fill is still working.
    filled_quantity: int
    #: This event's own execution price and size, present on a fill or a
    #: partial fill and ``None`` on every other event.
    fill_price: JsonMoney | None
    fill_quantity: int | None
    #: **Signed on an ``mleg`` parent**: a negative average fill price is a
    #: net *credit*. The sign is the fact, not a presentation choice -- see
    #: ``Order.filled_avg_price``.
    filled_avg_price: JsonMoney | None
    #: The resulting position size, signed, as the broker sees it. Carried
    #: because rule 9 exists: reconnecting into an unverified position state
    #: is how a bot doubles a position it already holds, and this is the
    #: broker's own answer to what it holds.
    position_quantity: int | None


class WsQuoteFrame(ApiModel):
    """A quote, tagged."""

    type: Literal["quote"] = "quote"
    quote: WsQuote


class WsTradeUpdateFrame(ApiModel):
    """A ``trade_updates`` event, tagged."""

    type: Literal["trade_update"] = "trade_update"
    update: WsTradeUpdate


class WsErrorFrame(ApiModel):
    """A stated condition on a socket that has no status code to carry one.

    The body is :class:`ApiErrorBody` in the same position it occupies in
    :class:`ApiErrorResponse`, so ``api.ts`` parses one error shape everywhere
    and branches on one vocabulary of codes. That is the whole reason it nests
    under ``error`` rather than flattening: over HTTP the envelope *is* the
    response, and a client holding two error parsers uses the wrong one on the
    day it matters.

    **A refusal does not close the socket.** Closing would make a rejected
    subscription look exactly like a dead connection, which is the confusion
    this contract exists to prevent.
    """

    type: Literal["error"] = "error"
    error: ApiErrorBody


WsServerFrame: TypeAlias = Annotated[
    WsQuoteFrame | WsTradeUpdateFrame | WsErrorFrame,
    Field(discriminator="type"),
]
"""Everything the server may send on ``/api/ws``. Three kinds, discriminated.

Discriminated rather than merely tagged: a client that has to infer the kind
from which fields are present infers wrongly the first time a payload gains a
nullable field, and one of these kinds is about money.
"""


class WsSubscribeRequest(ApiModel):
    """The client naming the symbols whose **quotes** it wants.

    A delivery filter on this connection and nothing more. It does **not**
    reach the vendor sockets: which symbols Corollary streams from Alpaca is
    decided by ``engine/stream.py``'s two budgets in priority order, and a
    client-supplied list is admitted there at the lowest priority there is --
    see :class:`WsMarketsVisibleRequest`, which is the message that feeds it.
    A browser asking for a *delivery filter* has never been a reason to spend
    a stream slot, and still is not.

    ``symbols`` has **no default**, on the same reasoning
    ``plan_stream_subscriptions`` gives for its two lists: an omitted list is
    a silent choice. ``null`` means *every symbol the fan-out publishes* and
    spells itself, which reads differently from a forgotten field.

    Applied **whole or not at all**. One malformed symbol refuses the entire
    message and leaves the previous filter in place, for the reason
    ``stream.py`` refuses a partial subscription: the client would believe it
    is watching a list it is not watching.
    """

    type: Literal["subscribe"] = "subscribe"
    symbols: list[str] | None


class WsMarketsVisibleRequest(ApiModel):
    """The Markets viewport hint: which rows the client says are on screen.

    Decision 18. The engine owns the socket, so the *client* is the only
    thing that knows which Markets rows a human is looking at, and the ~22
    equity stream slots left after a full book of position underlyings are
    worth spending on them. The client sends this debounced on a settled
    viewport, and only when the set actually differs -- every resubscribe is
    a gap in the marks.

    **It is a hint, and it can only ever occupy the lowest tier.** It becomes
    :attr:`~corollary.engine.stream.SubscriptionPriority.MARKETS_VISIBLE`
    units and nothing else. There is no priority field and no stream field,
    because there is no other priority or stream this could take: a client
    that could outrank a held contract could make a position mark stale by
    scrolling, which is rule 4 -- the engine enforces, the UI displays --
    applied to a stream budget. Churn is harmless by construction: every
    Markets row is polled anyway, so losing a slot costs freshness, never a
    price.

    ``symbols`` are **equity tickers**. An OCC contract here is a caller bug
    rather than a chain subscription; pointing this tier at option contracts
    is Phase 4 work (U7) with its own producer. The list has no default and
    is not nullable -- an empty list is *nothing is on screen*, which is what
    scrolling away or leaving the page means, and it spells itself. The
    length is bounded server-side at
    :data:`~corollary.engine.runtime.MAX_MARKETS_VISIBLE_SYMBOLS`; the bound
    is checked in ``routes/ws.py`` rather than here so that the refusal can
    name it, the way ``subscribe``'s does.

    Applied **whole or not at all**, like ``subscribe``: one bad entry
    refuses the message and the previous hint stands.

    **A refusal is always stated, and the client must handle it.** There is
    no acknowledgement frame -- the server frame contract has three kinds and
    a fourth would be the thing it exists to forbid -- so silence means the
    hint landed and an
    :class:`WsErrorFrame` with ``code="subscription_refused"`` means it did
    not. Both validators can produce one: the transport's shape and bound
    checks here, and the engine's own, which are **narrower** (a viewport row
    is an equity ticker of at most 16 characters, while this endpoint's shape
    filter must also admit a 21-character OCC contract for ``subscribe``). A
    client that treats no-reply as success will therefore be wrong about the
    band between them, which is why the engine's refusal is forwarded rather
    than logged and dropped.
    """

    type: Literal["markets_visible"] = "markets_visible"
    symbols: list[str]


WsClientFrame: TypeAlias = WsSubscribeRequest | WsMarketsVisibleRequest
"""Everything a client may send. Two kinds: a delivery filter and a hint.

An alias rather than a bare model, because the two are genuinely different
questions. ``subscribe`` decides what this **connection** is delivered;
``markets_visible`` is an input to what Corollary subscribes to **from the
vendor**, at the lowest priority there is. The name is what the transport
dispatches on, and conflating them would let scrolling the Markets page
change what a position row receives.
"""


# --------------------------------------------------------------------------
# GET /api/settings/sentiment, POST /api/settings/sentiment/audit
# --------------------------------------------------------------------------

#: ``sentiment_accuracy.window`` (``db.models.SENTIMENT_WINDOWS``).
SentimentWindow: TypeAlias = Literal["1h", "1d"]
#: ``sentiment_accuracy.basis`` (``db.models.ACCURACY_BASES``):
#: ``trailing_28d`` is what demotion is judged on, ``since_demotion`` what
#: re-promotion is judged on (decision 13).
SentimentAccuracyBasis: TypeAlias = Literal["trailing_28d", "since_demotion"]
#: ``audit_run.trigger`` (``db.models.AUDIT_RUN_TRIGGERS``).
AuditRunTrigger: TypeAlias = Literal["scheduled", "manual"]
#: ``audit_run.status`` (``db.models.AUDIT_RUN_STATUSES``).
AuditRunStatus: TypeAlias = Literal["running", "succeeded", "failed"]
#: Which transition a source's sample counts toward: an ``unaudited`` or
#: ``active`` source can be demoted (or first promoted), a ``demoted`` one
#: re-promoted. Decision 13.
SentimentEligibilityKind: TypeAlias = Literal["demote", "repromote"]


class SentimentCounts(ApiModel):
    """One ``sentiment_accuracy`` row's counts. **No percentage**: the
    client derives one, so no rounded figure travels beside its numbers.

    ``graded`` is graded **directional** labels -- the accuracy denominator
    and what the 30 / 100 floors count; ``correct`` is at most ``graded``;
    ``neutral`` is graded neutral labels, in neither (Q5).

    ``sessions`` is how many distinct sessions the ``graded`` labels span,
    the count the five-session floor reads (R3). It is each scope's own
    stored figure: the ``watch`` and ``discovery`` counts do **not** sum to
    the combined one, since one session can hold a label of each. ``null``
    means the row was written before that floor existed and carries no
    count -- never read it as meeting the floor.
    """

    graded: int
    correct: int
    neutral: int
    sessions: int | None


class SentimentWindowAccuracy(ApiModel):
    """One window on one basis, from one run: the combined figure and its split.

    ``combined`` is ``scope = all``, the only figure a transition reads.
    ``watch`` and ``discovery`` are decision 12's display-only split, which
    sum to it.
    """

    window: SentimentWindow
    basis: SentimentAccuracyBasis
    combined: SentimentCounts
    watch: SentimentCounts
    discovery: SentimentCounts


class SentimentWindowProgress(ApiModel):
    """One window's progress toward its floors: ``needed`` more graded labels,
    ``0`` once ``graded`` has reached it; ``sessionsNeeded`` more distinct
    sessions, ``0`` once ``sessions`` has reached ``sessionFloor`` (R3).

    ``sessions`` and ``sessionsNeeded`` are ``null`` together, exactly when
    the row predates the session floor: a shortfall from a count nobody took
    would be a number nobody counted.
    """

    window: SentimentWindow
    graded: int
    needed: int
    sessions: int | None
    sessions_needed: int | None

    @model_validator(mode="after")
    def _sessions_needed_exactly_when_counted(self) -> "SentimentWindowProgress":
        if (self.sessions is None) != (self.sessions_needed is None):
            raise ValueError("sessions and sessions_needed are null together or not at all")
        return self


class SentimentEligibility(ApiModel):
    """Whether a source may transition at the next run, as of the last one.

    ``kind`` follows the status: ``demote`` for ``unaudited`` / ``active``
    (floor 30, ``trailing_28d``), ``repromote`` for ``demoted`` (floor 100,
    ``since_demotion``). ``sessionFloor`` is the distinct sessions each
    window needs beside its label floor, on either kind --
    ``audit.MIN_ELIGIBLE_SESSIONS``, served so no client restates it.
    ``eligible`` is every window at or over ``floor`` **and** at or over
    ``sessionFloor``, with a ``null`` session count never eligible; it is
    the engine's own rule (``audit.window_is_eligible``), so Settings never
    calls a source eligible that the engine would judge ineligible.
    Eligible means the floors are met, which a transition needs and which
    does not make one: an eligible source at 61% stays active, inside the
    52-66% band. ``asOfRunId`` is the run the counts come from; ``null`` when no run has
    counted anything on this basis yet -- no run has succeeded, or the latest
    one is the run that demoted the source, so nothing is graded *since*.
    Every window then reads ``graded: 0`` and ``sessions: 0``, with
    ``sessionsNeeded`` the whole ``sessionFloor``, which are counts, not
    guesses.
    """

    kind: SentimentEligibilityKind
    basis: SentimentAccuracyBasis
    floor: int
    session_floor: int
    eligible: bool
    windows: list[SentimentWindowProgress]
    as_of_run_id: int | None


class SentimentSourceAudit(ApiModel):
    """One labelling source in the self-audit (decisions 12 and 13).

    ``changedAt`` is ``null`` exactly while ``unaudited``: the source has
    **never been audited**, and ``neverAudited`` says so in words, rather
    than a date anyone invented. ``statusMissing`` is ``true`` when the
    source has **no** ``sentiment_source_status`` row at all -- a damaged
    database, since both are seeded. ``status``, ``changedAt`` and
    ``neverAudited`` are then a display fallback (``unaudited``), not a
    record, and claim nothing. ``reason`` is the latest transition's, as
    the run wrote it. ``accuracy`` is ``accuracyRun``'s rows for this
    source -- the newest **succeeded, non-voided** run -- every basis that
    run computed, ordered by window then basis; empty when no standing run
    has succeeded.
    """

    source: NewsLabelSource
    status: NewsSourceStatus
    changed_at: datetime | None
    never_audited: bool
    status_missing: bool
    reason: str | None
    accuracy: list[SentimentWindowAccuracy]
    eligibility: SentimentEligibility


class AuditRunSummary(ApiModel):
    """One ``audit_run`` row. ``finishedAt`` is ``null`` exactly while ``running``."""

    id: int
    trigger: AuditRunTrigger
    status: AuditRunStatus
    started_at: datetime
    finished_at: datetime | None


class VoidedAuditRun(ApiModel):
    """One ``audit_run`` row voided by ``scripts/void_audit_run.py`` (remainder
    spec R4, migration 0018).

    ``voidedAt`` is when it was voided, aware UTC. ``reason`` is the stored
    ``void_reason``, verbatim: the owner's words, as given to the script.
    Display only -- no route voids, demotes or re-promotes (R4, parent Q6).
    The run's ``status`` still records what it did; this records that it no
    longer stands.
    """

    id: int
    voided_at: datetime
    reason: str


class SentimentAuditStatus(ApiModel):
    """``GET /api/settings/sentiment``.

    **A voided run never appears in ``lastRun`` or ``accuracyRun``** (R4
    step 3: every reader excludes voided runs). ``lastRun`` is the newest
    **non-voided** run in any state; ``accuracyRun`` the newest
    **non-voided succeeded** one. Every source's accuracy figures and its
    eligibility come from ``accuracyRun``, so once the newest run is voided
    they come from the standing run before it, or there are none -- both
    ``null`` when no run stands. A voided run's ``sentiment_accuracy`` rows
    stay stored and are never served.

    ``voidedRuns`` lists every voided run, **newest void first** (by
    ``voidedAt``, then ``id``), and is empty -- never ``null`` -- when
    nothing has been voided.

    ``nextRunAt`` is the scheduled job's next slot, ``null`` with no
    scheduler running. ``manualAvailableAt`` is when the once-an-hour manual
    limit next admits a run, ``null`` when it admits one now. A voided
    manual run still counts toward it: the limit is on how often a run
    starts, not on whether it stands. Display only: the ``POST`` enforces
    the limit itself (rule 4).
    """

    sources: list[SentimentSourceAudit]
    last_run: AuditRunSummary | None
    accuracy_run: AuditRunSummary | None
    voided_runs: list[VoidedAuditRun]
    next_run_at: datetime | None
    manual_available_at: datetime | None


class SentimentAuditStarted(ApiModel):
    """``POST /api/settings/sentiment/audit``'s 202.

    The run has committed its ``running`` ``audit_run`` row -- ``runId`` is
    that row's id -- and is grading on the engine's event loop; it takes
    minutes, so its outcome is read from ``GET /api/settings/sentiment``'s
    ``lastRun``, never waited for here.
    """

    status: Literal["started"] = "started"
    trigger: Literal["manual"] = "manual"
    run_id: int
    requested_at: datetime


# --------------------------------------------------------------------------
# The confirmed Cash session (rule 5)
# --------------------------------------------------------------------------


class CashSessionConfirm(ApiModel):
    """``POST /api/account/cash-session``'s body: what the confirm dialog showed.

    ``accountNumber`` is the **masked** number (``••••1234``) the dialog read
    from ``GET /api/account?account=cash`` -- ``accountNumberMasked`` there.
    The full number is never sent to the browser, so it cannot be echoed. The
    server reads the live account itself and refuses unless the two match
    (rule 4: a value from the client is a claim, never a fact). Bounded so a
    pasted essay is a 422, not a log line.
    """

    account_number: str = Field(min_length=1, max_length=64)


class CashSessionState(ApiModel):
    """The engine's Cash session: ``GET``, and a successful ``POST``.

    ``active`` false means every other field is ``None``. Active means a
    human confirmed the live account ``accountNumberMasked`` at
    ``confirmedAt``, and ``balance`` is that account's **equity as the server
    read it at that confirmation** -- a decimal string, never a JSON number,
    and never re-read by ``GET``. The session is in memory only: a restart has
    none (rule 5).
    """

    active: bool
    account_number_masked: str | None
    confirmed_at: datetime | None
    balance: DecimalString | None


# --------------------------------------------------------------------------
# The Fear & Greed composite and Market Pulse (Phase 3 step 8, U7)
# --------------------------------------------------------------------------
#
# Spec ``2026-11-17-phase-3-step-8-composite.md``, *Design -> API* and C8-C11,
# C14, C15. Everything here is derived on read by
# ``corollary.data.macro.composite.read_composite`` over stored rows; nothing
# is stored that these models carry except each component's latest raw value.

#: C1's orientation, said in words: which way a higher raw value points.
CompositeOrientation: TypeAlias = Literal["greed_up", "fear_up"]
#: ``ExclusionReason``'s values, as U2 defines them (rule 8).
CompositeExclusion: TypeAlias = Literal["forming", "stale", "no_variance", "no_value"]
#: ``UnavailableReason``'s values: no Alpaca row at all, or rows but nothing usable.
CompositeUnavailableCode: TypeAlias = Literal["no_rows", "no_usable_components"]


class CompositeSummary(ApiModel):
    """The composite's head: the four fields News and Pulse both print (C10).

    One type, built by one function (``corollary.api.composite.composite_summary``)
    for both routes, so "Pulse agrees with the gauge to the digit" holds by
    construction. :class:`Composite` extends it; Pulse embeds it bare.
    """

    as_of: CalendarDate | None
    composite: int | None
    components_averaged: int
    components_total: int


class CompositePrevious(ApiModel):
    """C9: the composite as of the session before ``asOf``, by the same function."""

    as_of: CalendarDate
    composite: int | None
    components_averaged: int


class CompositeComponent(ApiModel):
    """One of the seven components, always present (rule 8).

    ``raw_value`` is the component's **latest** raw value, for display only
    (C15) -- never a series. ``raw_label`` says it in words. Both are ``None``
    when the component has no value (``no_value``).

    ``lag_sessions`` is 0 or 1 when the component is averaged; a ``stale``
    one reports its actual lag. ``z`` is unoriented and is rounded to
    :data:`~corollary.api.composite.Z_DISPLAY_QUANTUM` *for display*: the
    score beside it was computed from the unrounded value, and nothing reads
    this one back.
    """

    key: str
    name: str
    #: What the row is a proxy of, in a sentence (C2).
    description: str
    #: The thing the component stands in for -- C2's *Proxy of* column.
    proxy_of: str
    #: What is actually measured, on this plan's data.
    proxy: str
    #: The stored row's source, e.g. ``alpaca_daily:sip`` or ``fred:VIXCLS``.
    source: str | None
    raw_value: JsonMoney | None
    raw_label: str | None
    value_date: CalendarDate | None
    lag_sessions: int | None
    observations: int
    forming_needs: int
    forming: bool
    z: JsonMoney | None
    score: int | None
    orientation: CompositeOrientation
    excluded_reason: CompositeExclusion | None
    #: U2's words for the exclusion, naming its inputs. ``None`` when averaged.
    excluded_detail: str | None
    members: int | None
    universe_as_of: CalendarDate | None


class Composite(CompositeSummary):
    """``GET /api/news/composite``: the head (C10), the as-of rule (C8, C14), C9, seven rows."""

    expected_as_of: CalendarDate
    #: C14: ``asOf`` is older than ``expectedAsOf``. Derived from the rows and
    #: the calendar, never from the scheduler's in-memory status.
    stale: bool
    #: C8 (Q28 b): an averaged component lags ``asOf`` by one session.
    provisional: bool
    #: Names each lagged component and its date. ``None`` when not provisional.
    provisional_note: str | None
    #: Why there is no composite, in words. ``None`` when there is one.
    unavailable_reason: str | None
    #: The same, as a code a client can branch on.
    unavailable_code: CompositeUnavailableCode | None
    previous: CompositePrevious | None
    #: Points, only when both days average the same component set (C9).
    change: int | None
    #: ``"component set changed"`` when they do not.
    change_note: str | None
    #: The newest ``computed_at`` among the rows in ``asOf``'s windows.
    computed_at: datetime | None
    components: list[CompositeComponent]


class PulseUnavailable(ApiModel):
    """A Pulse card with nothing to show, and why (rule 8: never silence)."""

    unavailable_reason: str


class PulseVix(ApiModel):
    """C11: the newest non-missing ``VIXCLS`` close, and the change against the one before.

    ``intraday`` is always ``False``: this plan has no intraday VIX source
    (C5), and the card says *last close*. ``previous_close`` and ``change``
    are ``None`` when only one observation is stored.
    """

    close: JsonMoney
    previous_close: JsonMoney | None
    change: JsonMoney | None
    date: CalendarDate
    intraday: Literal[False]
    source: str


class PulseTopSector(ApiModel):
    """C11: the best of the eleven sector funds today, from one snapshot request.

    Ranked by the Markets table's change rule; ties by symbol. ``answered``
    is how many of ``of`` funds had a price and a previous close.
    ``session_date`` is the session of the winning fund's daily bar (``None``
    if its snapshot carried none). ``feed`` is the configured snapshot feed
    the provider reports, never a literal; ``None`` from a provider that does
    not report one.
    """

    etf: str
    sector: str
    change_pct: JsonMoney
    session_date: CalendarDate | None
    answered: int
    of: int
    feed: str | None


class MarketPulse(ApiModel):
    """``GET /api/markets/pulse``: three cards, each independently available."""

    vix: PulseVix | PulseUnavailable
    #: The same type and the same function as News's head (C10).
    composite: CompositeSummary
    top_sector: PulseTopSector | PulseUnavailable


# --------------------------------------------------------------------------
# Social attention (Phase 3 step 9, U5)
# --------------------------------------------------------------------------
#
# Spec ``2026-12-20-phase-3-step-9-social-consensus.md``, *API* and S5-S7,
# S13, S14. Every figure is derived on read by ``corollary.data.news.social``
# over the stored buckets and coverage (``corollary.api.social`` serialises
# it); nothing here is stored. **No message text** is in any of these models,
# and no route serves a history: counts, shares and velocities only.

#: S6's derived window status.
SocialWindowStatus: TypeAlias = Literal["complete", "counting", "incomplete"]
#: S6's reasons for ``incomplete``.
SocialIncompleteReason: TypeAlias = Literal["started_late", "gap", "stalled"]
#: S7: a session compares per minute, an overnight per hour.
SocialWindowUnit: TypeAlias = Literal["minute", "hour"]
#: S1: why a symbol is in the social set.
SocialReason: TypeAlias = Literal["markets", "position"]


class SocialBaseline(ApiModel):
    """S7's baseline for one shown window.

    ``complete`` is how many complete windows the mean uses (at most 30),
    ``incomplete`` how many of the 45 before it were not complete (windows
    predating the walk are neither). ``per_window`` is the mean scaled to the
    span the velocity compares (the whole window, or the provisional
    overnight's counted span), so the panel can print *"780 vs 260"*;
    ``None`` while forming or when no velocity is compared.
    """

    complete: int
    incomplete: int
    forming: bool
    per_window: JsonMoney | None


class SocialWindow(ApiModel):
    """One row's figures for one of the panel's two windows (S7).

    ``start``/``end`` are always the panel's window (``asOf``'s session, or
    the top-level ``overnight``), whatever the status: a row never carries a
    window of its own. ``velocity`` is printed only for a ``complete``
    window, or a ``provisional`` overnight (its rate so far), with a formed
    baseline. ``length`` is in ``unit``s.
    """

    start: datetime
    end: datetime
    unit: SocialWindowUnit
    length: JsonMoney
    mentions: int
    bullish: int
    bearish: int
    labeled: int
    #: S8: ``bullish / labeled`` as an integer percentage, ``None`` below 20 labelled.
    bull_share: int | None
    status: SocialWindowStatus
    incomplete_reason: SocialIncompleteReason | None
    baseline: SocialBaseline
    velocity: JsonMoney | None
    provisional: bool


class SocialToday(ApiModel):
    """Q32 (a): today's session so far, counts only and **no velocity**."""

    date: CalendarDate
    mentions: int
    bullish: int
    bearish: int
    labeled: int
    #: The walk's front: today's counts run to here.
    counted_through: datetime | None
    status: SocialWindowStatus


class SocialOvernight(ApiModel):
    """The panel's one overnight (S7), from the clock and the calendar.

    ``hours`` is its real elapsed length (17.5 on a weeknight, 65.5 over a
    weekend). ``after_session_date`` is the session whose close starts it
    (*"since Fri close"*). ``in_progress`` is true from 90% elapsed until its
    open; whether a *row* is provisional also depends on that row's walk.
    """

    start: datetime
    end: datetime
    hours: JsonMoney
    after_session_date: CalendarDate
    in_progress: bool


class SocialRow(ApiModel):
    """One symbol in the social set, pinned to the panel's two windows (S7).

    ``session`` is ``None`` only when the panel has no ``asOf``; ``overnight``
    only when the panel has no overnight. ``counted_through`` is the walk's
    front, so lag is visible, and it is also what a stalled row is worded
    from (*"nothing usable for HD since 09:12"*): a stalled walk's front is
    where its last usable answer left it. There is deliberately no stall-time
    field.
    """

    ticker: str
    reasons: list[SocialReason]
    #: S1: StockTwits answered 404 for it; it is left out until a restart.
    unknown_symbol: bool
    session: SocialWindow | None
    overnight: SocialWindow | None
    today: SocialToday | None
    counted_through: datetime | None


class SocialAttention(ApiModel):
    """``GET /api/news/social``: the panel's two windows and every row's figures for them.

    ``rows`` are in the server's order (session velocity descending, then
    forming, then none; ticker breaks ties) and the client keeps it (S14).
    ``stale`` is derived from the rows and the calendar, never the
    scheduler's in-memory status (S13). An empty store is 200 with
    ``as_of`` ``None``, never a refusal.
    """

    #: The newest session complete for at least one row (S7).
    as_of: CalendarDate | None
    #: The latest session whose close passed by 2 hours (S13).
    expected_as_of: CalendarDate
    stale: bool
    #: S13's sentence, naming both sessions. ``None`` when not stale.
    stale_note: str | None
    overnight: SocialOvernight | None
    #: Today, while the session window is open.
    in_session: CalendarDate | None
    #: S5: while StockTwits' refusal pauses the job, when counts resume.
    refused_until: datetime | None
    baseline_needs: int
    baseline_window: int
    rows: list[SocialRow]


# --------------------------------------------------------------------------
# Analyst consensus (Phase 3 step 9, U9)
# --------------------------------------------------------------------------

#: Why a sector leader is excluded from its fund's weighted roll-up (S10, S11).
ConsensusExcludedReason = Literal["no_coverage", "not_fetched", "zero_analysts"]


class ConsensusSeed(ApiModel):
    """The current accepted SPDR seed behind the consensus leaders (S12)."""

    #: The seed's report date (format in UTC).
    as_of: CalendarDate
    #: When the N-PORT snapshot was filed, if known (format in UTC).
    filed_date: CalendarDate | None
    #: ``SpdrSeed.staleness()`` warning sentences; empty when fresh.
    stale: list[str]


class ConsensusLeader(ApiModel):
    """One leader in a fund's sector roll-up (S11 step 4).

    ``weight`` is this fund's own holding weight, serialised through
    :data:`JsonMoney` (display only; roll-up arithmetic stays ``Decimal``).
    ``period`` is the leader's newest stored month (``YYYY-MM-01``, format in
    UTC), or ``None`` when unserved.
    """

    symbol: str
    weight: JsonMoney
    period: CalendarDate | None
    strong_buy: int | None
    buy: int | None
    hold: int | None
    sell: int | None
    strong_sell: int | None
    analysts: int | None
    excluded_reason: ConsensusExcludedReason | None


class ConsensusSector(ApiModel):
    """One SPDR sector fund's weighted consensus roll-up (S11, S12).

    ``buy``/``hold``/``sell`` are integer percentages summing to 100 by
    largest remainder, ``net = buy - sell``. All four are ``None`` when no
    leader has coverage (never 0/0/0). ``period_from``/``period_to`` span
    covered leaders only (owner, 2026-12-21).
    """

    sector: str
    etf: str
    buy: int | None
    hold: int | None
    sell: int | None
    net: int | None
    leaders_covered: int
    leaders_total: int
    period_from: CalendarDate | None
    period_to: CalendarDate | None
    leaders: list[ConsensusLeader]


class SectorConsensus(ApiModel):
    """``GET /api/news/consensus``: eleven sector roll-ups and both as-of dates.

    ``sectors`` are in server order (``net`` descending, sectors without
    coverage last, ties broken by sector name) and the client keeps it (S14).
    ``stale`` is derived from the fetch timestamps and the clock, never the
    scheduler's status (S13). Missing data is 200 with ``unavailable_reason``,
    never a refusal.
    """

    seed: ConsensusSeed | None
    period_from: CalendarDate | None
    period_to: CalendarDate | None
    fetched_at: datetime | None
    stale: bool
    stale_note: str | None
    unavailable_reason: str | None
    sectors: list[ConsensusSector]
