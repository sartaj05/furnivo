"""add workspace ownership to business records

Revision ID: n5c7e9a1b3d2
Revises: m4b0c3d5e7f9
Create Date: 2026-12-15 00:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = 'n5c7e9a1b3d2'
down_revision = 'm4b0c3d5e7f9'
branch_labels = None
depends_on = None


TENANT_TABLES = (
    'staff_invitations',
    'products',
    'product_variants',
    'quotes',
    'quote_items',
    'furniture_configurations',
    'quote_client_access',
    'quote_revisions',
    'orders',
    'project_updates',
    'inventory_items',
    'notifications',
    'notification_deliveries',
    'invoices',
    'payments',
    'suppliers',
    'purchase_orders',
    'purchase_order_items',
    'audit_logs',
    'payment_intents',
    'payment_reconciliations',
    'e_invoices',
    'payment_operations',
    'background_jobs',
    'contracts',
    'contract_signatures',
    'project_support_tickets',
    'delivery_schedules',
    'branches',
    'user_branches',
    'warehouses',
    'warehouse_stock',
    'stock_movements',
    'return_requests',
    'credit_notes',
    'quote_presets',
    'customer_pricing',
    'production_jobs',
    'bom_items',
    'production_tasks',
    'quality_inspections',
    'production_handoffs',
    'customers',
    'leads',
    'lead_notes',
    'lead_tasks',
    'media_assets',
    'field_visits',
    'integration_connections',
    'sync_runs',
    'warranties',
    'service_tickets',
    'departments',
    'user_departments',
    'access_permissions',
    'project_ownerships',
    'approval_requests',
)


def _ensure_default_tenant(bind):
    tenant_id = bind.execute(
        sa.text("SELECT id FROM tenants WHERE slug = 'furnivo-demo' LIMIT 1")
    ).scalar()
    if tenant_id:
        return tenant_id
    bind.execute(
        sa.text(
            "INSERT INTO tenants (created_at, updated_at, name, slug, plan, status, branding_json, is_active) "
            "VALUES (CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'Furnivo Demo Workspace', 'furnivo-demo', 'Starter', 'Trial', '{}', 1)"
        )
    )
    return bind.execute(
        sa.text("SELECT id FROM tenants WHERE slug = 'furnivo-demo' LIMIT 1")
    ).scalar_one()


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if 'tenants' not in tables:
        return

    tenant_id = _ensure_default_tenant(bind)

    for table in TENANT_TABLES:
        if table not in tables:
            continue
        columns = {column['name'] for column in sa.inspect(bind).get_columns(table)}
        if 'tenant_id' not in columns:
            with op.batch_alter_table(table, schema=None) as batch_op:
                batch_op.add_column(sa.Column('tenant_id', sa.Integer(), nullable=True))
                batch_op.create_index(f'ix_{table}_tenant_id', ['tenant_id'], unique=False)
                batch_op.create_foreign_key(f'fk_{table}_tenant_id', 'tenants', ['tenant_id'], ['id'], ondelete='CASCADE')
        bind.execute(
            sa.text(f'UPDATE {table} SET tenant_id = :tenant_id WHERE tenant_id IS NULL'),
            {'tenant_id': tenant_id},
        )
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column('tenant_id', existing_type=sa.Integer(), nullable=False)

    bind.execute(
        sa.text('UPDATE users SET active_tenant_id = :tenant_id WHERE active_tenant_id IS NULL'),
        {'tenant_id': tenant_id},
    )
    bind.execute(
        sa.text(
            "INSERT INTO tenant_memberships (created_at, updated_at, tenant_id, user_id, role, status) "
            "SELECT CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :tenant_id, u.id, "
            "CASE WHEN u.role = 'admin' THEN 'Owner' ELSE 'Member' END, 'Active' "
            "FROM users u WHERE NOT EXISTS ("
            "SELECT 1 FROM tenant_memberships tm WHERE tm.tenant_id = :tenant_id AND tm.user_id = u.id"
            ")"
        ),
        {'tenant_id': tenant_id},
    )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table in reversed(TENANT_TABLES):
        if table not in tables:
            continue
        columns = {column['name'] for column in sa.inspect(bind).get_columns(table)}
        if 'tenant_id' not in columns:
            continue
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(f'fk_{table}_tenant_id', type_='foreignkey')
            batch_op.drop_index(f'ix_{table}_tenant_id')
            batch_op.drop_column('tenant_id')
