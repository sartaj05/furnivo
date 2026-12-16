from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request
from ..extensions import db
from ..models import Notification, NotificationDelivery, User
from ..services.jobs import create_background_job, enqueue_job
from ..services.notifications import normalize_delivery_webhook, notification_provider_status, schedule_notification, verify_notification_webhook_signature
from ..services.audit import record_audit
from ..tenancy import set_current_tenant
from ..utils import current_user, roles_required

notifications_bp = Blueprint('notifications', __name__)


@notifications_bp.get('/provider-status')
@roles_required('admin', 'sales')
def provider_status():
    return jsonify(notification_provider_status())


@notifications_bp.get('')
@roles_required('admin', 'sales', 'designer', 'client', 'workshop_operator')
def list_notifications():
    items = db.session.scalars(
        db.select(Notification).where(Notification.user_id == current_user().id).order_by(Notification.id.desc()).limit(50)
    ).all()
    return jsonify({'items': [item.to_dict() for item in items], 'mode': 'api'})


@notifications_bp.patch('/<int:notification_id>/read')
@roles_required('admin', 'sales', 'designer', 'client', 'workshop_operator')
def mark_read(notification_id):
    item = db.session.scalar(db.select(Notification).where(Notification.id == notification_id, Notification.user_id == current_user().id))
    if not item:
        return jsonify({'message': 'Notification not found.'}), 404
    item.is_read = True
    db.session.commit()
    return jsonify({'item': item.to_dict(), 'mode': 'api'})


@notifications_bp.post('/<int:notification_id>/deliver')
@roles_required('admin', 'sales', 'designer', 'client', 'workshop_operator')
def deliver(notification_id):
    item = db.session.scalar(db.select(Notification).where(Notification.id == notification_id, Notification.user_id == current_user().id))
    if not item:
        return jsonify({'message': 'Notification not found.'}), 404
    payload = request.get_json(silent=True) or {}
    channel = str(payload.get('channel', '')).strip().lower()
    recipient = str(payload.get('recipient') or (current_user().email if channel == 'email' else '')).strip()
    if channel not in {'email', 'whatsapp', 'sms'} or not recipient:
        return jsonify({'message': 'Choose email, WhatsApp or SMS and provide a recipient.'}), 400
    delivery = NotificationDelivery(notification_id=item.id, channel=channel, recipient=recipient, status='queued', next_attempt_at=datetime.now(timezone.utc))
    item.delivery_status = 'queued'
    db.session.add(delivery); db.session.flush()
    job = create_background_job(current_app._get_current_object(), 'notification-delivery', current_user().active_tenant_id, current_user().id, {'delivery_id': delivery.id})
    record_audit(current_user().id, 'Notification delivery queued', 'notification', item.id, f'{channel} to {recipient}'); db.session.commit(); enqueue_job(current_app._get_current_object(), job.id)
    return jsonify({'item': delivery.to_dict(), 'job': job.to_dict(), 'mode': 'api'}), 202


@notifications_bp.post('/deliveries/<int:delivery_id>/retry')
@roles_required('admin', 'sales', 'designer', 'client', 'workshop_operator')
def retry_delivery(delivery_id):
    delivery = db.session.get(NotificationDelivery, delivery_id)
    if not delivery:
        return jsonify({'message': 'Delivery record not found.'}), 404
    if current_user().role != 'admin' and delivery.notification.user_id != current_user().id:
        return jsonify({'message': 'You do not have access to this delivery.'}), 403
    if delivery.status == 'sent':
        return jsonify({'item': delivery.to_dict(), 'mode': 'api', 'idempotent': True})
    delivery.status = 'queued'
    delivery.next_attempt_at = datetime.now(timezone.utc)
    job = create_background_job(current_app._get_current_object(), 'notification-delivery', delivery.tenant_id, current_user().id, {'delivery_id': delivery.id})
    record_audit(current_user().id, 'Notification delivery retry queued', 'notification_delivery', delivery.id, delivery.channel); db.session.commit(); enqueue_job(current_app._get_current_object(), job.id)
    return jsonify({'item': delivery.to_dict(), 'job': job.to_dict(), 'mode': 'api'}), 202


@notifications_bp.post('/deliveries/retry-pending')
@roles_required('admin')
def retry_pending():
    job = create_background_job(current_app._get_current_object(), 'notification-retry', current_user().active_tenant_id, current_user().id, next_run_at=datetime.now(timezone.utc))
    db.session.commit(); enqueue_job(current_app._get_current_object(), job.id)
    return jsonify({'job': job.to_dict(), 'count': 0, 'mode': 'api', 'queued': True}), 202


