"""Analyst consensus: the latest period, each leader's shares, the sector roll-up.

Phase 3 step 9, decisions S10 and S11
(``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``).
**Pure**: it imports nothing from the database, the scheduler, the providers
or the API -- only the standard library and the seed module, which is itself
standard-library only. The provider builds
:class:`RecommendationPeriod` values; the job (U8) stores them; the route (U9)
reads them back and calls :func:`sector_rollup`.

The rules, as implemented here
------------------------------

* **The served period is each leader's latest** (decision 11), chosen by date,
  never by response order (:func:`latest_period`). A month that appears twice
  is refused rather than picked between.
* **A leader's own shares** (S11 step 1): buy = (``strongBuy`` + ``buy``) /
  total, hold = ``hold`` / total, sell = (``sell`` + ``strongSell``) / total,
  total the sum of the five counts. **A period whose five counts are all zero
  is no coverage** (S10), the same as a leader with no period at all.
* **The sector's shares** (S11 step 2) are the mean of the covered leaders'
  own shares **weighted by fund weight**, renormalised over the covered
  leaders only. Each company counts by how much of the fund it is, never by
  how many analysts follow it -- so counts are not pooled. Alphabet's two
  classes are two leaders with two weights and count once each, which is
  Alphabet at its combined weight, exactly what XLC holds.
* **Integer percentages summing to 100** (S11 step 3) by largest remainder,
  ties to buy, then hold, then sell. ``net`` = buy - sell, in points.
* **No covered leader, no shares.** ``None``, never a 0/0/0 bar.

No float, and no rounding before the integers
---------------------------------------------

Weights arrive as the seed's ``Decimal`` and every share is ``Decimal``. The
integer rounding is **exact**: :func:`sector_rollup` never divides on the way
to it. It hands :func:`largest_remainder` three numerators over a common
denominator -- ``sum(w_i * c_ik * prod(T_j for j != i))`` -- which are exact
products of the inputs, and :func:`largest_remainder` works by ``divmod`` in a
context that **traps** ``Inexact``. So a true tie between two remainders is
always a tie, and never a 28th-digit artifact of dividing by 3 deciding which
category gets the seat. The ``Decimal`` shares served beside the integers are
those same numerators divided once, at the default precision, for display.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, Inexact, InvalidOperation, Rounded, localcontext
from enum import StrEnum
from typing import Final

from corollary.data.seeds import LEADERS_PER_FUND, SpdrHolding, SpdrSeed

__all__ = [
    "CATEGORY_ORDER",
    "ConsensusOutcome",
    "Exclusion",
    "LeaderInput",
    "LeaderRollup",
    "Percentages",
    "RecommendationPeriod",
    "SectorRollup",
    "Shares",
    "largest_remainder",
    "latest_period",
    "leader_holdings",
    "leader_shares",
    "sector_rollup",
]

#: The largest-remainder tie order, S11 step 3 (*planner assumption*).
CATEGORY_ORDER: Final = ("buy", "hold", "sell")

#: Precision for the exact arithmetic. Far above anything the inputs need
#: (five leaders, counts in the tens, weights to a few decimals), and
#: ``Inexact`` is trapped regardless, so an input that ever outgrew it raises
#: rather than rounds.
_EXACT_PRECISION: Final = 500

_HUNDRED: Final = Decimal(100)


class ConsensusOutcome(StrEnum):
    """A successful fetch's outcome, as S10's ``analyst_consensus_fetch`` stores it.

    A *failed* fetch has no outcome: it is never recorded as a fetch (Q12).
    """

    OK = "ok"
    NO_COVERAGE = "no_coverage"


class Exclusion(StrEnum):
    """Why a leader is left out of its sector's roll-up (S11 step 4)."""

    #: No period stored: Finnhub answered with no coverage, or the leader has
    #: not been fetched successfully yet. The caller holds the fetch record
    #: that tells the two apart.
    NO_PERIOD = "no_period"
    #: The latest period's five counts are all zero (S10).
    ALL_ZERO = "all_zero"


