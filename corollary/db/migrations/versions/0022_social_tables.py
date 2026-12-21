"""social_bucket, social_cursor, social_coverage: step 9's social counting

**Revises 0021** (step 8's ``composite_component_value``). Spec
``2026-12-20-phase-3-step-9-social-consensus.md``, *Database* and unit U3;
numbered at merge per Q22's rule, so the number may move when it lands.

* ``social_bucket`` -- primary key ``(ticker, bucket_start)``: one symbol's
  raw StockTwits counts for one 30-minute UTC bucket (S3). ``mentions`` is a
  whole number of at least 1 (an empty bucket has no row), ``bullish`` and
  ``bearish`` whole numbers of at least 0 that together never exceed it.
  ``first_id`` is the smallest message id counted in the bucket, above 0;
  S4's anchor is its minimum across symbols. The 30-minute grid is enforced
  by ``corollary.data.news.social_store``, not here: a CHECK over SQLite's
  datetime text would be a second, weaker copy of the rule.
* ``social_cursor`` -- primary key ``ticker``: the walk's ``last_id`` (above
  0, never lowered by the store), the last answer's ``more``,
  ``last_polled_at``, the ``no_progress`` count (at least 0, default 0) and
  the nullable ``stalled_since`` (S2, S5).
* ``social_coverage`` -- surrogate ``id``, ``ticker`` indexed, and
  ``start_at <= end_at``. The newest interval per ticker is the open one
  (S6).

Downgrade drops all three. The counts are accumulated forward from a live
stream and cannot be re-fetched past the vendor's paging, so dropping them
loses that history.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Copies, not imports, for the reason every earlier revision states: a
# migration is a frozen record of the schema on the day.
# tests/db/test_social_tables.py runs every CHECK against both this and
# ``create_all()``, so drift fails a test.
def _positive_count(column: str) -> str:
    return f"typeof({column}) = 'integer' AND {column} > 0"


def _non_negative_count(column: str) -> str:
    return f"typeof({column}) = 'integer' AND {column} >= 0"


def upgrade() -> None:
    op.create_table(
        "social_bucket",
        sa.Column("ticker", sa.String(length=16), nullable=False),
        sa.Column("bucket_start", sa.DateTime(), nullable=False),
        sa.Column("mentions", sa.Integer(), nullable=False),
        sa.Column("bullish", sa.Integer(), nullable=False),
        sa.Column("bearish", sa.Integer(), nullable=False),
        sa.Column("first_id", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(_positive_count("mentions"), name="ck_social_bucket_mentions"),
        sa.CheckConstraint(_non_negative_count("bullish"), name="ck_social_bucket_bullish"),
        sa.CheckConstraint(_non_negative_count("bearish"), name="ck_social_bucket_bearish"),
        sa.CheckConstraint("bullish + bearish <= mentions", name="ck_social_bucket_labelled"),
        sa.CheckConstraint(_positive_count("first_id"), name="ck_social_bucket_first_id"),
        sa.PrimaryKeyConstraint("ticker", "bucket_start"),
    )
    op.create_table(
        "social_cursor",
        sa.Column("ticker", sa.String(length=16), nullable=False),
        sa.Column("last_id", sa.BigInteger(), nullable=False),
        sa.Column("more", sa.Boolean(), nullable=False),
        sa.Column("last_polled_at", sa.DateTime(), nullable=False),
        sa.Column("no_progress", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("stalled_since", sa.DateTime(), nullable=True),
        sa.CheckConstraint(_positive_count("last_id"), name="ck_social_cursor_last_id"),
        sa.CheckConstraint(_non_negative_count("no_progress"), name="ck_social_cursor_no_progress"),
        sa.PrimaryKeyConstraint("ticker"),
    )
    op.create_table(
        "social_coverage",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ticker", sa.String(length=16), nullable=False),
        sa.Column("start_at", sa.DateTime(), nullable=False),
        sa.Column("end_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("start_at <= end_at", name="ck_social_coverage_order"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_social_coverage_ticker", "social_coverage", ["ticker"])


def downgrade() -> None:
    op.drop_index("ix_social_coverage_ticker", table_name="social_coverage")
    op.drop_table("social_coverage")
    op.drop_table("social_cursor")
    op.drop_table("social_bucket")
