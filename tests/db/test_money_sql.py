"""Money in SQL — the operations that must never return a plausible wrong number.

See ``corollary.db.types`` for why ``Money`` is stored as TEXT and why SQL
comparisons produce wrong answers.

``test_the_storage_layer_really_is_lexicographic`` pins those five answers as
raw SQL, so the danger stays documented in executable form. Every other test
here proves the ORM refuses to ask the question at all.
"""

# Tagged ``risk``, nearly all of it. Every refusal below stops SQLite
# answering a question about a risk ceiling with a plausible wrong number --
# rule 4 failing silently, which is the failure mode the ``Money`` type exists
# to make impossible. The permits are tagged too, for the reason CLAUDE.md
# gives limits: a guard that also blocked reading and writing a ceiling would
# leave the risk manager unable to load the numbers it enforces.
#
# Left bare: ``test_count_is_still_allowed`` and
# ``test_is_null_is_still_allowed``. Both are about the guard's *breadth*, and
# neither asks anything about a value -- counting rows and testing for NULL
# have no representation problem to get wrong.

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Select, desc, func, select, text, union
from sqlalchemy.orm import Session

from corollary.db.models import RiskLimit
from corollary.db.seed import risk_limits, seed
from corollary.db.types import MoneyComparisonError


@pytest.fixture
def seeded(session: Session) -> Session:
    seed(session)
    session.commit()
    return session


# --------------------------------------------------------------------- #
# The five measurements, as raw SQL: the wrong answers are real
# --------------------------------------------------------------------- #


@pytest.mark.risk
def test_the_storage_layer_really_is_lexicographic(seeded: Session) -> None:
    """Raw SQL, deliberately bypassing every guard below.

    If this test ever starts failing, the storage representation changed and
    the guards may no longer be needed. Until then they are.
    """
    assert seeded.execute(text("SELECT MAX(value) FROM risk_limit")).scalar_one() == "8"
    assert seeded.execute(text("SELECT MIN(value) FROM risk_limit")).scalar_one() == "20"
    assert (
        seeded.execute(
            text("SELECT COUNT(*) FROM risk_limit WHERE value > '10'")
        ).scalar_one()
        == 5
    )
    assert (
        seeded.execute(
            text("SELECT COUNT(*) FROM risk_limit WHERE value <= '8'")
        ).scalar_one()
        == 5
    )
    assert seeded.execute(
        text("SELECT value FROM risk_limit ORDER BY value ASC")
    ).scalars().all() == ["20", "25", "40", "7", "8"]


# --------------------------------------------------------------------- #
# ... and the ORM refuses to ask any of them
# --------------------------------------------------------------------- #


@pytest.mark.risk
def test_greater_than_raises_instead_of_returning_every_row(seeded: Session) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(RiskLimit.key).where(RiskLimit.value > Decimal("10")))


@pytest.mark.risk
def test_less_than_or_equal_raises_instead_of_returning_every_row(
    seeded: Session,
) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(RiskLimit.key).where(RiskLimit.value <= Decimal("8")))


@pytest.mark.risk
def test_the_phase_six_ceiling_query_raises(seeded: Session) -> None:
    """The exact shape from the audit: a ceiling check that reads as correct."""
    computed_risk = Decimal("35")
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(RiskLimit).where(RiskLimit.value < computed_risk))


@pytest.mark.risk
def test_greater_than_or_equal_raises() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value >= Decimal("1")


@pytest.mark.risk
def test_between_raises() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value.between(Decimal("1"), Decimal("2"))


@pytest.mark.risk
def test_equality_raises_because_seven_is_different_text_from_seven_point_zero() -> None:
    """The two Decimals are equal; the two strings are not."""
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value == Decimal("7.0")


@pytest.mark.risk
def test_inequality_raises() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value != Decimal("7.0")


@pytest.mark.risk
def test_is_distinct_from_raises_for_the_reason_equality_does() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value.is_distinct_from(Decimal("7.0"))
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value.is_not_distinct_from(Decimal("7.0"))


@pytest.mark.risk
def test_in_raises() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value.in_([Decimal("7"), Decimal("20")])


def test_is_null_is_still_allowed() -> None:
    """NULL has no representation problem; only values do."""
    assert RiskLimit.value.is_(None) is not None
    assert (RiskLimit.value == None) is not None  # noqa: E711


@pytest.mark.risk
def test_arithmetic_raises_because_sqlite_would_coerce_to_a_float() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value + Decimal("1")


# --------------------------------------------------------------------- #
# ORDER BY and the aggregates — caught at execution, not construction
# --------------------------------------------------------------------- #


