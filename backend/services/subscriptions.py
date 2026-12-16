import json
import os
import urllib.error
import urllib.parse
import urllib.request
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, or_

from ..extensions import db
from ..models import MediaAsset, Quote, StaffInvitation, Subscription, Tenant, TenantMembership


TRIAL_DAYS = int(os.getenv('SUBSCRIPTION_TRIAL_DAYS', '14'))

PLAN_CATALOG = {
    'Starter': {
        'monthly_amount': 0,
        'currency': 'INR',
        'trial_days': TRIAL_DAYS,
        'seats': 10,
        'limits': {
            'users': 10,
            'quotes_per_month': 50,
            'storage_mb': 500,
            'ai_briefs_per_month': 25,
        },
        'features': {
            'custom_branding': False,
            'advanced_reports': False,
            'accounting_integrations': False,
            'priority_support': False,
        },
    },
    'Growth': {
        'monthly_amount': 2499,
        'currency': 'INR',
        'trial_days': TRIAL_DAYS,
        'seats': 15,
        'limits': {
            'users': 15,
            'quotes_per_month': 500,
            'storage_mb': 5000,
            'ai_briefs_per_month': 250,
        },
        'features': {
            'custom_branding': True,
            'advanced_reports': True,
            'accounting_integrations': True,
            'priority_support': False,
        },
    },
    'Scale': {
        'monthly_amount': 7999,
        'currency': 'INR',
        'trial_days': TRIAL_DAYS,
        'seats': 50,
        'limits': {
            'users': 50,
            'quotes_per_month': 5000,
            'storage_mb': 25000,
            'ai_briefs_per_month': 1000,
        },
        'features': {
            'custom_branding': True,
            'advanced_reports': True,
            'accounting_integrations': True,
            'priority_support': True,
        },
    },
}

ACTIVE_STATUSES = {'trialing', 'active', 'incomplete', 'past_due'}
BLOCKED_STATUSES = {'canceled', 'cancelled', 'unpaid', 'incomplete_expired', 'expired'}


def plan_details(plan):
    return PLAN_CATALOG.get(plan, PLAN_CATALOG['Starter'])


def _utcnow():
    return datetime.now(timezone.utc)


def _as_aware(value):
    if value and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def ensure_subscription(tenant, *, trial=True):
    subscription = tenant.subscription
    if subscription:
        return subscription
    plan = tenant.plan if tenant.plan in PLAN_CATALOG else 'Starter'
    details = plan_details(plan)
    now = _utcnow()
    subscription = Subscription(
        tenant_id=tenant.id,
        provider='demo',
        plan=plan,
        status='trialing' if trial else 'active',
        seats=details['seats'],
        monthly_amount=details['monthly_amount'],
        trial_ends_at=now + timedelta(days=details['trial_days']) if trial else None,
    )
    db.session.add(subscription)
    return subscription


def _effective_status(subscription):
    if not subscription:
        return 'missing'
    status = str(subscription.status or 'trialing').lower()
    trial_end = _as_aware(subscription.trial_ends_at)
    if status == 'trialing' and trial_end and trial_end <= _utcnow():
        return 'expired'
    if subscription.cancel_at_period_end and subscription.current_period_end:
        period_end = subscription.current_period_end
        if period_end < date.today():
            return 'canceled'
    return status


def usage_for_tenant(tenant_id):
    today = date.today()
    month_start = today.replace(day=1)
    month_end = today.replace(day=monthrange(today.year, today.month)[1])
    active_users = db.session.scalar(
        db.select(func.count(TenantMembership.id)).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.status == 'Active',
        )
    ) or 0
    pending_invites = db.session.scalar(
        db.select(func.count(StaffInvitation.id)).where(
            StaffInvitation.tenant_id == tenant_id,
            StaffInvitation.accepted_at.is_(None),
            StaffInvitation.expires_at >= _utcnow(),
        )
    ) or 0
    quotes = db.session.scalar(
        db.select(func.count(Quote.id)).where(
            Quote.tenant_id == tenant_id,
            Quote.quote_date >= month_start,
            Quote.quote_date <= month_end,
        )
    ) or 0
    storage_bytes = db.session.scalar(
        db.select(func.coalesce(func.sum(MediaAsset.bytes), 0)).where(
            MediaAsset.tenant_id == tenant_id,
            MediaAsset.is_active.is_(True),
        )
    ) or 0
    return {
        'users': int(active_users),
        'pending_invites': int(pending_invites),
        'reserved_users': int(active_users + pending_invites),
        'quotes_per_month': int(quotes),
        'storage_mb': round(float(storage_bytes) / (1024 * 1024), 2),
    }


