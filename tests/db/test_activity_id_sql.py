"""``activity_id`` in SQL — the operations that would silently skip rows.

Design decision 13. ``fill.activity_id`` is composite: a 17-digit timestamp,
``::``, then a UUID. The shape is uniform across every activity type, which is
exactly what makes it look orderable::

    FILL   20260910131125217::a9d576c2-…     real time, 13:11:25.217
    FEE    20260910000000000::a2a0c406-…     zeroed
    JNLC   20260805000000000::4b47d1d0-…     zeroed

**Non-trade rows carry a date-only id with the time zeroed out** — every
``FEE``, every journal, and every ``OPEXP``, ``OPEXC`` and ``OPASN``. So within
one day all of them sort *below* every fill of that day.

Take the ingestion cursor as ``MAX(activity_id)`` and it lands on the day's
last **fill**, with that same day's expiry and assignment rows sitting under
it. The next pull asks for everything newer and never sees them again — not
late, not duplicated, gone. Missing rows become missing realized trades become
a wrong lifetime P&L, with nothing anywhere saying so. The first symptom is a
terminal that believes you never win.

There is a second, independent reason: the id does not sort chronologically
even ignoring the zeroed halves, because stamps repeat and the UUID then breaks
the tie arbitrarily. The tests here prove the ORM refuses to ask.

The resume cursor is the vendor's own ``since_id`` page token, which
``corollary.engine.ingest`` already takes. Sequencing is ``Fill.at``, per
contract symbol — ``ix_fill_account_at`` and ``ix_fill_symbol``.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from corollary.db.models import Fill
from corollary.db.types import ActivityIdComparisonError

# --------------------------------------------------------------------- #
# Real ids, from the probe recorded in the design spec
# --------------------------------------------------------------------- #

#: A fill on 2026-09-10 at 13:11:25.217 UTC. The stamp is the real time.
FILL_ID = "20260910131125217::a9d576c2-3f08-4b1e-9d77-1c0a5e6f2b44"

#: A fee on the *same day*, with the time zeroed. Lexicographically this is
#: below every fill of 2026-09-10, which is the whole trap.
FEE_ID = "20260910000000000::a2a0c406-7d51-4e2a-b3c9-6f8d1e0a5b72"

#: An option expiry, same day, same zeroed shape. This is the row whose loss
#: goes missing — an ``OPEXP`` is the most common way an option position ends.
OPEXP_ID = "20260910000000000::c4f10b8e-2a63-4d95-8e07-9b3c1d7a0f56"

#: A journal from five weeks earlier, also zeroed.
JNLC_ID = "20260805000000000::4b47d1d0-6c29-4a83-9f15-2e7b8d0c3a61"

AT = datetime(2026, 9, 10, 13, 11, 25, 217000, tzinfo=timezone.utc)
IWM_PUT = "IWM261120P00280000"


def a_fill(**overrides: object) -> Fill:
    """A well-formed row, so each test overrides only what it probes."""
    fields: dict[str, object] = {
        "account": "paper",
        "activity_id": FILL_ID,
        "order_id": "a9d576c2-3f08-4b1e-9d77-1c0a5e6f2b44",
        "group_id": None,
        "symbol": IWM_PUT,
        "side": "buy",
        "position_intent": "buy_to_open",
        "qty": 1,
        "price": Decimal("8.21"),
        "at": AT,
    }
    fields.update(overrides)
    return Fill(**fields)


@pytest.fixture
def one_day(session: Session) -> Session:
    """One trading day as Alpaca really returns it: a fill and three zeroed rows."""
    session.add(a_fill(activity_id=FILL_ID, at=AT))
    session.add(
        a_fill(
            activity_id=FEE_ID,
            order_id=None,
            symbol="USD",
            position_intent=None,
            at=AT - timedelta(minutes=5),
        )
    )
    session.add(
        a_fill(
            activity_id=OPEXP_ID,
            order_id=None,
            side="sell",
            position_intent=None,
            at=AT + timedelta(hours=7),
        )
    )
    session.add(
        a_fill(
            activity_id=JNLC_ID,
            order_id=None,
            symbol="USD",
            position_intent=None,
            at=datetime(2026, 8, 5, 12, 0, tzinfo=timezone.utc),
        )
    )
    session.commit()
    return session


# --------------------------------------------------------------------- #
# ... and the ORM refuses to ask any of it
# --------------------------------------------------------------------- #


def test_min_raises(one_day: Session) -> None:
    with pytest.raises(ActivityIdComparisonError):
        one_day.execute(select(func.min(Fill.activity_id))).scalar_one()


def test_sum_raises(one_day: Session) -> None:
    """SQLite coerces the leading digits to a float and sums them."""
    with pytest.raises(ActivityIdComparisonError):
        one_day.execute(select(func.sum(Fill.activity_id))).scalar_one()


def test_avg_raises(one_day: Session) -> None:
    with pytest.raises(ActivityIdComparisonError):
        one_day.execute(select(func.avg(Fill.activity_id))).scalar_one()


def test_total_raises(one_day: Session) -> None:
    with pytest.raises(ActivityIdComparisonError):
        one_day.execute(select(func.total(Fill.activity_id))).scalar_one()


def test_count_is_still_allowed(one_day: Session) -> None:
    """Counting rows asks nothing about the value."""
    assert one_day.execute(select(func.count(Fill.activity_id))).scalar_one() == 4


def test_legacy_query_order_by_raises(one_day: Session) -> None:
    with pytest.raises(ActivityIdComparisonError):
        one_day.query(Fill).order_by(Fill.activity_id).all()


def test_asc_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id.asc()


def test_desc_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id.desc()


def test_greater_than_or_equal_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id >= FILL_ID


def test_less_than_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id < FILL_ID


def test_less_than_or_equal_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id <= FILL_ID


def test_between_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id.between(JNLC_ID, FILL_ID)


def test_equality_raises_even_though_an_id_has_one_spelling() -> None:
    """Not the ``Money`` reason, and the docstring says which reason it is.

    ``'7'`` and ``'7.0'`` spell one number two ways, which is why ``Money``
    blocks ``==``. An activity id has exactly one spelling, so a point lookup
    would answer correctly. It is blocked anyway: ``==`` and ``>=`` differ by
    one character on the same column, and the guard that permits the first
    teaches that the column is ordinarily comparable. Idempotency does not
    need it — ``uq_fill_activity_id`` is DDL and the match is a Python dict.
    """
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id == FILL_ID


def test_inequality_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id != FILL_ID


def test_in_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id.in_([FILL_ID, FEE_ID])


def test_not_in_raises() -> None:
    with pytest.raises(ActivityIdComparisonError):
        Fill.activity_id.not_in([FILL_ID])


def test_is_null_is_still_allowed() -> None:
    """NULL asks nothing about the value, exactly as for ``Money``."""
    assert Fill.activity_id.is_(None) is not None
    assert (Fill.activity_id == None) is not None  # noqa: E711


def test_the_message_names_the_rule_and_says_what_to_do_instead() -> None:
    """Rule 8: a rejection records the rule and the inputs, never just 'no'."""
    with pytest.raises(ActivityIdComparisonError) as caught:
        Fill.activity_id > FILL_ID
    message = str(caught.value)
    assert "fill.activity_id" in message
    assert "'>'" in message
    assert "since_id" in message
    assert "Fill.at" in message


def test_the_max_message_names_max_and_says_what_to_do_instead(
    one_day: Session,
) -> None:
    with pytest.raises(ActivityIdComparisonError) as caught:
        one_day.execute(select(func.max(Fill.activity_id))).scalar_one()
    message = str(caught.value)
    assert "MAX()" in message
    assert "since_id" in message


def test_the_order_by_message_names_the_column(one_day: Session) -> None:
    with pytest.raises(ActivityIdComparisonError) as caught:
        one_day.execute(select(Fill.activity_id).order_by(Fill.activity_id)).all()
    message = str(caught.value)
    assert "ORDER BY" in message
    assert "fill.activity_id" in message
    assert "Fill.at" in message


# --------------------------------------------------------------------- #
# Ordinary use is untouched — and so is idempotency
# --------------------------------------------------------------------- #


def test_reading_and_writing_activity_id_is_untouched(one_day: Session) -> None:
    """The guard blocks questions about ordering, not ordinary use."""
    rows = one_day.scalars(select(Fill).where(Fill.account == "paper")).all()
    assert {row.activity_id for row in rows} == {
        FILL_ID,
        FEE_ID,
        OPEXP_ID,
        JNLC_ID,
    }
    assert all(type(row.activity_id) is str for row in rows)


# --------------------------------------------------------------------- #
# The DDL is byte-identical, so no migration is owed
# --------------------------------------------------------------------- #


def test_the_create_table_text_is_unchanged(session: Session) -> None:
    sql = session.execute(
        text("SELECT sql FROM sqlite_master WHERE type='table' AND name='fill'")
    ).scalar_one()
    assert "activity_id VARCHAR(128) NOT NULL" in sql
    assert "UNIQUE (activity_id)" in sql