@pytest.mark.risk
def test_order_by_the_bare_column_raises(seeded: Session) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(RiskLimit.value).order_by(RiskLimit.value)).all()


@pytest.mark.risk
def test_order_by_desc_raises() -> None:
    with pytest.raises(MoneyComparisonError):
        RiskLimit.value.desc()


@pytest.mark.risk
def test_legacy_query_order_by_raises(seeded: Session) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.query(RiskLimit).order_by(RiskLimit.value).all()


_VALUE = RiskLimit.value
_SMALLEST = select(RiskLimit.key).order_by(_VALUE).limit(1)


@pytest.mark.risk
@pytest.mark.parametrize(
    "statement",
    [
        pytest.param(
            select(RiskLimit.key).where(RiskLimit.key == _SMALLEST.scalar_subquery()),
            id="scalar_subquery",
        ),
        pytest.param(select(_SMALLEST.subquery()), id="subquery"),
        pytest.param(select(_SMALLEST.cte()), id="cte"),
        pytest.param(select(func.row_number().over(order_by=_VALUE)), id="window"),
        pytest.param(select(func.row_number().over(order_by=desc("value")), _VALUE), id="window_name"),
        pytest.param(select(_VALUE.label("v")).order_by("v"), id="label"),
        pytest.param(select(_VALUE.label("v")).order_by(desc("v")), id="label_desc"),
        pytest.param(select(_VALUE).order_by("value"), id="name"),
        pytest.param(select(RiskLimit).order_by("value"), id="entity_name"),
        pytest.param(select(RiskLimit.key).order_by("value"), id="unselected_name"),
        pytest.param(union(select(_VALUE.label("v")), select(_VALUE)).order_by("v"), id="union"),
    ],
)
def test_order_by_raises_wherever_it_sits(seeded: Session, statement: Select[Any]) -> None:
    with pytest.raises(MoneyComparisonError, match="ORDER BY"):
        seeded.execute(statement).all()


@pytest.mark.risk
def test_ordering_by_another_column_is_still_allowed(seeded: Session) -> None:
    ranked = select(
        RiskLimit.key.label("k"),
        RiskLimit.value,
        func.row_number().over(order_by=RiskLimit.key).label("n"),
    ).cte()
    assert len(seeded.execute(select(ranked).order_by(ranked.c.n)).all()) == 5
    by_name = seeded.execute(select(RiskLimit.key.label("k"), _VALUE).order_by("k")).all()
    assert by_name[0].k == "max_concurrent_positions"


@pytest.mark.risk
def test_max_raises_instead_of_answering_eight(seeded: Session) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(func.max(RiskLimit.value))).scalar_one()


@pytest.mark.risk
def test_min_raises_instead_of_answering_twenty(seeded: Session) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(func.min(RiskLimit.value))).scalar_one()


@pytest.mark.risk
def test_sum_raises(seeded: Session) -> None:
    """SUM was only ever safe by accident.

    SQLite coerced the text to a number and the result processor happened to
    reject the ``int`` it got back — an error, but for the wrong reason and
    only for values that summed to a whole number.
    """
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(func.sum(RiskLimit.value))).scalar_one()


@pytest.mark.risk
def test_avg_raises(seeded: Session) -> None:
    with pytest.raises(MoneyComparisonError):
        seeded.execute(select(func.avg(RiskLimit.value))).scalar_one()


def test_count_is_still_allowed(seeded: Session) -> None:
    """Counting rows asks nothing about the value."""
    assert seeded.execute(select(func.count(RiskLimit.value))).scalar_one() == 5


@pytest.mark.risk
def test_selecting_and_updating_money_is_untouched(seeded: Session) -> None:
    """The guard blocks questions about ordering, not ordinary use."""
    row = seeded.get(RiskLimit, "max_risk_per_trade_pct")
    assert row is not None
    row.value = Decimal("6")
    seeded.commit()
    seeded.expunge_all()

    again = seeded.get(RiskLimit, "max_risk_per_trade_pct")
    assert again is not None
    assert again.value == Decimal("6")


# --------------------------------------------------------------------- #
# The supported way to get the right answer
# --------------------------------------------------------------------- #


@pytest.mark.risk
def test_risk_limits_reads_every_ceiling_as_a_decimal(seeded: Session) -> None:
    limits = risk_limits(seeded)
    assert limits == {
        "max_risk_per_trade_pct": Decimal("7"),
        "max_daily_loss_pct": Decimal("20"),
        "max_concurrent_positions": Decimal("8"),
        "max_exposure_per_underlying": Decimal("25"),
        "max_net_directional_pct": Decimal("40"),
    }
    assert all(type(v) is Decimal for v in limits.values())
