from ..extensions import db
import hashlib
import hmac
import json
import os
import smtplib
import base64
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from sqlalchemy import or_
from ..models import Notification, NotificationDelivery, QuoteClientAccess, User


RETRY_BACKOFF_MINUTES = [5, 10, 20, 40]


def _now():
    return datetime.now(timezone.utc)


def _max_delivery_attempts():
    try:
        return max(1, int(os.getenv('NOTIFICATION_MAX_ATTEMPTS', '4')))
    except (TypeError, ValueError):
        return 4


def notification_provider_status():
    email = bool(os.getenv('NOTIFICATION_EMAIL_URL') or os.getenv('SMTP_HOST'))
    twilio = bool(os.getenv('TWILIO_ACCOUNT_SID') and os.getenv('TWILIO_AUTH_TOKEN'))
    whatsapp = bool(os.getenv('WHATSAPP_WEBHOOK_URL') or (twilio and os.getenv('TWILIO_WHATSAPP_FROM')))
    sms = bool(os.getenv('SMS_WEBHOOK_URL') or (twilio and os.getenv('TWILIO_FROM_NUMBER')))
    production = os.getenv('ENVIRONMENT', 'development').lower() in {'staging', 'production'}
    webhook = bool(os.getenv('NOTIFICATION_WEBHOOK_SECRET'))
    return {
        'channels': {
            'in_app': {'configured': True, 'provider': 'Furnivo'},
            'email': {'configured': email, 'provider': 'HTTP provider or SMTP'},
            'whatsapp': {'configured': whatsapp, 'provider': 'Webhook or Twilio'},
            'sms': {'configured': sms, 'provider': 'Webhook or Twilio'},
        },
        'retry_policy': {'max_attempts': _max_delivery_attempts(), 'backoff_minutes': RETRY_BACKOFF_MINUTES},
        'scheduling': {'supported': True, 'worker_endpoint': '/api/notifications/process-scheduled'},
        'delivery_webhook': {'configured': webhook or not production, 'required_in_production': True},
        'mode': 'api',
    }


def verify_notification_webhook_signature(raw_body, headers):
    """Verify provider delivery callbacks before changing delivery state."""
    secret = os.getenv('NOTIFICATION_WEBHOOK_SECRET', '')
    supplied = headers.get('X-Notification-Webhook-Signature', '')
    if not secret:
        return os.getenv('ENVIRONMENT', 'development').lower() not in {'staging', 'production'}
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return bool(supplied) and hmac.compare_digest(supplied, expected)


def normalize_delivery_webhook(payload):
    payload = payload or {}
    provider_message_id = str(
        payload.get('MessageSid')
        or payload.get('message_sid')
        or payload.get('provider_message_id')
        or payload.get('id')
        or ''
    )
    raw_status = str(payload.get('MessageStatus') or payload.get('status') or payload.get('delivery_status') or '').lower()
    status = {
        'queued': 'queued',
        'accepted': 'queued',
        'sending': 'sending',
        'sent': 'sent',
        'delivered': 'delivered',
        'read': 'delivered',
        'failed': 'failed',
        'undelivered': 'failed',
        'canceled': 'failed',
        'cancelled': 'failed',
    }.get(raw_status, 'pending')
    return {
        'provider_message_id': provider_message_id,
        'status': status,
        'error': str(payload.get('ErrorMessage') or payload.get('error') or '')[:200],
    }


def _twilio_send(channel, recipient, message, delivery_id):
    account_sid = os.getenv('TWILIO_ACCOUNT_SID', '')
    auth_token = os.getenv('TWILIO_AUTH_TOKEN', '')
    from_number = os.getenv('TWILIO_WHATSAPP_FROM' if channel == 'whatsapp' else 'TWILIO_FROM_NUMBER', '')
    if not account_sid or not auth_token or not from_number:
        raise RuntimeError(f'TWILIO_{"WHATSAPP_FROM" if channel == "whatsapp" else "FROM_NUMBER"} is not configured.')
    to_number = recipient if recipient.startswith('whatsapp:') or channel != 'whatsapp' else f'whatsapp:{recipient}'
    sender = from_number if channel != 'whatsapp' or from_number.startswith('whatsapp:') else f'whatsapp:{from_number}'
    body = urllib.parse.urlencode({'To': to_number, 'From': sender, 'Body': message, 'StatusCallback': os.getenv('TWILIO_STATUS_CALLBACK', '')}).encode()
    token = base64.b64encode(f'{account_sid}:{auth_token}'.encode()).decode()
    provider_request = urllib.request.Request(f'https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json', data=body, headers={'Authorization': f'Basic {token}', 'Content-Type': 'application/x-www-form-urlencoded', 'Idempotency-Key': f'notification-delivery-{delivery_id}'}, method='POST')
    with urllib.request.urlopen(provider_request, timeout=10) as response:
        if response.status >= 300: raise RuntimeError(f'Twilio returned HTTP {response.status}.')
        try: return json.loads(response.read().decode() or '{}')
        except (TypeError, ValueError): return {}


