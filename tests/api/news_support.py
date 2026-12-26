"""Shared builders for the news and watch route tests. No network, no broker.

A test SPDR seed, a direct ``news_article`` writer (the ingest has its own
suite; these tests are about what the routes serve from whatever is stored),
and an asset directory put into an :class:`AssetDirectoryHolder` through its
real ``refresh`` -- so the holder's own refusals (empty list, nothing
optionable) still apply to what a test hands it.
"""

import asyncio
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from corollary.api.deps import (
    broker_for_account,
    fundamentals_data,
    market_data,
    service_registry,
)
from corollary.data.news.assets import AssetDirectoryHolder
from corollary.data.providers.interface import AssetDirectory, EquityAsset
from corollary.data.seeds import SPDR_SECTORS, SpdrHolding, SpdrSeed
from corollary.db.models import (
    AuditRun,
    NewsArticle,
    NewsArticleTicker,
    SentimentAccuracy,
    SentimentLabelRow,
    SentimentSourceStatus,
    TickerTradeability,
    WatchSymbol,
)

#: Two holdings in XLK, one in every other fund -- every fund present, as
#: ``SpdrSeed`` requires. All twelve are leaders (fewer than five per fund).
_HOLDINGS: dict[str, tuple[tuple[str, str], ...]] = {
    "XLB": (("LIN", "5"),),
    "XLC": (("META", "5"),),
    "XLE": (("XOM", "5"),),
    "XLF": (("JPM", "5"),),
    "XLI": (("GE", "5"),),
    "XLK": (("NVDA", "10"), ("MSFT", "9")),
    "XLP": (("PG", "5"),),
    "XLRE": (("PLD", "5"),),
    "XLU": (("NEE", "5"),),
    "XLV": (("LLY", "5"),),
    "XLY": (("HD", "5"),),
}

SEED_AS_OF = date(2026, 9, 22)


VENDOR_DEPENDENCIES = {broker_for_account, market_data, fundamentals_data, service_registry}


def calls(dependant: Any) -> set[Any]:
    """Every callable a route depends on, however deep."""
    found = {dependant.call}
    for child in dependant.dependencies:
        found |= calls(child)
    return found


def make_seed() -> SpdrSeed:
    rows = tuple(
        SpdrHolding(etf, SPDR_SECTORS[etf], symbol, Decimal(weight))
        for etf, held in _HOLDINGS.items()
        for symbol, weight in held
    )
    return SpdrSeed(as_of=SEED_AS_OF, rows=rows)


SEED_LEADERS: frozenset[str] = frozenset(
    symbol for held in _HOLDINGS.values() for symbol, _ in held
)


class _Source:
    def __init__(self, directory: AssetDirectory) -> None:
        self.directory = directory

    async def active_equities(self) -> AssetDirectory:
        return self.directory


def fill_directory(holder: AssetDirectoryHolder, symbols: Iterable[str]) -> None:
    """Hold a directory listing ``symbols``, every one optionable and tradable."""
    assets = tuple(
        EquityAsset(
            symbol=symbol,
            name=f"{symbol} Inc.",
            tradable=True,
            has_options=True,
            exchange="NASDAQ",
        )
        for symbol in sorted(set(symbols))
    )
    asyncio.run(holder.refresh(_Source(AssetDirectory(assets=assets))))


_FEED_FOR_VENDOR = {
    "alpaca": "alpaca_news",
    "finnhub": "finnhub_company",
    "massive": "massive_news",
}


def add_article(
    engine: Engine,
    *,
    vendor: str,
    vendor_id: str,
    headline: str,
    published_at: datetime,
    tickers: Sequence[str],
    publisher: str | None = "Benzinga",
    canonical_id: int | None = None,
    url: str | None = None,
) -> int:
    """Write one article and its tags exactly as given. Returns its id."""
    link = url or f"https://example.com/{vendor}/{vendor_id}"
    with Session(engine) as session:
        row = NewsArticle(
            vendor=vendor,
            vendor_id=vendor_id,
            feed=_FEED_FOR_VENDOR[vendor],
            canonical_id=canonical_id,
            url=link,
            url_key=link.lower(),
            headline=headline,
            headline_key=headline.lower(),
            summary=None,
            publisher=publisher,
            published_at=published_at,
            ingested_at=published_at,
        )
        session.add(row)
        session.flush()
        for ticker in tickers:
            session.add(NewsArticleTicker(article_id=row.id, ticker=ticker))
        session.commit()
        return row.id


def add_manual_watches(engine: Engine, tickers: Iterable[str], *, at: datetime) -> None:
    """Active manual watches written directly -- the cap tests' filler."""
    with Session(engine) as session:
        for ticker in tickers:
            session.add(WatchSymbol(ticker=ticker, added_at=at))
        session.commit()


def filler_symbols(count: int, *, exclude: Iterable[str] = ()) -> list[str]:
    """``count`` distinct well-formed symbols, none of them in ``exclude``."""
    taken = set(exclude)
    out: list[str] = []
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for first in letters:
        for second in letters:
            symbol = f"QZ{first}{second}"
            if symbol not in taken:
                out.append(symbol)
            if len(out) == count:
                return out
    raise AssertionError("ran out of filler symbols")