def subscription_snapshot(tenant):
    subscription = ensure_subscription(tenant)
    details = plan_details(subscription.plan)
    usage = usage_for_tenant(tenant.id)
    effective_status = _effective_status(subscription)
    trial_end = _as_aware(subscription.trial_ends_at)
    trial_days_remaining = max(0, (trial_end.date() - date.today()).days) if effective_status == 'trialing' and trial_end else 0
    return {
        **subscription.to_dict(),
        'effective_status': effective_status,
        'access_enabled': effective_status in ACTIVE_STATUSES,
        'billing_required': effective_status in {'expired', *BLOCKED_STATUSES},
        'trial_days_remaining': trial_days_remaining,
        'limits': details['limits'],
        'features': details['features'],
        'usage': usage,
        'seat_limit': details['seats'],
    }


def check_subscription_limit(tenant, metric, requested=1):
    snapshot = subscription_snapshot(tenant)
    if snapshot['billing_required']:
        return False, {
            'code': 'subscription_inactive',
            'message': 'This workspace subscription is inactive. Update billing before creating more records.',
            'status': 402,
            'subscription': snapshot,
        }
    limit_key = 'users' if metric == 'users' else metric
    limit = snapshot['seats'] if metric == 'users' else snapshot['limits'].get(limit_key)
    if limit is None:
        return True, snapshot
    usage_key = 'reserved_users' if metric == 'users' else metric
    usage = snapshot['usage'].get(usage_key, 0)
    if usage + requested > limit:
        return False, {
            'code': 'subscription_limit_reached',
            'message': f"The {snapshot['plan']} plan allows {limit} {metric.replace('_', ' ')}.",
            'status': 402,
            'limit': limit,
            'usage': usage,
            'subscription': snapshot,
        }
    return True, snapshot


def check_subscription_feature(tenant, feature):
    snapshot = subscription_snapshot(tenant)
    if snapshot['billing_required']:
        return False, {
            'code': 'subscription_inactive',
            'message': 'This workspace subscription is inactive. Update billing before using this feature.',
            'status': 402,
            'subscription': snapshot,
        }
    if not snapshot['features'].get(feature, False):
        return False, {
            'code': 'feature_not_in_plan',
            'message': f'The {snapshot["plan"]} plan does not include {feature.replace("_", " ")}.',
            'status': 402,
            'feature': feature,
            'subscription': snapshot,
        }
    return True, snapshot


def _provider_request(request, label):
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read().decode()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'{label} provider returned HTTP {exc.code}.') from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f'{label} provider is unavailable.') from exc
    try:
        return json.loads(body or '{}')
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f'{label} provider returned invalid JSON.') from exc


