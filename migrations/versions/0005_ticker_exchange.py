# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Listing exchange on `tickers` for the ticker page (FR-1527).

Revision ID: 0005
Revises: 0004

Expand only: one nullable column. Rows are filled by the run's identity step.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tickers", sa.Column("exchange", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tickers", "exchange")
