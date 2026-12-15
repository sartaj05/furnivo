import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import or_

from ..extensions import db
from ..models import Invoice, Payment, PaymentIntent, PaymentReconciliation, utcnow
from .conversion import activate_order_after_payment


PAID_STATUSES = {'paid', 'captured', 'succeeded', 'completed'}
FAILED_STATUSES = {'failed', 'payment_failed', 'canceled', 'cancelled'}
DISPUTED_STATUSES = {'disputed', 'chargeback'}


def _configured_provider():
    return os.getenv('PAYMENT_PROVIDER', 'demo').strip().lower() or 'demo'


def payment_provider_status():
    provider = _configured_provider()
    live_refunds_requested = os.getenv('PAYMENT_LIVE_REFUNDS', 'false').lower() == 'true'
    if provider == 'stripe':
        configured = bool(os.getenv('STRIPE_SECRET_KEY'))
        webhook_ready = bool(os.getenv('STRIPE_WEBHOOK_SECRET'))
        capabilities = ['checkout', 'refunds', 'webhooks']
        missing = [name for name, present in [('STRIPE_SECRET_KEY', configured), ('STRIPE_WEBHOOK_SECRET', webhook_ready)] if not present]
    elif provider == 'razorpay':
        configured = bool(os.getenv('RAZORPAY_KEY_ID') and os.getenv('RAZORPAY_KEY_SECRET'))
        webhook_ready = bool(os.getenv('RAZORPAY_WEBHOOK_SECRET'))
        capabilities = ['payment_links', 'refunds', 'webhooks']
        missing = [name for name, present in [('RAZORPAY_KEY_ID/RAZORPAY_KEY_SECRET', configured), ('RAZORPAY_WEBHOOK_SECRET', webhook_ready)] if not present]
    elif provider == 'demo':
        configured = True
        webhook_ready = os.getenv('ENVIRONMENT', 'development').lower() not in {'staging', 'production'} or bool(os.getenv('PAYMENT_WEBHOOK_SECRET'))
        capabilities = ['checkout', 'refunds', 'webhooks']
        missing = [] if webhook_ready else ['PAYMENT_WEBHOOK_SECRET']
    else:
        configured = False
        webhook_ready = False
        capabilities = []
        missing = ['PAYMENT_PROVIDER']
    live_ready = provider != 'demo' and configured and webhook_ready
    return {
        'provider': provider,
        'configured': configured,
        'webhook_ready': webhook_ready,
        'live_refunds': live_refunds_requested and configured and provider != 'demo',
        'live_ready': live_ready,
        'capabilities': capabilities,
        'missing_configuration': missing,
        'mode': 'live' if provider != 'demo' and configured else 'demo',
    }


def verify_webhook_signature(provider, raw_body, headers):
    """Verify provider webhooks before any payment state changes."""
    provider = (provider or 'demo').lower()
    if provider == 'demo':
        secret = os.getenv('PAYMENT_WEBHOOK_SECRET', '')
        supplied = headers.get('X-Payment-Webhook-Secret', '')
        if not secret:
            return os.getenv('ENVIRONMENT', 'development').lower() not in {'staging', 'production'}
        return hmac.compare_digest(supplied, secret)
    if provider == 'razorpay':
        secret = os.getenv('RAZORPAY_WEBHOOK_SECRET', '')
        supplied = headers.get('X-Razorpay-Signature', '')
        if not secret or not supplied:
            return False
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(supplied, expected)
    if provider == 'stripe':
        secret = os.getenv('STRIPE_WEBHOOK_SECRET', '')
        signature = headers.get('Stripe-Signature', '')
        if not secret or not signature:
            return False
        parts = {}
        for item in signature.split(','):
            key, _, value = item.partition('=')
            parts.setdefault(key, []).append(value)
        try:
            timestamp = int(parts.get('t', ['0'])[0])
        except (TypeError, ValueError):
            return False
        tolerance = int(os.getenv('PAYMENT_WEBHOOK_TOLERANCE_SECONDS', '300'))
        if abs(time.time() - timestamp) > tolerance:
            return False
        expected = hmac.new(secret.encode(), f'{timestamp}.'.encode() + raw_body, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(value, expected) for value in parts.get('v1', []))
    return False


def _provider_request(request, label):
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read().decode()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'{label} provider returned HTTP {exc.code}.') from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f'{label} provider is unavailable.') from exc
    try:
        return json.loads(body)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f'{label} provider returned invalid JSON.') from exc