def _require_count(name: str, value: object) -> int:
    # ``bool`` is an ``int`` subclass, and ``True`` is not an analyst count.
    if type(value) is not int:
        raise TypeError(f"{name} must be an int, not {type(value).__name__}")
    if value < 0:
        raise ValueError(f"{name} must not be negative, got {value}")
    return value


@dataclass(frozen=True, slots=True)
class RecommendationPeriod:
    """One month of one symbol's analyst counts, as Finnhub reports it.

    ``symbol`` is this codebase's spelling (the seed's), not necessarily the
    one sent to the vendor. ``period`` is the date-only first of the month
    (``2026-09-01``); it formats as a month **in UTC** (S12).
    """

    symbol: str
    period: date
    strong_buy: int
    buy: int
    hold: int
    sell: int
    strong_sell: int

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError(f"a period needs a symbol, got {self.symbol!r}")
        # ``datetime`` is a ``date`` subclass; an instant is not a month.
        if not isinstance(self.period, date) or isinstance(self.period, datetime):
            raise TypeError(f"period must be a date, not {type(self.period).__name__}")
        for name in ("strong_buy", "buy", "hold", "sell", "strong_sell"):
            _require_count(name, getattr(self, name))

    @property
    def total(self) -> int:
        return self.strong_buy + self.buy + self.hold + self.sell + self.strong_sell

    @property
    def is_all_zero(self) -> bool:
        """S10: stored, and treated as no coverage for the roll-up."""
        return self.total == 0

    @property
    def buy_count(self) -> int:
        """``strongBuy`` folded into ``buy``."""
        return self.strong_buy + self.buy

    @property
    def sell_count(self) -> int:
        """``strongSell`` folded into ``sell``."""
        return self.sell + self.strong_sell


@dataclass(frozen=True, slots=True)
class Shares:
    """Buy, hold and sell as fractions of 1. ``Decimal``, never float."""

    buy: Decimal
    hold: Decimal
    sell: Decimal


@dataclass(frozen=True, slots=True)
class Percentages:
    """Integer percentages that sum to exactly 100 (S11 step 3)."""

    buy: int
    hold: int
    sell: int

    def __post_init__(self) -> None:
        for name in CATEGORY_ORDER:
            _require_count(name, getattr(self, name))
        if self.buy + self.hold + self.sell != 100:
            raise ValueError(
                f"percentages must sum to 100, got {self.buy}+{self.hold}+{self.sell}"
            )

    @property
    def net(self) -> int:
        """Buy minus sell, in points. It orders the sectors."""
        return self.buy - self.sell


@dataclass(frozen=True, slots=True)
class LeaderInput:
    """One fund leader: its fund weight (percent, from the seed) and its stored periods."""

    symbol: str
    weight: Decimal
    #: Every stored period for this symbol, in any order. Empty when none.
    periods: tuple[RecommendationPeriod, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.weight, Decimal):
            raise TypeError(
                f"{self.symbol}: weight must be a Decimal, not {type(self.weight).__name__}"
            )
        if not self.weight.is_finite() or self.weight <= 0:
            raise ValueError(f"{self.symbol}: weight must be finite and positive, got {self.weight}")
        for row in self.periods:
            if row.symbol != self.symbol:
                raise ValueError(f"leader {self.symbol} was given a period for {row.symbol}")


@dataclass(frozen=True, slots=True)
class LeaderRollup:
    """One leader as served beside the sector's shares (S11 step 4)."""

    symbol: str
    weight: Decimal
    #: The latest period, with its raw counts -- served even when excluded.
    period: RecommendationPeriod | None
    #: The leader's own shares; ``None`` exactly when ``exclusion`` is set.
    shares: Shares | None
    exclusion: Exclusion | None