def create_notification(user_id, title, body, notification_type='info', related_type='', related_id='', channel='in_app', scheduled_for=None):
    if not user_id:
        return None
    item = Notification(
        user_id=user_id,
        type=notification_type,
        channel=channel,
        title=title,
        body=body,
        related_type=related_type,
        related_id=str(related_id or ''),
        delivery_status='scheduled' if scheduled_for else 'delivered',
        scheduled_for=scheduled_for,
    )
    db.session.add(item)
    return item


def notify_roles(roles, title, body, notification_type='info', exclude_user_id=None, related_type='', related_id=''):
    users = db.session.scalars(db.select(User).where(User.role.in_(roles), User.is_active.is_(True))).all()
    return [create_notification(user.id, title, body, notification_type, related_type, related_id) for user in users if user.id != exclude_user_id]


def notify_quote_client(quote, title, body, notification_type='info'):
    accesses = db.session.scalars(db.select(QuoteClientAccess).where(QuoteClientAccess.quote_id == quote.id)).all()
    return [create_notification(access.user_id, title, body, notification_type, 'quote', quote.id) for access in accesses]


def schedule_notification(user_id, title, body, channel, recipient, scheduled_for, notification_type='reminder', related_type='', related_id=''):
    if scheduled_for <= _now():
        raise ValueError('scheduled_for must be in the future.')
    if channel not in {'in_app', 'email', 'whatsapp', 'sms'}:
        raise ValueError('Unsupported notification channel.')
    item = create_notification(
        user_id,
        title,
        body,
        notification_type,
        related_type,
        related_id,
        channel=channel,
        scheduled_for=scheduled_for,
    )
    db.session.flush()
    if channel != 'in_app':
        db.session.add(NotificationDelivery(
            notification_id=item.id,
            channel=channel,
            recipient=recipient,
            status='scheduled',
            next_attempt_at=scheduled_for,
        ))
    return item