def create_checkout(invoice, idempotency_key=None):
    provider = _configured_provider()
    amount = Decimal(str(invoice.balance))
    if amount <= 0:
        raise RuntimeError('This invoice has no outstanding balance.')
    currency = os.getenv('PAYMENT_CURRENCY', 'INR').lower()
    external_id = f'demo_{uuid4().hex}'
    provider_payment_id = ''
    checkout_url = f'/pay/{invoice.invoice_number}?intent={external_id}'

    if provider == 'stripe':
        secret = os.getenv('STRIPE_SECRET_KEY')
        if not secret:
            raise RuntimeError('Stripe credentials are not configured.')
        data = urllib.parse.urlencode({
            'mode': 'payment',
            'success_url': os.getenv('PAYMENT_SUCCESS_URL', 'http://localhost:5173/#/app/invoices'),
            'cancel_url': os.getenv('PAYMENT_CANCEL_URL', 'http://localhost:5173/#/app/invoices'),
            'client_reference_id': str(invoice.id),
            'line_items[0][price_data][currency]': currency,
            'line_items[0][price_data][product_data][name]': invoice.invoice_number,
            'line_items[0][price_data][unit_amount]': int(amount * 100),
            'line_items[0][quantity]': 1,
            'metadata[invoice_id]': str(invoice.id),
            'metadata[invoice_number]': invoice.invoice_number,
            'payment_intent_data[metadata][invoice_id]': str(invoice.id),
            'payment_intent_data[metadata][invoice_number]': invoice.invoice_number,
        }).encode()
        headers = {'Authorization': f'Bearer {secret}', 'Content-Type': 'application/x-www-form-urlencoded'}
        if idempotency_key:
            headers['Idempotency-Key'] = idempotency_key
        result = _provider_request(urllib.request.Request('https://api.stripe.com/v1/checkout/sessions', data=data, headers=headers, method='POST'), 'Stripe')
        external_id = str(result.get('id') or '')
        checkout_url = str(result.get('url') or '')
        if not external_id or not checkout_url:
            raise RuntimeError('Stripe did not return a checkout session.')
    elif provider == 'razorpay':
        key_id = os.getenv('RAZORPAY_KEY_ID')
        key_secret = os.getenv('RAZORPAY_KEY_SECRET')
        if not key_id or not key_secret:
            raise RuntimeError('Razorpay credentials are not configured.')
        credentials = base64.b64encode(f'{key_id}:{key_secret}'.encode()).decode()
        payload = json.dumps({
            'amount': int(amount * 100),
            'currency': currency.upper(),
            'description': invoice.invoice_number,
            'reference_id': invoice.invoice_number,
            'notes': {'invoice_id': str(invoice.id), 'invoice_number': invoice.invoice_number},
            'callback_url': os.getenv('PAYMENT_SUCCESS_URL', 'http://localhost:5173/#/app/invoices'),
            'callback_method': 'get',
        }).encode()
        headers = {'Authorization': f'Basic {credentials}', 'Content-Type': 'application/json'}
        result = _provider_request(urllib.request.Request('https://api.razorpay.com/v1/payment_links', data=payload, headers=headers, method='POST'), 'Razorpay')
        external_id = str(result.get('id') or '')
        checkout_url = str(result.get('short_url') or result.get('short_url_v1') or '')
        provider_payment_id = str(result.get('payment_id') or '')
        if not external_id or not checkout_url:
            raise RuntimeError('Razorpay did not return a payment link.')
    elif provider != 'demo':
        raise RuntimeError('Unsupported payment provider.')

    intent = PaymentIntent(invoice_id=invoice.id, provider=provider, external_id=external_id, provider_payment_id=provider_payment_id, checkout_url=checkout_url, amount=amount)
    db.session.add(intent)
    db.session.commit()
    return intent


def _find_intent(external_id='', provider_payment_id='', invoice_id=None):
    filters = []
    if external_id:
        filters.append(PaymentIntent.external_id == external_id)
    if provider_payment_id:
        filters.append(PaymentIntent.provider_payment_id == provider_payment_id)
    if invoice_id:
        filters.append(PaymentIntent.invoice_id == invoice_id)
    if not filters:
        return None
    return db.session.scalar(db.select(PaymentIntent).where(or_(*filters)).order_by(PaymentIntent.id.desc()))


