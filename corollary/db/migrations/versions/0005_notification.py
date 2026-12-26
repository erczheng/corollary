"""notification, notification_delivery: rule 9's halt alert lands somewhere

Phase 3 decision 14. Rule 9 says a dead-man's-switch halt *fires a critical
notification*, and until this revision that notification was a log line: the
``notification`` table Phase 2's Database section described never landed, and
the bell rendered fixtures. Two tables.

``notification``: one row per notification raised (see
``NotificationRecord`` in ``corollary/db/models.py``).
``notification_delivery``: one row per channel delivery attempt (see
``NotificationDelivery`` in ``corollary/db/models.py``). ``event`` carries no
CHECK; the seeded routes and engine constants are the authority.

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-24

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Copies, not imports, for the reason every earlier revision states: a
# migration is a frozen record of the schema on the day.

_ACCOUNT_MODES = ("paper", "cash")
_NOTIFICATION_CHANNELS = ("bell", "discord")
_NOTIFICATION_SEVERITIES = ("critical", "warning", "info")
_NOTIFICATION_DELIVERY_STATUSES = ("delivered", "failed", "dropped")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def upgrade() -> None:
    op.create_table(
        "notification",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("event", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("account", sa.String(length=8), nullable=True),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            _in_list("severity", _NOTIFICATION_SEVERITIES),
            name="ck_notification_severity",
        ),
        # NULL admitted on purpose: an engine event belongs to no book.
        sa.CheckConstraint(
            f"account IS NULL OR {_in_list('account', _ACCOUNT_MODES)}",
            name="ck_notification_account",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notification_account_at", "notification", ["account", "at"]
    )
    op.create_table(
        "notification_delivery",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("notification_id", sa.String(length=32), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
        sa.Column("detail", sa.String(length=400), nullable=False),
        sa.CheckConstraint(
            _in_list("channel", _NOTIFICATION_CHANNELS),
            name="ck_notification_delivery_channel",
        ),
        sa.CheckConstraint(
            _in_list("status", _NOTIFICATION_DELIVERY_STATUSES),
            name="ck_notification_delivery_status",
        ),
        # No foreign key on notification_id -- see NotificationDelivery in
        # corollary/db/models.py.
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notification_delivery_notification_id",
        "notification_delivery",
        ["notification_id"],
    )


def downgrade() -> None:
    """Drops both tables, and with them every notification and delivery record.

    That is the real cost of going back: the bell empties, and the record of
    which alerts reached Discord and which did not is gone. Nothing else
    reads either table, so nothing downstream breaks -- the engine's
    notifier degrades to logging its own write failures.
    """
    op.drop_index(
        "ix_notification_delivery_notification_id",
        table_name="notification_delivery",
    )
    op.drop_table("notification_delivery")
    op.drop_index("ix_notification_account_at", table_name="notification")
    op.drop_table("notification")
