"""add persistent authentication security fields

Revision ID: p6d8f0a2c4e1
Revises: n5c7e9a1b3d2
Create Date: 2026-12-15 00:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = 'p6d8f0a2c4e1'
down_revision = 'n5c7e9a1b3d2'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    users_columns = {column['name'] for column in sa.inspect(bind).get_columns('users')}
    with op.batch_alter_table('users', schema=None) as batch_op:
        if 'email_verified_at' not in users_columns:
            batch_op.add_column(sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))
        if 'email_verification_token_hash' not in users_columns:
            batch_op.add_column(sa.Column('email_verification_token_hash', sa.String(length=128), nullable=True))
            batch_op.create_index('ix_users_email_verification_token_hash', ['email_verification_token_hash'], unique=True)
        if 'email_verification_expires_at' not in users_columns:
            batch_op.add_column(sa.Column('email_verification_expires_at', sa.DateTime(timezone=True), nullable=True))

    bind.execute(sa.text('UPDATE users SET email_verified_at = CURRENT_TIMESTAMP WHERE email_verified_at IS NULL'))

    if 'login_attempts' not in sa.inspect(bind).get_table_names():
        op.create_table(
            'login_attempts',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('key', sa.String(length=320), nullable=False),
            sa.Column('failed_attempts', sa.Integer(), nullable=False),
            sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('key'),
        )
        op.create_index('ix_login_attempts_key', 'login_attempts', ['key'], unique=True)


def downgrade():
    bind = op.get_bind()
    if 'login_attempts' in sa.inspect(bind).get_table_names():
        op.drop_index('ix_login_attempts_key', table_name='login_attempts')
        op.drop_table('login_attempts')
    columns = {column['name'] for column in sa.inspect(bind).get_columns('users')}
    with op.batch_alter_table('users', schema=None) as batch_op:
        if 'email_verification_expires_at' in columns:
            batch_op.drop_column('email_verification_expires_at')
        if 'email_verification_token_hash' in columns:
            batch_op.drop_index('ix_users_email_verification_token_hash')
            batch_op.drop_column('email_verification_token_hash')
        if 'email_verified_at' in columns:
            batch_op.drop_column('email_verified_at')