def _find_reconciliation(external_id='', provider_payment_id=''):
    filters = []
    if external_id:
        filters.append(PaymentReconciliation.external_id == external_id)
    if provider_payment_id:
        filters.append(PaymentReconciliation.provider_payment_id == provider_payment_id)
    if not filters:
        return None
    return db.session.scalar(db.select(PaymentReconciliation).where(or_(*filters)).order_by(PaymentReconciliation.id.desc()))


def _decimal(value, divisor=1):
    if value in (None, ''):
        return None
    try:
        return Decimal(str(value)) / Decimal(str(divisor))
    except (InvalidOperation, ValueError, TypeError):
        return None


def settle_payment(external_id, status='paid', amount=None, provider_payment_id='', invoice_id=None, failure_code='', failure_message='', dispute_reason=''):
    intent = _find_intent(external_id, provider_payment_id, invoice_id)
    if not intent:
        return None
    normalized_status = str(status or 'pending').lower()
    intent.status = normalized_status
    intent.last_webhook_at = utcnow()
    if provider_payment_id:
        intent.provider_payment_id = provider_payment_id
    intent.failure_code = str(failure_code or '')[:80]
    intent.failure_message = str(failure_message or '')[:255]
    invoice = intent.invoice
    payment_amount = _decimal(amount) or Decimal(str(intent.amount or 0))
    reconciliation = _find_reconciliation(intent.external_id, intent.provider_payment_id)
    payment_reference = intent.provider_payment_id or intent.external_id

    if normalized_status in PAID_STATUSES:
        if payment_amount <= 0:
            raise RuntimeError('Provider returned an invalid payment amount.')
        payment = db.session.scalar(db.select(Payment).where(Payment.invoice_id == invoice.id, Payment.reference.in_({intent.external_id, payment_reference})))
        if not payment:
            if payment_amount > invoice.balance:
                raise RuntimeError('Provider payment exceeds the invoice balance.')
            invoice.amount_paid += payment_amount
            db.session.add(Payment(invoice_id=invoice.id, amount=payment_amount, method=intent.provider.title(), reference=payment_reference))
            activate_order_after_payment(invoice)
        if not reconciliation:
            reconciliation = PaymentReconciliation(invoice_id=invoice.id, provider=intent.provider.title(), external_id=intent.external_id, provider_payment_id=intent.provider_payment_id, amount=payment_amount, status='Paid')
            db.session.add(reconciliation)
        else:
            reconciliation.provider_payment_id = intent.provider_payment_id or reconciliation.provider_payment_id
            reconciliation.amount = max(Decimal(str(reconciliation.amount or 0)), payment_amount)
            reconciliation.status = 'Paid'
            reconciliation.dispute_reason = ''
        invoice.refresh_status()
    elif normalized_status in FAILED_STATUSES:
        if not reconciliation:
            reconciliation = PaymentReconciliation(invoice_id=invoice.id, provider=intent.provider.title(), external_id=intent.external_id, provider_payment_id=intent.provider_payment_id, amount=max(payment_amount, Decimal('0')), status='Failed', dispute_reason=intent.failure_message)
            db.session.add(reconciliation)
        else:
            reconciliation.status = 'Failed'
            reconciliation.dispute_reason = intent.failure_message
    elif normalized_status in DISPUTED_STATUSES:
        if not reconciliation:
            reconciliation = PaymentReconciliation(invoice_id=invoice.id, provider=intent.provider.title(), external_id=intent.external_id, provider_payment_id=intent.provider_payment_id, amount=max(payment_amount, Decimal('0')), status='Disputed', dispute_reason=str(dispute_reason or 'Provider dispute'))
            db.session.add(reconciliation)
        else:
            reconciliation.status = 'Disputed'
            reconciliation.dispute_reason = str(dispute_reason or reconciliation.dispute_reason or 'Provider dispute')[:255]
    db.session.commit()
    return invoice


def apply_refund_webhook(external_id, provider_payment_id='', refund_id='', amount=None, refunded_total=None):
    reconciliation = _find_reconciliation(external_id, provider_payment_id)
    if not reconciliation:
        return None
    current = Decimal(str(reconciliation.refunded_amount or 0))
    reported_total = _decimal(refunded_total)
    new_total = max(current, reported_total if reported_total is not None else current + (_decimal(amount) or Decimal('0')))
    new_total = min(new_total, Decimal(str(reconciliation.amount or 0)))
    difference = new_total - current
    if difference > 0:
        reconciliation.invoice.amount_paid = max(reconciliation.invoice.amount_paid - difference, 0)
    reconciliation.refunded_amount = new_total
    reconciliation.refund_status = 'Refunded' if new_total >= reconciliation.amount else 'Partially refunded'
    reconciliation.provider_refund_id = str(refund_id or reconciliation.provider_refund_id or '')[:180]
    reconciliation.status = 'Refunded' if new_total >= reconciliation.amount else reconciliation.status
    reconciliation.invoice.refresh_status()
    db.session.commit()
    return reconciliation.invoice


