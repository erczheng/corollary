"""The analyst-consensus roll-up (step 9, S10 and S11), by hand computation.

Every expected figure below is worked out in the test's own docstring or
comment, from the counts and weights in front of it, so a wrong number has to
be wrong twice to pass.
"""

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

import corollary.data.consensus as consensus_module
from corollary.data.consensus import (
    ConsensusOutcome,
    Exclusion,
    LeaderInput,
    Percentages,
    RecommendationPeriod,
    Shares,
    largest_remainder,
    latest_period,
    leader_holdings,
    leader_shares,
    sector_rollup,
)
from corollary.data.seeds import SPDR_FUNDS, SPDR_SECTORS, SpdrHolding, SpdrSeed


def period(
    symbol: str,
    month: date,
    strong_buy: int,
    buy: int,
    hold: int,
    sell: int,
    strong_sell: int,
) -> RecommendationPeriod:
    return RecommendationPeriod(
        symbol=symbol,
        period=month,
        strong_buy=strong_buy,
        buy=buy,
        hold=hold,
        sell=sell,
        strong_sell=strong_sell,
    )


DEC = date(2026, 12, 1)
NOV = date(2026, 11, 1)
OCT = date(2026, 10, 1)


def leader(symbol: str, weight: str, *periods: RecommendationPeriod) -> LeaderInput:
    return LeaderInput(symbol=symbol, weight=Decimal(weight), periods=tuple(periods))


def single(strong_buy: int, buy: int, hold: int, sell: int, strong_sell: int) -> Percentages:
    """One leader alone: its own shares are the sector's."""
    rolled = sector_rollup([leader("AAA", "10", period("AAA", DEC, strong_buy, buy, hold, sell, strong_sell))])
    assert rolled.percentages is not None
    return rolled.percentages


# --------------------------------------------------------------------------
# The period: a record and its validation
# --------------------------------------------------------------------------


def test_a_period_totals_its_five_counts() -> None:
    p = period("AAPL", DEC, 12, 22, 15, 3, 1)
    assert p.total == 53
    assert not p.is_all_zero


def test_an_all_zero_period_says_so() -> None:
    assert period("AAPL", DEC, 0, 0, 0, 0, 0).is_all_zero


@pytest.mark.parametrize("bad", [-1, True, Decimal("1"), 1.0])
def test_a_count_must_be_a_non_negative_int(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        RecommendationPeriod(
            symbol="AAPL", period=DEC, strong_buy=bad,  # type: ignore[arg-type]
            buy=0, hold=0, sell=0, strong_sell=0,
        )


def test_the_outcomes_are_the_two_strings_s10_stores() -> None:
    assert ConsensusOutcome.OK.value == "ok"
    assert ConsensusOutcome.NO_COVERAGE.value == "no_coverage"


# --------------------------------------------------------------------------
# The latest period
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "order",
    [(DEC, NOV, OCT), (OCT, NOV, DEC), (NOV, DEC, OCT)],
    ids=["newest-first", "oldest-first", "shuffled"],
)
def test_the_latest_period_is_chosen_regardless_of_order(order: tuple[date, ...]) -> None:
    periods = [period("AAPL", month, 1, 1, 1, 1, 1) for month in order]
    chosen = latest_period(periods)
    assert chosen is not None
    assert chosen.period == DEC


def test_no_periods_has_no_latest() -> None:
    assert latest_period([]) is None


def test_two_symbols_cannot_share_a_latest_period() -> None:
    with pytest.raises(ValueError, match="symbol"):
        latest_period([period("AAPL", DEC, 1, 0, 0, 0, 0), period("MSFT", NOV, 1, 0, 0, 0, 0)])


def test_one_month_twice_is_refused_rather_than_picked_between() -> None:
    with pytest.raises(ValueError, match="2026-12-01"):
        latest_period([period("AAPL", DEC, 1, 0, 0, 0, 0), period("AAPL", DEC, 2, 0, 0, 0, 0)])


# --------------------------------------------------------------------------
# One leader's own shares
# --------------------------------------------------------------------------