def _parse_scheduled_for(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        raise ValueError('scheduled_for must be a valid ISO-8601 timestamp.')
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


@notifications_bp.post('/schedule')
@roles_required('admin', 'sales')
def schedule():
    payload = request.get_json(silent=True) or {}
    title = str(payload.get('title', '')).strip()
    body = str(payload.get('body', '')).strip()
    channel = str(payload.get('channel', 'in_app')).strip().lower()
    if not title or not body:
        return jsonify({'message': 'Title and body are required.'}), 400
    if channel not in {'in_app', 'email', 'whatsapp', 'sms'}:
        return jsonify({'message': 'Channel must be in_app, email, WhatsApp or SMS.'}), 400
    try:
        scheduled_for = _parse_scheduled_for(payload.get('scheduled_for'))
        users = db.session.scalars(
            db.select(User).where(
                User.role.in_(payload.get('roles') if isinstance(payload.get('roles'), list) and payload.get('roles') else ['admin', 'sales', 'designer']),
                User.is_active.is_(True),
            )
        ).all()
        items = [schedule_notification(
                user.id,
                title,
                body,
                channel,
                str(payload.get('recipient') or user.email),
                scheduled_for,
                related_type=str(payload.get('related_type', '')).strip(),
                related_id=str(payload.get('related_id', '')).strip(),
            ) for user in users]
    except ValueError as exc:
        return jsonify({'message': str(exc)}), 400
    job = create_background_job(current_app._get_current_object(), 'notification-dispatch', current_user().active_tenant_id, current_user().id, {'notification_ids': [item.id for item in items]}, next_run_at=scheduled_for)
    db.session.commit(); enqueue_job(current_app._get_current_object(), job.id)
    record_audit(current_user().id, 'Notification scheduled', 'notification', '', f'{len(items)} recipient(s) via {channel}')
    db.session.commit()
    return jsonify({'items': [item.to_dict() for item in items], 'count': len(items), 'job': job.to_dict(), 'mode': 'api'}), 201


@notifications_bp.post('/process-scheduled')
@roles_required('admin')
def process_scheduled():
    job = create_background_job(current_app._get_current_object(), 'notification-dispatch', current_user().active_tenant_id, current_user().id, next_run_at=datetime.now(timezone.utc))
    db.session.commit(); enqueue_job(current_app._get_current_object(), job.id)
    return jsonify({'job': job.to_dict(), 'count': 0, 'mode': 'api', 'queued': True}), 202


@notifications_bp.post('/webhooks/<provider>')
def delivery_webhook(provider):
    raw_body = request.get_data(cache=True)
    if not verify_notification_webhook_signature(raw_body, request.headers):
        return jsonify({'message': 'Invalid notification webhook signature.'}), 401
    payload = request.get_json(silent=True) or request.form.to_dict()
    event = normalize_delivery_webhook(payload)
    if not event['provider_message_id']:
        return jsonify({'message': 'Provider message id is required.'}), 400
    delivery = db.session.scalar(db.select(NotificationDelivery).where(NotificationDelivery.provider_message_id == event['provider_message_id']))
    if not delivery:
        return jsonify({'message': 'Notification delivery not found.'}), 404
    set_current_tenant(delivery.tenant_id)
    if delivery.status != 'delivered' or event['status'] == 'delivered':
        delivery.status = event['status']
        if event['error']:
            delivery.error = event['error']
        elif event['status'] in {'sent', 'delivered'}:
            delivery.error = ''
        delivery.attempted_at = datetime.now(timezone.utc)
        delivery.notification.delivery_status = delivery.status
        db.session.commit()
    return jsonify({'item': delivery.to_dict(), 'provider': provider, 'mode': 'api'})


@notifications_bp.post('/broadcast')
@roles_required('admin', 'sales')
def broadcast_notification():
    payload = request.get_json(silent=True) or {}; title = str(payload.get('title', '')).strip(); body = str(payload.get('body', '')).strip(); channel = str(payload.get('channel', 'in_app')).lower()
    if not title or not body: return jsonify({'message': 'Title and body are required.'}), 400
    if channel not in {'in_app', 'email', 'whatsapp', 'sms'}: return jsonify({'message': 'Channel must be in_app, email, WhatsApp or SMS.'}), 400
    roles = payload.get('roles') if isinstance(payload.get('roles'), list) else ['admin', 'sales', 'designer']
    users = db.session.scalars(db.select(User).where(User.role.in_(roles), User.is_active.is_(True))).all(); items = []; deliveries = []; jobs = []
    for user in users:
        item = Notification(user_id=user.id, type='broadcast', channel=channel, title=title, body=body, related_type=str(payload.get('related_type', '')).strip(), related_id=str(payload.get('related_id', '')).strip())
        db.session.add(item); db.session.flush(); items.append(item)
        if channel != 'in_app':
            delivery = NotificationDelivery(notification_id=item.id, channel=channel, recipient=user.email if channel == 'email' else str(payload.get('recipient') or user.email), status='queued', next_attempt_at=datetime.now(timezone.utc))
            item.delivery_status = 'queued'; db.session.add(delivery); db.session.flush(); deliveries.append(delivery)
            jobs.append(create_background_job(current_app._get_current_object(), 'notification-delivery', current_user().active_tenant_id, current_user().id, {'delivery_id': delivery.id}))
    db.session.commit()
    for job in jobs: enqueue_job(current_app._get_current_object(), job.id)
    record_audit(current_user().id, 'Notification broadcast queued', 'notification', '', f'{len(items)} recipients via {channel}'); db.session.commit()
    return jsonify({'items': [item.to_dict() for item in items], 'deliveries': [item.to_dict() for item in deliveries], 'jobs': [job.to_dict() for job in jobs], 'mode': 'api', 'queued': True})


@notifications_bp.get('/delivery-summary')
@roles_required('admin', 'sales')
def delivery_summary():
    deliveries = db.session.scalars(db.select(NotificationDelivery).order_by(NotificationDelivery.id.desc()).limit(500)).all()
    statuses = ['sent', 'pending', 'pending_configuration', 'failed']
    return jsonify({'summary': {status: sum(item.status == status for item in deliveries) for status in statuses}, 'items': [item.to_dict() for item in deliveries[:50]], 'mode': 'api'})
