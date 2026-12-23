"""The Phase-2 configuration, engine-state and ledger tables.

Nine of the ten tables the design spec lists, plus ``ledger_rejection``, which
the spec does not list: decision 14 added it at step 8 so that a gap in
lifetime P&L can state its cause after the process that found it has gone. The
tenth of the original ten — ``notification`` — is still deliberately absent.

Three config tables rather than one key/value table, because the risk limits
need an exact decimal and the other two do not; collapsing them would push
every limit through a text column and lose the type at the boundary. One
``audit_log`` spanning all three, per PRD §8.7: "one log rather than three"
— on a bad day the question is simply whether *anything* changed first.

**The ledger half — ``fill``, ``realized_trade``, ``mleg_group`` and
``mleg_leg`` — exists because Alpaca computes no realized P&L at all.** There
is no P&L field on any activity, no ``position_intent`` on a fill, and no leg
grouping on a position. Every figure the Activity page shows is therefore
Corollary's arithmetic over the broker's raw record, and these four tables are
where that record and that arithmetic are kept. ``fill`` exists in particular
because ``page_size`` on the activities endpoint maxes at 100 and re-fetching
all history per request is untenable.

**Money on these tables is signed, and that changes what SQL may do with it.**
``Money`` is TEXT on SQLite (see ``corollary.db.types``), so SQL compares it
lexicographically and every ordering, aggregate and arithmetic operation
raises ``MoneyComparisonError`` instead of answering. On ``risk_limit`` that
cost is small — five rows, read whole. On ``realized_trade`` it has a
second-order consequence worth knowing before step 7: **lifetime realized
P&L, average win, average loss and win rate are all Python folds over loaded
rows**, because ``SUM``, ``AVG``, ``MIN`` and ``ORDER BY`` are unavailable to
every one of them. That bounds how many rows the Activity page can afford to
load, and the bound is real rather than an optimisation to defer.
"""

import datetime as dt
from decimal import Decimal
from datetime import datetime
from typing import Any, Mapping, NamedTuple

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    validates,
)

from corollary.data.calendar_event import (
    IPO_FIELDS,
    KIND_SOURCE,
    CalendarKind,
    CalendarSource,
    EarningsSession,
    IpoStatus,
)
from corollary.data.consensus import ConsensusOutcome
from corollary.data.news.article import FEED_VENDOR, NewsFeed
from corollary.data.news.labels import SOURCE_TIER, Direction, LabelSource, SentimentTier
from corollary.db.types import ActivityId, Money, UtcDateTime

__all__ = [
    "ACCOUNT_MODES",
    "ACCURACY_BASES",
    "ACCURACY_SCOPES",
    "AnalystConsensus",
    "AnalystConsensusFetch",
    "AUDIT_RUN_STATUSES",
    "AUDIT_RUN_TRIGGERS",
    "AuditLog",
    "AuditRun",
    "CALENDAR_EVENT_KINDS",
    "CALENDAR_EVENT_SOURCES",
    "CalendarEvent",
    "COMPOSITE_COMPONENTS",
    "COMPOSITE_UNIVERSE_COMPONENTS",
    "CompositeComponentValue",
    "CONSENSUS_OUTCOMES",
    "CASH_SESSION_ACTIVE_PREFIX",
    "CASH_SESSION_AUDIT_FIELD",
    "CASH_SESSION_INACTIVE",
    "Base",
    "EARNINGS_SESSIONS",
    "ECON_FETCH_DETAIL_MAX",
    "ECON_FETCH_OUTCOMES",
    "EconReleaseFetch",
    "EconReleaseValue",
    "IPO_STATUSES",
    "CLOSE_KINDS",
    "DataFeed",
    "EngineState",
    "ENGINE_STATE_ID",
    "FILL_SIDES",
    "Fill",
    "FredObservationRecord",
    "ISIN_TICKER_SOURCES",
    "IsinTicker",
    "LABEL_MEMBERSHIP_SKIP_REASONS",
    "LABEL_OUTCOME_SCOPES",
    "LABEL_SKIP_REASONS",
    "LabelOutcome",
    "LabelOutcomeVoided",
    "LimitRange",
    "MlegGroup",
    "MlegLeg",
    "NEWS_FEEDS",
    "NEWS_VENDORS",
    "NewsArticle",
    "NewsArticleTicker",
    "NOTIFICATION_DELIVERY_STATUSES",
    "NOTIFICATION_SEVERITIES",
    "NotificationDelivery",
    "NotificationRecord",
    "NotificationRoute",
    "POSITION_INTENTS",
    "REJECTION_SOURCES",
    "RealizedTrade",
    "RejectionRecord",
    "RiskLimit",
    "RISK_LIMIT_ABSOLUTE_MAX",
    "RISK_LIMIT_RANGES",
    "SENTIMENT_DIRECTIONS",
    "SENTIMENT_SOURCE_STATUSES",
    "SENTIMENT_SOURCES",
    "SENTIMENT_TIERS",
    "SENTIMENT_WINDOWS",
    "SentimentAccuracy",
    "SentimentLabelRow",
    "SentimentSourceStatus",
    "SocialBucket",
    "SocialCoverage",
    "SocialCursor",
    "TickerIpoDate",
    "TickerTradeability",
    "WatchSymbol",
    "validate_risk_limit",
]

#: The only row ``engine_state`` may ever hold. Enforced by a CHECK
#: constraint below rather than by callers passing the right number.
ENGINE_STATE_ID = 1

#: PRD §8.7's three audited categories, matching the frontend's
#: ``AuditCategory`` union so a row renders without translation, plus Phase 3
#: decision 21's ``watchlist`` -- a manual watch added or removed (migration
#: 0008), plus step 6's ``sentiment`` -- a source's audit status changed
#: (decision 13, migration 0014). Only an audit run, scheduled or manual,
#: writes it, and a void (``audit_void.py``) for each status it restores. Plus
#: ``account`` -- a Cash session confirmed or ended (rule 5, migration 0016).
AUDIT_CATEGORIES = (
    "risk",
    "feed",
    "notification",
    "watchlist",
    "sentiment",
    "account",
)

#: The one ``field`` an ``account`` audit row may carry, and its two value
#: shapes: ``inactive``, or ``active ••••1234`` -- the masked tail the
#: confirmation was checked against. ``ck_audit_log_account_row`` holds the
#: shape, so no ``account`` row can carry a full account number (rule 6).
CASH_SESSION_AUDIT_FIELD = "cash_session"
CASH_SESSION_INACTIVE = "inactive"
CASH_SESSION_ACTIVE_PREFIX = "active "

#: Decision 13's per-source state. Every source starts ``unaudited``, and
#: **no audit run transitions into it** -- a run's transitions go
#: ``unaudited -> active | demoted`` and between those two only. The one way
#: back is voiding the run that moved it (R4, migration 0018), which restores
#: the seed's NULLs; ``ck_sentiment_source_status_transition`` holds that
#: shape and ``ck_audit_log_sentiment_row`` admits its record. Defined here rather than with the audit tables below because
#: ``AuditLog``'s CHECK reads it.
SENTIMENT_SOURCE_STATUSES: tuple[str, ...] = ("unaudited", "active", "demoted")

#: ``news_article.feed``'s CHECK set. Derived from :class:`NewsFeed` rather
#: than restated, so the record a provider builds and the row it lands in
#: cannot disagree about which feeds exist. (Migration 0008 restates the
#: literals, as every migration does; a test pins the two together.)
NEWS_FEEDS: tuple[str, ...] = tuple(feed.value for feed in NewsFeed)

#: ``news_article.vendor``'s CHECK set: every vendor that owns a feed in
#: :data:`FEED_VENDOR`, in first-appearance order.
NEWS_VENDORS: tuple[str, ...] = tuple(dict.fromkeys(FEED_VENDOR.values()))

#: PRD §10's two channels. ``Notifier`` gains more later; adding one is a
#: migration, which is the point — a typo must not create a third silently.
NOTIFICATION_CHANNELS = ("bell", "discord")

#: The frontend's ``NotificationSeverity`` union in ``web/src/lib/notifications.ts``,
#: spelled identically so a row renders without translation. Severity is a
#: property of the *event*; the engine's halt is ``critical`` by definition.
NOTIFICATION_SEVERITIES = ("critical", "warning", "info")

#: What happened to one attempt to deliver one notification on one channel.
#:
#: * ``delivered`` -- the channel took it (a bell row written, a 2xx from Discord).
#: * ``failed`` -- an attempt was made and did not land: a timeout, a transport
#:   error, a non-2xx. A retry is a second row, never an overwrite.
#: * ``dropped`` -- **no attempt was made**, and the row says why: no webhook
#:   configured, a build with Discord switched off, the delivery task not
#:   running, its queue full, or the process shutting down first. Distinct from
#:   ``failed`` because the remedy is different -- a dropped alert is a
#:   configuration or lifecycle problem, a failed one is the far end.
NOTIFICATION_DELIVERY_STATUSES = ("delivered", "failed", "dropped")

#: Which vocabulary a ``ledger_rejection.rule`` is drawn from. Two, because a
#: refusal to *fetch* and a refusal to *book* are different failures with
#: different remedies — ``RejectionRule`` is the matcher's and ``IngestRule``
#: is ingestion's, and neither is translated into the other on the way in.
REJECTION_SOURCES = ("ledger", "ingest")

#: The two books, spelled exactly as the frontend's ``AccountMode`` union in
#: ``web/src/lib/types.ts`` — ``type AccountMode = 'paper' | 'cash'``. Same
#: standard ``AUDIT_CATEGORIES`` holds itself to: a row renders without
#: translation, so there is no mapping table to get wrong.
ACCOUNT_MODES = ("paper", "cash")

#: **Three values, not two.** The probe against the real paper account
#: observed ``buy`` ×7, ``sell_short`` ×4 and ``sell`` ×1.
#:
#: ``sell_short`` opens a short (STO) and ``sell`` closes a long (STC), so
#: ``side`` does separate those two. It does *not* separate ``buy``: BTO and
#: BTC are both ``buy``. Two of the four actions are indistinguishable from
#: ``side`` alone, which is the entire reason ``position_intent`` is a
#: separate column rather than something derived from this one.
FILL_SIDES = ("buy", "sell", "sell_short")

#: Alpaca's own spelling, so a response field stores without translation.
#: This lives on the **order**, not the fill — which is why every ledger row
#: needs a fill→order join, and why ``fill.position_intent`` is nullable.
POSITION_INTENTS = (
    "buy_to_open",
    "buy_to_close",
    "sell_to_open",
    "sell_to_close",
)

#: The four ways a lot stops existing. ``fill`` is a closing trade; the other
#: three are option events, which arrive as their own activity types
#: (``OPEXP``, ``OPEXC``, ``OPASN``) and are not fills at all. Phase 1's
#: ledger had four statuses and no concept of expiry, which left the most
#: common way an option position ends with no render path — and it is a
#: realized loss.
CLOSE_KINDS = ("fill", "expiry", "exercise", "assignment")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def _in_list_or_null(column: str, values: tuple[str, ...]) -> str:
    """``_in_list``, spelled so a NULL is admitted on purpose rather than by luck.

    SQLite already satisfies a CHECK that evaluates to NULL, so bare
    ``_in_list`` would admit NULL anyway. Writing the branch out means the
    next reader does not have to know that, and means removing the
    nullability is a visible edit rather than an invisible one.
    """
    return f"{column} IS NULL OR {_in_list(column, values)}"


#: Same width as ``corollary.db.types._MONEY_TEXT_WIDTH``. Repeated as a
#: literal rather than imported for the same reason the migration repeats it:
#: a CHECK constraint is part of the schema, and the schema should not change
#: shape because a private constant moved.
_MONEY_TEXT_WIDTH = 40


def _money_shape(column: str, *, nullable: bool = False) -> str:
    """A CHECK that a **signed** money column holds a plain decimal string.

    This is a *shape* constraint, not a policy one, and the distinction is
    the whole reason it is not ``ck_risk_limit_value``. That constraint
    rejects anything not starting with a digit, because a negative or zero
    risk ceiling silently stops the bot trading. Copied onto ``pnl`` it would
    reject **every losing trade**, which is the normal case. So this one
    admits a leading ``-``, admits zero (an ``OPEXP`` closes at zero; a
    scratch trade nets zero), and puts no bound on magnitude — a P&L has no
    defensible ceiling and inventing one would reject a real broker row.

    What it does refuse is text that is not a number, because
    ``Money.process_result_value`` calls ``Decimal(value)`` on the way out and
    ``Decimal('NaN')`` *succeeds*. What a stored NaN then does is worth
    stating exactly, because the obvious guess is wrong and the truth is a
    stronger reason to keep this CHECK:

    * ``Decimal('NaN') > 0`` and ``< 0`` **raise** ``InvalidOperation`` --
      they do *not* answer False the way ``float('nan')`` does. So
      ``sorted()`` over the loaded rows raises too, and "biggest loser"
      becomes a 500 on the Activity page rather than a wrong ordering.
    * ``Decimal('NaN') == 0`` is **False**, silently -- equality is the one
      comparison that does not raise.
    * ``sum()`` over rows containing one **folds the whole total to NaN**,
      silently. Lifetime P&L, average win and average loss all go with it.
    * ``Decimal('Infinity')`` is worse, because arithmetic on it propagates
      silently rather than raising at all.

    So the failure is a mix of loud and silent, and the silent half is the
    dangerous one. Nothing on the read path catches either value --
    ``Decimal(value)`` accepts both, and ``wire.as_decimal('NaN')`` returns
    a NaN quite happily -- so this CHECK is the only guard, and it sits at
    the write boundary on purpose: the cheapest place to refuse a value is
    before it is stored, not on every fold that later reads it.

    Rejected: ``''``, ``'-'``, ``'+7'``, ``'--7'``, ``' 7'``, ``'7.'``,
    ``'7.5.5'``, ``'1E+2'``, ``'NaN'``, ``'Infinity'``, ``'-Infinity'``.
    Accepted: ``'0'``, ``'0.00'``, ``'7'``, ``'-7'``, ``'-0.07'``,
    ``'123.45'``.

    ``'1E+2'`` is refused rather than parsed because ``Money`` binds with
    ``format(value, 'f')`` and therefore never writes an exponent; a value in
    that form arrived some other way, and one canonical spelling per number is
    what a text column owes its own constraints.
    """
    # The magnitude, with any sign stripped, so every test below reads as a
    # statement about digits rather than about signs.
    body = (
        f"(CASE WHEN substr({column}, 1, 1) = '-' "
        f"THEN substr({column}, 2) ELSE {column} END)"
    )
    shape = (
        f"typeof({column}) = 'text' "
        f"AND length({column}) BETWEEN 1 AND {_MONEY_TEXT_WIDTH} "
        f"AND {body} GLOB '[0-9]*' "
        f"AND NOT {body} GLOB '*[^0-9.]*' "
        f"AND NOT {body} GLOB '*.' "
        f"AND length({body}) - length(replace({body}, '.', '')) <= 1"
    )
    if nullable:
        return f"{column} IS NULL OR ({shape})"
    return shape


def _positive_count(column: str) -> str:
    """A CHECK that a count column holds a whole number above zero.

    ``typeof()`` is not belt-and-braces here. SQLite applies INTEGER
    *affinity*, which converts only when the conversion is lossless, so
    ``INSERT ... VALUES (1.5)`` into an INTEGER column stores a REAL and
    reports no error. Options trade in whole contracts and a leg ratio in
    simplest form is a whole number by definition — a fractional one is not a
    spread, it is a parse error.

    ``> 0`` because these columns store the **normalised, unsigned**
    convention. A non-trade activity arrives with a signed ``qty`` and no
    ``side``; ingestion turns the sign into a side and keeps the magnitude. A
    negative value here means that normalisation did not happen, which is how
    a matcher books an exercise backwards.
    """
    return f"typeof({column}) = 'integer' AND {column} > 0"


class Base(DeclarativeBase):
    """Declarative base. ``Base.metadata`` is Alembic's target."""


# --------------------------------------------------------------------- #
# What a risk ceiling is allowed to be
# --------------------------------------------------------------------- #


class LimitRange(NamedTuple):
    """The inclusive range one ceiling may be set to.

    ``whole`` marks a count rather than a percentage: 8.5 concurrent
    positions is not a setting, it is a typo.
    """

    low: Decimal
    high: Decimal
    whole: bool


