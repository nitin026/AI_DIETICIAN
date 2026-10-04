"""Add users.role to gate cross-patient clinic and observability views.

Revision ID: 0001_add_user_role
Revises:
Create Date: 2026-09-23

Every existing account becomes a patient. Promoting a clinician is a deliberate
UPDATE, so an upgrade can never widen anybody's access by itself.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_add_user_role"
down_revision = "0000_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=32), nullable=False, server_default="patient"),
    )


def downgrade() -> None:
    op.drop_column("users", "role")
