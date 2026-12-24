"""opportunity_skills: the dictionary entries a description snapshot names (#103)

Revision ID: e7a2c9d4b6f1
Revises: d5f9b2a7e3c1
Create Date: 2026-12-24 16:00:00
"""

import collections.abc as cabc

import alembic.op as op
import sqlalchemy as sa

revision: str = "e7a2c9d4b6f1"
down_revision: str | None = "d5f9b2a7e3c1"
branch_labels: str | cabc.Sequence[str] | None = None
depends_on: str | cabc.Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "opportunity_skills",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("skill", sa.String(length=64), nullable=False),
        sa.Column("requirement", sa.String(length=16), nullable=True),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.ForeignKeyConstraint(["opportunity_id"], ["opportunities.id"]),
        sa.ForeignKeyConstraint(["snapshot_id"], ["job_snapshots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_id", "skill", "source"),
    )
    op.create_index("ix_opportunity_skills_snapshot_id", "opportunity_skills", ["snapshot_id"])
    op.create_index(
        "ix_opportunity_skills_opportunity_id", "opportunity_skills", ["opportunity_id"]
    )
    op.create_index("ix_opportunity_skills_skill", "opportunity_skills", ["skill"])
    with op.batch_alter_table("job_snapshots", schema=None) as batch_op:
        batch_op.add_column(sa.Column("skills_version", sa.String(length=32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("job_snapshots", schema=None) as batch_op:
        batch_op.drop_column("skills_version")
    op.drop_index("ix_opportunity_skills_skill", table_name="opportunity_skills")
    op.drop_index("ix_opportunity_skills_opportunity_id", table_name="opportunity_skills")
    op.drop_index("ix_opportunity_skills_snapshot_id", table_name="opportunity_skills")
    op.drop_table("opportunity_skills")
