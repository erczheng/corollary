"""analyst_consensus, analyst_consensus_fetch: step 9's sector consensus

**Revises 0022** (step 9 U3's social tables). Spec
``2026-12-20-phase-3-step-9-social-consensus.md``, *Database*, S9, S10 and
unit U8; numbered at merge per Q22's rule, so the number may move when it
lands.

* ``analyst_consensus`` -- primary key ``(symbol, period)``: one month of one
  symbol's Finnhub analyst counts. **Every period a response returns** is
  stored (S10), so an answer that omits a month never overwrites a newer
  one. ``period`` is the first of a month as ``YYYY-MM-DD`` text; the five
  counts are whole numbers of at least 0, all-zero allowed (the roll-up, not
  the table, treats that as no coverage). ``fetched_at`` is the fetch that
  last wrote the row.
* ``analyst_consensus_fetch`` -- primary key ``symbol``: the last
  **successful** fetch, its ``outcome`` (``ok`` or ``no_coverage``) and how
  many ``periods`` it carried, which is 0 exactly for ``no_coverage``. A
  failure never writes here (Q12), so a failed symbol stays due.

Downgrade drops both. The periods can be fetched again, but Finnhub returns
only recent months, so older stored ones would be lost.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Copies, not imports, for the reason every earlier revision states: a
# migration is a frozen record of the schema on the day.
# tests/db/test_analyst_consensus_tables.py runs every CHECK against both
# this and ``create_all()``, so drift fails a test.
def _non_negative_count(column: str) -> str:
    return f"typeof({column}) = 'integer' AND {column} >= 0"


_COUNTS = ("strong_buy", "buy", "hold", "sell", "strong_sell")


def upgrade() -> None:
    op.create_table(
        "analyst_consensus",
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in _COUNTS),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "date(period, 'start of month') IS period", name="ck_analyst_consensus_period"
        ),
        *(
            sa.CheckConstraint(_non_negative_count(name), name=f"ck_analyst_consensus_{name}")
            for name in _COUNTS
        ),
        sa.PrimaryKeyConstraint("symbol", "period"),
    )
    op.create_table(
        "analyst_consensus_fetch",
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("periods", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('ok', 'no_coverage')", name="ck_analyst_consensus_fetch_outcome"
        ),
        sa.CheckConstraint(
            _non_negative_count("periods"), name="ck_analyst_consensus_fetch_periods"
        ),
        sa.CheckConstraint(
            "(outcome = 'no_coverage') = (periods = 0)",
            name="ck_analyst_consensus_fetch_coverage",
        ),
        sa.PrimaryKeyConstraint("symbol"),
    )


def downgrade() -> None:
    op.drop_table("analyst_consensus_fetch")
    op.drop_table("analyst_consensus")