def request_provider_refund(reconciliation, amount, idempotency_key=None):
    provider = (reconciliation.provider or 'demo').lower()
    if provider in {'demo', 'manual', 'bank transfer'}:
        return f'demo_refund_{uuid4().hex}'
    if os.getenv('PAYMENT_LIVE_REFUNDS', 'false').lower() != 'true':
        raise RuntimeError('Live refunds are disabled.')
    if provider == 'stripe' and os.getenv('STRIPE_SECRET_KEY'):
        target = reconciliation.provider_payment_id or reconciliation.external_id
        if target.startswith('cs_'):
            request = urllib.request.Request(f'https://api.stripe.com/v1/checkout/sessions/{urllib.parse.quote(target)}', headers={'Authorization': f"Bearer {os.getenv('STRIPE_SECRET_KEY')}"}, method='GET')
            target = str(_provider_request(request, 'Stripe').get('payment_intent') or '')
        if not target:
            raise RuntimeError('Stripe payment intent is missing for this reconciliation.')
        data = urllib.parse.urlencode({'payment_intent': target, 'amount': int(Decimal(str(amount)) * 100)}).encode()
        headers = {'Authorization': f"Bearer {os.getenv('STRIPE_SECRET_KEY')}", 'Content-Type': 'application/x-www-form-urlencoded'}
        if idempotency_key:
            headers['Idempotency-Key'] = idempotency_key
        return str(_provider_request(urllib.request.Request('https://api.stripe.com/v1/refunds', data=data, headers=headers, method='POST'), 'Stripe').get('id') or '')
    if provider == 'razorpay' and os.getenv('RAZORPAY_KEY_ID') and os.getenv('RAZORPAY_KEY_SECRET'):
        target = reconciliation.provider_payment_id or reconciliation.external_id
        if not target:
            raise RuntimeError('Razorpay payment id is missing for this reconciliation.')
        credentials = base64.b64encode(f"{os.getenv('RAZORPAY_KEY_ID')}:{os.getenv('RAZORPAY_KEY_SECRET')}".encode()).decode()
        data = json.dumps({'amount': int(Decimal(str(amount)) * 100), 'speed': 'normal'}).encode()
        headers = {'Authorization': f'Basic {credentials}', 'Content-Type': 'application/json'}
        return str(_provider_request(urllib.request.Request(f'https://api.razorpay.com/v1/payments/{urllib.parse.quote(target)}/refund', data=data, headers=headers, method='POST'), 'Razorpay').get('id') or '')
    raise RuntimeError('Live refund provider credentials are not configured.')


def _metadata(entity):
    value = entity.get('metadata') or entity.get('notes') or {}
    return value if isinstance(value, dict) else {}


def _stripe_webhook(payload):
    event_type = str(payload.get('type') or 'payment.updated')
    entity = ((payload.get('data') or {}).get('object') or {})
    metadata = _metadata(entity)
    invoice_id = metadata.get('invoice_id') or entity.get('client_reference_id')
    provider_payment_id = ''
    external_id = str(entity.get('id') or '')
    status = 'pending'
    failure_code = ''
    failure_message = ''
    dispute_reason = ''
    refunded_total = None
    amount = _decimal(entity.get('amount_total') or entity.get('amount_received') or entity.get('amount') or entity.get('amount_refunded'), 100)
    if event_type in {'checkout.session.completed', 'checkout.session.async_payment_succeeded', 'payment_intent.succeeded'}:
        status = 'paid' if event_type != 'checkout.session.completed' or entity.get('payment_status') == 'paid' else 'pending'
    elif event_type in {'checkout.session.async_payment_failed', 'payment_intent.payment_failed'}:
        status = 'failed'
        error = entity.get('last_payment_error') or {}
        failure_code = str(error.get('code') or entity.get('failure_code') or '')
        failure_message = str(error.get('message') or entity.get('failure_message') or 'Payment failed')
    elif event_type in {'checkout.session.expired', 'payment_intent.canceled'}:
        status = 'canceled'
    elif event_type == 'charge.dispute.created':
        status = 'disputed'
        dispute_reason = str(entity.get('reason') or 'Provider dispute')
    elif event_type in {'charge.refunded', 'refund.created'}:
        status = 'refunded'
        provider_payment_id = str(entity.get('payment_intent') or '')
        refunded_total = _decimal(entity.get('amount_refunded'), 100)
        amount = _decimal(entity.get('amount') or entity.get('amount_refunded'), 100)
    if event_type.startswith('payment_intent.'):
        provider_payment_id = str(entity.get('id') or '')
        external_id = str(metadata.get('checkout_session_id') or metadata.get('payment_link_id') or external_id)
    elif event_type.startswith('checkout.session.'):
        provider_payment_id = str(entity.get('payment_intent') or '')
    elif event_type.startswith('charge.'):
        provider_payment_id = str(entity.get('payment_intent') or entity.get('id') or provider_payment_id)
        external_id = str(metadata.get('checkout_session_id') or metadata.get('payment_link_id') or provider_payment_id or external_id)
    return {'event_id': str(payload.get('id') or ''), 'event_type': event_type, 'external_id': external_id, 'provider_payment_id': provider_payment_id, 'invoice_id': invoice_id, 'status': status, 'amount': amount, 'refunded_total': refunded_total, 'refund_id': str(entity.get('id') or '') if status == 'refunded' else '', 'failure_code': failure_code, 'failure_message': failure_message, 'dispute_reason': dispute_reason}


