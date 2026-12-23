"""The stored analyst consensus, read and shaped for ``GET /api/news/consensus``.

Phase 3 step 9, unit U9. Spec
``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
*API*, S9-S14, and the 2026-12-21 owner decisions.

Everything numeric comes straight from U7's :func:`sector_rollup` (``Decimal``
through to exact largest-remainder rounding) and U8's :func:`load_consensus`
(which withholds stored periods while the newest successful fetch said
``no_coverage``). This module adds only:

* **Exclusion wording**: maps U7's :class:`Exclusion` onto the API's three wire
  values (``not_fetched``, ``no_coverage``, ``zero_analysts``) using U8's fetch
  record.
* **Both as-of dates** (S12): the seed's report/filed dates and staleness
  sentences alongside the covered leaders' period range.
* **Stale** (S13): derived from the current leaders' ``fetched_at`` timestamps
  and the request clock, never from ``Scheduler.status()``.
* **Availability** (``unavailableReason``): missing data is always 200 with a
  stated reason, never a refusal.
* **Server row order** (S14): ``net`` descending, sectors without coverage
  last, ties broken deterministically by sector name ascending.

Read-only: no broker, no runtime (rule 9), and no vendor call.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Final, Protocol

from fastapi import Request
from sqlalchemy.orm import Session

from corollary.api.schemas import (
    ConsensusExcludedReason,
    ConsensusLeader,
    ConsensusSector,
    ConsensusSeed,
    SectorConsensus,
)
from corollary.calendars import NYSE_TZ
from corollary.data.consensus import (
    Exclusion,
    LeaderInput,
    LeaderRollup,
    leader_holdings,
    sector_rollup,
)
from corollary.data.consensus_store import (
    FetchRecord,
    StoredLeader,
    current_leaders,
    load_consensus,
)
from corollary.data.providers.finnhub import FINNHUB_API_KEY_ENV
from corollary.data.seeds import SPDR_SECTORS, SpdrSeed

__all__ = [
    "NO_KEY_REASON",
    "NO_SEED_REASON",
    "NOT_FETCHED_REASON",
    "STALE_AFTER_DAYS",
    "ConsensusRead",
    "ConsensusRefusalSource",
    "consensus_refusal",
    "consensus_response",
    "read_consensus",
    "refused_reason",
]

#: S13: consensus is stale when any current leader's last successful fetch is
#: more than this many days old (*planner assumption*).
STALE_AFTER_DAYS: Final = 14
_STALE_AFTER: Final = timedelta(days=STALE_AFTER_DAYS)

#: ``unavailableReason`` wording, kept in one place.
NO_SEED_REASON: Final = "no SPDR seed yet"
NO_KEY_REASON: Final = (
    f"{FINNHUB_API_KEY_ENV} not set; Finnhub analyst consensus is unavailable."
)
NOT_FETCHED_REASON: Final = "Analyst consensus has not been fetched yet."


def refused_reason(status: int | None) -> str:
    """``unavailableReason`` when Finnhub refused ``/stock/recommendation``."""
    if status is None:
        return "Finnhub refused /stock/recommendation"
    return f"Finnhub refused /stock/recommendation ({status})"


# --------------------------------------------------------------------------
# Refusal: what the consensus job publishes
# --------------------------------------------------------------------------


class ConsensusRefusalSource(Protocol):
    """What U8/U9 hangs on ``app.state.consensus_refusal``."""

    def current(self) -> tuple[int | None, datetime] | None: ...


def consensus_refusal(request: Request) -> tuple[int | None, datetime] | None:
    """The latest Finnhub 401/403 refusal, or ``None`` with no publisher/refusal."""
    source: ConsensusRefusalSource | None = getattr(
        request.app.state, "consensus_refusal", None
    )
    if source is None:
        return None
    return source.current()


# --------------------------------------------------------------------------
# Reading and shaping
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ConsensusRead:
    """The consensus response assembled from the store, seed, refusal and env."""

    response: SectorConsensus


def _utc(instant: datetime) -> datetime:
    return instant.astimezone(timezone.utc)


def _key_is_set(env: Mapping[str, str], name: str) -> bool:
    """Blank counts as absent, matching ``routes/settings.py:_is_set``."""
    return bool((env.get(name) or "").strip())


def _excluded_reason(
    exclusion: Exclusion | None, fetch: FetchRecord | None
) -> ConsensusExcludedReason | None:
    """Map U7's :class:`Exclusion` + U8's fetch record to the wire enum."""
    if exclusion is None:
        return None
    if exclusion is Exclusion.ALL_ZERO:
        return "zero_analysts"
    # Exclusion.NO_PERIOD: distinguish never-fetched from Finnhub's no_coverage.
    if fetch is None:
        return "not_fetched"
    return "no_coverage"


def _leader(row: LeaderRollup, stored: StoredLeader) -> ConsensusLeader:
    period = row.period
    return ConsensusLeader(
        symbol=row.symbol,
        weight=row.weight,
        period=None if period is None else period.period,
        strong_buy=None if period is None else period.strong_buy,
        buy=None if period is None else period.buy,
        hold=None if period is None else period.hold,
        sell=None if period is None else period.sell,
        strong_sell=None if period is None else period.strong_sell,
        analysts=None if period is None else period.total,
        excluded_reason=_excluded_reason(row.exclusion, stored.fetch),
    )


def _staleness(
    fetch_times: list[datetime], now: datetime
) -> tuple[bool, str | None]:
    """S13: stale when any current leader's last successful fetch is >14 days old.

    Uses exact elapsed time (``now - oldest > timedelta(days=14)``) so a fetch
    at exactly 14 days old is not stale and anything past it is.
    """
    if not fetch_times:
        return False, None
    oldest = min(fetch_times)
    if _utc(now) - oldest <= _STALE_AFTER:
        return False, None
    oldest_date = oldest.astimezone(NYSE_TZ).date()
    return True, (
        f"Oldest successful leader fetch is from {oldest_date.isoformat()} "
        f"(more than {STALE_AFTER_DAYS} days old)."
    )


def _unavailable_reason(
    *,
    refusal: tuple[int | None, datetime] | None,
    finnhub_configured: bool,
    any_fetched: bool,
) -> str | None:
    """Priority: active refusal, missing key, nothing fetched yet, else served."""
    if refusal is not None:
        return refused_reason(refusal[0])
    if not finnhub_configured:
        return NO_KEY_REASON
    if not any_fetched:
        return NOT_FETCHED_REASON
    return None


def _sector_sort_key(item: ConsensusSector) -> tuple[bool, int, str]:
    """Server order (S14): net desc, no-coverage last, sector name asc tiebreak."""
    return (item.net is None, 0 if item.net is None else -item.net, item.sector)


def read_consensus(
    session: Session,
    *,
    now: datetime,
    seed: SpdrSeed | None,
    refusal: tuple[int | None, datetime] | None,
    env: Mapping[str, str],
) -> ConsensusRead:
    """Read stored consensus rows for the current accepted seed."""
    if seed is None:
        return ConsensusRead(
            response=SectorConsensus(
                seed=None,
                period_from=None,
                period_to=None,
                fetched_at=None,
                stale=False,
                stale_note=None,
                unavailable_reason=NO_SEED_REASON,
                sectors=[],
            )
        )

    now_utc = _utc(now)
    today = now_utc.astimezone(NYSE_TZ).date()
    seed_info = ConsensusSeed(
        as_of=seed.as_of,
        filed_date=seed.filed_date,
        stale=list(seed.staleness(today)),
    )

    by_etf = leader_holdings(seed)
    all_symbols = current_leaders(seed)
    stored_by_symbol = load_consensus(session, all_symbols)

    sectors: list[ConsensusSector] = []
    covered_from: list[date] = []
    covered_to: list[date] = []
    for etf, holdings in by_etf.items():
        # Weights stay keyed by ETF via leader_holdings; never join by symbol alone.
        inputs = [
            LeaderInput(
                symbol=holding.symbol,
                weight=holding.weight,
                periods=stored_by_symbol[holding.symbol].periods,
            )
            for holding in holdings
        ]
        rollup = sector_rollup(inputs)
        leaders = [
            _leader(row, stored_by_symbol[row.symbol]) for row in rollup.leaders
        ]
        covered = sum(1 for row in rollup.leaders if row.exclusion is None)
        period_from: date | None = None
        period_to: date | None = None
        if rollup.period_range is not None:
            period_from, period_to = rollup.period_range
            covered_from.append(period_from)
            covered_to.append(period_to)
        pct = rollup.percentages
        sectors.append(
            ConsensusSector(
                sector=SPDR_SECTORS[etf],
                etf=etf,
                buy=None if pct is None else pct.buy,
                hold=None if pct is None else pct.hold,
                sell=None if pct is None else pct.sell,
                net=None if pct is None else pct.net,
                leaders_covered=covered,
                leaders_total=len(rollup.leaders),
                period_from=period_from,
                period_to=period_to,
                leaders=leaders,
            )
        )

    sectors.sort(key=_sector_sort_key)

    fetch_times = [
        _utc(stored.fetch.fetched_at)
        for stored in stored_by_symbol.values()
        if stored.fetch is not None
    ]
    # *API*: fetchedAt is the newest fetch among *served* leaders, so a
    # no-coverage answer (re-asked daily, its periods withheld) never makes
    # the figures on screen look fresher than they are. Stale (S13) still
    # reads every current leader's fetch.
    served_times = [
        _utc(stored.fetch.fetched_at)
        for stored in stored_by_symbol.values()
        if stored.fetch is not None and stored.periods
    ]
    fetched_at = max(served_times) if served_times else None
    stale, stale_note = _staleness(fetch_times, now_utc)
    unavailable = _unavailable_reason(
        refusal=refusal,
        finnhub_configured=_key_is_set(env, FINNHUB_API_KEY_ENV),
        any_fetched=bool(fetch_times),
    )

    return ConsensusRead(
        response=SectorConsensus(
            seed=seed_info,
            period_from=min(covered_from) if covered_from else None,
            period_to=max(covered_to) if covered_to else None,
            fetched_at=fetched_at,
            stale=stale,
            stale_note=stale_note,
            unavailable_reason=unavailable,
            sectors=sectors,
        )
    )


def consensus_response(read: ConsensusRead) -> SectorConsensus:
    """Return the shaped ``GET /api/news/consensus`` response."""
    return read.response