def deliver_notification(notification, channel, recipient, existing_delivery=None):
    delivery = existing_delivery or NotificationDelivery(notification_id=notification.id, channel=channel, recipient=recipient, status='queued')
    if existing_delivery is None:
        db.session.add(delivery)
    db.session.flush()
    if delivery.status == 'sent' or delivery.status == 'delivered':
        return delivery
    if delivery.attempt_count >= _max_delivery_attempts():
        delivery.status = 'failed'
        delivery.error = delivery.error or 'Maximum delivery attempts reached.'
        delivery.next_attempt_at = None
        notification.delivery_status = delivery.status
        db.session.commit()
        return delivery
    delivery.attempt_count += 1
    delivery.status = 'sending'
    delivery.error = ''
    try:
        if channel == 'email':
            provider_url = os.getenv('NOTIFICATION_EMAIL_URL', '')
            if provider_url:
                payload = json.dumps({'to': recipient, 'subject': notification.title, 'text': notification.body, 'idempotency_key': f'notification-delivery-{delivery.id}'}).encode()
                headers = {'Content-Type': 'application/json'}
                if os.getenv('NOTIFICATION_EMAIL_TOKEN'): headers['Authorization'] = f"Bearer {os.getenv('NOTIFICATION_EMAIL_TOKEN')}"
                provider_request = urllib.request.Request(provider_url, data=payload, headers=headers, method='POST')
                with urllib.request.urlopen(provider_request, timeout=10) as response:
                    if response.status >= 300: raise RuntimeError(f'Email provider returned HTTP {response.status}.')
                    try: provider_result = json.loads(response.read().decode() or '{}')
                    except (TypeError, ValueError): provider_result = {}
                    delivery.provider_message_id = str(provider_result.get('id') or provider_result.get('message_id') or '')
            else:
                host = os.getenv('SMTP_HOST', '')
                if not host: raise RuntimeError('NOTIFICATION_EMAIL_URL is not configured.')
                message = EmailMessage(); message['Subject'] = notification.title; message['From'] = os.getenv('NOTIFICATION_FROM_EMAIL', 'notifications@furnivo.local'); message['To'] = recipient; message.set_content(notification.body)
                port = int(os.getenv('SMTP_PORT', '587'))
                with smtplib.SMTP(host, port, timeout=10) as smtp:
                    if os.getenv('SMTP_TLS', 'true').lower() == 'true': smtp.starttls()
                    if os.getenv('SMTP_USERNAME'): smtp.login(os.getenv('SMTP_USERNAME'), os.getenv('SMTP_PASSWORD', ''))
                    smtp.send_message(message)
        elif channel == 'whatsapp':
            webhook = os.getenv('WHATSAPP_WEBHOOK_URL', '')
            if webhook:
                payload = json.dumps({'to': recipient, 'title': notification.title, 'body': notification.body, 'idempotency_key': f'notification-delivery-{delivery.id}'}).encode()
                request = urllib.request.Request(webhook, data=payload, headers={'Content-Type': 'application/json'}, method='POST')
                with urllib.request.urlopen(request, timeout=10) as response:
                    if response.status >= 300: raise RuntimeError(f'WhatsApp provider returned HTTP {response.status}.')
                    try: provider_result = json.loads(response.read().decode() or '{}')
                    except (TypeError, ValueError): provider_result = {}
                    delivery.provider_message_id = str(provider_result.get('id') or provider_result.get('message_id') or '')
            else:
                provider_result = _twilio_send(channel, recipient, notification.body, delivery.id)
                delivery.provider_message_id = str(provider_result.get('sid') or provider_result.get('id') or '')
        elif channel == 'sms':
            webhook = os.getenv('SMS_WEBHOOK_URL', '')
            if webhook:
                payload = json.dumps({'to': recipient, 'message': notification.body, 'idempotency_key': f'notification-delivery-{delivery.id}'}).encode()
                provider_request = urllib.request.Request(webhook, data=payload, headers={'Content-Type': 'application/json'}, method='POST')
                with urllib.request.urlopen(provider_request, timeout=10) as response:
                    if response.status >= 300: raise RuntimeError(f'SMS provider returned HTTP {response.status}.')
                    try: provider_result = json.loads(response.read().decode() or '{}')
                    except (TypeError, ValueError): provider_result = {}
                    delivery.provider_message_id = str(provider_result.get('sid') or provider_result.get('id') or provider_result.get('message_id') or '')
            else:
                provider_result = _twilio_send(channel, recipient, notification.body, delivery.id)
                delivery.provider_message_id = str(provider_result.get('sid') or provider_result.get('id') or '')
        else:
            raise RuntimeError('Unsupported notification channel.')
        delivery.status = 'sent'
        delivery.next_attempt_at = None
    except Exception as exc:
        delivery.status = 'pending_configuration' if 'not configured' in str(exc) else 'pending'
        delivery.error = str(exc)
        if delivery.attempt_count >= _max_delivery_attempts():
            delivery.status = 'failed'
            delivery.next_attempt_at = None
        else:
            delivery.next_attempt_at = _now() + timedelta(minutes=RETRY_BACKOFF_MINUTES[min(delivery.attempt_count - 1, len(RETRY_BACKOFF_MINUTES) - 1)])
    delivery.attempted_at = _now()
    notification.delivery_status = delivery.status
    db.session.commit()
    return delivery


def retry_pending_deliveries(limit=25):
    now = datetime.now(timezone.utc)
    items = db.session.scalars(db.select(NotificationDelivery).where(NotificationDelivery.status.in_(['pending', 'pending_configuration']), NotificationDelivery.attempt_count < _max_delivery_attempts(), or_(NotificationDelivery.next_attempt_at.is_(None), NotificationDelivery.next_attempt_at <= now)).order_by(NotificationDelivery.id).limit(limit)).all()
    return [deliver_notification(item.notification, item.channel, item.recipient, existing_delivery=item) for item in items]


def dispatch_scheduled_notifications(notification_ids=None, limit=25):
    now = _now()
    query = db.select(Notification).where(
        Notification.scheduled_for.is_not(None),
        Notification.scheduled_for <= now,
        Notification.delivery_status == 'scheduled',
    )
    if notification_ids:
        query = query.where(Notification.id.in_(notification_ids))
    items = db.session.scalars(query.order_by(Notification.scheduled_for, Notification.id).limit(limit)).all()
    results = []
    for item in items:
        if item.channel == 'in_app':
            item.delivery_status = 'delivered'
            db.session.commit()
            results.append(item)
            continue
        delivery = db.session.scalar(
            db.select(NotificationDelivery)
            .where(NotificationDelivery.notification_id == item.id, NotificationDelivery.status == 'scheduled')
            .order_by(NotificationDelivery.id)
        )
        if not delivery:
            item.delivery_status = 'failed'
            db.session.commit()
            results.append(item)
            continue
        results.append(deliver_notification(item, delivery.channel, delivery.recipient, existing_delivery=delivery))
    return results
