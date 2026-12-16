import re
import json
import hashlib
import os
from datetime import date
from flask import Blueprint, jsonify, request
from sqlalchemy import or_
from ..extensions import db
from ..models import Subscription, SubscriptionEvent, Tenant, TenantMembership, utcnow
from ..services.payments import verify_webhook_signature
from ..services.subscriptions import ACTIVE_STATUSES, PLAN_CATALOG, BLOCKED_STATUSES, cancel_provider_subscription, check_subscription_limit, create_subscription_checkout, ensure_subscription, normalize_subscription_webhook, plan_details, subscription_snapshot
from ..services.audit import record_audit
from ..tenancy import set_current_tenant
from ..utils import current_user, roles_required

tenants_bp = Blueprint('tenants', __name__)
def _membership(tenant_id):
    return db.session.scalar(db.select(TenantMembership).where(TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == current_user().id, TenantMembership.status == 'Active'))


def _tenant_view(tenant):
    item = tenant.to_dict(); plan = PLAN_CATALOG.get(tenant.plan, PLAN_CATALOG['Starter']); item['plan_limits'] = plan['limits']; item['seat_limit'] = plan['seats']; return item


@tenants_bp.get('')
@roles_required('admin', 'sales', 'designer', 'client')
def list_tenants():
    memberships = db.session.scalars(db.select(TenantMembership).where(TenantMembership.user_id == current_user().id, TenantMembership.status == 'Active').order_by(TenantMembership.id)).all()
    return jsonify({'memberships': [{'tenant': _tenant_view(item.tenant), 'role': item.role, 'status': item.status, 'subscription': subscription_snapshot(item.tenant) if item.tenant else None} for item in memberships], 'active_tenant_id': current_user().active_tenant_id, 'plans': PLAN_CATALOG, 'mode': 'api'})


@tenants_bp.get('/plans')
def plans():
    return jsonify({'plans': PLAN_CATALOG, 'mode': 'api'})


@tenants_bp.post('')
@roles_required('admin')
def create_tenant():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get('name', '')).strip()
    slug = re.sub(r'[^a-z0-9]+', '-', str(payload.get('slug') or name).lower()).strip('-')
    if not name or not slug:
        return jsonify({'message': 'Workspace name is required.'}), 400
    if db.session.scalar(db.select(Tenant).where(Tenant.slug == slug)):
        return jsonify({'message': 'Workspace slug already exists.'}), 409
    tenant = Tenant(name=name, slug=slug, plan='Starter', status='Trial', branding_json='{}')
    db.session.add(tenant); db.session.flush()
    db.session.add(TenantMembership(tenant_id=tenant.id, user_id=current_user().id, role='Owner', status='Active'))
    subscription = ensure_subscription(tenant); current_user().active_tenant_id = tenant.id
    record_audit(current_user().id, 'Tenant workspace created', 'tenant', tenant.id, tenant.slug)
    db.session.commit()
    return jsonify({'tenant': _tenant_view(tenant), 'subscription': subscription.to_dict(), 'mode': 'api'}), 201