def create_subscription_checkout(tenant, plan, idempotency_key=None):
    details = plan_details(plan)
    if plan == 'Starter':
        return {'provider': 'demo', 'status': 'active', 'checkout_url': ''}
    secret = os.getenv('STRIPE_SECRET_KEY', '')
    if not secret:
        return {
            'provider': 'demo',
            'status': 'demo_checkout',
            'checkout_url': f'/#/app/tenant-workspaces?plan={urllib.parse.quote(plan)}',
        }
    currency = os.getenv('SUBSCRIPTION_CURRENCY', details['currency']).lower()
    success_url = os.getenv('SUBSCRIPTION_SUCCESS_URL', f"{os.getenv('PUBLIC_APP_URL', 'http://localhost:5173').rstrip('/')}/#/app/tenant-workspaces")
    cancel_url = os.getenv('SUBSCRIPTION_CANCEL_URL', success_url)
    price_id = os.getenv(f'STRIPE_PRICE_{plan.upper()}')
    fields = {
        'mode': 'subscription',
        'success_url': success_url,
        'cancel_url': cancel_url,
        'client_reference_id': str(tenant.id),
        'metadata[tenant_id]': str(tenant.id),
        'metadata[plan]': plan,
        'subscription_data[metadata][tenant_id]': str(tenant.id),
        'subscription_data[metadata][plan]': plan,
        'subscription_data[trial_period_days]': str(details['trial_days']),
        'line_items[0][quantity]': '1',
    }
    if price_id:
        fields['line_items[0][price]'] = price_id
    else:
        fields.update({
            'line_items[0][price_data][currency]': currency,
            'line_items[0][price_data][product_data][name]': f'Furnivo {plan}',
            'line_items[0][price_data][unit_amount]': str(int(Decimal(str(details['monthly_amount'])) * 100)),
            'line_items[0][price_data][recurring][interval]': 'month',
        })
    headers = {'Authorization': f'Bearer {secret}', 'Content-Type': 'application/x-www-form-urlencoded'}
    if idempotency_key:
        headers['Idempotency-Key'] = idempotency_key
    result = _provider_request(urllib.request.Request('https://api.stripe.com/v1/checkout/sessions', data=urllib.parse.urlencode(fields).encode(), headers=headers, method='POST'), 'Stripe')
    return {'provider': 'stripe', 'status': 'checkout_pending', 'external_id': str(result.get('id') or ''), 'checkout_url': str(result.get('url') or '')}


def cancel_provider_subscription(subscription):
    if subscription.provider != 'stripe' or not subscription.provider_subscription_id:
        return {'status': 'local'}
    secret = os.getenv('STRIPE_SECRET_KEY', '')
    if not secret:
        raise RuntimeError('Stripe credentials are not configured.')
    payload = urllib.parse.urlencode({'cancel_at_period_end': 'true'}).encode()
    request = urllib.request.Request(
        f"https://api.stripe.com/v1/subscriptions/{urllib.parse.quote(subscription.provider_subscription_id)}",
        data=payload,
        headers={'Authorization': f'Bearer {secret}', 'Content-Type': 'application/x-www-form-urlencoded'},
        method='POST',
    )
    return _provider_request(request, 'Stripe')


def normalize_subscription_webhook(payload):
    event_type = str(payload.get('type') or payload.get('event') or 'subscription.updated')
    entity = ((payload.get('data') or {}).get('object') or payload.get('payload') or {})
    metadata = entity.get('metadata') or {}
    if not isinstance(metadata, dict):
        metadata = {}
    subscription_id = str(entity.get('subscription') or entity.get('id') or '')
    if event_type.startswith('customer.subscription.'):
        subscription_id = str(entity.get('id') or subscription_id)
    if event_type.startswith('invoice.'):
        status = 'active' if event_type == 'invoice.paid' else 'past_due'
        period_end = None
    elif event_type == 'checkout.session.completed':
        status = 'active'
        period_end = None
        subscription_id = str(entity.get('subscription') or '')
    elif event_type == 'customer.subscription.deleted':
        status = 'canceled'
        period_end = entity.get('current_period_end')
    else:
        status = str(entity.get('status') or 'active').lower()
        period_end = entity.get('current_period_end')
    if event_type == 'customer.subscription.updated':
        status = str(entity.get('status') or 'active').lower()
    return {
        'event_id': str(payload.get('id') or ''),
        'event_type': event_type,
        'tenant_id': metadata.get('tenant_id') or entity.get('client_reference_id'),
        'plan': metadata.get('plan'),
        'provider_customer_id': str(entity.get('customer') or ''),
        'provider_subscription_id': subscription_id,
        'checkout_session_id': str(entity.get('id') or '') if event_type == 'checkout.session.completed' else '',
        'status': status,
        'current_period_end': datetime.fromtimestamp(int(period_end), timezone.utc).date() if period_end else None,
    }
