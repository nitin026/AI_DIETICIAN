"""users: verified phone for reminders (Phase 5.9)

Revision ID: 0004_phone
Revises: 0003_sessions
Create Date: 2026-10-04 19:10:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0004_phone'
down_revision: Union[str, None] = '0003_sessions'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('phone', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('phone_verified_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('phone_pending', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('phone_otp_hash', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('phone_otp_expires_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('phone_otp_attempts', sa.Integer(), server_default='0', nullable=False))
        batch_op.create_unique_constraint('uq_users_phone', ['phone'])


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_constraint('uq_users_phone', type_='unique')
        batch_op.drop_column('phone_otp_attempts')
        batch_op.drop_column('phone_otp_expires_at')
        batch_op.drop_column('phone_otp_hash')
        batch_op.drop_column('phone_pending')
        batch_op.drop_column('phone_verified_at')
        batch_op.drop_column('phone')