def test_strong_buy_folds_into_buy_and_strong_sell_into_sell() -> None:
    """2+3 buy, 4 hold, 1+0 sell over 10: 0.5 / 0.4 / 0.1."""
    shares = leader_shares(period("AAA", DEC, 2, 3, 4, 1, 0))
    assert shares == Shares(buy=Decimal("0.5"), hold=Decimal("0.4"), sell=Decimal("0.1"))

    shares = leader_shares(period("AAA", DEC, 0, 1, 0, 2, 1))
    assert shares == Shares(buy=Decimal("0.25"), hold=Decimal("0"), sell=Decimal("0.75"))


def test_an_all_zero_period_has_no_shares() -> None:
    assert leader_shares(period("AAA", DEC, 0, 0, 0, 0, 0)) is None


def test_shares_are_decimal_and_never_float() -> None:
    shares = leader_shares(period("AAPL", DEC, 12, 22, 15, 3, 1))
    assert shares is not None
    for value in (shares.buy, shares.hold, shares.sell):
        assert type(value) is Decimal


# --------------------------------------------------------------------------
# The roll-up, by hand, with unequal weights
# --------------------------------------------------------------------------


def test_the_roll_up_matches_a_hand_computation_with_unequal_weights() -> None:
    """Five leaders, two excluded, three covered at weights 10, 20 and 5.

    AAA w=10: 2+3 / 4 / 1+0 of 10  -> 0.50 / 0.40 / 0.10
    BBB w=20: 1+1 / 2 / 0+0 of 4   -> 0.50 / 0.50 / 0.00
    CCC w=5 : all zero             -> excluded, all_zero
    DDD w=15: no period            -> excluded, no_period
    EEE w=5 : 0+1 / 0 / 2+1 of 4   -> 0.25 / 0.00 / 0.75

    Renormalised over 10+20+5 = 35:
      buy  = (10*0.50 + 20*0.50 + 5*0.25) / 35 = 16.25 / 35 = 46.428571...%
      hold = (10*0.40 + 20*0.50 + 5*0.00) / 35 = 14.00 / 35 = 40%
      sell = (10*0.10 + 20*0.00 + 5*0.75) / 35 =  4.75 / 35 = 13.571428...%

    Floors 46 / 40 / 13 sum to 99; the one seat goes to the largest
    remainder, sell's .571 over buy's .429: 46 / 40 / 14, net +32.

    An *unweighted* mean of the three would give buy 41.67%, and pooling the
    counts would give 8/18 = 44.4%; neither is 46.
    """
    rolled = sector_rollup(
        [
            leader("AAA", "10", period("AAA", DEC, 2, 3, 4, 1, 0)),
            leader("BBB", "20", period("BBB", DEC, 1, 1, 2, 0, 0)),
            leader("CCC", "5", period("CCC", DEC, 0, 0, 0, 0, 0)),
            leader("DDD", "15"),
            leader("EEE", "5", period("EEE", NOV, 0, 1, 0, 2, 1)),
        ]
    )

    assert rolled.percentages == Percentages(buy=46, hold=40, sell=14)
    assert rolled.percentages.net == 32
    assert rolled.shares is not None
    assert rolled.shares.buy == Decimal("16.25") / Decimal(35)
    assert rolled.shares.hold == Decimal("0.4")
    assert rolled.shares.sell == Decimal("4.75") / Decimal(35)
    assert rolled.covered_weight == Decimal("35")
    assert rolled.period_range == (NOV, DEC)

    by_symbol = {row.symbol: row for row in rolled.leaders}
    assert [row.symbol for row in rolled.leaders] == ["AAA", "BBB", "CCC", "DDD", "EEE"]
    assert by_symbol["AAA"].exclusion is None
    assert by_symbol["AAA"].shares == Shares(Decimal("0.5"), Decimal("0.4"), Decimal("0.1"))
    assert by_symbol["CCC"].exclusion is Exclusion.ALL_ZERO
    assert by_symbol["CCC"].period is not None  # its raw counts are still served
    assert by_symbol["CCC"].shares is None
    assert by_symbol["DDD"].exclusion is Exclusion.NO_PERIOD
    assert by_symbol["DDD"].period is None
    assert by_symbol["DDD"].weight == Decimal("15")


