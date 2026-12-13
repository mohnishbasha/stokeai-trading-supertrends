# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Advisory model reviews: append-only `model_reviews` (ADR-138, FR-1529 to FR-1532).

Revision ID: 0006
Revises: 0005

Expand only: one new table, no change to an existing one. It reuses the
`supertrends_reject_mutation()` trigger function from 0002, so it is append-only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = ("pick", "run", "scoring")
STATUSES = ("accepted", "rejected", "error", "skipped")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.create_table(
        "model_reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=True),
        sa.Column("recommendation_id", sa.Text(), nullable=True),
        sa.Column("symbol", sa.Text(), nullable=True),
        sa.Column("trade_date", sa.Date(), nullable=True),
        sa.Column("config_hash", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column(
            "body",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "rejection_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("tokens_in", sa.Integer(), nullable=True),
        sa.Column("tokens_out", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(_in("kind", KINDS), name=op.f("ck_model_reviews_kind")),
        sa.CheckConstraint(_in("status", STATUSES), name=op.f("ck_model_reviews_status")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_model_reviews_run_id_runs")),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["recommendations.id"],
            name=op.f("fk_model_reviews_recommendation_id_recommendations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_reviews")),
    )
    op.create_index("ix_model_reviews_kind_run", "model_reviews", ["kind", "run_id"])
    op.create_index("ix_model_reviews_symbol", "model_reviews", ["symbol"])
    op.execute(
        "CREATE TRIGGER trg_model_reviews_append_only BEFORE UPDATE OR DELETE ON model_reviews "
        "FOR EACH ROW EXECUTE FUNCTION supertrends_reject_mutation()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_model_reviews_append_only ON model_reviews")
    op.drop_index("ix_model_reviews_symbol", table_name="model_reviews")
    op.drop_index("ix_model_reviews_kind_run", table_name="model_reviews")
    op.drop_table("model_reviews")
