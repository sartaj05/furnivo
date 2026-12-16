"""add subscription lifecycle, billing and webhook state

Revision ID: r8f2a7c9d1e3
Revises: q7e1f3a9c5b2
Create Date: 2026-12-16 00:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = 'r8f2a7c9d1e3'
down_revision = 'q7e1f3a9c5b2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('subscriptions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('provider_customer_id', sa.String(length=180), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('provider_subscription_id', sa.String(length=180), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('checkout_session_id', sa.String(length=180), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('checkout_idempotency_key', sa.String(length=180), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('trial_ends_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('cancel_at_period_end', sa.Boolean(), nullable=False, server_default=sa.text('0')))
        batch_op.add_column(sa.Column('canceled_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('failure_reason', sa.String(length=255), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('last_billing_event_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.alter_column('provider_customer_id', server_default=None)
        batch_op.alter_column('provider_subscription_id', server_default=None)
        batch_op.alter_column('checkout_session_id', server_default=None)
        batch_op.alter_column('checkout_idempotency_key', server_default=None)
        batch_op.alter_column('cancel_at_period_end', server_default=None)
        batch_op.alter_column('failure_reason', server_default=None)

    op.create_table(
        'subscription_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tenant_id', sa.Integer(), nullable=True),
        sa.Column('provider', sa.String(length=40), nullable=False),
        sa.Column('event_id', sa.String(length=180), nullable=False),
        sa.Column('event_type', sa.String(length=120), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('error', sa.String(length=255), nullable=False),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'event_id', name='uq_subscription_event_provider_id'),
    )
    with op.batch_alter_table('subscription_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_subscription_events_tenant_id'), ['tenant_id'], unique=False)


def downgrade():
    with op.batch_alter_table('subscription_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_subscription_events_tenant_id'))
    op.drop_table('subscription_events')
    with op.batch_alter_table('subscriptions', schema=None) as batch_op:
        batch_op.drop_column('last_billing_event_at')
        batch_op.drop_column('failure_reason')
        batch_op.drop_column('canceled_at')
        batch_op.drop_column('cancel_at_period_end')
        batch_op.drop_column('trial_ends_at')
        batch_op.drop_column('checkout_idempotency_key')
        batch_op.drop_column('checkout_session_id')
        batch_op.drop_column('provider_subscription_id')
        batch_op.drop_column('provider_customer_id')
