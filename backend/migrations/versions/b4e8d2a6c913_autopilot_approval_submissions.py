"""autopilot: per-clip approval, Clip Army submission deadline, reminder state

Revision ID: b4e8d2a6c913
Revises: a7c3e9f1b2d4
Create Date: 2026-12-18 09:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b4e8d2a6c913"
down_revision: Union[str, Sequence[str], None] = "a7c3e9f1b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("clips", sa.Column("approval_status", sa.String(length=20), nullable=False, server_default="pending"))
    op.create_index("ix_clips_approval_status", "clips", ["approval_status"])
    op.add_column("clips", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("clips", sa.Column("approval_note", sa.Text(), nullable=True))
    op.add_column("publications", sa.Column("submission_deadline", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_publications_submission_deadline", "publications", ["submission_deadline"])
    op.add_column("publications", sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("publications", sa.Column("alerts", JSON, nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("publications", "alerts")
    op.drop_column("publications", "submitted_at")
    op.drop_index("ix_publications_submission_deadline", table_name="publications")
    op.drop_column("publications", "submission_deadline")
    op.drop_column("clips", "approval_note")
    op.drop_column("clips", "approved_at")
    op.drop_index("ix_clips_approval_status", table_name="clips")
    op.drop_column("clips", "approval_status")