@dataclass(frozen=True, slots=True)
class SectorRollup:
    """One fund's consensus. ``shares``/``percentages`` are ``None`` with no coverage."""

    #: In the order given, covered or not.
    leaders: tuple[LeaderRollup, ...]
    shares: Shares | None
    percentages: Percentages | None
    #: The sum of the covered leaders' weights: the renormalising denominator.
    covered_weight: Decimal
    #: Earliest and latest of the covered leaders' latest periods (S12's
    #: "Nov-Dec 2026"); equal when they agree; ``None`` with no coverage.
    period_range: tuple[date, date] | None


def leader_holdings(
    seed: SpdrSeed, per_fund: int = LEADERS_PER_FUND
) -> dict[str, tuple[SpdrHolding, ...]]:
    """Each fund's leaders as seed rows, so each carries **its own fund's** weight.

    S11: :meth:`SpdrSeed.leaders` returns symbols only. The weights are joined
    back from ``seed.rows`` by **``(etf, symbol)``**, never by symbol alone: a
    symbol can be held by two funds (``SpdrSeed``'s docstring), and joined by
    symbol it would take whichever fund's row came last. Membership and order
    come from ``leaders()``, so the tie rule stays the seed's. Keys are in
    ``SPDR_FUNDS`` order, heaviest leader first within each.
    """
    by_key = {(row.etf, row.symbol): row for row in seed.rows}
    return {
        etf: tuple(by_key[(etf, symbol)] for symbol in symbols)
        for etf, symbols in seed.leaders(per_fund).items()
    }


def latest_period(periods: Iterable[RecommendationPeriod]) -> RecommendationPeriod | None:
    """The newest period by date, whatever order they arrived in.

    Raises ``ValueError`` if the periods name more than one symbol, or one
    month twice: choosing between two answers for one month would be a guess.
    """
    rows = tuple(periods)
    if not rows:
        return None
    symbols = {row.symbol for row in rows}
    if len(symbols) > 1:
        raise ValueError(f"periods for more than one symbol: {sorted(symbols)}")
    seen: set[date] = set()
    for row in rows:
        if row.period in seen:
            raise ValueError(f"{row.symbol}: period {row.period.isoformat()} appears twice")
        seen.add(row.period)
    return max(rows, key=lambda row: row.period)


def leader_shares(period: RecommendationPeriod) -> Shares | None:
    """One leader's own shares (S11 step 1), or ``None`` for an all-zero period."""
    if period.is_all_zero:
        return None
    total = Decimal(period.total)
    return Shares(
        buy=Decimal(period.buy_count) / total,
        hold=Decimal(period.hold) / total,
        sell=Decimal(period.sell_count) / total,
    )


def largest_remainder(buy: Decimal, hold: Decimal, sell: Decimal) -> Percentages:
    """Integer percentages summing to 100, from three **proportional** parts.

    The parts need not sum to 1: shares, counts, or any numerators over a
    common denominator give the same answer for the same proportions. Each
    part's exact quota is ``100 * part / sum``; each category takes its
    floor, and the seats left over go to the largest remainders, ties to
    buy, then hold, then sell.

    Exact: computed by ``divmod`` with ``Inexact`` trapped, so remainders
    are compared without rounding. Raises ``ValueError`` for a negative or
    non-finite part, or when all three are zero.
    """
    parts = (buy, hold, sell)
    for name, part in zip(CATEGORY_ORDER, parts):
        if not isinstance(part, Decimal):
            raise TypeError(f"{name} must be a Decimal, not {type(part).__name__}")
        if not part.is_finite() or part < 0:
            raise ValueError(f"{name} must be finite and non-negative, got {part}")

    with localcontext() as ctx:
        ctx.prec = _EXACT_PRECISION
        ctx.traps[Inexact] = True
        ctx.traps[Rounded] = True
        ctx.traps[InvalidOperation] = True
        total = buy + hold + sell
        if total == 0:
            raise ValueError("largest remainder needs at least one non-zero part")
        floors: list[int] = []
        remainders: list[Decimal] = []
        for part in parts:
            quotient, remainder = divmod(part * _HUNDRED, total)
            floors.append(int(quotient))
            remainders.append(remainder)

    seats = 100 - sum(floors)
    # The quotas sum to exactly 100, so 0 <= seats < 3.
    if not 0 <= seats < len(parts):
        raise AssertionError(f"largest remainder left {seats} seats; the quotas do not close")
    # Largest remainder first; among equals, the category order.
    # copy_negate, not unary minus: minus rounds to the ambient 28 digits, which
    # would turn two remainders differing past the 28th digit into a false tie.
    ranked = sorted(range(len(parts)), key=lambda index: (remainders[index].copy_negate(), index))
    for index in ranked[:seats]:
        floors[index] += 1
    return Percentages(buy=floors[0], hold=floors[1], sell=floors[2])


