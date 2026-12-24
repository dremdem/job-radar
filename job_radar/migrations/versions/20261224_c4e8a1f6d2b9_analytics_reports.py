"""analytics_reports: what the analytics sections counted for a finished period (#98)

Revision ID: c4e8a1f6d2b9
Revises: b7d3e2a91c40
Create Date: 2026-12-24 12:00:00
"""

import collections.abc as cabc

import alembic.op as op
import sqlalchemy as sa

revision: str = "c4e8a1f6d2b9"
down_revision: str | None = "b7d3e2a91c40"
branch_labels: str | cabc.Sequence[str] | None = None
depends_on: str | cabc.Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analytics_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("period_start", "period_end", "kind"),
    )
    op.create_index("ix_analytics_reports_period_start", "analytics_reports", ["period_start"])


def downgrade() -> None:
    op.drop_index("ix_analytics_reports_period_start", table_name="analytics_reports")
    op.drop_table("analytics_reports")