def add_label(
    engine: Engine,
    *,
    article_id: int,
    ticker: str,
    source: str,
    direction: str,
    rule_id: str | None = None,
    reasoning: str | None = None,
) -> None:
    """One ``sentiment_label`` row, written directly (the labeller has its own suite)."""
    tier = {"rules": "rules", "massive": "vendor"}[source]
    with Session(engine) as session:
        session.add(
            SentimentLabelRow(
                article_id=article_id,
                ticker=ticker,
                source=source,
                tier=tier,
                direction=direction,
                reasoning=reasoning,
                rule_id=rule_id if source == "rules" else None,
                labeled_at=datetime(2026, 9, 26, 12, 0, tzinfo=timezone.utc),
            )
        )
        session.commit()


def add_verdict(
    engine: Engine,
    *,
    ticker: str,
    session_date: date,
    passes: bool = True,
    avg_volume_20d: int | None = 2_500_000,
    last_close: Decimal | None = Decimal("41.20"),
    sessions_available: int = 20,
    failures: str = "",
    checked_at: datetime | None = None,
) -> None:
    """One ``ticker_tradeability`` row, as the cache would hold it."""
    with Session(engine) as session:
        session.add(
            TickerTradeability(
                ticker=ticker,
                session_date=session_date,
                has_options=True,
                standard_root=True,
                avg_volume_20d=avg_volume_20d,
                last_close=last_close,
                sessions_available=sessions_available,
                passes=passes,
                failures=failures if not passes else "",
                checked_at=checked_at or datetime(2026, 9, 26, 11, 30, tzinfo=timezone.utc),
            )
        )
        session.commit()


# --------------------------------------------------------------------------
# The sentiment self-audit's tables (decisions 12-13)
# --------------------------------------------------------------------------


def add_audit_run(
    engine: Engine,
    *,
    started_at: datetime,
    finished_at: datetime | None,
    trigger: str = "scheduled",
    status: str = "succeeded",
    detail: str | None = None,
    voided_at: datetime | None = None,
    void_reason: str | None = None,
) -> int:
    """One ``audit_run`` row, as a run would have left it. Returns its id.

    ``voided_at`` and ``void_reason`` are a void as ``audit_void`` leaves
    the row (R4, migration 0018): both or neither, on a finished run --
    ``ck_audit_run_voided`` refuses anything else, so a test cannot build a
    void the schema would not hold.
    """
    with Session(engine) as session:
        run = AuditRun(
            started_at=started_at,
            finished_at=finished_at,
            trigger=trigger,
            status=status,
            detail=detail,
            voided_at=voided_at,
            void_reason=void_reason,
        )
        session.add(run)
        session.commit()
        return run.id


def add_accuracy(
    engine: Engine,
    run_id: int,
    *,
    source: str,
    window: str,
    basis: str = "trailing_28d",
    watch: tuple[int, int, int] = (0, 0, 0),
    discovery: tuple[int, int, int] = (0, 0, 0),
    sessions: int | None = None,
    watch_sessions: int | None = None,
    discovery_sessions: int | None = None,
) -> None:
    """One window's three ``sentiment_accuracy`` rows: ``all`` is the sum of
    the ``(graded, correct, neutral)`` splits, as ``compute_accuracy`` writes it.

    ``sessions`` is the ``all`` row's session count, ``watch_sessions`` and
    ``discovery_sessions`` the splits'. They are given separately because
    they do **not** sum: one session can hold a watch label and a discovery
    label. Each defaults to NULL -- a row written before Q23b, which no
    reader may treat as eligible -- so a test that wants the floor met
    states its session counts.
    """
    combined = tuple(w + d for w, d in zip(watch, discovery, strict=True))
    with Session(engine) as session:
        for scope, (graded, correct, neutral), scope_sessions in (
            ("all", combined, sessions),
            ("watch", watch, watch_sessions),
            ("discovery", discovery, discovery_sessions),
        ):
            session.add(
                SentimentAccuracy(
                    audit_run_id=run_id,
                    source=source,
                    window=window,
                    basis=basis,
                    scope=scope,
                    graded=graded,
                    correct=correct,
                    neutral=neutral,
                    sessions=scope_sessions,
                )
            )
        session.commit()


def set_source_status(
    engine: Engine,
    source: str,
    status: str,
    *,
    at: datetime,
    run_id: int | None = None,
) -> int:
    """Move one ``sentiment_source_status`` row as a run would; returns the run id.

    The schema refuses a non-``unaudited`` row that names no run, so one is
    made (succeeded, starting and finishing at ``at``) when ``run_id`` is not
    given.
    """
    if run_id is None:
        run_id = add_audit_run(engine, started_at=at, finished_at=at)
    with Session(engine) as session:
        row = session.get(SentimentSourceStatus, source)
        assert row is not None, f"no seeded sentiment_source_status row for {source}"
        row.status = status
        row.changed_at = at
        row.reason = "test transition"
        row.audit_run_id = run_id
        session.commit()
    return run_id