def sector_rollup(leaders: Sequence[LeaderInput]) -> SectorRollup:
    """One fund's roll-up over its leaders (S11), in the order given.

    Raises ``ValueError`` if a symbol appears twice: Alphabet's two classes
    are two *different* symbols, and a repeated one is a caller's bug that
    would count a company twice.
    """
    seen: set[str] = set()
    for item in leaders:
        if item.symbol in seen:
            raise ValueError(f"leader {item.symbol} appears twice")
        seen.add(item.symbol)

    rows: list[LeaderRollup] = []
    covered: list[tuple[Decimal, RecommendationPeriod]] = []
    for item in leaders:
        latest = latest_period(item.periods)
        if latest is None:
            rows.append(LeaderRollup(item.symbol, item.weight, None, None, Exclusion.NO_PERIOD))
            continue
        shares = leader_shares(latest)
        if shares is None:
            rows.append(LeaderRollup(item.symbol, item.weight, latest, None, Exclusion.ALL_ZERO))
            continue
        rows.append(LeaderRollup(item.symbol, item.weight, latest, shares, None))
        covered.append((item.weight, latest))

    if not covered:
        return SectorRollup(
            leaders=tuple(rows),
            shares=None,
            percentages=None,
            covered_weight=Decimal(0),
            period_range=None,
        )

    numerators = _weighted_numerators(covered)
    total = sum(numerators, Decimal(0))
    shares = Shares(
        buy=numerators[0] / total,
        hold=numerators[1] / total,
        sell=numerators[2] / total,
    )
    months = [latest.period for _, latest in covered]
    return SectorRollup(
        leaders=tuple(rows),
        shares=shares,
        percentages=largest_remainder(*numerators),
        covered_weight=sum((weight for weight, _ in covered), Decimal(0)),
        period_range=(min(months), max(months)),
    )


def _weighted_numerators(
    covered: Sequence[tuple[Decimal, RecommendationPeriod]],
) -> tuple[Decimal, Decimal, Decimal]:
    """Buy, hold and sell numerators of the weighted mean, over one common denominator.

    The weighted mean of share ``k`` is ``sum(w_i * c_ik / T_i) / sum(w_i)``.
    Multiplying through by ``sum(w_i) * prod(T_j)`` leaves
    ``sum(w_i * c_ik * prod(T_j for j != i))`` -- products only, so exact.
    The three share the denominator and sum to it, which is all
    :func:`largest_remainder` and the display shares need.
    """
    with localcontext() as ctx:
        ctx.prec = _EXACT_PRECISION
        ctx.traps[Inexact] = True
        ctx.traps[Rounded] = True
        out = [Decimal(0), Decimal(0), Decimal(0)]
        for index, (weight, period) in enumerate(covered):
            others = Decimal(1)
            for other_index, (_, other) in enumerate(covered):
                if other_index != index:
                    others *= Decimal(other.total)
            scale = weight * others
            out[0] += scale * period.buy_count
            out[1] += scale * period.hold
            out[2] += scale * period.sell_count
    return out[0], out[1], out[2]
