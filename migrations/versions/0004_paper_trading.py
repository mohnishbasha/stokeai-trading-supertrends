# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Opt-in Alpaca paper trading: `paper_orders` and append-only `paper_order_events` (ADR-136).

Revision ID: 0004
Revises: 0003

Expand only: two new tables, no change to an existing one. `paper_order_events` reuses the
`supertrends_reject_mutation()` trigger function from 0002, so it is append-only like the pick
history.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY_TABLES = ("paper_order_events",)
STATUSES = (
    "skipped",
    "pending",
    "submitted",
    "filled",
    "closing",
    "closed",
    "canceled",
    "rejected",
    "error",
)
EXIT_REASONS = ("invalidated", "stop", "sell_signal", "time", "manual")
EVENT_KINDS = (
    "intent",
    "skipped",
    "submitted",
    "status",
    "fill",
    "stop_submitted",
    "exit_submitted",
    "closed",
    "error",
    "sync",
    "equity",
    "breaker_tripped",
    "breaker_reset",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ts(name: str, *, nullable: bool = True) -> sa.Column[sa.DateTime]:
    if nullable:
        return sa.Column(name, sa.DateTime(timezone=True), nullable=True)
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "paper_orders",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("recommendation_id", sa.Text(), nullable=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("side", sa.Text(), nullable=False),
        sa.Column("notional_usd", sa.Float(), nullable=False),
        sa.Column("shares", sa.Integer(), server_default="0", nullable=False),
        sa.Column("reference_price", sa.Float(), nullable=True),
        sa.Column("limit_price", sa.Float(), nullable=True),
        sa.Column("invalidation_level", sa.Float(), nullable=True),
        sa.Column("atr", sa.Float(), nullable=True),
        sa.Column("client_order_id", sa.Text(), nullable=False),
        sa.Column("alpaca_order_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("alpaca_status", sa.Text(), nullable=True),
        sa.Column("skip_reason", sa.Text(), nullable=True),
        _ts("submitted_at"),
        _ts("filled_at"),
        sa.Column("filled_shares", sa.Float(), nullable=True),
        sa.Column("filled_avg_price", sa.Float(), nullable=True),
        sa.Column("stop_price", sa.Float(), nullable=True),
        sa.Column("stop_alpaca_id", sa.Text(), nullable=True),
        sa.Column("exit_due_date", sa.Date(), nullable=True),
        sa.Column("exit_reason", sa.Text(), nullable=True),
        sa.Column("exit_alpaca_id", sa.Text(), nullable=True),
        _ts("exit_at"),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("realized_pl", sa.Float(), nullable=True),
        sa.Column("last_price", sa.Float(), nullable=True),
        sa.Column("unrealized_pl", sa.Float(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.CheckConstraint(_in("side", ("buy", "sell")), name=op.f("ck_paper_orders_side")),
        sa.CheckConstraint(_in("status", STATUSES), name=op.f("ck_paper_orders_status")),
        sa.CheckConstraint(
            f"exit_reason IS NULL OR {_in('exit_reason', EXIT_REASONS)}",
            name=op.f("ck_paper_orders_exit_reason"),
        ),
        sa.CheckConstraint("notional_usd > 0", name=op.f("ck_paper_orders_notional_positive")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_paper_orders_run_id_runs")),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["recommendations.id"],
            name=op.f("fk_paper_orders_recommendation_id_recommendations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_orders")),
        sa.UniqueConstraint("client_order_id", name=op.f("uq_paper_orders_client_order_id")),
        sa.UniqueConstraint(
            "trade_date", "symbol", "side", name=op.f("uq_paper_orders_date_symbol_side")
        ),
    )
    op.create_index("ix_paper_orders_trade_date", "paper_orders", ["trade_date"])
    op.create_index("ix_paper_orders_status", "paper_orders", ["status"])
    op.create_table(
        "paper_order_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("paper_order_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        _ts("at", nullable=False),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.CheckConstraint(_in("kind", EVENT_KINDS), name=op.f("ck_paper_order_events_kind")),
        sa.ForeignKeyConstraint(
            ["paper_order_id"],
            ["paper_orders.id"],
            name=op.f("fk_paper_order_events_paper_order_id_paper_orders"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_order_events")),
    )
    op.create_index(
        "ix_paper_order_events_order_at", "paper_order_events", ["paper_order_id", "at"]
    )
    op.create_index("ix_paper_order_events_kind_at", "paper_order_events", ["kind", "at"])
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION supertrends_reject_mutation()"
        )


def downgrade() -> None:
    for table in reversed(APPEND_ONLY_TABLES):
        op.execute(f"DROP TRIGGER trg_{table}_append_only ON {table}")
    op.drop_index("ix_paper_order_events_kind_at", table_name="paper_order_events")
    op.drop_index("ix_paper_order_events_order_at", table_name="paper_order_events")
    op.drop_table("paper_order_events")
    op.drop_index("ix_paper_orders_status", table_name="paper_orders")
    op.drop_index("ix_paper_orders_trade_date", table_name="paper_orders")
    op.drop_table("paper_orders")