def test_the_roll_up_uses_each_leaders_latest_period_only() -> None:
    """AAA's December is all buy; its older November (all sell) must not count."""
    rolled = sector_rollup(
        [leader("AAA", "10", period("AAA", NOV, 0, 0, 0, 0, 9), period("AAA", DEC, 4, 0, 0, 0, 0))]
    )
    assert rolled.percentages == Percentages(buy=100, hold=0, sell=0)
    assert rolled.leaders[0].period is not None
    assert rolled.leaders[0].period.period == DEC


def test_an_uncovered_leader_is_excluded_and_the_weights_renormalise() -> None:
    """Dropping an uncovered leader must equal never listing it."""
    with_gap = sector_rollup(
        [
            leader("AAA", "13.08", period("AAA", DEC, 5, 10, 8, 2, 0)),
            leader("BBB", "7.21"),
            leader("CCC", "4.40", period("CCC", DEC, 1, 3, 6, 4, 1)),
        ]
    )
    without = sector_rollup(
        [
            leader("AAA", "13.08", period("AAA", DEC, 5, 10, 8, 2, 0)),
            leader("CCC", "4.40", period("CCC", DEC, 1, 3, 6, 4, 1)),
        ]
    )
    assert with_gap.shares == without.shares
    assert with_gap.percentages == without.percentages
    assert with_gap.covered_weight == Decimal("17.48")


def test_an_all_zero_latest_period_counts_as_no_coverage() -> None:
    zero = sector_rollup(
        [
            leader("AAA", "10", period("AAA", DEC, 2, 3, 4, 1, 0)),
            leader("BBB", "90", period("BBB", DEC, 0, 0, 0, 0, 0)),
        ]
    )
    assert zero.percentages == Percentages(buy=50, hold=40, sell=10)
    assert zero.covered_weight == Decimal("10")


def test_all_five_uncovered_gives_no_shares_never_zero_zero_zero() -> None:
    rolled = sector_rollup(
        [
            leader("AAA", "20", period("AAA", DEC, 0, 0, 0, 0, 0)),
            leader("BBB", "15"),
            leader("CCC", "10"),
            leader("DDD", "8", period("DDD", NOV, 0, 0, 0, 0, 0)),
            leader("EEE", "5"),
        ]
    )
    assert rolled.shares is None
    assert rolled.percentages is None
    assert rolled.period_range is None
    assert rolled.covered_weight == Decimal("0")
    assert all(row.exclusion is not None for row in rolled.leaders)


def test_no_leaders_at_all_gives_no_shares() -> None:
    rolled = sector_rollup([])
    assert rolled.percentages is None
    assert rolled.leaders == ()


# --------------------------------------------------------------------------
# XLC: Alphabet's two classes are two leaders with two weights
# --------------------------------------------------------------------------


def test_googl_and_goog_at_their_two_weights_equal_one_company_at_the_sum() -> None:
    """The 2026-06-30 seed: GOOGL 13.08% and GOOG 10.42% -> 23.50% combined.

    Both classes carry the same analysts, so the same counts. Counted once
    each, they must land exactly where one Alphabet at 23.50% does.
    """
    alphabet = (6, 40, 12, 1, 0)
    others = [
        leader("META", "21.95", period("META", DEC, 9, 45, 8, 1, 1)),
        leader("NFLX", "5.10", period("NFLX", DEC, 4, 22, 15, 2, 1)),
        leader("TTWO", "4.44", period("TTWO", DEC, 3, 18, 5, 0, 0)),
    ]
    two_classes = sector_rollup(
        [
            leader("GOOGL", "13.08", period("GOOGL", DEC, *alphabet)),
            leader("GOOG", "10.42", period("GOOG", DEC, *alphabet)),
            *others,
        ]
    )
    one_company = sector_rollup(
        [leader("GOOGL", "23.50", period("GOOGL", DEC, *alphabet)), *others]
    )

    assert two_classes.shares == one_company.shares
    assert two_classes.percentages == one_company.percentages
    assert two_classes.covered_weight == one_company.covered_weight == Decimal("54.99")
    assert [row.symbol for row in two_classes.leaders][:2] == ["GOOGL", "GOOG"]


