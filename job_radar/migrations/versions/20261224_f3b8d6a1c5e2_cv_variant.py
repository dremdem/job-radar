"""cv_variant: the CV chosen for a vacancy, and the one an analysis read (#108)

Revision ID: f3b8d6a1c5e2
Revises: e7a2c9d4b6f1
Create Date: 2026-12-24 20:30:00
"""

import collections.abc as cabc

import alembic.op as op
import sqlalchemy as sa

revision: str = "f3b8d6a1c5e2"
down_revision: str | None = "e7a2c9d4b6f1"
branch_labels: str | cabc.Sequence[str] | None = None
depends_on: str | cabc.Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("opportunities") as batch:
        batch.add_column(sa.Column("cv_variant", sa.String(length=128), nullable=True))
    with op.batch_alter_table("claude_analyses") as batch:
        batch.add_column(sa.Column("cv_variant", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("cv_version", sa.String(length=12), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("claude_analyses") as batch:
        batch.drop_column("cv_version")
        batch.drop_column("cv_variant")
    with op.batch_alter_table("opportunities") as batch:
        batch.drop_column("cv_variant")
