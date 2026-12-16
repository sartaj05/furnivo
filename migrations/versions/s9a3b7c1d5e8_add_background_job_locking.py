"""add durable background job locking and retry state

Revision ID: s9a3b7c1d5e8
Revises: r8f2a7c9d1e3
Create Date: 2026-12-16 00:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = 's9a3b7c1d5e8'
down_revision = 'r8f2a7c9d1e3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('background_jobs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='0'))
        batch_op.add_column(sa.Column('max_attempts', sa.Integer(), nullable=False, server_default='3'))
        batch_op.add_column(sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('locked_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('locked_by', sa.String(length=120), nullable=False, server_default=''))
        batch_op.create_index('ix_background_jobs_next_run_at', ['next_run_at'], unique=False)
        batch_op.alter_column('attempt_count', server_default=None)
        batch_op.alter_column('max_attempts', server_default=None)
        batch_op.alter_column('locked_by', server_default=None)


def downgrade():
    with op.batch_alter_table('background_jobs', schema=None) as batch_op:
        batch_op.drop_index('ix_background_jobs_next_run_at')
        batch_op.drop_column('locked_by')
        batch_op.drop_column('locked_at')
        batch_op.drop_column('next_run_at')
        batch_op.drop_column('max_attempts')
        batch_op.drop_column('attempt_count')