def test_a_duplicated_leader_is_refused() -> None:
    with pytest.raises(ValueError, match="AAA"):
        sector_rollup(
            [
                leader("AAA", "10", period("AAA", DEC, 1, 0, 0, 0, 0)),
                leader("AAA", "5", period("AAA", DEC, 1, 0, 0, 0, 0)),
            ]
        )


def test_a_leader_whose_periods_name_another_symbol_is_refused() -> None:
    with pytest.raises(ValueError, match="BBB"):
        sector_rollup([leader("AAA", "10", period("BBB", DEC, 1, 0, 0, 0, 0))])


@pytest.mark.parametrize("weight", ["0", "-1", "NaN", "Infinity"])
def test_a_weight_must_be_finite_and_positive(weight: str) -> None:
    with pytest.raises(ValueError, match="weight"):
        sector_rollup([leader("AAA", weight, period("AAA", DEC, 1, 0, 0, 0, 0))])


def test_a_float_weight_is_refused() -> None:
    with pytest.raises(TypeError, match="Decimal"):
        sector_rollup(
            [LeaderInput(symbol="AAA", weight=10.0, periods=())]  # type: ignore[arg-type]
        )


# --------------------------------------------------------------------------
# Largest remainder: integer percentages summing to exactly 100
# --------------------------------------------------------------------------


def test_a_tie_between_buy_and_hold_goes_to_buy() -> None:
    """1 buy / 3 hold / 4 sell of 8: 12.5 / 37.5 / 50.

    Floors 12 / 37 / 50 = 99; buy and hold both hold .5. Ties go to buy.
    """
    assert single(1, 0, 3, 4, 0) == Percentages(buy=13, hold=37, sell=50)


def test_a_tie_between_hold_and_sell_goes_to_hold() -> None:
    """4 buy / 1 hold / 3 sell of 8: 50 / 12.5 / 37.5 -> 50 / 13 / 37."""
    assert single(0, 4, 1, 3, 0) == Percentages(buy=50, hold=13, sell=37)


def test_a_tie_between_buy_and_sell_goes_to_buy() -> None:
    """1 buy / 4 hold / 3 sell of 8: 12.5 / 50 / 37.5 -> 13 / 50 / 37."""
    assert single(1, 0, 4, 3, 0) == Percentages(buy=13, hold=50, sell=37)


def test_a_three_way_tie_goes_to_buy() -> None:
    """1 / 1 / 1 of 3: 33.33 each, floors 99, the seat to buy: 34 / 33 / 33."""
    assert single(0, 1, 1, 1, 0) == Percentages(buy=34, hold=33, sell=33)


def test_two_seats_go_to_buy_then_hold_on_a_three_way_tie() -> None:
    """1 / 1 / 4 of 6: 16.67 / 16.67 / 66.67, floors 98, two seats.

    All three remainders are .667, so the seats go to buy, then hold.
    """
    assert single(1, 0, 1, 4, 0) == Percentages(buy=17, hold=17, sell=66)


def test_the_largest_remainder_wins_over_tie_order() -> None:
    """Tie order only breaks ties; a larger remainder wins wherever it sits.

    Single leader 2 buy / 1 hold / 4 sell of 7: 28.571 / 14.286 / 57.143.
    Floors 28 / 14 / 57 = 99; remainders .571 / .286 / .143 -> buy.
    And 1 / 4 / 2 of 7: 14.286 / 57.143 / 28.571 -> sell's .571 wins.
    """
    assert single(1, 1, 1, 3, 1) == Percentages(buy=29, hold=14, sell=57)
    assert single(0, 1, 4, 2, 0) == Percentages(buy=14, hold=57, sell=29)


def test_remainders_differing_past_28_digits_are_not_a_false_tie() -> None:
    """The ranking compares remainders exactly, not at the ambient precision.

    Hold's remainder exceeds buy's by 1e-30 of a percent. Negating with unary
    minus rounds both to 28 digits, ties them, and hands the seat to buy by
    category order; the larger remainder must win it.
    """
    # Literals, not arithmetic: building these at the ambient precision would
    # round away the very digits under test. The three sum to exactly 1.
    assert largest_remainder(
        Decimal("0.335"),
        Decimal("0.33500000000000000000000000000001"),
        Decimal("0.32999999999999999999999999999999"),
    ) == Percentages(buy=33, hold=34, sell=33)