#: Per-limit ranges. These mirror ``web/src/lib/settings.ts``
#: ``validateRiskLimit`` and the ``min``/``max`` on each entry of
#: ``RISK_LIMITS``, and the mirroring is checked by
#: ``test_the_ranges_match_the_settings_page``.
#:
#: The server is authoritative — CLAUDE.md rule 4 is explicit that a value
#: arriving from the client is never trusted — but it must not silently
#: *disagree* with the control the human types into either. A field that
#: accepts a number the server then rejects is a bug report whichever way
#: round it happens.
RISK_LIMIT_RANGES: Mapping[str, LimitRange] = {
    "max_risk_per_trade_pct": LimitRange(Decimal("1"), Decimal("25"), False),
    "max_daily_loss_pct": LimitRange(Decimal("1"), Decimal("50"), False),
    "max_concurrent_positions": LimitRange(Decimal("1"), Decimal("20"), True),
    "max_exposure_per_underlying": LimitRange(Decimal("5"), Decimal("100"), False),
    "max_net_directional_pct": LimitRange(Decimal("5"), Decimal("100"), False),
}

#: Exclusive upper bound for a key that has no entry above.
#:
#: Unknown keys are tolerated — ``seed.risk_limit_value`` answers ``None`` for
#: one and says so — but "no configured range" is not "no rules". Every limit
#: this app has is a percentage or a count, so three integer digits is a
#: generous structural bound rather than a guess at a policy. It is the same
#: bound the CHECK constraint enforces, expressed the only way SQL can
#: express it on a text column; a future limit measured in dollars means
#: changing both together.
RISK_LIMIT_ABSOLUTE_MAX = Decimal("1000")

#: The same rules again, as SQL, because rule 4 says the engine enforces
#: limits and Python is not the only way into this file.
#:
#: It reads oddly because it has to. ``value`` is TEXT (see
#: ``corollary.db.types.Money``), so ``value > 0`` would be a lexicographic
#: comparison and ``CAST(value AS REAL)`` would put an IEEE double in the one
#: place this schema exists to keep floats out of. What is left is the shape
#: of the text: it must start with a digit (no ``-7``, no ``+7``, no
#: ``Infinity``, no ``NaN``), contain nothing but digits and at most one
#: point, contain at least one non-zero digit (no ``0``, no ``0.00``), not end
#: on the point, and carry at most three digits before it (no ``999999``).
#: Those are exactly the five values the audit round-tripped, and each one is
#: a distinct way to disable the risk manager.
_RISK_LIMIT_VALUE_CHECK = (
    "typeof(value) = 'text' "
    "AND length(value) BETWEEN 1 AND 24 "
    "AND value GLOB '[0-9]*' "
    "AND NOT value GLOB '*[^0-9.]*' "
    "AND value GLOB '*[1-9]*' "
    "AND NOT value GLOB '*.' "
    "AND length(value) - length(replace(value, '.', '')) <= 1 "
    "AND (CASE WHEN instr(value, '.') = 0 "
    "THEN length(value) ELSE instr(value, '.') - 1 END) <= 3"
)


def validate_risk_limit(key: str | None, value: Decimal) -> None:
    """Raise ``ValueError`` unless ``value`` is a usable ceiling for ``key``.

    Each rejected value below round-tripped without complaint before this
    existed, and each one disables the risk manager in its own way:

    * ``Decimal('Infinity')`` — every ceiling check passes, so there is no
      limit at all.
    * ``Decimal('NaN')`` — checked before the ordering comparisons, because
      ``Decimal`` *raises* ``InvalidOperation`` on ``NaN < 1`` rather than
      answering. Unguarded that is an exception in the risk manager, not a
      passed check — but an exception mid-approval is its own failure, so it
      is refused here rather than thrown later.
    * ``Decimal('-7')`` and ``Decimal('0')`` — every trade is over the
      ceiling, so the bot silently never trades.
    * ``Decimal('999999')`` — a 999999% ceiling is not a ceiling.

    ``key`` may be ``None`` while an object is half-built; the universal rules
    still apply and the per-limit range is checked as soon as both are known.

    A non-``Decimal`` is *not* this function's business: the column type owns
    the money rule and ``Money.process_bind_param`` raises on anything else.
    Two owners for one rule is how they end up disagreeing.
    """
    if not isinstance(value, Decimal):
        return

    if not value.is_finite():
        raise ValueError(
            f"risk limit {key or '(unnamed)'} must be a finite number, got {value} — "
            "an infinite or undefined ceiling is no ceiling at all"
        )
    if value <= 0:
        raise ValueError(
            f"risk limit {key or '(unnamed)'} must be greater than zero, got {value} — "
            "a zero or negative ceiling rejects every trade"
        )

    limit_range = RISK_LIMIT_RANGES.get(key or "")
    if limit_range is None:
        if value >= RISK_LIMIT_ABSOLUTE_MAX:
            raise ValueError(
                f"risk limit {key or '(unnamed)'} must be below "
                f"{RISK_LIMIT_ABSOLUTE_MAX}, got {value}"
            )
        return

    if limit_range.whole and value != value.to_integral_value():
        raise ValueError(
            f"risk limit {key} counts positions and must be a whole number, "
            f"got {value}"
        )
    if not (limit_range.low <= value <= limit_range.high):
        raise ValueError(
            f"risk limit {key} must be between {limit_range.low} and "
            f"{limit_range.high}, got {value}"
        )


class RiskLimit(Base):
    """One risk ceiling, as edited in Settings and enforced by the engine.

    ``value`` is exact. It is the single column in this file where CLAUDE.md's
    money rule bites — see ``corollary.db.types.Money`` for why a plain
    ``Numeric`` would not hold on SQLite, and why comparing this column in SQL
    raises rather than answering.

    A key with no row means **no ceiling is configured**, not zero and not a
    default. Nothing in this package invents one; ``seed.risk_limit_value``
    returns ``None`` and says so.

    What the value may *be* is enforced twice, because rule 4 says the engine
    enforces limits and a caller can only reach one of the two layers:
    ``validate_risk_limit`` on assignment, and ``ck_risk_limit_value`` for
    anything arriving as raw SQL.
    """

    __tablename__ = "risk_limit"
    __table_args__ = (
        CheckConstraint(_RISK_LIMIT_VALUE_CHECK, name="ck_risk_limit_value"),
    )

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Decimal] = mapped_column(Money, nullable=False)

    @validates("key", "value")
    def _validate(self, field: str, incoming: Any) -> Any:
        """Validate on both fields, so neither assignment order slips through.

        ``RiskLimit(key=..., value=...)`` sets attributes in keyword order,
        and a caller building the object field by field may set either first.
        Checking only ``value`` would mean ``limit.value = Decimal('99')``
        before ``limit.key = 'max_risk_per_trade_pct'`` validated against no
        range at all.
        """
        if field == "value":
            validate_risk_limit(self.key, incoming)
        elif self.value is not None:
            validate_risk_limit(incoming, self.value)
        return incoming


class DataFeed(Base):
    """One of the three ``ALPACA_*_FEED`` settings.

    ``key`` is the environment variable name itself — ``ALPACA_OPTIONS_FEED``
    and friends — so the stored row names exactly what it configures. The
    values are still read only inside ``data/providers/alpaca.py``; this table
    is what Settings edits, not a second place the provider is chosen.
    """

    __tablename__ = "data_feed"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(32), nullable=False)


class NotificationRoute(Base):
    """Whether one event reaches one channel.

    A row per (event, channel) pair rather than a row per event with a boolean
    column per channel: adding SMS later is then a data change, not a schema
    change, and the audit log's ``field`` is already ``event.channel``.
    """

    __tablename__ = "notification_route"
    __table_args__ = (
        CheckConstraint(
            _in_list("channel", NOTIFICATION_CHANNELS),
            name="ck_notification_route_channel",
        ),
    )

    event: Mapped[str] = mapped_column(String(64), primary_key=True)
    channel: Mapped[str] = mapped_column(String(16), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)


#: A ``sentiment`` audit row is a source transition (migration 0014): ``field``
#: is the source, ``previous_value`` its old status, ``new_value`` its new one.
#: Scoped to that category -- every other category's values are unconstrained
#: here. The sources are ``SENTIMENT_SOURCES``, restated from ``LabelSource``
#: because that constant is defined with the label table, below this one.
#:
#: **``new_value`` may be ``unaudited`` since migration 0018, for one shape
#: only: a void's restoration** (R4, ``corollary.data.news.audit_void``). No
#: *run* transitions into ``unaudited``; voiding the run that moved a source
#: out of it writes ``active|demoted -> unaudited``. ``previous_value <>
#: new_value`` already confines that to exactly the restore shape. A restore
#: row's ``at`` is the void instant, which lies inside no run's span, so the
#: history join (:class:`SentimentSourceStatus`) never takes it for a run's
#: transition.
_AUDIT_LOG_SENTIMENT_ROW = (
    "category <> 'sentiment' OR ("
    + _in_list("field", tuple(s.value for s in LabelSource))
    + " AND "
    + _in_list("previous_value", SENTIMENT_SOURCE_STATUSES)
    + " AND "
    + _in_list("new_value", SENTIMENT_SOURCE_STATUSES)
    # Decision 13: an unchanged source writes no row, so a no-op transition
    # (``active`` to ``active``) is refused rather than logged.
    + " AND previous_value <> new_value"
    + ")"
)

#: GLOB, not LIKE: GLOB is case-sensitive and has character classes, so the
#: tail is four ASCII letters or digits and nothing else.
_CASH_SESSION_ACTIVE_GLOB = CASH_SESSION_ACTIVE_PREFIX + "••••" + "[A-Za-z0-9]" * 4


def _cash_session_value(column: str) -> str:
    return (
        f"({column} = '{CASH_SESSION_INACTIVE}' "
        f"OR {column} GLOB '{_CASH_SESSION_ACTIVE_GLOB}')"
    )


_AUDIT_LOG_ACCOUNT_ROW = (
    "category <> 'account' OR ("
    f"field = '{CASH_SESSION_AUDIT_FIELD}'"
    + " AND "
    + _cash_session_value("previous_value")
    + " AND "
    + _cash_session_value("new_value")
    # Ending a session that did not exist changes nothing, and writes nothing.
    + f" AND NOT (previous_value = '{CASH_SESSION_INACTIVE}'"
    + f" AND new_value = '{CASH_SESSION_INACTIVE}')"
    + ")"
)


