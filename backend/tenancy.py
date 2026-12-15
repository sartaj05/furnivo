"""Workspace context and database guards for tenant-owned records."""

from contextvars import ContextVar

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session, with_loader_criteria


_current_tenant = ContextVar('furnivo_current_tenant', default=None)
_guards_registered = False


def current_tenant_id():
    return _current_tenant.get()


def set_current_tenant(tenant_id):
    if tenant_id is None:
        clear_current_tenant()
        return None
    _current_tenant.set(int(tenant_id))
    return int(tenant_id)


def clear_current_tenant():
    _current_tenant.set(None)


def require_current_tenant():
    tenant_id = current_tenant_id()
    if not tenant_id:
        raise RuntimeError('An active workspace is required for this operation.')
    return tenant_id


def set_public_tenant(session, slug):
    """Resolve the tenant that owns unauthenticated public submissions."""
    from .models import Tenant

    tenant = session.scalar(select(Tenant).where(Tenant.slug == slug, Tenant.is_active.is_(True)))
    if not tenant:
        raise RuntimeError('The public workspace is not configured.')
    set_current_tenant(tenant.id)
    return tenant


def _tenant_member_ids(tenant_id):
    from .models import TenantMembership

    return select(TenantMembership.user_id).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.status == 'Active',
    )


def _foreign_key_belongs_to_tenant(session, table, column, value, tenant_id):
    """Reject direct foreign-key writes that point at another workspace."""
    if value is None:
        return True
    if table.name == 'users':
        from .models import TenantMembership

        if any(
            membership.user_id == value
            and membership.tenant_id == tenant_id
            and membership.status == 'Active'
            for membership in session.new
            if isinstance(membership, TenantMembership)
        ):
            return True
        return session.connection().execute(
            text('SELECT 1 FROM tenant_memberships WHERE user_id = :user_id AND tenant_id = :tenant_id AND status = :status LIMIT 1'),
            {'user_id': value, 'tenant_id': tenant_id, 'status': 'Active'},
        ).first() is not None
    tenant_column = table.c.get('tenant_id')
    if tenant_column is None:
        return True
    return session.connection().execute(
        select(tenant_column).where(column == value),
    ).scalar_one_or_none() == tenant_id


def _tenant_for_reference(session, table, column, value):
    if value is None:
        return None
    if table.name == 'users':
        row = session.connection().execute(
            text('SELECT tenant_id FROM tenant_memberships WHERE user_id = :user_id AND status = :status ORDER BY tenant_id LIMIT 1'),
            {'user_id': value, 'status': 'Active'},
        ).first()
        return row[0] if row else None
    tenant_column = table.c.get('tenant_id')
    if tenant_column is None:
        return None
    return session.connection().execute(
        select(tenant_column).where(column == value),
    ).scalar_one_or_none()


def register_tenant_guards():
    """Install automatic query filters and tenant assignment once per process."""
    global _guards_registered
    if _guards_registered:
        return
    _guards_registered = True

    @event.listens_for(Session, 'do_orm_execute')
    def _apply_tenant_filters(execute_state):
        tenant_id = current_tenant_id()
        if not tenant_id or not execute_state.is_select or execute_state.is_column_load:
            return
        from .models import TenantScopedMixin, User

        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                TenantScopedMixin,
                lambda cls: cls.tenant_id == tenant_id,
                include_aliases=True,
            ),
            with_loader_criteria(
                User,
                lambda cls: cls.id.in_(_tenant_member_ids(tenant_id)),
                include_aliases=True,
            ),
        )

    @event.listens_for(Session, 'before_flush')
    def _assign_and_validate_tenants(session, flush_context, instances):
        tenant_id = current_tenant_id()
        from .models import TenantScopedMixin

        for item in session.new:
            if not isinstance(item, TenantScopedMixin):
                continue
            if item.tenant_id is None:
                item.tenant_id = tenant_id
                if item.tenant_id is None:
                    for foreign_key in item.__table__.foreign_keys:
                        reference = _tenant_for_reference(
                            session,
                            foreign_key.column.table,
                            foreign_key.column,
                            getattr(item, foreign_key.parent.name, None),
                        )
                        if reference:
                            item.tenant_id = reference
                            break
            if not item.tenant_id:
                raise RuntimeError('Tenant-owned records require an active workspace.')
            if tenant_id and item.tenant_id != tenant_id:
                raise RuntimeError('Tenant-owned records cannot cross workspace boundaries.')

        if not tenant_id:
            return

        for item in list(session.new) + list(session.dirty):
            if not isinstance(item, TenantScopedMixin) or item.tenant_id != tenant_id:
                continue
            for foreign_key in item.__table__.foreign_keys:
                value = getattr(item, foreign_key.parent.name, None)
                target_table = foreign_key.column.table
                if target_table.name in {'tenants', 'tenant_memberships', 'subscriptions'}:
                    continue
                if value is not None and not _foreign_key_belongs_to_tenant(
                    session,
                    target_table,
                    foreign_key.column,
                    value,
                    tenant_id,
                ):
                    raise RuntimeError('A record references data from another workspace.')