def _razorpay_webhook(payload):
    event_type = str(payload.get('event') or payload.get('type') or 'payment.updated')
    body = payload.get('payload') or {}
    payment_entity = ((body.get('payment') or {}).get('entity') or {})
    link_entity = ((body.get('payment_link') or {}).get('entity') or {})
    refund_entity = ((body.get('refund') or {}).get('entity') or {})
    entity = payment_entity or link_entity or refund_entity
    metadata = _metadata(entity) or _metadata(link_entity)
    provider_payment_id = str(payment_entity.get('id') or refund_entity.get('payment_id') or link_entity.get('payment_id') or '')
    external_id = str(link_entity.get('id') or metadata.get('payment_link_id') or provider_payment_id or entity.get('id') or payload.get('external_id') or '')
    amount = _decimal(payment_entity.get('amount') or link_entity.get('amount_paid') or link_entity.get('amount') or refund_entity.get('amount'), 100)
    status = str(payload.get('status') or ('paid' if 'paid' in event_type or 'captured' in event_type else 'pending')).lower()
    if 'failed' in event_type:
        status = 'failed'
    elif 'refund' in event_type:
        status = 'refunded'
    elif 'dispute' in event_type or 'chargeback' in event_type:
        status = 'disputed'
    failure_code = str(payment_entity.get('error_code') or payment_entity.get('error_reason') or '')
    failure_message = str(payment_entity.get('error_description') or payment_entity.get('error_reason') or 'Payment failed') if status == 'failed' else ''
    return {'event_id': str(payload.get('id') or ''), 'event_type': event_type, 'external_id': external_id, 'provider_payment_id': provider_payment_id, 'invoice_id': metadata.get('invoice_id'), 'status': status, 'amount': amount, 'refunded_total': None, 'refund_id': str(refund_entity.get('id') or '') if status == 'refunded' else '', 'failure_code': failure_code, 'failure_message': failure_message, 'dispute_reason': str(entity.get('reason') or 'Provider dispute') if status == 'disputed' else ''}


def normalize_webhook(provider, payload):
    provider = (provider or 'demo').lower()
    if provider == 'stripe':
        return _stripe_webhook(payload)
    if provider == 'razorpay':
        return _razorpay_webhook(payload)
    external_id = str(payload.get('external_id') or payload.get('payment_link_id') or payload.get('session_id') or '')
    status = str(payload.get('status', 'paid')).lower()
    return {'event_id': str(payload.get('id') or payload.get('event_id') or ''), 'event_type': str(payload.get('type') or 'payment.updated'), 'external_id': external_id, 'provider_payment_id': str(payload.get('payment_id') or ''), 'invoice_id': payload.get('invoice_id'), 'status': status, 'amount': _decimal(payload.get('amount')), 'refunded_total': _decimal(payload.get('refunded_amount')), 'refund_id': str(payload.get('refund_id') or ''), 'failure_code': str(payload.get('failure_code') or ''), 'failure_message': str(payload.get('failure_message') or payload.get('reason') or ''), 'dispute_reason': str(payload.get('dispute_reason') or payload.get('reason') or '')}
