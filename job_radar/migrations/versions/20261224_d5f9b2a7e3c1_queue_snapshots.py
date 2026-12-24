"""queue_snapshots: how many vacancies were in each state on one day (#102)

Revision ID: d5f9b2a7e3c1
Revises: c4e8a1f6d2b9
Create Date: 2026-12-24 15:00:00
"""

import collections.abc as cabc

import alembic.op as op
import sqlalchemy as sa

revision: str = "d5f9b2a7e3c1"
down_revision: str | None = "c4e8a1f6d2b9"
branch_labels: str | cabc.Sequence[str] | None = None
depends_on: str | cabc.Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "queue_snapshots",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("day"),
    )


def downgrade() -> None:
    op.drop_table("queue_snapshots")