def test_exact_integers_need_no_seat() -> None:
    assert single(1, 1, 1, 1, 0) == Percentages(buy=50, hold=25, sell=25)


def test_a_weighted_tie_is_exact_and_not_a_rounding_artifact() -> None:
    """Thirds in Decimal round at the 28th digit; the tie must still be a tie.

    AAA w=1: 1/1/1 of 3; BBB w=2: 1/1/1 of 3. Every share is exactly 1/3,
    every remainder exactly 1/3 of a point. Buy takes the seat.
    """
    rolled = sector_rollup(
        [
            leader("AAA", "1", period("AAA", DEC, 0, 1, 1, 1, 0)),
            leader("BBB", "2", period("BBB", DEC, 1, 0, 1, 0, 1)),
        ]
    )
    assert rolled.percentages == Percentages(buy=34, hold=33, sell=33)


@pytest.mark.parametrize(
    "counts",
    [
        (12, 22, 15, 3, 1),
        (0, 7, 0, 0, 0),
        (3, 5, 7, 11, 13),
        (1, 0, 0, 0, 6),
        (17, 1, 1, 1, 1),
    ],
)
def test_percentages_always_sum_to_exactly_100(counts: tuple[int, int, int, int, int]) -> None:
    pct = single(*counts)
    assert pct.buy + pct.hold + pct.sell == 100
    assert min(pct.buy, pct.hold, pct.sell) >= 0


def test_largest_remainder_takes_proportional_parts() -> None:
    """Shares or raw counts: the same proportions give the same integers."""
    expected = Percentages(buy=13, hold=37, sell=50)
    assert largest_remainder(Decimal("0.125"), Decimal("0.375"), Decimal("0.5")) == expected
    assert largest_remainder(Decimal(1), Decimal(3), Decimal(4)) == expected


def test_largest_remainder_keeps_a_tie_between_rounded_thirds() -> None:
    """Three equal 28-digit thirds sum to 0.999...9, and are still a tie."""
    third = Decimal(1) / Decimal(3)
    assert largest_remainder(third, third, third) == Percentages(buy=34, hold=33, sell=33)


@pytest.mark.parametrize(
    "parts",
    [("0", "0", "0"), ("-1", "1", "1"), ("NaN", "1", "1"), ("Infinity", "1", "1")],
)
def test_largest_remainder_refuses_parts_with_no_proportion(parts: tuple[str, str, str]) -> None:
    with pytest.raises(ValueError):
        largest_remainder(*(Decimal(p) for p in parts))


def test_net_is_buy_minus_sell_in_points() -> None:
    assert Percentages(buy=13, hold=37, sell=50).net == -37


# --------------------------------------------------------------------------
# leader_holdings: the leaders, joined back to their own fund's weights
# --------------------------------------------------------------------------


def _seed(extra: dict[str, list[tuple[str, str]]]) -> SpdrSeed:
    """Every fund present (the seed requires all eleven), with ``extra`` rows on top.

    Funds not named in ``extra`` hold one filler symbol each.
    """
    rows: list[SpdrHolding] = []
    for etf in SPDR_FUNDS:
        held = extra.get(etf, [(f"F{etf}", "1.00")])
        rows.extend(
            SpdrHolding(etf=etf, sector=SPDR_SECTORS[etf], symbol=symbol, weight=Decimal(weight))
            for symbol, weight in held
        )
    return SpdrSeed(as_of=date(2026, 6, 30), rows=tuple(rows))


