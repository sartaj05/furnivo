"""add live payment webhook state and provider payment ids

Revision ID: q7e1f3a9c5b2
Revises: p6d8f0a2c4e1
Create Date: 2026-12-15 00:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = 'q7e1f3a9c5b2'
down_revision = 'p6d8f0a2c4e1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('payment_intents', schema=None) as batch_op:
        batch_op.add_column(sa.Column('provider_payment_id', sa.String(length=180), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('failure_code', sa.String(length=80), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('failure_message', sa.String(length=255), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('last_webhook_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.alter_column('provider_payment_id', server_default=None)
        batch_op.alter_column('failure_code', server_default=None)
        batch_op.alter_column('failure_message', server_default=None)

    with op.batch_alter_table('payment_reconciliations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('provider_payment_id', sa.String(length=180), nullable=False, server_default=''))
        batch_op.alter_column('provider_payment_id', server_default=None)

    op.create_table(
        'payment_webhook_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tenant_id', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=40), nullable=False),
        sa.Column('event_id', sa.String(length=180), nullable=False),
        sa.Column('event_type', sa.String(length=120), nullable=False),
        sa.Column('external_id', sa.String(length=180), nullable=False),
        sa.Column('payload_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('error', sa.String(length=255), nullable=False),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'event_id', name='uq_payment_webhook_provider_event'),
    )
    with op.batch_alter_table('payment_webhook_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_payment_webhook_events_tenant_id'), ['tenant_id'], unique=False)


def downgrade():
    with op.batch_alter_table('payment_webhook_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_payment_webhook_events_tenant_id'))
    op.drop_table('payment_webhook_events')

    with op.batch_alter_table('payment_reconciliations', schema=None) as batch_op:
        batch_op.drop_column('provider_payment_id')

    with op.batch_alter_table('payment_intents', schema=None) as batch_op:
        batch_op.drop_column('last_webhook_at')
        batch_op.drop_column('failure_message')
        batch_op.drop_column('failure_code')
        batch_op.drop_column('provider_payment_id')
