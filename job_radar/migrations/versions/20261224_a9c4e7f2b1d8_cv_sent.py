"""cv_sent: the CV that went out with an application (#108)

Revision ID: a9c4e7f2b1d8
Revises: f3b8d6a1c5e2
Create Date: 2026-12-24 21:00:00
"""

import collections.abc as cabc

import alembic.op as op
import sqlalchemy as sa

revision: str = "a9c4e7f2b1d8"
down_revision: str | None = "f3b8d6a1c5e2"
branch_labels: str | cabc.Sequence[str] | None = None
depends_on: str | cabc.Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("opportunities") as batch:
        batch.add_column(sa.Column("cv_sent", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("cv_sent_version", sa.String(length=12), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("opportunities") as batch:
        batch.drop_column("cv_sent_version")
        batch.drop_column("cv_sent")
