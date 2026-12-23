"""Shipped defaults for the three config tables and the engine singleton.

Seeding exists so Phase 6's risk manager reads a table that already has the
CLAUDE.md ceilings in it, rather than a table that might be empty.

**A seed is not a fallback, and the difference is the whole point.** ``seed()``
inserts a row that is *absent* and never touches one that is present. Nothing
here — and nothing that reads these tables — substitutes a number for a
missing row. ``risk_limit_value`` returns ``Decimal | None`` and ``None``
means "no ceiling configured", exactly as the frontend's ``riskLimitFor``
returns ``number | null`` for the same reason: two order tickets once did this
lookup themselves with different invented fallbacks, ``?? 7`` in one and
``?? 0`` in the other, so one reported a ceiling nobody had set and the other
reported every trade as over-limit. A missing limit is a condition to report,
not a hole to plug.
"""

from decimal import Decimal
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from corollary.db.models import (
    ENGINE_STATE_ID,
    DataFeed,
    EngineState,
    NotificationRoute,
    RiskLimit,
    SentimentSourceStatus,
)

__all__ = [
    "DATA_FEED_DEFAULTS",
    "NOTIFICATION_ROUTE_DEFAULTS",
    "RISK_LIMIT_DEFAULTS",
    "SENTIMENT_SOURCE_STATUS_DEFAULTS",
    "risk_limit_value",
    "risk_limits",
    "seed",
]

#: The ceilings from CLAUDE.md rule 4. ``Decimal`` from a string literal, not
#: from an int or a float — the column is exact and the constant should read
#: as exact too.
#:
#: What "risk" means is stated in CLAUDE.md and is not re-derived per call
#: site: defined-risk structures use maximum loss at expiry, long options use
#: premium paid, undefined-risk structures use a stress loss at ±2σ of the
#: underlying's 20-day realized volatility.
RISK_LIMIT_DEFAULTS: Mapping[str, Decimal] = {
    "max_risk_per_trade_pct": Decimal("7"),
    "max_daily_loss_pct": Decimal("20"),
    "max_concurrent_positions": Decimal("8"),
    "max_exposure_per_underlying": Decimal("25"),
    "max_net_directional_pct": Decimal("40"),
}

#: The three feed variables named in CLAUDE.md, keyed by the environment
#: variable each one mirrors, with the values a Basic plan can actually serve.
#:
#: Historical equity bars default to **sip**, never iex: IEX is ~2.5% of US
#: volume and SIP is free for anything with an ``end`` older than 15 minutes,
#: so an iex default would silently reinterpret every ``min_avg_volume``
#: threshold in every strategy YAML by a factor of forty.
#:
#: These are the seeded rows, not a runtime lookup. The provider still reads
#: the environment; this table is what Settings edits.
DATA_FEED_DEFAULTS: Mapping[str, str] = {
    "ALPACA_OPTIONS_FEED": "indicative",
    "ALPACA_STOCK_FEED_HISTORICAL": "sip",
    "ALPACA_STOCK_FEED_REALTIME": "iex",
}

#: PRD §10's shipped routing table, one row per (event, channel).
#:
#: Defaults, not invariants: Settings may turn any cell off, including a
#: critical one, behind a confirm that names what stops arriving.
NOTIFICATION_ROUTE_DEFAULTS: tuple[tuple[str, str, bool], ...] = (
    ("order_filled", "bell", True),
    ("order_filled", "discord", True),
    ("order_rejected", "bell", True),
    ("order_rejected", "discord", True),
    ("stop_loss_hit", "bell", True),
    ("stop_loss_hit", "discord", True),
    ("daily_loss_halt", "bell", True),
    ("daily_loss_halt", "discord", True),
    ("engine_error", "bell", True),
    ("engine_error", "discord", True),
    # The owner's own actions (migration 0006). A halt or resume is worth the
    # bell; a settings change is a record for Discord, and the Settings page
    # already shows it in the audit log.
    ("operator_halt", "bell", True),
    ("operator_halt", "discord", True),
    ("operator_resume", "bell", True),
    ("operator_resume", "discord", True),
    ("price_alert", "bell", True),
    ("price_alert", "discord", True),
    ("recommendations_ready", "bell", True),
    ("recommendations_ready", "discord", False),
    ("strategy_promotion", "bell", True),
    ("strategy_promotion", "discord", False),
    ("risk_limits_changed", "bell", False),
    ("risk_limits_changed", "discord", True),
    ("data_feeds_changed", "bell", False),
    ("data_feeds_changed", "discord", True),
    ("notification_routes_changed", "bell", False),
    ("notification_routes_changed", "discord", True),
    # A manual watch added or removed (Phase 3 decision 20, migration 0008):
    # ``info``, a record for Discord, not worth the bell.
    ("watchlist_changed", "bell", False),
    ("watchlist_changed", "discord", True),
    # An adopted NPORT-P/A for a loaded SPDR quarter (owner decision
    # 2026-09-30, migration 0011): ``info``. Decision 20's info-event
    # defaults -- bell off, Discord on -- a parent-session assumption.
    ("spdr_seed_amended", "bell", False),
    ("spdr_seed_amended", "discord", True),
    # The self-audit's transitions (Phase 3 decisions 13 and 14, migration
    # 0014). Bell on *and* Discord on for both: each changes what Phase 4's
    # scanner may read, and a withdrawal heard on two channels with its
    # restoration heard on one is an asymmetry nobody would design.
    # ``sentiment_demoted`` is a warning, ``sentiment_repromoted`` info.
    ("sentiment_demoted", "bell", True),
    ("sentiment_demoted", "discord", True),
    ("sentiment_repromoted", "bell", True),
    ("sentiment_repromoted", "discord", True),
    # A sentiment audit run voided by the owner (R4, migration 0018):
    # ``info``, the same channels as ``sentiment_repromoted`` -- it changes
    # what Phase 4 may read, and Q8 is "any action i do should be put into
    # the discord". Emitted by ``scripts/void_audit_run.py`` only.
    ("sentiment_audit_voided", "bell", True),
    ("sentiment_audit_voided", "discord", True),
    # A manual sentiment audit run started (step 6, migration 0014): an
    # operator action on decision 20's config-event terms -- ``info``, bell
    # off, Discord on.
    ("sentiment_audit_requested", "bell", False),
    ("sentiment_audit_requested", "discord", True),
    # A manual calendar entry added, edited or removed (Phase 3 decisions 9
    # and 20, migration 0015): ``info``, a record for Discord, not the bell.
    ("calendar_changed", "bell", False),
    ("calendar_changed", "discord", True),
    # A Cash session confirmed or ended (rule 5, migration 0016): ``info``,
    # but **bell on as well as Discord** -- an orchestrator decision. Which
    # book the engine may read is not a settings record; a confirmation that
    # real money is now in scope is worth the bell, and so is its end.
    ("cash_session_confirmed", "bell", True),
    ("cash_session_confirmed", "discord", True),
    ("cash_session_ended", "bell", True),
    ("cash_session_ended", "discord", True),
)