def test_a_symbol_held_by_two_funds_takes_each_funds_own_weight() -> None:
    """AMZN leads XLY at 22.10% and also sits in XLC at 4.00%.

    Joined by symbol alone, one fund would take the other's weight. Joined
    by ``(etf, symbol)``, each keeps its own.
    """
    seed = _seed(
        {
            "XLY": [("AMZN", "22.10"), ("TSLA", "15.30"), ("HD", "6.20")],
            "XLC": [("META", "21.95"), ("GOOGL", "13.08"), ("GOOG", "10.42"), ("AMZN", "4.00")],
        }
    )
    holdings = leader_holdings(seed)

    xly = {row.symbol: row.weight for row in holdings["XLY"]}
    xlc = {row.symbol: row.weight for row in holdings["XLC"]}
    assert xly["AMZN"] == Decimal("22.10")
    assert xlc["AMZN"] == Decimal("4.00")
    assert all(row.etf == "XLY" for row in holdings["XLY"])
    assert all(row.etf == "XLC" for row in holdings["XLC"])


def test_leader_holdings_follows_the_seeds_membership_and_order() -> None:
    """``leaders()`` decides who and in what order, ties by symbol included."""
    seed = _seed(
        {
            "XLC": [
                ("META", "21.95"),
                ("GOOGL", "13.08"),
                ("GOOG", "10.42"),
                ("NFLX", "5.10"),
                ("TTWO", "4.44"),
                ("EA", "4.44"),  # ties TTWO; EA sorts first, so TTWO is sixth
                ("OMC", "3.00"),
            ]
        }
    )
    holdings = leader_holdings(seed)

    assert list(holdings) == list(SPDR_FUNDS)
    for etf, symbols in seed.leaders().items():
        assert tuple(row.symbol for row in holdings[etf]) == symbols
    assert [row.symbol for row in holdings["XLC"]] == ["META", "GOOGL", "GOOG", "NFLX", "EA"]
    assert [row.weight for row in holdings["XLC"]][:3] == [
        Decimal("21.95"),
        Decimal("13.08"),
        Decimal("10.42"),
    ]
    assert all(type(row.weight) is Decimal for rows in holdings.values() for row in rows)


def test_leader_holdings_passes_per_fund_through() -> None:
    seed = _seed({"XLK": [("NVDA", "14"), ("MSFT", "12"), ("AAPL", "11")]})
    assert [row.symbol for row in leader_holdings(seed, per_fund=2)["XLK"]] == ["NVDA", "MSFT"]
    assert seed.leaders(per_fund=2)["XLK"] == ("NVDA", "MSFT")


def test_leader_holdings_feed_the_roll_up_with_alphabets_two_weights() -> None:
    """The join and the roll-up together: XLC's two classes at 13.08 and 10.42."""
    seed = _seed({"XLC": [("GOOGL", "13.08"), ("GOOG", "10.42")]})
    stored = {
        "GOOGL": (period("GOOGL", DEC, 6, 40, 12, 1, 0),),
        "GOOG": (period("GOOG", DEC, 6, 40, 12, 1, 0),),
    }
    rolled = sector_rollup(
        [
            LeaderInput(symbol=row.symbol, weight=row.weight, periods=stored[row.symbol])
            for row in leader_holdings(seed)["XLC"]
        ]
    )
    assert rolled.covered_weight == Decimal("23.50")
    alone = sector_rollup([leader("GOOGL", "1", period("GOOGL", DEC, 6, 40, 12, 1, 0))])
    assert rolled.percentages == alone.percentages


# --------------------------------------------------------------------------
# Purity: the module imports nothing it is not allowed to
# --------------------------------------------------------------------------


def test_consensus_imports_only_the_standard_library_and_the_seed() -> None:
    """Spec, module layout: no database, scheduler, provider or API import.

    Rule 9's isolation in particular: nothing from ``corollary.engine`` or
    ``corollary.api``. Stricter still, the one ``corollary`` import allowed
    is the seed (``leader_holdings`` reads it), itself standard-library only.
    """
    source = Path(consensus_module.__file__).read_text(encoding="utf-8")
    imported: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    assert imported, "the walk found no imports at all"
    ours = {name for name in imported if name.split(".")[0] == "corollary"}
    assert ours == {"corollary.data.seeds"}
    assert not [name for name in imported if name.split(".")[0] in {"sqlalchemy", "httpx"}]


def test_no_float_in_the_module_source() -> None:
    source = Path(consensus_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    floats = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, float)]
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "float"
    ]
    assert floats == [] and calls == []