class AuditLog(Base):
    """Every configuration change, newest first, each row carrying what it replaced.

    ``previous_value`` and ``new_value`` are text for every category. The
    audit log records *what a human changed*, and rendering "5" → "7" needs no
    arithmetic; typing it as a decimal would also mean a feed change had no
    home in the same log.

    The ``sentiment`` category is the exception to "a human changed": an
    audit run, scheduled or manual, writes it, one row per source
    transition, and a void writes one per status it restores;
    ``ck_audit_log_sentiment_row`` holds its shape (see
    :class:`SentimentSourceStatus` for how a row joins back to its run).

    The ``account`` category records a Cash session confirmed or ended
    (rule 5), ``field`` ``cash_session``, values ``inactive`` or ``active
    ••••1234``. It is a record only: the session itself is never read back
    from here, so a restart has no session whatever this table says.
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint(
            _in_list("category", AUDIT_CATEGORIES), name="ck_audit_log_category"
        ),
        CheckConstraint(_AUDIT_LOG_SENTIMENT_ROW, name="ck_audit_log_sentiment_row"),
        CheckConstraint(_AUDIT_LOG_ACCOUNT_ROW, name="ck_audit_log_account_row"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    #: The stored key — ``max_risk_per_trade_pct``, ``ALPACA_OPTIONS_FEED``,
    #: or ``engine_error.discord`` — never the label it was worded with on the
    #: day. The frontend resolves it to a label at render time.
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_value: Mapped[str] = mapped_column(String(128), nullable=False)
    new_value: Mapped[str] = mapped_column(String(128), nullable=False)


class EngineState(Base):
    """The engine's halt state and its start marker. Exactly one row, ever.

    The singleton is a CHECK constraint, so a second row is a database error
    rather than a subtle one: two rows would mean two answers to "is the
    engine halted", and rule 9 says recovery from a halt requires an explicit
    human resume — a second row is a way to resume by accident.

    ``halted`` defaults to True. Cold start comes up halted until the opening
    snapshot succeeds; coming up running and discovering the connection is
    down afterwards is the wrong order.

    ``t0`` is the first-ever-start marker the equity curve is drawn against.
    It is nullable because it has not been written yet, and once written it is
    never rewritten.
    """

    __tablename__ = "engine_state"
    __table_args__ = (
        CheckConstraint(f"id = {ENGINE_STATE_ID}", name="ck_engine_state_singleton"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=False, default=ENGINE_STATE_ID
    )
    halted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    halted_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    halted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    t0: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


# --------------------------------------------------------------------- #
# The ledger — the broker's raw record, and Corollary's arithmetic over it
# --------------------------------------------------------------------- #


class Fill(Base):
    """One account activity, normalised. The raw record everything else folds.

    This table exists for a mundane reason and a load-bearing one. The mundane
    one: ``page_size`` on ``/v2/account/activities`` maxes at 100, so
    re-fetching all history to answer one request is untenable. The
    load-bearing one: Alpaca computes **no realized P&L at all**, so every
    figure the Activity page shows is arithmetic over these rows, and
    arithmetic needs its inputs kept.

    "Fill" is the table's name rather than its full contents, and the gap is
    deliberate. A ``FILL`` activity is one kind of row here; an ``OPEXP``,
    ``OPEXC`` or ``OPASN`` is another, and those are not fills — they are how
    the *most common* way an option position ends arrives. Ingestion
    discriminates on ``activity_type`` and writes both branches here, because
    the matcher wants one sequence of lot movements, not two.

    **Two things are normalised on the way in, and neither is a normalisation
    the broker does for you:**

    * ``qty`` is stored **unsigned**, with the direction in ``side``. A
      ``FILL`` arrives that way already; a non-trade activity arrives with a
      *signed* ``qty`` and no ``side`` at all (``-2`` when contracts leave a
      long, ``+2`` when a short is assigned away). Ingestion turns the sign
      into a side and keeps the magnitude, so ``ck_fill_qty`` can insist on a
      positive count — a negative value here means that step did not happen,
      which is how a matcher books an exercise backwards.
    * ``price`` is the money for the lot movement, which on an option event is
      **not on the event row**. ``OPEXC`` and ``OPASN`` carry
      ``net_amount: "0"``; the strike arrives on the paired ``OPTRD`` or is
      parsed out of the OCC symbol. A row written straight from ``net_amount``
      books every exercise as a total loss. It is also the one money column in
      this schema that is **nullable**, for a reason the column comment
      states.

    ``order_id``, ``group_id`` and ``position_intent`` are all nullable, and
    each absence means something specific rather than "missing data" — see the
    column comments.
    """

    __tablename__ = "fill"
    __table_args__ = (
        # Idempotent ingestion is this constraint and nothing else. Ingestion
        # runs on startup and on an interval, re-pulling an overlapping window
        # every time; without the UNIQUE the second pass doubles every fill
        # and the matcher books every position twice.
        UniqueConstraint("activity_id", name="uq_fill_activity_id"),
        CheckConstraint(_in_list("account", ACCOUNT_MODES), name="ck_fill_account"),
        CheckConstraint(_in_list("side", FILL_SIDES), name="ck_fill_side"),
        CheckConstraint(
            _in_list_or_null("position_intent", POSITION_INTENTS),
            name="ck_fill_position_intent",
        ),
        CheckConstraint(_positive_count("qty"), name="ck_fill_qty"),
        CheckConstraint(
            _money_shape("price", nullable=True), name="ck_fill_price"
        ),
        # Ingestion resumes from the newest row it already holds, per book.
        Index("ix_fill_account_at", "account", "at"),
        # The matcher's open-lot queue is per contract symbol.
        Index("ix_fill_symbol", "symbol"),
        # The fill->order join for `position_intent`, and fee attribution.
        Index("ix_fill_order_id", "order_id"),
        # Fee attribution for the option events, which have no `order_id`.
        Index("ix_fill_group_id", "group_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The activity id, **composite**: a 17-digit timestamp, ``::``, then a
    #: UUID — ``20260910131125598::68cda3e9-…``, 55 characters. Not a bare
    #: UUID, and a column sized for one would truncate it.
    #:
    #: It is the **idempotency key** — ``uq_fill_activity_id`` above rests on
    #: it — and the **resume cursor Alpaca itself takes**, since ``page_token``
    #: is the last row's id. It is **not** a chronological **sort** key.
    #: ``ORDER BY activity_id`` does not sequence fills: only the 17-digit
    #: stamp half orders, stamps repeat, and the UUID half then breaks the tie
    #: arbitrarily. On this account's real data the first pair it inverts is
    #: the two legs of one vertical — wrong lot order into the FIFO matcher,
    #: wrong ``open_price`` out of it. Sequence by :attr:`at`, per contract
    #: symbol, which is what ``ix_fill_account_at`` and ``ix_fill_symbol``
    #: exist for. The measurement and the full reasoning live on
    #: :attr:`~corollary.engine.execution.interface._ActivityBase.stamp`.
    #:
    #: The type is :class:`~corollary.db.types.ActivityId` rather than a bare
    #: ``String`` so that ordering, comparison and aggregation **raise** —
    #: decision 13, and in particular ``MAX(activity_id)``, which is not a
    #: resume cursor but the bug: non-trade rows carry a **zeroed** time, so
    #: every ``FEE``, journal, ``OPEXP``, ``OPEXC`` and ``OPASN`` of a day
    #: sorts *below* that day's last fill and a ``MAX`` cursor steps straight
    #: over them. ``ActivityId`` is a ``TypeDecorator`` over ``String(128)``
    #: with no bind or result processing, so this emits the same
    #: ``VARCHAR(128)`` it always did and revision ``0002`` still matches.
    activity_id: Mapped[str] = mapped_column(ActivityId(128), nullable=False)
    #: The **leg's** order id on an ``mleg`` order, not the parent's — each leg
    #: is a full order object with its own id, and the parent id appears
    #: nowhere on the fill. Reaching the parent is a two-hop join through
    #: ``GET /v2/orders?nested=true``. NULL because a non-trade activity has no
    #: ``order_id`` at all.
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: *"ID used to link activities who share a sibling relationship"* — the
    #: only linkage a non-trade activity gets, and therefore the only way to
    #: attribute a fee to an expiry, an assignment or an exercise. It is also
    #: the field that would pair the two rows of an option event if Alpaca
    #: really does reuse one ``id`` across both.
    group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: OCC for a contract, the bare ticker for the paired ``OPTRD`` on the
    #: underlying. Wide enough for an adjusted root's numeric suffix.
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    #: NULL means **not known**, which is a state the broker really produces:
    #: intent lives on the order, so the join can fail, and a non-trade
    #: activity has no order to join to. Guessing would defeat the column —
    #: ``buy`` being both BTO and BTC is the precise ambiguity it resolves.
    position_intent: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Contracts, whole and unsigned. See the class docstring.
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    #: NULL means **the ledger could not establish this price**, and it is
    #: reached by exactly one path: an ``OPEXC``/``OPASN`` on a contract whose
    #: deliverable could not be verified.
    #:
    #: Those settle at **intrinsic value** — ``max(close − strike, 0)`` — and
    #: an adjusted root (``AAPL1``, ``GME1``) is precisely the finding that the
    #: OCC strike is no longer the price at which the deliverable changes
    #: hands. ``engine/ledger.py`` already refuses the realized trade on that
    #: rule (``UNVERIFIED_DELIVERABLE``) and the Activity page counts the close
    #: in ``not_booked``; writing the intrinsic anyway put an estimate derived
    #: from the rejected premise into a column of prices actually paid, on a
    #: row already flagged as unaccounted for.
    #:
    #: **Never 0 in its place.** Zero is a price — it is what an ``OPEXP``
    #: closes at — and on a long it books a total loss. An option event with
    #: no settlement price at all is refused before it becomes a row, so
    #: nothing else here is ever NULL: a ``FILL`` always carries what was
    #: paid.
    price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class RealizedTrade(Base):
    """One closed round trip, as the FIFO matcher emits it.

    A row per matched slice rather than per position: a closing fill that
    consumes two opening lots at different prices realises two trades, because
    each had its own basis and averaging them loses the only thing the row is
    for.

    ``pnl`` is **signed**, and that is what changes what SQL may do with it.
    Being ``Money`` it is TEXT on SQLite, so ``ORDER BY pnl`` is
    lexicographic: ``'-410' < '-7' < '120'`` puts the biggest loss first only
    by coincidence of the digits, and with −7 and −41 the order inverts. So
    the type raises ``MoneyComparisonError`` rather than answering, and
    **"biggest loser" is a Python sort over loaded rows.** The consequence
    worth knowing before the Activity page is built: lifetime realized P&L,
    average win, average loss and win rate are *all* Python folds, because
    ``SUM``, ``AVG``, ``MIN`` and ``ORDER BY`` are unavailable to every one of
    them. That bounds how many rows the page can afford to load, and the bound
    is real rather than an optimisation to defer.

    The money CHECKs here are ``_money_shape``, not ``ck_risk_limit_value``,
    and the difference is the whole point: a risk ceiling may not be negative
    or zero, whereas a P&L is negative on every losing trade and zero on a
    scratch. What ``_money_shape`` still refuses is text that is not a number,
    because ``Decimal('NaN')`` *succeeds* on the way out. A stored NaN then
    **raises** ``InvalidOperation`` on any ordering comparison — so the
    "biggest loser" sort fails rather than mis-sorting — while ``sum()``
    folds lifetime P&L to NaN *silently*. See ``_money_shape`` for why the
    silent half is the one that matters.
    """

    __tablename__ = "realized_trade"
    __table_args__ = (
        CheckConstraint(
            _in_list("account", ACCOUNT_MODES), name="ck_realized_trade_account"
        ),
        CheckConstraint(
            _in_list("close_kind", CLOSE_KINDS), name="ck_realized_trade_close_kind"
        ),
        CheckConstraint(_positive_count("qty"), name="ck_realized_trade_qty"),
        CheckConstraint(
            _money_shape("open_price"), name="ck_realized_trade_open_price"
        ),
        CheckConstraint(
            _money_shape("close_price"), name="ck_realized_trade_close_price"
        ),
        CheckConstraint(_money_shape("pnl"), name="ck_realized_trade_pnl"),
        CheckConstraint(
            _money_shape("pnl_pct", nullable=True), name="ck_realized_trade_pnl_pct"
        ),
        # The Activity page reads one book, newest close first. That ordering
        # is on `closed_at`, a timestamp, which orders fine — it is only the
        # money columns SQL may not sort.
        Index("ix_realized_trade_account_closed_at", "account", "closed_at"),
        Index("ix_realized_trade_symbol", "symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(8), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The opening lot's fill time, from ``fill`` — not from the position,
    #: which carries no open date at all.
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    closed_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: Contracts in this slice, whole and positive.
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    open_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    #: NOT NULL, including on an expiry: an ``OPEXP`` closes at **zero**, which
    #: is a price rather than an absence. Zero is a full loss on a long and the
    #: full credit kept on a short, and the matcher has to state which.
    close_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    #: Signed. ``(close − open) × qty × multiplier`` on a long, inverted on a
    #: short, with ``multiplier`` read **per contract** from the contracts
    #: endpoint — never assumed to be 100, because an adjusted contract's
    #: deliverable is not 100 shares and a wrong multiplier here is a wrong
    #: max-loss figure in the risk manager later.
    pnl: Mapped[Decimal] = mapped_column(Money, nullable=False)
    #: Denominated on cost basis — ``open_price × qty × multiplier`` — so a
    #: short's basis is the credit received, matching the frontend's negative
    #: ``openUnitValue``. NULL where that basis is zero: a percentage of
    #: nothing is not zero percent, and reporting 0% would read as a flat
    #: trade.
    pnl_pct: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: How the lot stopped existing. Three of the four are not fills at all;
    #: Phase 1's ledger had no concept of expiry, which left the most common
    #: ending with no render path — and it is a realized loss.
    close_kind: Mapped[str] = mapped_column(String(16), nullable=False)


class MlegGroup(Base):
    """One historical ``mleg`` order, standing as evidence that legs belong together.

    Decision 5: group multi-leg **only where an mleg order proves it**. Alpaca
    returns a position per OCC symbol with no leg grouping, no order linkage
    and no open date, so a four-leg iron condor is four rows; this table is the
    record that says which four. Nothing is inferred — a heuristic on
    same-underlying/same-expiry/offsetting-sides is wrong on iron condors,
    wrong on ratio spreads, and wrong on any two unrelated positions that
    happen to rhyme.

    The stakes are rule 4's rather than cosmetic: a short leg rendered alone
    reports as an *undefined-risk* naked short, so a defined-risk credit spread
    would state the wrong risk class and be sized against the wrong number.

    A group here **proposes** a logical position; it does not assert one still
    exists. Liveness is a question about today's positions — every leg still
    held, on the expected side, in quantities consistent with the ratios — and
    is answered by the grouper, not stored. A partially-closed spread is not
    live, and its survivors fall back to ungrouped rows, because that spread
    genuinely no longer exists.
    """

    __tablename__ = "mleg_group"
    __table_args__ = (
        # One parent mleg order proposes exactly one group. Which also makes
        # re-ingestion idempotent for groups, and supplies the index the
        # grouper's lookup-by-order_id needs.
        UniqueConstraint("order_id", name="uq_mleg_group_order_id"),
        CheckConstraint(
            _in_list("account", ACCOUNT_MODES), name="ck_mleg_group_account"
        ),
        CheckConstraint(
            _money_shape("net_price", nullable=True), name="ck_mleg_group_net_price"
        ),
        Index("ix_mleg_group_account_opened_at", "account", "opened_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The **parent** order id, reached by the two-hop join — a fill carries
    #: its leg's id, and the parent appears nowhere on it. A one-hop
    #: implementation writes no groups at all, and does so silently.
    order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: Signed, and the sign *is* the direction: debit long, credit short.
    #: ``_money_shape`` admits the leading minus for exactly this reason. NULL
    #: means the direction could not be established, and NULL is what must then
    #: be reported — a group labelled debit or credit off a substituted number
    #: is the invented-value failure in the one place where the invented value
    #: picks the risk class.
    net_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: Delete-orphan rather than a nullable parent: a leg with no group is
    #: grouping evidence pointing at nothing, which is worse than no evidence.
    #: The foreign key carries ``ON DELETE CASCADE`` as well, so raw SQL cannot
    #: leave an orphan either.
    legs: Mapped[list["MlegLeg"]] = relationship(
        back_populates="group",
        cascade="all, delete-orphan",
    )


class MlegLeg(Base):
    """One leg of an ``mleg`` order, as the order itself reported it.

    ``(group_id, symbol)`` is the primary key, which makes a duplicate symbol
    within one group a loud error rather than a quiet merge. That is right
    because leg ratios arrive in simplest form — Alpaca requires the GCD across
    a group's ``ratio_qty`` values to be 1 — so two legs on one symbol would
    already have been combined into one. A second row for the same symbol is a
    parse error.

    ``position_intent`` is **NOT NULL here and nullable on** ``Fill``, and the
    asymmetry is deliberate: a leg is read straight off the order object, where
    the field is always present, whereas a fill's intent comes from a join to
    that order and the join can fail.

    There is no ``account`` column. A leg inherits its book from its group,
    because a denormalised copy is a second answer to "which book is this in",
    and two answers is how a cash leg ends up under a paper group.
    """

    __tablename__ = "mleg_leg"
    __table_args__ = (
        CheckConstraint(_in_list("side", FILL_SIDES), name="ck_mleg_leg_side"),
        CheckConstraint(
            _in_list("position_intent", POSITION_INTENTS),
            name="ck_mleg_leg_position_intent",
        ),
        CheckConstraint(_positive_count("ratio"), name="ck_mleg_leg_ratio"),
    )

    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("mleg_group.id", ondelete="CASCADE"),
        primary_key=True,
    )
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: In simplest form, so a whole number by definition. A fractional ratio is
    #: not a spread, it is a parse error — and SQLite's INTEGER *affinity* would
    #: store ``1.5`` as a REAL without complaint, which is why
    #: ``_positive_count`` asserts the storage class rather than trusting it.
    ratio: Mapped[int] = mapped_column(Integer, nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    position_intent: Mapped[str] = mapped_column(String(16), nullable=False)

    group: Mapped["MlegGroup"] = relationship(back_populates="legs")


class RejectionRecord(Base):
    """One thing ingestion would not book, kept so the gap has a stated cause.

    Decision 14: *"A gap with a stated cause is a decision the reader can
    agree with; a gap without one is indistinguishable from a bug, and the
    reader's only honest response is to stop trusting the number."* The
    ledger's refusals are computed on every pass and were, until this table,
    thrown away with the process — so the Activity page could say lifetime
    P&L was short a trade only for as long as the run that noticed lasted.

    **The class is not named for the table, and that is deliberate.** The
    table is ``ledger_rejection`` because that is the name the design records;
    the rows are not all the ledger's, because ingestion refuses things the
    matcher never sees — a symbol whose contract terms never arrived is
    refused before ``build_ledger`` is called at all. ``source`` says which
    vocabulary ``rule`` is drawn from:
    :class:`~corollary.engine.ledger.RejectionRule` for ``ledger``,
    :class:`~corollary.engine.ingest.IngestRule` for ``ingest``. Two enums,
    one table, no third spelling — a refusal to *fetch* and a refusal to
    *book* are different failures with different remedies, and collapsing
    them into one vocabulary would lose that.

    **No money column, on purpose.** A refusal is the absence of a figure; if
    it could state one it would not be a refusal. Nothing here is ``Money``,
    nothing here is ``Numeric``, and the arithmetic question this table
    answers — *how many trades are missing* — is a count.

    **"No money column" is true; "no money in the row" is not.** :attr:`inputs`
    is a JSON blob and several rules put stringified money inside it —
    ``strike``, ``net_amount``, ``paired_price``, ``multiplier``. Those are
    TEXT inside a blob, so neither ``Money``'s refusing comparator nor
    ``guard_money_sql`` can see them, and a future
    ``WHERE json_extract(inputs, '$.strike') > …`` gets SQLite's
    **lexicographic** answer with no raise — the exact failure ``Money``
    exists to make impossible elsewhere. Read the row, parse the value as a
    ``Decimal`` in Python, compare there. Do not write that query.

    **A row is a statement about the pass that wrote it, not a permanent
    accusation.** An in-memory refusal cannot go stale because it is rebuilt
    from current logic every pass; a persisted one can, and a leftover row
    claiming a gap that no longer exists is exactly the confident wrong reason
    decision 14 exists to prevent. So the writer
    (``IngestService._write_rejections``) reconciles rather than appends:
    every refusal the pass derived is upserted on :attr:`fingerprint`, and
    every row the pass re-examined and did *not* re-derive is deleted.

    **Free text on this table is redacted before it is written**, not on the
    way out. Rule 6 reaches a persistence boundary here for the first time:
    Alpaca embeds the account number in prose a field-name redactor cannot
    see inside — *"CAT fee for proceed of 15 trades on <date> by PA…"* — and
    a secret in a committed database row outlives a secret in a log.
    """

    __tablename__ = "ledger_rejection"
    __table_args__ = (
        # Two rows for one refusal would double the count the Activity page
        # reports, which is the one number this table exists to state.
        UniqueConstraint(
            "account", "fingerprint", name="uq_ledger_rejection_fingerprint"
        ),
        CheckConstraint(
            _in_list("account", ACCOUNT_MODES), name="ck_ledger_rejection_account"
        ),
        CheckConstraint(
            _in_list("source", REJECTION_SOURCES), name="ck_ledger_rejection_source"
        ),
        # "What is missing from this book, most recent first" — the whole read
        # pattern. `at` is a timestamp, so ORDER BY is available to it; that
        # is not true of the `Money` or `ActivityId` columns elsewhere here.
        Index("ix_ledger_rejection_account_at", "account", "at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(8), nullable=False)
    #: ``ledger`` or ``ingest`` — which enum ``rule`` is a member of.
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The rule's ``value``, never a sentence. Rule 8's *"the rule that
    #: rejected it"*: a rule is a thing you can count, filter and alert on.
    #: Deliberately **not** a CHECK-listed set — the two Python enums are the
    #: authority, and a constraint naming today's members would turn adding
    #: one into a migration for no gain in safety.
    rule: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The identity of this refusal: source, rule, and the subjects it names,
    #: hashed to something an index can hold. Derived, never authored —
    #: everything it is derived from is in the row beside it. A digest rather
    #: than the readable join because that join grows with the number of
    #: activities a symbol has, and a unique index should not.
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The contract, when the refusal is about one. ``None`` for a refusal
    #: about an order, or about an activity that carried no symbol at all —
    #: which is itself one of the rules.
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: The parent order, for the ``mleg`` refusals, which name an order and no
    #: activities.
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Every activity this refusal concerns, as a JSON array. A list rather
    #: than a column because a ledger rejection names exactly one and an
    #: ingest refusal may name a dozen — one symbol's whole history — and
    #: because nothing queries by activity id: the reconcile loads the
    #: account's rows and matches in Python, the way ``_write_fills`` does.
    #: This is also what the writer reads to decide whether a pass re-examined
    #: the row's subject and may therefore clear it.
    activity_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    #: Why, in prose, bounded and de-identified by ``vendor_detail`` at
    #: ``STORED_DETAIL_MAX`` — which is the *storage* bound, not the log's
    #: ``ERROR_BODY_MAX``. A stored refusal is mostly our own prose and its
    #: closing clause is the severity qualifier, so the log's 300 cut the one
    #: sentence that says whether a position merely lacks terms or has ended
    #: with its P&L permanently missing. The unabridged text is still in the
    #: log record the refusal emitted, under the same ``correlation_id``.
    #:
    #: Wider than ``STORED_DETAIL_MAX`` (1024) because that bounds the
    #: *content*: ``vendor_detail`` appends a truncation notice of at most 32
    #: characters on top of it.
    detail: Mapped[str] = mapped_column(String(1280), nullable=False)
    #: Rule 8's *"the inputs"* — the values the rule was applied to, as a JSON
    #: object of strings. Redacted the same way ``detail`` is.
    inputs: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    #: Rule 8's *"the timestamp"*, and **not** the activity's. This is when
    #: the refusal was recorded, which is the one instant that always exists:
    #: an activity arriving with no usable timestamp is itself a thing the
    #: matcher refuses, so a NOT NULL column holding the vendor's stamp could
    #: not be written for exactly the rows that most need writing.
    at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: When this refusal was **first** recorded, and never updated after.
    #:
    #: :attr:`at` is refreshed on every reassertion, which is right for *still
    #: true as of* and leaves the table unable to say how long a gap has
    #: persisted — and "how long" is what separates a gap that opened this
    #: morning from one that has been unexplained for a month. Set on insert
    #: by ``IngestService._write_rejections``, which deliberately keeps it out
    #: of the columns it refreshes.
    first_seen: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: The vendor's stamp for the activity, when it gave one. Nullable for the
    #: reason above, and separate so the two are never confused: ``at``
    #: answers *when did we notice*, this answers *when did it happen*.
    activity_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The ingestion pass that last asserted this row — the same id on every
    #: log line that pass emitted, so a stored gap traces back to the run that
    #: found it.
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)

    @validates("source")
    def _validate_source(self, _key: str, value: str) -> str:
        if value not in REJECTION_SOURCES:
            raise ValueError(
                f"source {value!r} is not one of {REJECTION_SOURCES}. The rule "
                "vocabularies are RejectionRule (ledger) and IngestRule "
                "(ingest); a third source means a third enum nobody has read."
            )
        return value


class NotificationRecord(Base):
    """One notification the engine raised, whichever channels it reached.

    Phase 3 decision 14; the table Phase 2's Database section described and
    never landed. Named ``NotificationRecord`` rather than ``Notification``
    because :class:`corollary.engine.runtime.Notification` is the in-flight
    value this row records, and two classes of one name one import apart is a
    bug waiting for an autocomplete. Same convention as :class:`RejectionRecord`.

    **Written for every notification, not only the bell's.** The bell shows a
    row only when a ``notification_delivery`` row says the bell received it --
    decided by the routing *at emit time* and never re-read. That is what lets
    unchecking a route stop future alerts without erasing ones already
    received, and it is also why the row exists when the bell is off: the
    Discord attempts need something to reference, and "the engine raised this
    and sent it nowhere" is itself a fact worth keeping.

    ``account`` is ``NULL`` for engine and audit events, which belong to no
    book and show in both -- an engine fault hidden because the other account
    happens to be selected is the one event you most need to see.

    ``event`` carries **no** CHECK, following ``notification_route.event``:
    the seeded routes and the engine's constants are the authority, and
    Phase 3 step 6 adds two events.
    """

    __tablename__ = "notification"
    __table_args__ = (
        CheckConstraint(
            _in_list("severity", NOTIFICATION_SEVERITIES),
            name="ck_notification_severity",
        ),
        CheckConstraint(
            _in_list_or_null("account", ACCOUNT_MODES),
            name="ck_notification_account",
        ),
        # The bell's read: one book's rows plus the book-less ones, newest
        # first.
        Index("ix_notification_account_at", "account", "at"),
    )

    #: A uuid4 hex, generated when the notification is *raised* rather than
    #: when this row is inserted, so the Discord sink can record its delivery
    #: against the same id without waiting on this write -- and so a failed
    #: write here does not leave Discord with nothing to name. That second
    #: half holds only because ``notification_delivery.notification_id`` is a
    #: soft reference, not a foreign key: see :class:`NotificationDelivery`.
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: When the event happened, UTC.
    at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    account: Mapped[str | None] = mapped_column(String(8), nullable=True)
    #: Bounded to Discord's embed title limit, which is the tighter of the two
    #: places it is shown.
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: The decision's id, so the bell entry, the halt record and the log
    #: lines read as the one event they are.
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Set once, by an explicit action. Opening the bell marks nothing read
    #: (PRD section 10): glancing at a badge is not reading the feed.
    read_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: Set once. A dismissed row leaves the bell and stays in the table.
    dismissed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class NotificationDelivery(Base):
    """One attempt to deliver one notification on one channel.

    Decision 14: *"an alert that silently did not arrive is the rule 9 failure
    the routing confirm exists to prevent."* So every attempt is a row --
    delivered, failed, or dropped without being tried -- and a retry is a new
    row rather than an update, which keeps "it failed, then it landed"
    distinguishable from "it landed".

    **``detail`` never carries the webhook URL.** Rule 6: the URL embeds its
    token, and a secret in a committed row outlives a secret in a log. The
    writer records a status code, an exception class name, or a
    ``vendor_detail``-scrubbed vendor message, and nothing else.

    **``notification_id`` is a soft reference -- indexed, deliberately not a
    foreign key.** ``PRAGMA foreign_keys=ON`` is set on every connection, so
    a foreign key would make every Discord outcome for an alert whose
    ``notification`` row failed to write an ``IntegrityError`` -- and the
    likely cause of that failure is lock contention during a halt, the moment
    the delivery record matters most. Without it the outcome always lands,
    and a delivery row with no parent *is* the evidence that the bell write
    failed. Readers go through ``notification`` (the bell route's ``EXISTS``),
    so an orphan can never surface as a bell item. The cost is that deleting
    a ``notification`` row does not cascade; nothing deletes them.
    """

    __tablename__ = "notification_delivery"
    __table_args__ = (
        CheckConstraint(
            _in_list("channel", NOTIFICATION_CHANNELS),
            name="ck_notification_delivery_channel",
        ),
        CheckConstraint(
            _in_list("status", NOTIFICATION_DELIVERY_STATUSES),
            name="ck_notification_delivery_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    #: ``notification.id`` -- a soft reference, see the class docstring.
    notification_id: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: Bounded by the writer to ``wire.ERROR_BODY_MAX`` plus the truncation
    #: notice ``vendor_detail`` appends.
    detail: Mapped[str] = mapped_column(String(400), nullable=False)


class FredObservationRecord(Base):
    """One FRED observation of one series, as last fetched.

    Three series: ``DGS3MO``, the risk-free rate's source (decision 19, step
    3), and since step 8's U4 ``VIXCLS`` and ``BAMLH0A0HYM2``, the inputs to
    the composite's ``volatility`` and ``junk_bond`` components
    (:mod:`corollary.data.macro.fred_macro`). Named ``...Record`` because
    :class:`corollary.data.providers.fred.FredObservation` is the value this row
    records -- the :class:`NotificationRecord` convention.

    **One row per ``(series_id, date)``, upserted.** FRED revises
    observations, and a re-fetch overwrites what it finds; nothing here is an
    append-only history.

    **``value`` is ``NULL`` when FRED reported ``"."`` -- no observation.**
    Stored rather than skipped, so a retraction (a value FRED later replaces
    with ``"."``) overwrites the stale number instead of leaving it to be read
    as current. Readers filter ``value IS NOT NULL``; that is a presence test,
    which ``Money`` permits, not a comparison of the stored text.

    **Displayed, never exported** (step 8, C15). ICE's notice on
    ``BAMLH0A0HYM2`` prohibits reproduction of the raw series, so no route
    serves this table's history, as CSV or in bulk. What is served is each
    series' **latest** value for display: the OAS beside the composite's junk
    row, and the VIX close on Market Pulse with its change from the
    observation before.
    """

    __tablename__ = "fred_observation"
    __table_args__ = (
        CheckConstraint(
            _money_shape("value", nullable=True), name="ck_fred_observation_value"
        ),
    )

    series_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: The observation's date -- the session it describes, not when it was
    #: published or fetched. A date, not an instant.
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    #: In the series' own units (``DGS3MO`` is percent). ``Money`` for its
    #: exact-decimal storage; SQL comparison of it is refused.
    value: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: When this row was last written from a FRED response, UTC. The durable
    #: answer to "how fresh is this feed", which survives a restart.
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


def _feed_vendor_pairing() -> str:
    """A CHECK that each feed is stored under the vendor that owns it.

    :class:`corollary.data.news.article.NewsArticle` refuses the contradiction
    at construction; this refuses it at the write boundary too, because
    ``vendor`` is half of the idempotency key ``(vendor, vendor_id)`` and a
    mismatched pair would let one article land under two keys.
    """
    return " OR ".join(
        f"(feed = '{feed.value}' AND vendor = '{vendor}')"
        for feed, vendor in FEED_VENDOR.items()
    )


class NewsArticle(Base):
    """One article as one vendor's feed delivered it (Phase 3 decision 3).

    **Keyed ``(vendor, vendor_id)``**, so re-polling is idempotent. ``feed`` is
    provenance -- which poll fetched the row -- and is CHECK-constrained to
    :data:`NEWS_FEEDS`, ``vendor`` to :data:`NEWS_VENDORS`, and the pair to
    :data:`~corollary.data.news.article.FEED_VENDOR`'s mapping.

    **``canonical_id``: NULL means this row is canonical.** A cross-vendor
    duplicate points at its group's canonical row; the canonical row points
    at nothing. A row naming *itself* is refused (``ck_news_article_canonical``)
    so there is one spelling of "canonical", not two. A canonical row is
    itself canonical -- no chains -- which is ingest's invariant to keep:
    SQLite admits no subquery in a CHECK, so the schema cannot state it.

    **The self-FK has no ``ON DELETE`` action, and that is the enforcement of
    decision 21's "a group goes as a unit, so no ``canonical_id`` dangles".**
    SQLite's default (``NO ACTION``) checks an immediate foreign key at the end
    of each *statement*, so:

    * deleting a canonical row while any duplicate still names it **fails**;
    * deleting a duplicate alone succeeds;
    * deleting a whole group in one ``DELETE ... WHERE id IN (...)`` succeeds.

    ``CASCADE`` was rejected because it would delete a labelled duplicate along
    with its canonical row, and ``SET NULL`` because it would silently promote
    every duplicate to canonical -- one story shown several times in the feed.
    ``RESTRICT`` was rejected because SQLite fires it per row, mid-statement,
    which can refuse the one-statement group delete retention needs. (All of
    this rests on ``PRAGMA foreign_keys=ON``, which ``create_db_engine`` sets.)

    **Two columns beyond the spec's list: ``url_key`` and ``headline_key``.**
    Decision 3 links a duplicate to its canonical row *by normalised URL,
    falling back to normalised headline within +/-10 minutes*. Both lookups
    run against every incoming article, so the normalised forms are stored and
    indexed rather than recomputed over the table:

    * ``url_key`` -- the article's URL as ingest's URL normaliser renders it.
      Indexed alone; equality is a URL match.
    * ``headline_key`` -- the headline as ingest's headline normaliser renders
      it. Indexed together with ``published_at``, so "same headline within
      +/-10 minutes" is one range scan.

    Both are **NOT NULL** and neither is unique: equal keys across vendors are
    precisely the duplicates a group exists to hold. The normalisation
    functions themselves belong to the ingest unit; whatever they are, a row's
    keys must be exactly what they return for that row's ``url`` and
    ``headline``, and changing a normaliser means re-deriving every stored key.

    **Retention (decision 21).** ``summary`` is nulled after 90 days; the rest
    of a labelled article's row -- headline, URL, publisher, time -- is kept
    indefinitely, and unlabelled groups are deleted whole.
    """

    __tablename__ = "news_article"
    __table_args__ = (
        CheckConstraint(_in_list("feed", NEWS_FEEDS), name="ck_news_article_feed"),
        CheckConstraint(
            _in_list("vendor", NEWS_VENDORS), name="ck_news_article_vendor"
        ),
        CheckConstraint(_feed_vendor_pairing(), name="ck_news_article_feed_vendor"),
        CheckConstraint(
            "canonical_id IS NULL OR canonical_id <> id",
            name="ck_news_article_canonical",
        ),
        UniqueConstraint("vendor", "vendor_id", name="uq_news_article_vendor_id"),
        Index("ix_news_article_published_at", "published_at"),
        Index("ix_news_article_canonical_id", "canonical_id"),
        Index("ix_news_article_url_key", "url_key"),
        Index(
            "ix_news_article_headline_key_published_at",
            "headline_key",
            "published_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor: Mapped[str] = mapped_column(String(16), nullable=False)
    vendor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    feed: Mapped[str] = mapped_column(String(32), nullable=False)
    #: NULL: this row is canonical. Otherwise the canonical row of its group.
    canonical_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("news_article.id"), nullable=True
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    url_key: Mapped[str] = mapped_column(String(2048), nullable=False)
    headline: Mapped[str] = mapped_column(String(1024), nullable=False)
    headline_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    #: Nulled by the nightly retention job once the article is 90 days old.
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(128), nullable=True)
    #: The vendor's publication time, UTC.
    published_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: When this row was first written, UTC.
    ingested_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class NewsArticleTicker(Base):
    """One ticker an article is tagged to. ``MARKET`` is a ticker value.

    A child table because Massive tags one story to eight symbols and labels
    each separately (decision 3). Uppercase and non-blank by CHECK -- the
    record uppercases every tag, and a lowercase row would never match a
    lookup. Rows go with their article (``ON DELETE CASCADE``).
    """

    __tablename__ = "news_article_ticker"
    __table_args__ = (
        CheckConstraint(
            "ticker <> '' AND ticker = upper(ticker)",
            name="ck_news_article_ticker_ticker",
        ),
        Index("ix_news_article_ticker_ticker", "ticker"),
    )

    article_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("news_article.id", ondelete="CASCADE"),
        primary_key=True,
    )
    ticker: Mapped[str] = mapped_column(String(32), primary_key=True)


#: ``sentiment_label.direction``'s CHECK set, from :class:`Direction`.
SENTIMENT_DIRECTIONS: tuple[str, ...] = tuple(d.value for d in Direction)

#: ``sentiment_label.tier``'s CHECK set, from :class:`SentimentTier`.
SENTIMENT_TIERS: tuple[str, ...] = tuple(t.value for t in SentimentTier)

#: ``sentiment_label.source``'s CHECK set, from :class:`LabelSource`.
SENTIMENT_SOURCES: tuple[str, ...] = tuple(s.value for s in LabelSource)


def _source_tier_pairing() -> str:
    """A CHECK that each source is stored under its tier (:data:`SOURCE_TIER`)."""
    return " OR ".join(
        f"(source = '{source.value}' AND tier = '{tier.value}')"
        for source, tier in SOURCE_TIER.items()
    )


class SentimentLabelRow(Base):
    """One label on one ticker of one article, by one source (Phase 3 decision 4).

    Design, *Database*: ``sentiment_label(id, article_id, ticker, source, tier,
    direction, reasoning, rule_id, labeled_at)``, UNIQUE ``(article_id,
    ticker, source)``. **No ``confidence`` column.** An item with no row
    displays ``Unclassified``: the table stores labels, never their absence.

    ``direction``, ``tier`` and ``source`` are CHECK-constrained to the enums
    in :mod:`corollary.data.news.labels`, and the source/tier pairing to
    :data:`~corollary.data.news.labels.SOURCE_TIER`. ``rule_id`` is non-null
    (and non-blank) exactly when ``source = 'rules'``. ``ticker`` is
    non-blank uppercase, as ``news_article_ticker``'s tags are.

    **The article FK has no ``ON DELETE`` action, deliberately.** Decision 21
    keeps labels and every labelled article's headline, URL, publisher and
    time indefinitely, and the retention prune deletes only groups of which
    no member carries a label (``retention.prune`` is passed
    :func:`corollary.data.news.labelling.labelled_article_ids`, read under
    the write lock the prune takes first, and the prune shares the news
    store's lock with every label write). So the prune never deletes a
    labelled article, and if anything ever tried, SQLite's statement-end
    check refuses it. ``CASCADE`` was rejected because it would turn a wrong
    retention predicate into labels silently destroyed; ``SET NULL`` because
    a label with no article is an orphan. Named ``...Row`` because
    :class:`~corollary.data.news.labels.SentimentLabel` is the labeller's
    record of the same thing.
    """

    __tablename__ = "sentiment_label"
    __table_args__ = (
        CheckConstraint(
            _in_list("direction", SENTIMENT_DIRECTIONS), name="ck_sentiment_label_direction"
        ),
        CheckConstraint(_in_list("tier", SENTIMENT_TIERS), name="ck_sentiment_label_tier"),
        CheckConstraint(
            _in_list("source", SENTIMENT_SOURCES), name="ck_sentiment_label_source"
        ),
        CheckConstraint(_source_tier_pairing(), name="ck_sentiment_label_source_tier"),
        CheckConstraint(
            "(source = 'rules' AND rule_id IS NOT NULL AND rule_id <> '') "
            "OR (source <> 'rules' AND rule_id IS NULL)",
            name="ck_sentiment_label_rule_id",
        ),
        CheckConstraint(
            "ticker <> '' AND ticker = upper(ticker)",
            name="ck_sentiment_label_ticker",
        ),
        UniqueConstraint(
            "article_id", "ticker", "source", name="uq_sentiment_label_article_ticker_source"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("news_article.id"), nullable=False
    )
    ticker: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    tier: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    #: The rules tier's matched phrase, or the vendor's own text verbatim.
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The pattern that fired, for a rules label; ``NULL`` for a vendor label.
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: When the row was written, UTC. A label never changes after that (Q7):
    #: a later differing label for the same key is logged, not applied.
    labeled_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class WatchSymbol(Base):
    """One manual watch, from the owner's click to its removal (decision 21).

    Manual watches only: the seed, the Markets universe and position
    underlyings are derived where they live and never copied here.

    **A removed watch keeps its row** -- ``removed_at`` is set, nothing is
    deleted -- and a re-add is a new row. At most one row per ticker is
    *active* (``removed_at IS NULL``), which a partial unique index enforces;
    any number of removed rows is history, not a conflict.
    """

    __tablename__ = "watch_symbol"
    __table_args__ = (
        # Uppercase and non-blank, as ``news_article_ticker``'s tags are. The
        # partial unique index below compares case-sensitively, so without
        # this ``acme`` and ``ACME`` could both be active watches of one
        # symbol. ``BRK.B`` passes: ``upper`` leaves the dot alone.
        # (``ticker_tradeability.ticker`` is deliberately unconstrained -- it
        # caches ``malformed_ticker`` verdicts, which need the bad input.)
        CheckConstraint(
            "ticker <> '' AND ticker = upper(ticker)",
            name="ck_watch_symbol_ticker",
        ),
        # ``UtcDateTime`` stores a fixed-width ISO string, so this text
        # comparison orders correctly.
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= added_at",
            name="ck_watch_symbol_removed_after_added",
        ),
        Index(
            "ux_watch_symbol_active_ticker",
            "ticker",
            unique=True,
            sqlite_where=text("removed_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(32), nullable=False)
    added_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class TickerTradeability(Base):
    """One cached tradeability verdict per ticker per session date (decision 21).

    Holds every :class:`corollary.data.news.tradeability.TradeabilityResult`
    the filter can produce, so three columns are nullable:

    * ``standard_root`` -- ``None``: the standard-contract check was not run.
    * ``avg_volume_20d`` -- ``None``: no completed session to average over,
      or a partial window with no usable IPO date (Q12). An integer share
      count otherwise (Q10: a recent listing averages over the 1-20 sessions
      it has).
    * ``last_close`` -- ``None``: no completed bar. ``Money``; SQL comparison
      of it is refused, so a "close >= $5" filter reads rows into Python.

    ``(ticker, session_date)`` is the primary key, which is the spec's UNIQUE
    pair; the table has no surrogate id because nothing refers to a row.

    **``failures`` is one column beyond the spec's list**: the result's
    :class:`~corollary.data.news.tradeability.TradeabilityFailure` values,
    comma-joined in the filter's declaration order, and ``''`` exactly when the
    ticker passes. A failure is cached for the whole session, so a cached row
    that could not say *why* would make the one question worth asking about it
    unanswerable until tomorrow. ``passes`` is kept as its own column for the
    candidate query, and ``ck_ticker_tradeability_passes`` holds the two
    together. The tokens are not validated in SQL; the writer builds the
    string from the enum and nothing else.
    """

    __tablename__ = "ticker_tradeability"
    __table_args__ = (
        CheckConstraint(
            "typeof(sessions_available) = 'integer' AND sessions_available >= 0",
            name="ck_ticker_tradeability_sessions_available",
        ),
        CheckConstraint(
            "avg_volume_20d IS NULL OR "
            "(typeof(avg_volume_20d) = 'integer' AND avg_volume_20d >= 0)",
            name="ck_ticker_tradeability_avg_volume_20d",
        ),
        CheckConstraint(
            _money_shape("last_close", nullable=True),
            name="ck_ticker_tradeability_last_close",
        ),
        CheckConstraint(
            "(passes = 1 AND failures = '') OR (passes = 0 AND failures <> '')",
            name="ck_ticker_tradeability_passes",
        ),
    )

    ticker: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: The session the verdict is for; only sessions strictly before it count.
    session_date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    has_options: Mapped[bool] = mapped_column(Boolean, nullable=False)
    standard_root: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    avg_volume_20d: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_close: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: The ADV divisor: 20 for an established name, 1-20 for a recent listing
    #: (Q10, on a real IPO date since Q12), 0 when nothing could be averaged
    #: (no completed session, or ``ipo_date_unavailable``) -- "ADV over N
    #: sessions".
    sessions_available: Mapped[int] = mapped_column(Integer, nullable=False)
    passes: Mapped[bool] = mapped_column(Boolean, nullable=False)
    failures: Mapped[str] = mapped_column(String(256), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class TickerIpoDate(Base):
    """One ticker's IPO date, as the vendor states it -- owner decision Q12 (migration 0009).

    The tradeability filter asks for an IPO date only for a **partial ADV
    window** -- a ticker whose first completed bar falls after the window's
    first session, with none in the one-year lookback -- and a date does not
    change, so each ticker costs at most one Finnhub ``/stock/profile2`` call
    ever. Cached across sessions, unlike ``ticker_tradeability``'s per-session
    verdicts.

    **Only a successfully parsed date is ever stored**, which is why
    ``ipo_date`` is ``NOT NULL``. A body with no usable ``ipo`` fails the ticker
    closed for that session (its ``ticker_tradeability`` row says
    ``ipo_date_unavailable``) and is asked again next session; a transport
    failure, a 403 or a timeout stores nothing anywhere and is retried next
    cycle. Storing either as a permanent answer would turn a vendor outage
    into a ticker that can never be judged again.

    ``fetched_at`` is when the date was fetched, UTC. ``ticker`` carries
    ``watch_symbol``'s non-blank uppercase CHECK so a lookup cannot miss on
    case.
    """

    __tablename__ = "ticker_ipo_date"
    __table_args__ = (
        CheckConstraint(
            "ticker <> '' AND ticker = upper(ticker)",
            name="ck_ticker_ipo_date_ticker",
        ),
    )

    ticker: Mapped[str] = mapped_column(String(32), primary_key=True)
    ipo_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


#: A snapshot attempt is one of these (migration 0010). ``refused`` is
#: recorded so the UI can say why the seed did not move, and never becomes
#: current.
SPDR_SNAPSHOT_STATUSES: tuple[str, ...] = ("accepted", "refused")


class SpdrHoldingsSnapshot(Base):
    """One attempt to build the SPDR sector seed from a quarter's N-PORT filings.

    Phase 3 step 4, owner decision: the eleven Select Sector SPDRs' holdings
    come from SEC N-PORT, with CUSIPs resolved to tickers by Alpaca, and are
    stored here rather than written into the source tree. The builder is
    :mod:`corollary.data.seeds.nport`.

    **The current seed is the latest ``accepted`` row** -- by ``report_date``,
    then ``id``. A ``refused`` row records the rule and the reason the
    attempt failed validation (fail closed: the previous accepted snapshot
    stays current) and holds no ``spdr_holding`` rows. An attempt that was
    *aborted* -- SEC refused access, or a CUSIP lookup failed with something
    other than "unknown" -- stores nothing at all and is retried next run.

    ``report_date`` is N-PORT's ``repPdDate`` (the holdings' as-of date) for
    the quarter the filing index named; ``filed_date`` is the latest filing
    date among the funds' filings. ``built_at`` is when the attempt finished,
    UTC -- deliberately not called ``loaded_at``, since a refused attempt
    loaded nothing. ``skipped_lines`` counts equity lines that were logged and
    skipped (no CUSIP, a CUSIP Alpaca does not know, an unusable symbol or
    weight).
    """

    __tablename__ = "spdr_holdings_snapshot"
    __table_args__ = (
        CheckConstraint(
            "status IN ('accepted', 'refused')",
            name="ck_spdr_holdings_snapshot_status",
        ),
        # An accepted snapshot carries no refusal; a refused one always says why.
        CheckConstraint(
            "(status = 'accepted' AND rule IS NULL AND reason IS NULL) OR "
            "(status = 'refused' AND rule IS NOT NULL AND rule <> '' "
            "AND reason IS NOT NULL AND reason <> '')",
            name="ck_spdr_holdings_snapshot_verdict",
        ),
        CheckConstraint(
            "typeof(skipped_lines) = 'integer' AND skipped_lines >= 0",
            name="ck_spdr_holdings_snapshot_skipped_lines",
        ),
        Index("ix_spdr_holdings_snapshot_status_report_date", "status", "report_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    filed_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    built_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    skipped_lines: Mapped[int] = mapped_column(Integer, nullable=False)


class SpdrHoldingRow(Base):
    """One resolved common-equity holding of one fund in an accepted snapshot.

    ``weight`` is N-PORT's ``pctVal`` -- percent of the fund's net assets --
    as the exact decimal text the filing wrote, stored as ``Money`` (TEXT).
    SQL comparison of it is refused; the loader compares in Python.

    ``series_id`` and ``accession`` name the fund's filing, so any row traces
    back to the document it came from. ``symbol`` is Alpaca's answer for the
    ``cusip``, class shares in the dot form (``BRK.B``); a symbol is never
    derived from ``name``. A line N-PORT filed with no CUSIP (``000000000``)
    and only an ISIN is stored with ``cusip`` NULL and the ``isin`` that an
    :class:`~corollary.data.seeds.nport.IsinResolver` answered for; ``isin``
    is also kept, when the filing gave one, on CUSIP-resolved rows. Every row
    carries at least one of the two (CHECK). The key is ``(snapshot_id, etf, symbol)`` -- the
    seed's own invariant that no symbol appears twice within a fund.
    """

    __tablename__ = "spdr_holding"
    __table_args__ = (
        CheckConstraint(
            "etf <> '' AND etf = upper(etf)", name="ck_spdr_holding_etf"
        ),
        CheckConstraint(
            "symbol <> '' AND symbol = upper(symbol)", name="ck_spdr_holding_symbol"
        ),
        CheckConstraint(
            "cusip IS NULL OR (length(cusip) = 9 AND cusip = upper(cusip))",
            name="ck_spdr_holding_cusip",
        ),
        CheckConstraint(
            "isin IS NULL OR (length(isin) = 12 AND isin = upper(isin))",
            name="ck_spdr_holding_isin",
        ),
        CheckConstraint(
            "cusip IS NOT NULL OR isin IS NOT NULL", name="ck_spdr_holding_identifier"
        ),
        CheckConstraint(
            f"({_money_shape('weight')}) AND substr(weight, 1, 1) <> '-'",
            name="ck_spdr_holding_weight",
        ),
    )

    snapshot_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("spdr_holdings_snapshot.id", ondelete="CASCADE"),
        primary_key=True,
    )
    etf: Mapped[str] = mapped_column(String(8), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    sector: Mapped[str] = mapped_column(String(64), nullable=False)
    series_id: Mapped[str] = mapped_column(String(10), nullable=False)
    accession: Mapped[str] = mapped_column(String(20), nullable=False)
    cusip: Mapped[str | None] = mapped_column(String(9), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Money, nullable=False)


#: The ISIN sources :class:`IsinTicker` may record. One, for now.
ISIN_TICKER_SOURCES: tuple[str, ...] = ("openfigi",)


class IsinTicker(Base):
    """One **accepted** ISIN -> ticker answer, cached for the SPDR seed (migration 0012).

    Phase 3 spec Q17: the N-PORT equity lines filed with an ISIN and no
    CUSIP are resolved through OpenFIGI by
    :class:`corollary.data.seeds.isin.OpenFigiIsinResolver`, under the
    acceptance rule stated there. Only an answer that rule accepted is
    written; a refused ISIN is never stored and is asked again next run.

    A cached ``ticker`` is re-checked against the day's asset directory on
    every use, and a row whose ticker the broker no longer lists is deleted
    (that run leaves the line unresolved; the next asks OpenFIGI afresh).

    ``ticker`` is in the dot form (``BRK.B``). ``composite_figi`` is the
    accepted US composite record's ``compositeFIGI`` when the accepted
    records agree on one, else ``None``. ``resolved_at`` is aware UTC. No
    money columns.
    """

    __tablename__ = "isin_ticker"
    __table_args__ = (
        CheckConstraint(
            "length(isin) = 12 AND isin = upper(isin)", name="ck_isin_ticker_isin"
        ),
        CheckConstraint(
            "ticker <> '' AND ticker = upper(ticker)", name="ck_isin_ticker_ticker"
        ),
        CheckConstraint(
            "composite_figi IS NULL OR length(composite_figi) = 12",
            name="ck_isin_ticker_composite_figi",
        ),
        CheckConstraint("source IN ('openfigi')", name="ck_isin_ticker_source"),
    )

    isin: Mapped[str] = mapped_column(String(12), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), nullable=False)
    composite_figi: Mapped[str | None] = mapped_column(String(12), nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    resolved_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


# --------------------------------------------------------------------- #
# The self-audit (Phase 3 step 6, decisions 12 and 13, migration 0014)
# --------------------------------------------------------------------- #

#: Decision 12's two grading windows, in regular-session minutes from the
#: reference: ``1h`` is +60, ``1d`` is +390 (``calendars.py``, never a clock
#: offset). The spelling is the spec's.
SENTIMENT_WINDOWS: tuple[str, ...] = ("1h", "1d")

#: Why a label got an outcome row and no grade (decision 12). A label outside
#: both graded sets is recorded rather than silently dropped, so the run says
#: what it did not grade and never queues the label again.
#:
#: * ``off_watch_untradeable`` -- off the watch universe and failing decision
#:   21's tradeability filter.
#: * ``discovery_cap`` -- off-watch and tradeable, but its ticker fell outside
#:   that run's 250 discovery tickers.
#: * ``price_unavailable`` -- in a graded set, its window matured, but there is
#:   no SIP bar for the ticker (or SPY) at the reference or outcome instant: a
#:   renamed symbol, a vendor gap.
#:
#: **The third member extends the spec**, whose set is the first two only. It
#: is an orchestrator decision from the unit 6.1 audit, and the owner is told.
#: Without it a matured label with no price has three outcomes, all wrong: the
#: run fails forever on it, the label stays ungraded with nothing saying so
#: (decision 12: "never silently dropped from the audit"), or the grader
#: invents a price. Like the other two, a ``price_unavailable`` row carries no
#: prices (``ck_label_outcome_shape``).
#:
#: **When to give up and write it is unit 6.2's policy, not the schema's** --
#: for example only once the window ended more than a week before the run, so
#: a transient outage is retried next Saturday rather than recorded. The
#: schema cannot tell a permanent gap from a transient one; the grader must.
#:
#: * ``duplicate_copy`` -- **also extends the spec** (orchestrator decision,
#:   unit 6.4a's audit fix). One story stored twice -- an Alpaca and a Finnhub
#:   copy linked into one canonical group by decision 3 -- is labelled once per
#:   copy, but it is one event. The feed, Movers and the tradeability refresh
#:   show one label per (group, ticker, source)
#:   (:func:`corollary.data.news.signals.group_labels`), and the audit grades
#:   that same one; every other copy gets this row, so it is recorded, never
#:   counted toward a floor or an accuracy, and never reloaded.
#: * ``off_watch_unverdicted`` -- **owner decision Q24a** (migration 0020). An
#:   off-watch label with no tradeability verdict on or before its reference
#:   session, none of which the audit could backfill before decision 14's
#:   wait ran out. It was written ``off_watch_untradeable`` before 0020,
#:   which claimed a verdict nobody had reached; this reason says what is
#:   known. A membership skip, like the untradeable one.
LABEL_SKIP_REASONS: tuple[str, ...] = (
    "off_watch_untradeable",
    "discovery_cap",
    "price_unavailable",
    "duplicate_copy",
    "off_watch_unverdicted",
)

#: The skips that are decided by **membership** -- the label is in neither
#: graded set -- and so carry no ``scope``. ``price_unavailable`` is not one:
#: its label was in a graded set and only the bar was missing.
#: ``duplicate_copy`` is: the copy is in no graded set, its group's pick is.
LABEL_MEMBERSHIP_SKIP_REASONS: tuple[str, ...] = (
    "off_watch_untradeable",
    "discovery_cap",
    "duplicate_copy",
    "off_watch_unverdicted",
)

#: Which graded set one outcome's label was in, **as classified by the run
#: that wrote it** (``label_outcome.scope``, unit 6.3). Not ``ACCURACY_SCOPES``:
#: ``all`` is an aggregate of these two, never one label's classification.
LABEL_OUTCOME_SCOPES: tuple[str, ...] = ("watch", "discovery")

#: What started an audit run (decision 12's *Schedule*):
#:
#: * ``scheduled`` -- the Saturday 10:00 ET job.
#: * ``manual`` -- ``POST /api/settings/sentiment/audit``, at most once an hour.
AUDIT_RUN_TRIGGERS: tuple[str, ...] = ("scheduled", "manual")

#: An audit run's lifecycle. ``running`` is the only state with no
#: ``finished_at`` (``ck_audit_run_finished``):
#:
#: * ``running`` -- started, not yet finished. **At most one row is running**
#:   (``uq_audit_run_one_running``). A row left here by a process that died
#:   mid-run stays here and blocks the next run *loudly* -- its insert fails
#:   the unique index -- until it is closed; see :class:`AuditRun`.
#: * ``succeeded`` -- graded, computed accuracy, applied the transitions.
#: * ``failed`` -- stopped short; ``detail`` says where.
AUDIT_RUN_STATUSES: tuple[str, ...] = ("running", "succeeded", "failed")

#: Which labels a ``sentiment_accuracy`` row counts (decision 13), stored so
#: the figure a transition acted on is the figure kept:
#:
#: * ``trailing_28d`` -- graded labels over the trailing 28 calendar days; the
#:   demotion check and its 30-label floor.
#: * ``since_demotion`` -- labels graded since the source's demotion; the
#:   re-promotion check and its 100-label floor.
ACCURACY_BASES: tuple[str, ...] = ("trailing_28d", "since_demotion")

#: Which slice of a source's labels a row counts (decision 12). Transitions
#: act on ``all``; ``watch`` and ``discovery`` are the display splits.
ACCURACY_SCOPES: tuple[str, ...] = ("all", "watch", "discovery")

#: ``SENTIMENT_SOURCE_STATUSES`` -- decision 13's per-source state -- is
#: defined beside ``AUDIT_CATEGORIES``, because ``AuditLog``'s CHECK reads it.


def _non_negative_count(column: str) -> str:
    """A whole number, zero allowed. ``typeof`` for the reason ``_positive_count`` gives."""
    return f"typeof({column}) = 'integer' AND {column} >= 0"


def _price_check(column: str) -> str:
    """A nullable, non-negative money string -- a price, never a P&L."""
    return (
        f"({_money_shape(column, nullable=True)}) "
        f"AND ({column} IS NULL OR substr({column}, 1, 1) <> '-')"
    )


#: Decision 12: "a skipped row carries no prices". Restated the other way
#: too, because the converse is what a grader can get wrong silently: a graded
#: row carries everything it was graded on, **``benchmark_return`` included**.
#: Were it nullable, a grader that failed to fetch SPY could store a ticker's
#: raw return as its excess one and the row would look graded -- crediting the
#: label with beta, which Q5 rejects. NOT NULL makes that row unwritable; a
#: missing SPY bar is ``price_unavailable`` instead.
#:
#: A ``MARKET`` label grades against SPY's *raw* return (Q5), so it stores
#: SPY's return in ``benchmark_return`` **and the same value** in
#: ``excess_return`` -- the column holds "the return graded" in every row, and
#: a ``MARKET`` row is one where that return is the benchmark itself. Nothing
#: here checks the two are equal on a ``MARKET`` row: the ticker lives on
#: ``sentiment_label``, which a CHECK cannot read, and unit 6.2 tests it.
#:
#: ``correct`` is NULL on any graded neutral label (Q5), which a CHECK cannot
#: see either, for the same reason. **A directional graded row with
#: ``correct`` NULL silently drops out of every count** -- it is in neither
#: ``graded`` nor ``neutral`` -- so unit 6.2 must give a zero excess return an
#: explicit rule (correct, incorrect, or neutral) rather than leave it NULL.
_LABEL_OUTCOME_SHAPE = (
    "(skip_reason IS NOT NULL "
    "AND reference_at IS NULL AND reference_price IS NULL "
    "AND outcome_at IS NULL AND outcome_price IS NULL "
    "AND benchmark_return IS NULL AND excess_return IS NULL "
    "AND correct IS NULL) "
    "OR (skip_reason IS NULL "
    "AND reference_at IS NOT NULL AND reference_price IS NOT NULL "
    "AND outcome_at IS NOT NULL AND outcome_price IS NOT NULL "
    "AND benchmark_return IS NOT NULL AND excess_return IS NOT NULL)"
)

#: ``ck_label_outcome_scope``: ``label_outcome.scope`` is NULL **exactly** on
#: the membership skips (:data:`LABEL_MEMBERSHIP_SKIP_REASONS` -- the label
#: was in neither graded set) and one of :data:`LABEL_OUTCOME_SCOPES` on every
#: other row, graded and ``price_unavailable`` alike. Any other skip reason
#: matches neither branch and is refused. Every comparison is guarded with an
#: explicit ``IS [NOT] NULL``, because a CHECK that evaluates to NULL passes in
#: SQLite: ``scope IN (...)`` on a NULL scope is NULL, not false, and without
#: the guard a graded row with no scope would be admitted.
_LABEL_OUTCOME_SCOPE = (
    "(skip_reason IS NOT NULL AND "
    + _in_list("skip_reason", LABEL_MEMBERSHIP_SKIP_REASONS)
    + " AND scope IS NULL) "
    "OR ((skip_reason IS NULL OR skip_reason = 'price_unavailable') "
    "AND scope IS NOT NULL AND "
    + _in_list("scope", LABEL_OUTCOME_SCOPES)
    + ")"
)

#: ``detail`` is a JSON object or absent. ``CASE`` rather than ``AND`` because
#: ``json_type`` *raises* on malformed text instead of answering false, and
#: SQLite does not promise to short-circuit ``AND``.
_AUDIT_RUN_DETAIL = (
    "detail IS NULL OR "
    "(CASE WHEN json_valid(detail) THEN json_type(detail) = 'object' ELSE 0 END)"
)

#: ``ck_audit_run_voided`` (R4, migration 0018): a run stands -- both NULL --
#: or was voided with a reason, both set. The reason is non-blank (SQLite's
#: ``trim`` strips spaces only; the void tool strips all whitespace before it
#: gets here), and only a finished run can be voided: a ``running`` row has
#: decided nothing yet.
_AUDIT_RUN_VOIDED = (
    "(voided_at IS NULL AND void_reason IS NULL) "
    "OR (voided_at IS NOT NULL AND void_reason IS NOT NULL "
    "AND trim(void_reason) <> '' AND status <> 'running')"
)

#: A source is either untouched since its seed or carries the whole of the
#: transition that moved it: when, why, and which run. Every state but
#: ``unaudited`` is reached only by a run, so a row naming none was written by
#: something that is not the audit -- decision 13 makes the run the only writer.
_SOURCE_STATUS_TRANSITION = (
    "(status = 'unaudited' AND changed_at IS NULL AND reason IS NULL "
    "AND audit_run_id IS NULL) "
    "OR (status <> 'unaudited' AND changed_at IS NOT NULL "
    "AND reason IS NOT NULL AND reason <> '' AND audit_run_id IS NOT NULL)"
)


class AuditRun(Base):
    """One self-audit run (decision 12): when, why, and how it ended.

    Design, *Database*: ``audit_run(id, started_at, finished_at, trigger,
    status, detail)``. ``trigger`` in :data:`AUDIT_RUN_TRIGGERS`, ``status``
    in :data:`AUDIT_RUN_STATUSES`, both CHECK-constrained; ``finished_at`` is
    NULL exactly while ``running``.

    ``detail`` "carries the count of labels and tickers skipped by the
    discovery cap" -- a JSON **object**, so a later key needs no migration,
    and a failed run's error goes in the same place. The CHECK refuses
    anything that is not one. Text rather than SQLAlchemy's ``JSON``, because
    ``JSON`` writes Python ``None`` as the JSON text ``null`` rather than SQL
    NULL, which the CHECK would then refuse.

    **One run at a time.** ``uq_audit_run_one_running`` is a partial unique
    index on ``status`` where ``status = 'running'``, so a second ``running``
    row is refused. That matters because the manual trigger's once-an-hour
    limit governs manual runs only: without the index a POST at Saturday 10:01
    ET would start beside the 10:00 scheduled run, the two spans would
    overlap, and a transition's ``audit_log.at`` would fall inside both (see
    :class:`SentimentSourceStatus`'s history join). Finished rows, any number
    of them, are outside the index.

    **A stale ``running`` row blocks the next run loudly, by design.** A
    process that dies mid-run leaves its row ``running`` with ``finished_at``
    NULL, and the next run's insert fails the index rather than quietly
    starting beside it. Unit 6.4's scheduler must close a stale row first --
    set ``status = 'failed'`` and ``finished_at``, with ``detail`` saying it
    was found abandoned -- and only then insert the new run. That closing
    order puts the next run's ``started_at`` no earlier than the previous
    run's ``finished_at``; 6.4 must take ``started_at >=`` the closed row's
    ``finished_at`` (one clock reading may serve both), and the half-open
    join interval keeps two such spans disjoint even when the two are equal.

    Audit history is kept indefinitely (decision 21), so nothing that names a
    run cascades: every FK onto this table has no ``ON DELETE`` action.
    """

    __tablename__ = "audit_run"
    __table_args__ = (
        Index(
            "uq_audit_run_one_running",
            "status",
            unique=True,
            sqlite_where=text("status = 'running'"),
        ),
        CheckConstraint(
            _in_list('"trigger"', AUDIT_RUN_TRIGGERS), name="ck_audit_run_trigger"
        ),
        CheckConstraint(_in_list("status", AUDIT_RUN_STATUSES), name="ck_audit_run_status"),
        CheckConstraint(
            "(status = 'running' AND finished_at IS NULL) "
            "OR (status <> 'running' AND finished_at IS NOT NULL)",
            name="ck_audit_run_finished",
        ),
        CheckConstraint(_AUDIT_RUN_DETAIL, name="ck_audit_run_detail"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: ``trigger`` is an SQL keyword. SQLAlchemy quotes the column; the CHECK
    #: text quotes it by hand.
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: When the run was voided (R4, migration 0018), UTC; NULL while it
    #: stands. ``status`` keeps recording what the run *did*; whether it
    #: stands is this separate fact. Every reader of "the last run" excludes
    #: a voided one.
    voided_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The owner's reason, given to ``scripts/void_audit_run.py``. Both or
    #: neither with ``voided_at``, non-blank, and only on a finished run
    #: (``ck_audit_run_voided``). **A column-level CHECK, deliberately**: it
    #: is the one form SQLite's ``ALTER TABLE ADD COLUMN`` accepts, and a
    #: batch rebuild of ``audit_run`` is impossible on a populated database
    #: -- three tables reference it, ``PRAGMA foreign_keys=ON`` holds during
    #: migrations, and the rebuild's ``DROP TABLE`` fails on their rows. See
    #: migration 0018. Declared here at column level too, so ``create_all()``
    #: writes the DDL the migration does.
    void_reason: Mapped[str | None] = mapped_column(
        Text, CheckConstraint(_AUDIT_RUN_VOIDED, name="ck_audit_run_voided"), nullable=True
    )


def _label_outcome_checks(prefix: str) -> tuple[CheckConstraint, ...]:
    """``label_outcome``'s CHECKs, in its declared order, named for ``prefix``.

    One definition for the live table and its archive
    (:class:`LabelOutcomeVoided`), so an archived row is held to exactly the
    shape it had when it was graded.
    """
    return (
        CheckConstraint(_in_list('"window"', SENTIMENT_WINDOWS), name=f"ck_{prefix}_window"),
        CheckConstraint(
            _in_list_or_null("skip_reason", LABEL_SKIP_REASONS),
            name=f"ck_{prefix}_skip_reason",
        ),
        CheckConstraint(_LABEL_OUTCOME_SHAPE, name=f"ck_{prefix}_shape"),
        CheckConstraint(_LABEL_OUTCOME_SCOPE, name=f"ck_{prefix}_scope"),
        CheckConstraint(_price_check("reference_price"), name=f"ck_{prefix}_reference_price"),
        CheckConstraint(_price_check("outcome_price"), name=f"ck_{prefix}_outcome_price"),
        CheckConstraint(
            _money_shape("benchmark_return", nullable=True),
            name=f"ck_{prefix}_benchmark_return",
        ),
        CheckConstraint(
            _money_shape("excess_return", nullable=True),
            name=f"ck_{prefix}_excess_return",
        ),
    )


class LabelOutcome(Base):
    """One label's grade in one window, or the record that it was not graded.

    Design, *Database*: ``label_outcome(label_id, window, reference_at,
    reference_price, outcome_at, outcome_price, benchmark_return,
    excess_return, correct, skip_reason, audit_run_id)``, UNIQUE ``(label_id,
    window)`` -- the primary key here, as ``ticker_tradeability``'s UNIQUE is.
    ``window`` in :data:`SENTIMENT_WINDOWS`; ``skip_reason`` in
    :data:`LABEL_SKIP_REASONS` or NULL when graded; a skipped row carries no
    prices and a graded one carries all of them, ``benchmark_return``
    included (``ck_label_outcome_shape``). ``correct`` is NULL for a neutral
    label (Q5), and must not be NULL for a directional one -- see
    ``_LABEL_OUTCOME_SHAPE`` for why that is unit 6.2's rule to enforce.

    **``scope`` extends the spec's column list** (orchestrator decision, unit
    6.3; migration 0014 amended in place). ``sentiment_accuracy`` stores
    watch/discovery splits, and its trailing-28-day figure is recomputed every
    run from *past* outcome rows, so each row must keep the classification the
    run that graded it made. Recomputing it from today's watch universe would
    let membership drift rewrite history: a ticker added to the watch list
    would move every one of its old discovery grades into the watch split.
    ``scope`` is in :data:`LABEL_OUTCOME_SCOPES`, NULL **exactly** when
    ``skip_reason`` is one of :data:`LABEL_MEMBERSHIP_SKIP_REASONS`, and NOT
    NULL otherwise -- graded rows and ``price_unavailable`` rows both
    (``ck_label_outcome_scope``).

    **Prices are** ``Money`` -- exact decimal TEXT, every SQL comparison
    refused. **So are the two returns**, deliberately. A return is a ratio of
    two ``Money`` prices, computed as ``Decimal`` in Python, and the rule is
    that no float touches it on any path. The alternatives each break that:
    ``Float`` is a float; ``Numeric`` on SQLite applies NUMERIC *affinity*
    and stores a REAL (the leak ``corollary.db.types`` documents); an integer
    of basis points rounds away exactly the small excess returns whose
    *sign* is the grade. ``Money``'s refused comparisons cost nothing here:
    ``correct`` is decided in Python from the ``Decimal`` and stored, and
    accuracy is counted from ``correct``, never from comparing return text.
    The width is ``Money``'s 40 characters, and the shape CHECK refuses
    anything longer, so **the grader must quantize** every return to a fixed
    exponent before storing it. A ``Decimal`` quotient carries the context's
    28 significant digits, and a small one written out in plain notation --
    sign, ``0.``, leading zeros, then 28 digits -- can exceed 40 characters.
    Quantize the ticker's and SPY's returns, then subtract: the difference
    keeps their exponent. Unit 6.2 tests the widest case it can produce.

    The label and run FKs carry no ``ON DELETE`` action: outcomes and labels
    are kept indefinitely (decision 21).
    """

    __tablename__ = "label_outcome"
    __table_args__ = _label_outcome_checks("label_outcome")

    label_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sentiment_label.id"), primary_key=True
    )
    #: ``window`` is an SQL keyword (window functions); quoted in the CHECK.
    window: Mapped[str] = mapped_column(String(4), primary_key=True)
    #: The instant the reference price is taken at: the label's publication
    #: if inside the regular session, else the next session's open. UTC.
    reference_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    reference_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: ``reference_at`` plus the window, in session minutes. UTC.
    outcome_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    outcome_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: SPY's raw return over the same instants. Set on **every** graded row,
    #: ``MARKET`` included; NULL only on a skipped one.
    benchmark_return: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: The return graded: the ticker's in excess of SPY's, or -- on a
    #: ``MARKET`` label -- SPY's own, equal to ``benchmark_return`` (Q5).
    excess_return: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    skip_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: The graded set the label was in when this row was written; NULL on a
    #: membership skip. See the class docstring for why it is stored.
    scope: Mapped[str | None] = mapped_column(String(16), nullable=True)
    audit_run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("audit_run.id"), nullable=False
    )


class LabelOutcomeVoided(Base):
    """A voided run's grade, archived (R4, migration 0018). Nothing is deleted.

    Voiding run N moves every ``label_outcome`` row with ``audit_run_id = N``
    here, in the void's one transaction. The move frees ``label_outcome``'s
    ``(label_id, window)`` key, so the next run grades those labels afresh,
    while the record of what a notified demotion rested on survives.

    Exactly ``label_outcome``'s columns and CHECKs, plus ``voided_at``. The
    key is ``(label_id, window, audit_run_id)``: one label and window can be
    graded, voided, re-graded and voided again, and each voided grade is a
    row. No reader of accuracy reads this table.
    """

    __tablename__ = "label_outcome_voided"
    __table_args__ = _label_outcome_checks("label_outcome_voided")

    label_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sentiment_label.id"), primary_key=True
    )
    window: Mapped[str] = mapped_column(String(4), primary_key=True)
    reference_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    reference_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    outcome_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    outcome_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    benchmark_return: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    excess_return: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    skip_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scope: Mapped[str | None] = mapped_column(String(16), nullable=True)
    audit_run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("audit_run.id"), primary_key=True
    )
    #: The void's instant, UTC -- the same reading as ``audit_run.voided_at``.
    voided_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class SentimentAccuracy(Base):
    """One run's counts for one source, window, basis and scope (decisions 12, 13).

    Design, *Database*: ``sentiment_accuracy(audit_run_id, source, window,
    basis, scope, graded, correct, neutral)``, UNIQUE on everything but the
    counts -- the primary key here. **Counts only; the percentage is derived
    on read**, so no rounded figure is ever stored beside the numbers it came
    from.

    What the three counts mean, since the spec names them and no more:

    * ``graded`` -- graded **directional** labels: the accuracy denominator,
      and the number decision 13's 30 / 100 floors compare against.
    * ``correct`` -- how many of those were correct; at most ``graded``.
    * ``neutral`` -- graded neutral labels, reported beside the figure and
      counted in neither of the others (Q5).

    Skipped outcomes are in none of the three.

    ``sessions`` (migration 0017; R3, owner decision Q23b) is how many
    distinct regular sessions the ``graded`` labels span --
    ``corollary.data.news.audit.label_session``, counted over exactly the
    labels ``graded`` counts. Decision 13's eligibility needs at least
    ``MIN_ELIGIBLE_SESSIONS`` (5) in each window beside its 30 / 100 label
    floor, so the figure a transition acted on is the figure stored here.
    **NULL means the row was written before Q23b** and carries no session
    count; no reader may treat NULL as eligible. The runner writes it on every
    row it writes, zeros included.
    """

    __tablename__ = "sentiment_accuracy"
    __table_args__ = (
        CheckConstraint(
            _in_list("source", SENTIMENT_SOURCES), name="ck_sentiment_accuracy_source"
        ),
        CheckConstraint(
            _in_list('"window"', SENTIMENT_WINDOWS), name="ck_sentiment_accuracy_window"
        ),
        CheckConstraint(_in_list("basis", ACCURACY_BASES), name="ck_sentiment_accuracy_basis"),
        CheckConstraint(_in_list("scope", ACCURACY_SCOPES), name="ck_sentiment_accuracy_scope"),
        CheckConstraint(_non_negative_count("graded"), name="ck_sentiment_accuracy_graded"),
        CheckConstraint(
            f"{_non_negative_count('correct')} AND correct <= graded",
            name="ck_sentiment_accuracy_correct",
        ),
        CheckConstraint(_non_negative_count("neutral"), name="ck_sentiment_accuracy_neutral"),
        CheckConstraint(
            f"sessions IS NULL OR ({_non_negative_count('sessions')})",
            name="ck_sentiment_accuracy_sessions",
        ),
    )

    audit_run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("audit_run.id"), primary_key=True
    )
    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    window: Mapped[str] = mapped_column(String(4), primary_key=True)
    basis: Mapped[str] = mapped_column(String(16), primary_key=True)
    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    graded: Mapped[int] = mapped_column(Integer, nullable=False)
    correct: Mapped[int] = mapped_column(Integer, nullable=False)
    neutral: Mapped[int] = mapped_column(Integer, nullable=False)
    #: NULL: written before Q23b, never eligible. See the class docstring.
    sessions: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SentimentSourceStatus(Base):
    """One source's audit state (decision 13): one row per source, ever.

    Design, *Database*: ``sentiment_source_status(source, status, changed_at,
    reason, audit_run_id)``, ``status`` in :data:`SENTIMENT_SOURCE_STATUSES`.
    Both rows (``rules``, ``massive``) are seeded ``unaudited`` by migration
    0014 and by ``db.seed.seed()``, which only fills an absent row.

    **Only an audit run, scheduled or manual, decides a status, and a void
    (``data/news/audit_void.py``) only restores one an earlier run decided,
    or the seed's; there is no route to set it by hand.**
    ``ck_sentiment_source_status_transition`` holds the part of
    that a schema can: an ``unaudited`` row is the untouched seed -- no
    ``changed_at``, ``reason`` or ``audit_run_id`` -- and any other status
    carries all three.

    **``changed_at`` is NULL on an ``unaudited`` row by design**, not
    missing data: seeding is not a change, so there is no instant to record.
    The API's "since when" must read that as **"never audited"** and say so --
    never substitute the migration's date, the row's insert time, or "now".

    **This row holds the latest transition only; history is not a table.**
    ``reason`` -- the spec's "the reason carries the two accuracies" -- is the
    latest transition's. ``audit_log`` has no reason column, so a *past*
    transition's reason and run are recovered by a join instead:

    1. its ``audit_log`` row: ``category = 'sentiment'``, ``field`` = the
       source, ``previous_value`` / ``new_value`` = the two statuses
       (``ck_audit_log_sentiment_row`` holds that shape);
    2. joined to the **one** ``audit_run`` whose span contains that row's
       ``at``. The interval is **half-open**: ``started_at < audit_log.at <=
       finished_at``. Each run starts strictly after the previous finished --
       ``uq_audit_run_one_running`` allows one ``running`` row, and a stale
       one is closed (``finished_at`` set) before the next is inserted, see
       :class:`AuditRun` -- so the spans are disjoint and at most one matches;
    3. that run's ``sentiment_accuracy`` row that is "the figure a
       transition acted on" (decision 13), selected by:

       * ``source`` = ``audit_log.field``. That is also what tells two
         sources' transitions in the same run apart.
       * ``scope = 'all'`` -- decision 12: "Transitions act on ``all``";
         ``watch`` and ``discovery`` are display splits only.
       * ``basis`` from ``previous_value``: a ``demoted`` source was judged
         for re-promotion on ``since_demotion``; an ``unaudited`` or
         ``active`` one was judged for demotion on ``trailing_28d``.
       * one row per ``window``, both kept.

       A source transitions **at most once per run**, so ``(run, source)``
       names at most one ``audit_log`` row and the selection is unambiguous.

    Unit 6.4 (the runner) must meet three requirements for that join to hold:

    * it writes the ``audit_log`` row **inside the run's span** -- strictly
      after ``started_at``, and no later than ``finished_at``. So
      ``audit_log.at`` is the clock reading that sets ``finished_at`` in the
      closing transaction, **never** the transition's ``changed_at`` when the
      run took that from the same reading as ``started_at``: equal to
      ``started_at``, ``at`` falls outside the half-open span and the join
      finds no run, with no error (``audit.AuditLogFields``). ``changed_at``
      itself stays the run instant -- only ``since_demotion`` reads it;
    * it commits the ``audit_log`` rows and the ``sentiment_source_status``
      updates **in the same transaction** that sets the run's terminal
      ``status`` and ``finished_at``. A run that crashes after committing a
      transition but before closing would otherwise leave transitions whose
      run is still ``running`` with no ``finished_at``, which the join's
      interval cannot contain -- the join would find zero runs. In one
      transaction, either the run closed with its transitions or neither
      happened;
    * it never runs beside another run, which the unique index enforces.
    """

    __tablename__ = "sentiment_source_status"
    __table_args__ = (
        CheckConstraint(
            _in_list("source", SENTIMENT_SOURCES), name="ck_sentiment_source_status_source"
        ),
        CheckConstraint(
            _in_list("status", SENTIMENT_SOURCE_STATUSES),
            name="ck_sentiment_source_status_status",
        ),
        CheckConstraint(
            _SOURCE_STATUS_TRANSITION, name="ck_sentiment_source_status_transition"
        ),
    )

    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    #: When the last transition happened, UTC; NULL while ``unaudited``.
    changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    #: The two accuracies and their sample sizes behind the last transition.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    audit_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("audit_run.id"), nullable=True
    )


#: ``calendar_event.kind``'s CHECK set, derived from :class:`CalendarKind` so
#: the record a fetcher builds and the row it lands in cannot disagree about
#: which kinds exist. (Migration 0015 restates the literals, as every
#: migration does; ``tests/db/test_calendar_event.py`` pins them.)
CALENDAR_EVENT_KINDS: tuple[str, ...] = tuple(kind.value for kind in CalendarKind)

#: ``calendar_event.source``'s CHECK set, derived from :class:`CalendarSource`.
CALENDAR_EVENT_SOURCES: tuple[str, ...] = tuple(source.value for source in CalendarSource)

#: ``calendar_event.session``'s CHECK set, derived from :class:`EarningsSession`.
EARNINGS_SESSIONS: tuple[str, ...] = tuple(s.value for s in EarningsSession)

#: ``calendar_event.ipo_status``'s CHECK set, derived from :class:`IpoStatus`.
IPO_STATUSES: tuple[str, ...] = tuple(s.value for s in IpoStatus)


def _calendar_ipo_fields_only() -> str:
    """A CHECK that Q15's IPO columns are NULL on every row that is not an IPO."""
    nulls = " AND ".join(f"{name} IS NULL" for name in IPO_FIELDS)
    return f"kind = 'ipo' OR ({nulls})"