#: Decision 13: every sentiment source starts ``unaudited``. Seeded here as
#: well as by migration 0014 so a ``create_all()`` database matches a migrated
#: one. ``seed()`` only ever inserts an *absent* row, so it can never undo a
#: transition -- only an audit run, or a void restoring an earlier status,
#: writes one.
SENTIMENT_SOURCE_STATUS_DEFAULTS: tuple[str, ...] = ("rules", "massive")


def seed(session: Session) -> int:
    """Insert any missing default rows. Returns how many were inserted.

    Idempotent: run it on every startup. An existing row is left exactly as it
    is, because Settings is server-backed and re-seeding must never undo a
    change a human made. The caller commits.
    """
    inserted = 0

    existing_limits = set(session.scalars(select(RiskLimit.key)).all())
    for key, value in RISK_LIMIT_DEFAULTS.items():
        if key not in existing_limits:
            session.add(RiskLimit(key=key, value=value))
            inserted += 1

    existing_feeds = set(session.scalars(select(DataFeed.key)).all())
    for key, feed_value in DATA_FEED_DEFAULTS.items():
        if key not in existing_feeds:
            session.add(DataFeed(key=key, value=feed_value))
            inserted += 1

    existing_routes = set(
        session.execute(
            select(NotificationRoute.event, NotificationRoute.channel)
        ).all()
    )
    for event, channel, enabled in NOTIFICATION_ROUTE_DEFAULTS:
        if (event, channel) not in existing_routes:
            session.add(
                NotificationRoute(event=event, channel=channel, enabled=enabled)
            )
            inserted += 1

    existing_sources = set(session.scalars(select(SentimentSourceStatus.source)).all())
    for source in SENTIMENT_SOURCE_STATUS_DEFAULTS:
        if source not in existing_sources:
            session.add(SentimentSourceStatus(source=source, status="unaudited"))
            inserted += 1

    if session.get(EngineState, ENGINE_STATE_ID) is None:
        # Halted, per the spec's cold start: the engine comes up halted until
        # the opening snapshot succeeds, and rule 9 requires an explicit human
        # resume out of any halt.
        session.add(EngineState(id=ENGINE_STATE_ID, halted=True))
        inserted += 1

    return inserted


def risk_limit_value(session: Session, key: str) -> Decimal | None:
    """The configured ceiling for ``key``, or ``None`` if there is no row.

    ``None`` means **no ceiling is configured**. It is never a number, and a
    caller must report it rather than substitute one — see the module
    docstring.
    """
    row = session.get(RiskLimit, key)
    if row is None:
        return None
    return row.value


def risk_limits(session: Session) -> dict[str, Decimal]:
    """Every configured ceiling, keyed by name.

    This is the **supported way to compare a computed risk against the
    limits**, and it is a bulk read rather than a filter for a reason:
    ``Money`` is TEXT on SQLite, so

        select(RiskLimit).where(RiskLimit.value < computed_risk)

    is a lexicographic comparison. Against the seeded ceilings it approves a
    35%-of-account trade over the 40% net-directional limit and reports the 7%
    per-trade limit as unbreached, because ``'7' > '10'`` is true as text.
    That query now raises ``MoneyComparisonError`` instead of answering; see
    ``corollary.db.types``. Read the rows here and compare as ``Decimal``.

    The table holds five rows. There is no version of this app where loading
    all of them is the expensive choice.

    A key that is absent is absent — this returns what exists and invents
    nothing, exactly as ``risk_limit_value`` returns ``None`` rather than a
    substituted number.
    """
    return {row.key: row.value for row in session.scalars(select(RiskLimit)).all()}