@tenants_bp.post('/<int:tenant_id>/switch')
@roles_required('admin', 'sales', 'designer', 'client')
def switch_tenant(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    current_user().active_tenant_id = tenant.id
    record_audit(current_user().id, 'Tenant workspace switched', 'tenant', tenant.id, tenant.slug)
    db.session.commit()
    return jsonify({'tenant': _tenant_view(tenant), 'active_tenant_id': tenant.id, 'mode': 'api'})


@tenants_bp.patch('/<int:tenant_id>/subscription')
@roles_required('admin')
def update_subscription(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    payload = request.get_json(silent=True) or {}; subscription = ensure_subscription(tenant)
    plan = str(payload.get('plan', subscription.plan or 'Starter')).strip()
    if plan not in PLAN_CATALOG: return jsonify({'message': 'Choose a valid subscription plan.'}), 400
    try:
        seats = max(int(payload.get('seats', subscription.seats or PLAN_CATALOG[plan]['seats'])), 1)
    except (TypeError, ValueError):
        return jsonify({'message': 'Seat count must be a whole number.'}), 400
    active_members = subscription_snapshot(tenant)['usage']['users']
    if seats < active_members:
        return jsonify({'message': f'The workspace already has {active_members} active members.', 'code': 'active_members_exceed_seats'}), 400
    if seats > PLAN_CATALOG[plan]['seats']: return jsonify({'message': f'{plan} supports up to {PLAN_CATALOG[plan]["seats"]} seats.'}), 400
    status = str(payload.get('status', subscription.status or 'trialing')).strip().lower()
    if status not in {'trialing', 'active', 'past_due', 'canceled', 'cancelled', 'unpaid', 'checkout_pending'}:
        return jsonify({'message': 'Invalid subscription status.'}), 400
    subscription.plan = plan
    subscription.seats = seats
    subscription.monthly_amount = PLAN_CATALOG[plan]['monthly_amount']
    subscription.status = status
    if status in {'canceled', 'cancelled'}:
        subscription.canceled_at = utcnow()
    elif status in {'active', 'trialing'}:
        subscription.canceled_at = None
        subscription.cancel_at_period_end = False
    tenant.plan = subscription.plan; tenant.status = 'Active' if status in ACTIVE_STATUSES else 'Canceled' if status in BLOCKED_STATUSES else 'Trial'
    record_audit(current_user().id, 'Tenant subscription updated', 'subscription', tenant.id, subscription.plan)
    db.session.commit()
    return jsonify({'tenant': _tenant_view(tenant), 'subscription': subscription_snapshot(tenant), 'mode': 'api'})


@tenants_bp.patch('/<int:tenant_id>/branding')
@roles_required('admin')
def update_branding(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    payload = request.get_json(silent=True) or {}
    branding = {key: str(payload.get(key, '')).strip() for key in ('logo_url', 'primary_color', 'accent_color', 'support_email') if key in payload}
    tenant.branding_json = json.dumps(branding); db.session.commit(); record_audit(current_user().id, 'Tenant branding updated', 'tenant', tenant.id, tenant.slug); db.session.commit()
    return jsonify({'tenant': _tenant_view(tenant), 'mode': 'api'})


@tenants_bp.post('/<int:tenant_id>/subscription/checkout')
@roles_required('admin')
def subscription_checkout(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    plan = str((request.get_json(silent=True) or {}).get('plan', tenant.plan)).strip()
    if plan not in PLAN_CATALOG: return jsonify({'message': 'Choose a valid subscription plan.'}), 400
    subscription = ensure_subscription(tenant)
    idempotency_key = request.headers.get('Idempotency-Key') or str((request.get_json(silent=True) or {}).get('idempotency_key') or f'subscription-{tenant.id}-{plan}')
    if subscription.checkout_idempotency_key == idempotency_key and subscription.checkout_session_id:
        return jsonify({'plan': plan, 'amount': PLAN_CATALOG[plan]['monthly_amount'], 'provider': subscription.provider, 'status': subscription.status, 'checkout_url': subscription.external_id, 'subscription': subscription_snapshot(tenant), 'mode': 'api', 'idempotent': True})
    try:
        result = create_subscription_checkout(tenant, plan, idempotency_key=idempotency_key)
    except RuntimeError as exc:
        return jsonify({'message': str(exc)}), 502
    if result.get('provider') == 'stripe':
        subscription.provider = 'stripe'
        subscription.plan = plan
        subscription.monthly_amount = PLAN_CATALOG[plan]['monthly_amount']
        subscription.status = 'checkout_pending'
        subscription.external_id = result.get('checkout_url', '')
        subscription.checkout_session_id = result.get('external_id', '')
        subscription.checkout_idempotency_key = idempotency_key
        tenant.plan = plan
        db.session.commit()
    return jsonify({'plan': plan, 'amount': PLAN_CATALOG[plan]['monthly_amount'], 'provider': result.get('provider'), 'status': result.get('status'), 'checkout_url': result.get('checkout_url'), 'subscription': subscription_snapshot(tenant), 'mode': 'api'})


@tenants_bp.get('/<int:tenant_id>/subscription')
@roles_required('admin', 'sales', 'designer', 'client')
def subscription_status(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    return jsonify({'subscription': subscription_snapshot(tenant), 'mode': 'api'})


@tenants_bp.post('/<int:tenant_id>/subscription/cancel')
@roles_required('admin')
def cancel_subscription(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    subscription = ensure_subscription(tenant)
    try:
        cancel_provider_subscription(subscription)
    except RuntimeError as exc:
        return jsonify({'message': str(exc)}), 502
    subscription.cancel_at_period_end = True
    if not subscription.current_period_end:
        subscription.current_period_end = date.today()
    db.session.commit()
    record_audit(current_user().id, 'Subscription cancellation scheduled', 'subscription', tenant.id, subscription.plan)
    db.session.commit()
    return jsonify({'subscription': subscription_snapshot(tenant), 'mode': 'api'})


@tenants_bp.post('/<int:tenant_id>/subscription/resume')
@roles_required('admin')
def resume_subscription(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    if not _membership(tenant.id): return jsonify({'message': 'You do not have access to this workspace.'}), 403
    subscription = ensure_subscription(tenant)
    subscription.cancel_at_period_end = False
    subscription.canceled_at = None
    if subscription.status in {'canceled', 'cancelled'}:
        subscription.status = 'active'
    db.session.commit()
    record_audit(current_user().id, 'Subscription cancellation resumed', 'subscription', tenant.id, subscription.plan)
    db.session.commit()
    return jsonify({'subscription': subscription_snapshot(tenant), 'mode': 'api'})


@tenants_bp.post('/subscription/webhook/<provider>')
def subscription_webhook(provider):
    raw_body = request.get_data(cache=True)
    if not verify_webhook_signature(provider, raw_body, request.headers):
        return jsonify({'message': 'Invalid subscription webhook signature.'}), 401
    payload = request.get_json(silent=True) or {}
    event = normalize_subscription_webhook(payload)
    event_id = event.get('event_id') or hashlib.sha256(raw_body).hexdigest()
    existing = db.session.scalar(db.select(SubscriptionEvent).where(SubscriptionEvent.provider == provider.lower(), SubscriptionEvent.event_id == event_id))
    if existing and existing.status == 'processed':
        return jsonify({'event': existing.to_dict(), 'mode': 'api', 'idempotent': True})
    filters = []
    if event.get('provider_subscription_id'): filters.append(Subscription.provider_subscription_id == event['provider_subscription_id'])
    if event.get('checkout_session_id'): filters.append(Subscription.checkout_session_id == event['checkout_session_id'])
    if event.get('provider_customer_id'): filters.append(Subscription.provider_customer_id == event['provider_customer_id'])
    if event.get('tenant_id'):
        try: filters.append(Subscription.tenant_id == int(event['tenant_id']))
        except (TypeError, ValueError): pass
    subscription = db.session.scalar(db.select(Subscription).where(or_(*filters)).order_by(Subscription.id.desc())) if filters else None
    if not subscription:
        return jsonify({'message': 'Subscription record not found.'}), 404
    set_current_tenant(subscription.tenant_id)
    tenant = db.session.get(Tenant, subscription.tenant_id)
    if existing:
        existing.status = 'processing'; existing.error = ''; existing.event_type = event['event_type']; existing.tenant_id = subscription.tenant_id
        db.session.commit(); subscription_event = existing
    else:
        subscription_event = SubscriptionEvent(tenant_id=subscription.tenant_id, provider=provider.lower(), event_id=event_id, event_type=event['event_type'], status='processing')
        db.session.add(subscription_event); db.session.commit()
    try:
        subscription.provider = provider.lower()
        subscription.provider_customer_id = event.get('provider_customer_id') or subscription.provider_customer_id
        subscription.provider_subscription_id = event.get('provider_subscription_id') or subscription.provider_subscription_id
        subscription.checkout_session_id = event.get('checkout_session_id') or subscription.checkout_session_id
        if event.get('plan') in PLAN_CATALOG:
            subscription.plan = event['plan']; subscription.monthly_amount = PLAN_CATALOG[event['plan']]['monthly_amount']; tenant.plan = event['plan']
        subscription.status = event.get('status') or subscription.status
        subscription.current_period_end = event.get('current_period_end') or subscription.current_period_end
        subscription.last_billing_event_at = utcnow()
        if subscription.status in {'canceled', 'cancelled'}:
            subscription.canceled_at = utcnow(); subscription.cancel_at_period_end = False; tenant.status = 'Canceled'
        elif subscription.status in ACTIVE_STATUSES:
            tenant.status = 'Active' if subscription.status == 'active' else 'Trial'
        db.session.commit()
        subscription_event.status = 'processed'; subscription_event.processed_at = utcnow(); db.session.commit()
        return jsonify({'subscription': subscription_snapshot(tenant), 'event': subscription_event.to_dict(), 'mode': 'api'})
    except Exception as exc:
        db.session.rollback()
        failed = db.session.scalar(db.select(SubscriptionEvent).where(SubscriptionEvent.provider == provider.lower(), SubscriptionEvent.event_id == event_id))
        if failed:
            failed.status = 'failed'; failed.error = str(exc)[:255]; db.session.commit()
        return jsonify({'message': 'Subscription webhook processing failed.', 'retryable': True}), 502
