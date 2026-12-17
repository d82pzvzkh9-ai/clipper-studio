"""growth engine v1: schedule, growth features, hook type, manual metrics, decisions

Revision ID: a7c3e9f1b2d4
Revises: d1b703ed3164
Create Date: 2026-12-17 16:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a7c3e9f1b2d4"
down_revision: Union[str, Sequence[str], None] = "d1b703ed3164"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("publications", sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_publications_scheduled_for", "publications", ["scheduled_for"])
    op.add_column("publications", sa.Column("growth", JSON, nullable=False, server_default="{}"))
    op.add_column("moments", sa.Column("hook_type", sa.String(length=40), nullable=True))
    op.add_column("metric_snapshots", sa.Column("source", sa.String(length=20), nullable=False, server_default="api"))
    op.create_table(
        "growth_decisions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("change", JSON, nullable=False),
        sa.Column("evidence", JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("growth_decisions")
    op.drop_column("metric_snapshots", "source")
    op.drop_column("moments", "hook_type")
    op.drop_column("publications", "growth")
    op.drop_index("ix_publications_scheduled_for", table_name="publications")
    op.drop_column("publications", "scheduled_for")