def _calendar_kind_source_pairing() -> str:
    """A CHECK that each kind is stored under the one producer the spec gives it.

    :class:`corollary.data.calendar_event.CalendarEventInput` refuses the
    contradiction at construction; this refuses it at the write boundary too,
    because ``source`` is half of the upsert key and a mismatched pair would
    let one event land under two keys.
    """
    return " OR ".join(
        f"(kind = '{kind.value}' AND source = '{source.value}')"
        for kind, source in KIND_SOURCE.items()
    )


class CalendarEvent(Base):
    """One row of the News calendar (Phase 3 step 7, migration 0015).

    Decisions 7, 8 and 9, Q3 and Q15. Producers and their keys:

    * ``finnhub`` -- ``earnings`` and ``ipo``; ``alpaca`` -- ``dividend``;
      ``fred`` -- ``economic``; ``seed`` -- ``central-bank``. Each upserts on
      **UNIQUE (source, kind, vendor_id)**, so a re-fetch updates the row it
      wrote last time instead of adding a second. ``kind`` is in the key
      because a fetcher composes keys per endpoint (Finnhub's earnings and IPO
      calendars are separate), and two endpoints' keys must not collide.
      Not ``(kind, ticker, date)``: a rescheduled earnings date would then be
      a *new* row, leaving a phantom event on the old date.
    * ``manual`` -- ``geopolitical``, decision 9. No ``vendor_id`` (its
      identity is ``id``; SQLite's UNIQUE treats NULLs as distinct, so manual
      rows never collide). The only rows a person may edit or remove, and
      removal is a soft delete through ``deleted_at``. Not written to the
      configuration audit log.

    ``date`` is the **Eastern** session the event falls on and ``at`` the
    instant, nullable: a date-only event (an ex-date, a BoJ decision) is never
    stored as a midnight instant, which would group under the previous day in
    New York. Grouping and range reads run off ``date``.

    ``estimate``/``prior``/``actual`` are ``Money`` (TEXT, exact ``Decimal``;
    SQL comparison, ordering and aggregation refused). ``estimate`` is NULL on
    an economic release (Q3: consensus unavailable) -- CHECK-enforced.

    ``session`` is an earnings report's ``bmo``/``amc``/``dmh`` (decision 7:
    "Before open" / "After close"), NULL when the vendor gave none and NULL on
    every other kind -- both CHECK-enforced. It is not a time: an earnings row
    with a session keeps ``at`` NULL rather than a placeholder instant.

    ``exchange``, ``shares``, ``price_low``, ``price_high`` and
    ``ipo_status`` are Q15's IPO fields: NULL on every other kind
    (CHECK-enforced), and each nullable on an IPO, since Finnhub leaves most
    of them null on a ``filed`` row. ``shares`` is an INTEGER and positive.
    ``price_low <= price_high`` is **not** a CHECK -- the columns are
    ``Money`` TEXT, which compares lexicographically -- and is enforced by
    :class:`~corollary.data.calendar_event.CalendarEventInput` instead.

    ``deleted_at`` is not restricted to manual rows: the seed import also
    withdraws a seeded decision a corrected seed no longer lists, and revives
    it if a later file restores it. The API's refusal to edit a non-manual row
    lives in :mod:`corollary.data.calendar`.
    """

    __tablename__ = "calendar_event"
    __table_args__ = (
        CheckConstraint(_in_list("kind", CALENDAR_EVENT_KINDS), name="ck_calendar_event_kind"),
        CheckConstraint(
            _in_list("source", CALENDAR_EVENT_SOURCES), name="ck_calendar_event_source"
        ),
        CheckConstraint(_calendar_kind_source_pairing(), name="ck_calendar_event_kind_source"),
        CheckConstraint(
            "(source = 'manual' AND vendor_id IS NULL) OR "
            "(source <> 'manual' AND vendor_id IS NOT NULL AND vendor_id <> '')",
            name="ck_calendar_event_vendor_id",
        ),
        CheckConstraint("trim(title) <> ''", name="ck_calendar_event_title"),
        CheckConstraint(
            "ticker IS NULL OR (ticker <> '' AND ticker = upper(ticker))",
            name="ck_calendar_event_ticker",
        ),
        CheckConstraint(
            "kind NOT IN ('earnings', 'dividend') OR ticker IS NOT NULL",
            name="ck_calendar_event_ticker_required",
        ),
        CheckConstraint(
            "kind <> 'economic' OR estimate IS NULL",
            name="ck_calendar_event_economic_estimate",
        ),
        CheckConstraint(
            _in_list_or_null("session", EARNINGS_SESSIONS), name="ck_calendar_event_session"
        ),
        CheckConstraint(
            "session IS NULL OR kind = 'earnings'",
            name="ck_calendar_event_session_earnings_only",
        ),
        CheckConstraint(
            _money_shape("estimate", nullable=True), name="ck_calendar_event_estimate"
        ),
        CheckConstraint(_money_shape("prior", nullable=True), name="ck_calendar_event_prior"),
        CheckConstraint(
            _money_shape("actual", nullable=True), name="ck_calendar_event_actual"
        ),
        CheckConstraint(_calendar_ipo_fields_only(), name="ck_calendar_event_ipo_fields"),
        CheckConstraint(
            "exchange IS NULL OR trim(exchange) <> ''", name="ck_calendar_event_exchange"
        ),
        CheckConstraint(
            "shares IS NULL OR (typeof(shares) = 'integer' AND shares > 0)",
            name="ck_calendar_event_shares",
        ),
        CheckConstraint(
            _money_shape("price_low", nullable=True), name="ck_calendar_event_price_low"
        ),
        CheckConstraint(
            _money_shape("price_high", nullable=True), name="ck_calendar_event_price_high"
        ),
        CheckConstraint(
            "(price_low IS NULL) = (price_high IS NULL)", name="ck_calendar_event_price_pair"
        ),
        CheckConstraint(
            _in_list_or_null("ipo_status", IPO_STATUSES), name="ck_calendar_event_ipo_status"
        ),
        UniqueConstraint("source", "kind", "vendor_id", name="uq_calendar_event_vendor_key"),
        Index("ix_calendar_event_date", "date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    ticker: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: The Eastern session the event falls on. A date, not an instant.
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: The scheduled instant, UTC; NULL for a date-only event.
    at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    estimate: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    prior: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    actual: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: What ``estimate``/``prior``/``actual`` are in (``USD``, ``Percent``).
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Earnings only: ``bmo``/``amc``/``dmh``, or NULL when the vendor gave none.
    #: Not a time -- ``at`` stays NULL beside it (decision 7).
    session: Mapped[str | None] = mapped_column(String(8), nullable=True)
    #: IPO only (Q15): the listing venue as the vendor names it.
    exchange: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: IPO only: shares offered, a positive integer.
    shares: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: IPO only: the offer range; a single price is low == high.
    price_low: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    price_high: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    #: IPO only: ``expected``/``filed``/``priced``/``withdrawn``, or NULL.
    ipo_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: The producer's stable key for the event; NULL exactly on manual rows.
    vendor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    #: Set when the row was removed; a removed row is never read.
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


#: ``econ_release_fetch.outcome``. A copy of
#: ``corollary.data.econ_values.FETCH_OUTCOMES`` rather than an import, so the
#: models do not load the FRED provider; ``tests/db/test_econ_release_value.py``
#: fails if the two drift.
ECON_FETCH_OUTCOMES: tuple[str, ...] = ("figure", "not_posted", "no_value", "refused", "error")

#: The outcomes that carry a ``detail``; the other two carry none.
_ECON_DETAILED_OUTCOMES: tuple[str, ...] = ("no_value", "refused", "error")

#: ``econ_release_fetch.detail``'s bound: ``STORED_DETAIL_MAX`` (1024) of
#: content plus ``vendor_detail``'s truncation notice, the
#: ``ledger_rejection.detail`` precedent. ``econ_values.ATTEMPT_DETAIL_MAX``.
ECON_FETCH_DETAIL_MAX = 1280


class EconReleaseValue(Base):
    """An economic release's first print (spec R6, unit U6d; migration ``*_econ_release_value``).

    **Keyed to the calendar row, not stored on it.** ``(release_id,
    release_date)`` joins to ``calendar_event.vendor_id =
    "<release_id>:<release_date>"``. ``calendar_event.prior``/``.actual``
    stay NULL on economic rows: the daily release-dates refresh rewrites
    them through ``corollary.data.calendar._apply``, and a figure stored
    there would be nulled by the next refresh.

    **Written once, never updated** (Q23c keeps the first print).
    ``corollary.data.econ_store.store_first_print`` is insert-only: a second
    write for the same key keeps the first row. FRED's revisions never reach
    it, because the figure is read from the release day's vintage.

    ``actual`` and ``prior`` are ``Money`` (TEXT, exact ``Decimal``; SQL
    comparison refused), in ``unit_label`` units, four places. ``period`` is
    the observation date the figure describes (``2026-09-01`` for
    September's CPI). ``vintage_date`` is the vintage it was read from, which
    is the release day -- CHECK-enforced.
    """

    __tablename__ = "econ_release_value"
    __table_args__ = (
        CheckConstraint("release_id > 0", name="ck_econ_release_value_release_id"),
        CheckConstraint("trim(series_id) <> ''", name="ck_econ_release_value_series_id"),
        CheckConstraint("trim(unit_label) <> ''", name="ck_econ_release_value_unit_label"),
        CheckConstraint(_money_shape("actual"), name="ck_econ_release_value_actual"),
        CheckConstraint(_money_shape("prior"), name="ck_econ_release_value_prior"),
        CheckConstraint(
            "vintage_date = release_date", name="ck_econ_release_value_vintage_date"
        ),
    )

    release_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    #: The release day: the Eastern session FRED lists the release on.
    release_date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    series_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The observation date the figure describes. A date, not an instant.
    period: Mapped[dt.date] = mapped_column(Date, nullable=False)
    actual: Mapped[Decimal] = mapped_column(Money, nullable=False)
    prior: Mapped[Decimal] = mapped_column(Money, nullable=False)
    #: The seed's unit at the time of writing (``% m/m``, ``K``), kept with the
    #: figure so a later seed change cannot relabel a stored number.
    unit_label: Mapped[str] = mapped_column(String(32), nullable=False)
    vintage_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: When the figure was fetched, UTC.
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class EconReleaseFetch(Base):
    """The **last** fetch attempt for one release (U6d; migration ``*_econ_release_value``).

    A fact about attempts, upserted on every one, so the value table can stay
    write-once. The display state is **not** stored here or anywhere (R8): it
    is derived on read from this row, the value row and the clock.

    ``outcome`` is one of :data:`ECON_FETCH_OUTCOMES`. ``detail`` is NULL on
    ``figure`` and ``not_posted`` and required on the other three -- the
    vendor's message for ``refused`` (scrubbed by the provider), the computed
    reason for ``no_value``, the error type and a short scrubbed message for
    ``error`` -- all CHECK-enforced, so ``unavailable`` never shows a blank
    reason.
    """

    __tablename__ = "econ_release_fetch"
    __table_args__ = (
        CheckConstraint("release_id > 0", name="ck_econ_release_fetch_release_id"),
        CheckConstraint(
            _in_list("outcome", ECON_FETCH_OUTCOMES), name="ck_econ_release_fetch_outcome"
        ),
        CheckConstraint(
            f"({_in_list('outcome', _ECON_DETAILED_OUTCOMES)} "
            f"AND detail IS NOT NULL AND trim(detail) <> '' "
            f"AND length(detail) <= {ECON_FETCH_DETAIL_MAX}) "
            f"OR (NOT {_in_list('outcome', _ECON_DETAILED_OUTCOMES)} AND detail IS NULL)",
            name="ck_econ_release_fetch_detail",
        ),
    )

    release_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    release_date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    #: When the attempt ran, UTC.
    attempted_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


#: C2's seven component keys, as ``composite_component_value.component`` stores
#: them. A **literal copy** of ``corollary.data.macro.components.ComponentKey``:
#: ``db`` does not import ``corollary.data.macro``, and
#: ``tests/db/test_composite_component_value.py`` parses the CHECK below and
#: asserts it is the enum's value set, so the two cannot drift silently.
COMPOSITE_COMPONENTS: tuple[str, ...] = (
    "momentum",
    "strength",
    "breadth",
    "put_call",
    "volatility",
    "safe_haven",
    "junk_bond",
)

#: The two components computed over the SPDR seed (C3), and so the only two
#: that carry ``universe_as_of``.
COMPOSITE_UNIVERSE_COMPONENTS: tuple[str, ...] = ("strength", "breadth")


class CompositeComponentValue(Base):
    """One raw Fear & Greed component for one NYSE session (step 8, U3; migration ``*_composite_component_value``).

    Spec ``2026-11-17-phase-3-step-8-composite.md``, C1 and *Design ->
    Database*. One row per ``(date, component)``. Stores raw values only --
    never z, scores or the composite (parent decision 5), which are computed
    on read by ``corollary.data.macro.composite.read_composite``.

    **Written through one function.** ``corollary.data.macro.store.upsert_values``
    enforces C1's five-session recheck window (rows older than five sessions
    before a component's newest row are frozen); no CHECK can see that rule,
    so nothing else should write here.

    ``raw_value`` is ``Money`` (TEXT, exact ``Decimal``; SQL comparison
    refused), signed, quantized to ``1E-10`` by the store. ``members`` is the
    count behind the value: names counted for strength and breadth, contracts
    counted for put/call, else NULL. ``universe_as_of`` is the SPDR seed's
    report date and is set exactly for strength and breadth -- CHECK-enforced.
    """

    __tablename__ = "composite_component_value"
    __table_args__ = (
        CheckConstraint(
            _in_list("component", COMPOSITE_COMPONENTS),
            name="ck_composite_component_value_component",
        ),
        CheckConstraint(
            _money_shape("raw_value"), name="ck_composite_component_value_raw_value"
        ),
        CheckConstraint("trim(source) <> ''", name="ck_composite_component_value_source"),
        CheckConstraint(
            "members IS NULL OR members >= 0", name="ck_composite_component_value_members"
        ),
        CheckConstraint(
            f"({_in_list('component', COMPOSITE_UNIVERSE_COMPONENTS)} "
            f"AND universe_as_of IS NOT NULL) "
            f"OR (NOT {_in_list('component', COMPOSITE_UNIVERSE_COMPONENTS)} "
            f"AND universe_as_of IS NULL)",
            name="ck_composite_component_value_universe_as_of",
        ),
    )

    #: The NYSE session the value describes. A date, not an instant.
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    component: Mapped[str] = mapped_column(String(16), primary_key=True)
    raw_value: Mapped[Decimal] = mapped_column(Money, nullable=False)
    #: The feed or series, e.g. ``alpaca_daily:sip`` or ``fred:VIXCLS``.
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    members: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: The SPDR seed's report date, for strength and breadth only.
    universe_as_of: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    #: The last write, UTC.
    computed_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


# --------------------------------------------------------------------- #
# Step 9, U3: social counting's raw counts, cursors and coverage
# --------------------------------------------------------------------- #


class SocialBucket(Base):
    """One symbol's StockTwits counts for one 30-minute UTC bucket (step 9, U3; migration ``*_social_tables``).

    Spec ``2026-12-20-phase-3-step-9-social-consensus.md``, S3 and *Database*.
    Raw counts only (parent decision 5): windows, statuses, velocities and
    bull shares are derived on read by ``corollary.data.news.social``. A
    bucket with no messages has no row, so ``mentions`` is at least 1.

    **Written through one module.** ``corollary.data.news.social_store``
    refuses a ``bucket_start`` off the 30-minute UTC grid; no CHECK can see
    that, so nothing else should write here. ``first_id`` is the smallest
    message id counted in the bucket across every page, and S4's anchor is
    its minimum over all symbols in one bucket.
    """

    __tablename__ = "social_bucket"
    __table_args__ = (
        CheckConstraint(_positive_count("mentions"), name="ck_social_bucket_mentions"),
        CheckConstraint(_non_negative_count("bullish"), name="ck_social_bucket_bullish"),
        CheckConstraint(_non_negative_count("bearish"), name="ck_social_bucket_bearish"),
        CheckConstraint("bullish + bearish <= mentions", name="ck_social_bucket_labelled"),
        CheckConstraint(_positive_count("first_id"), name="ck_social_bucket_first_id"),
    )

    #: Normalised (``BRK.B``).
    ticker: Mapped[str] = mapped_column(String(16), primary_key=True)
    #: On the 30-minute UTC grid; the store refuses anything else.
    bucket_start: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    mentions: Mapped[int] = mapped_column(Integer, nullable=False)
    bullish: Mapped[int] = mapped_column(Integer, nullable=False)
    bearish: Mapped[int] = mapped_column(Integer, nullable=False)
    first_id: Mapped[int] = mapped_column(BigInteger, nullable=False)


class SocialCursor(Base):
    """One symbol's walk position and poll bookkeeping (step 9, U3; S2, S5).

    ``last_id`` is the largest message id counted -- never the vendor's
    ``cursor.since`` -- and the store never lowers it; an empty page does not
    write it, so ``CHECK last_id > 0`` cannot fail on one. ``more`` is the
    last counted answer's ``cursor.more`` (an absent one on a non-empty page
    is stored as behind). ``no_progress`` counts consecutive polls that made
    no progress; ``stalled_since`` is the fifth's time, and both clear on
    progress in the same transaction as the page.
    """

    __tablename__ = "social_cursor"
    __table_args__ = (
        CheckConstraint(_positive_count("last_id"), name="ck_social_cursor_last_id"),
        CheckConstraint(_non_negative_count("no_progress"), name="ck_social_cursor_no_progress"),
    )

    ticker: Mapped[str] = mapped_column(String(16), primary_key=True)
    last_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    more: Mapped[bool] = mapped_column(Boolean, nullable=False)
    #: Every poll's time, progress or not: for least-recently-polled (S5).
    last_polled_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    no_progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    stalled_since: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class SocialCoverage(Base):
    """One stretch ``[start_at, end_at]`` a symbol's walk has seen completely (step 9, U3; S6).

    The newest interval per ticker (by ``start_at``, then ``id``) is open and
    each page extends its ``end_at``, which is the walk's front: S4's 96-hour
    cap is measured from it. A restart past the cap opens a new interval;
    nothing is ever deleted or shortened.
    """

    __tablename__ = "social_coverage"
    __table_args__ = (
        CheckConstraint("start_at <= end_at", name="ck_social_coverage_order"),
        Index("ix_social_coverage_ticker", "ticker"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), nullable=False)
    start_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    end_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


# --------------------------------------------------------------------- #
# Step 9, U8: analyst consensus periods and fetch records
# --------------------------------------------------------------------- #

#: A successful fetch's outcome (S10). A failure is never recorded as a fetch
#: (Q12), so there is no third value.
CONSENSUS_OUTCOMES: tuple[str, ...] = tuple(outcome.value for outcome in ConsensusOutcome)

#: ``period`` is the date-only first of a month, as ``YYYY-MM-DD`` text.
#: ``date(period, 'start of month')`` is NULL for text that is no date (and
#: ``IS`` then fails, where ``=`` would answer NULL and pass), a different
#: day for any other day of the month, and different text for an instant or
#: a number -- so this one comparison refuses all of them.
_FIRST_OF_MONTH_CHECK = "date(period, 'start of month') IS period"


class AnalystConsensus(Base):
    """One month of one symbol's Finnhub analyst counts (step 9, U8; migration ``*_analyst_consensus``).

    Spec ``2026-12-20-phase-3-step-9-social-consensus.md``, S10 and
    *Database*. **Every period a response returns** is stored, upserted on
    ``(symbol, period)``, so an answer that omits a month never overwrites a
    newer stored one. Raw counts only: shares, the roll-up and ``net`` are
    derived on read (``corollary.data.consensus``). A period whose five counts
    are all zero is stored, and the roll-up treats it as no coverage.

    Written only by ``corollary.data.consensus_store``. Rows are never
    deleted: a leader that leaves the seed keeps its history (S9).
    """

    __tablename__ = "analyst_consensus"
    __table_args__ = (
        CheckConstraint(_FIRST_OF_MONTH_CHECK, name="ck_analyst_consensus_period"),
        CheckConstraint(
            _non_negative_count("strong_buy"), name="ck_analyst_consensus_strong_buy"
        ),
        CheckConstraint(_non_negative_count("buy"), name="ck_analyst_consensus_buy"),
        CheckConstraint(_non_negative_count("hold"), name="ck_analyst_consensus_hold"),
        CheckConstraint(_non_negative_count("sell"), name="ck_analyst_consensus_sell"),
        CheckConstraint(
            _non_negative_count("strong_sell"), name="ck_analyst_consensus_strong_sell"
        ),
    )

    #: This codebase's spelling, the seed's (``BRK.B``), not the vendor's.
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    #: The first of the month. Formats as a month **in UTC** (S12).
    period: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    strong_buy: Mapped[int] = mapped_column(Integer, nullable=False)
    buy: Mapped[int] = mapped_column(Integer, nullable=False)
    hold: Mapped[int] = mapped_column(Integer, nullable=False)
    sell: Mapped[int] = mapped_column(Integer, nullable=False)
    strong_sell: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The fetch that last wrote this row, UTC.
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class AnalystConsensusFetch(Base):
    """One symbol's last **successful** consensus fetch (step 9, U8; S9, S10).

    ``outcome`` is ``ok`` (``periods`` > 0 rows came back) or ``no_coverage``
    (an empty answer, ``periods`` = 0). A failure never writes this row, so a
    failed symbol stays due and is retried at the next run (Q12). An ``ok``
    row 7 or more New York days old is due again; a ``no_coverage`` row is
    due on any later New York day (S9; owner, 2026-12-21).
    """

    __tablename__ = "analyst_consensus_fetch"
    __table_args__ = (
        CheckConstraint(
            "outcome IN (" + ", ".join(f"'{o}'" for o in CONSENSUS_OUTCOMES) + ")",
            name="ck_analyst_consensus_fetch_outcome",
        ),
        CheckConstraint(_non_negative_count("periods"), name="ck_analyst_consensus_fetch_periods"),
        CheckConstraint(
            "(outcome = 'no_coverage') = (periods = 0)",
            name="ck_analyst_consensus_fetch_coverage",
        ),
    )

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    #: How many periods that answer carried.
    periods: Mapped[int] = mapped_column(Integer, nullable=False)
