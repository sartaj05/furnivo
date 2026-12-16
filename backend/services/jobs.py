import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from uuid import uuid4

from sqlalchemy import func, or_, select, update

from ..extensions import db
from ..models import BackgroundJob, Invoice, Notification, NotificationDelivery, Order, Product, utcnow
from ..tenancy import clear_current_tenant, set_current_tenant

executor = ThreadPoolExecutor(max_workers=2)


def _max_attempts(config):
    try:
        return max(1, int(config.get('WORKER_MAX_ATTEMPTS', 3)))
    except (TypeError, ValueError):
        return 3


def _lock_timeout(config):
    try:
        return max(30, int(config.get('WORKER_LOCK_TIMEOUT_SECONDS', 300)))
    except (TypeError, ValueError):
        return 300


def _retry_base_seconds(config):
    try:
        return max(1, int(config.get('WORKER_RETRY_BASE_SECONDS', 30)))
    except (TypeError, ValueError):
        return 30


def _retry_delay(config, attempt_count):
    return _retry_base_seconds(config) * (2 ** max(0, min(attempt_count - 1, 5)))


def worker_status(config):
    mode = str(config.get('BACKGROUND_JOB_MODE', 'thread')).lower()
    if mode == 'external':
        return {
            'mode': 'external',
            'provider': 'database-polling-worker',
            'capacity': 1,
            'poll_interval_seconds': float(config.get('WORKER_POLL_INTERVAL_SECONDS', 5)),
            'max_attempts': _max_attempts(config),
            'lock_timeout_seconds': _lock_timeout(config),
            'retryable': True,
        }
    return {
        'mode': mode if mode in {'thread', 'inline'} else 'thread',
        'provider': 'local-thread-pool' if mode == 'thread' else 'inline',
        'capacity': 2 if mode == 'thread' else 1,
        'max_attempts': _max_attempts(config),
        'retryable': True,
    }


def create_background_job(app, job_type, tenant_id, created_by_id, payload=None, next_run_at=None):
    item = BackgroundJob(
        job_type=job_type,
        tenant_id=tenant_id,
        created_by_id=created_by_id,
        payload_json=json.dumps(payload or {}),
        max_attempts=_max_attempts(app.config),
        next_run_at=next_run_at,
    )
    db.session.add(item)
    db.session.flush()
    return item


def _reclaim_stale_jobs(app):
    cutoff = utcnow() - timedelta(seconds=_lock_timeout(app.config))
    stale_jobs = db.session.scalars(
        select(BackgroundJob).where(
            BackgroundJob.status == 'Running',
            BackgroundJob.locked_at.is_not(None),
            BackgroundJob.locked_at < cutoff,
        )
    ).all()
    changed = 0
    for job in stale_jobs:
        job.locked_at = None
        job.locked_by = ''
        if job.attempt_count >= job.max_attempts:
            job.status = 'Failed'
            job.next_run_at = None
            job.error = 'Worker lock expired after the maximum retry attempts.'
        else:
            job.status = 'Queued'
            job.next_run_at = utcnow()
            job.error = 'Worker lock expired; job was returned to the retry queue.'
        changed += 1
    if changed:
        db.session.commit()
    return changed


def _claim_job(job_id, worker_id):
    now = utcnow()
    result = db.session.execute(
        update(BackgroundJob)
        .where(BackgroundJob.id == job_id, BackgroundJob.status == 'Queued')
        .values(
            status='Running',
            attempt_count=BackgroundJob.attempt_count + 1,
            locked_at=now,
            locked_by=worker_id,
            error='',
        )
    )
    db.session.commit()
    return result.rowcount == 1


def claim_next_job(app, worker_id):
    """Atomically claim the next eligible job for one worker lease."""
    with app.app_context():
        _reclaim_stale_jobs(app)
        now = utcnow()
        db.session.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.status == 'Queued',
                BackgroundJob.attempt_count >= BackgroundJob.max_attempts,
                or_(BackgroundJob.next_run_at.is_(None), BackgroundJob.next_run_at <= now),
            )
            .values(
                status='Failed',
                next_run_at=None,
                error='Maximum retry attempts exceeded.',
            )
        )
        db.session.commit()
        job_id = db.session.scalar(
            select(BackgroundJob.id)
            .where(
                BackgroundJob.status == 'Queued',
                BackgroundJob.attempt_count < BackgroundJob.max_attempts,
                or_(BackgroundJob.next_run_at.is_(None), BackgroundJob.next_run_at <= now),
            )
            .order_by(BackgroundJob.id)
            .limit(1)
        )
        if not job_id or not _claim_job(job_id, worker_id):
            return None
        return job_id


def execute_job(app, job_id, worker_id=None):
    with app.app_context():
        worker_id = worker_id or f'thread-{uuid4().hex}'
        if worker_id.startswith('thread-') and not _claim_job(job_id, worker_id):
            return
        job = db.session.get(BackgroundJob, job_id)
        if not job or job.status != 'Running' or job.locked_by != worker_id:
            return
        if job.tenant_id:
            set_current_tenant(job.tenant_id)
        followup_job_id = None
        try:
            time.sleep(0.05)
            if job.job_type == 'catalog-reindex':
                result = {'indexed_products': db.session.scalar(db.select(db.func.count()).select_from(Product)) or 0}
            elif job.job_type == 'report-refresh':
                result = {
                    'orders': db.session.scalar(db.select(db.func.count()).select_from(Order)) or 0,
                    'invoices': db.session.scalar(db.select(db.func.count()).select_from(Invoice)) or 0,
                }
            elif job.job_type in {'notification-dispatch', 'notification-retry', 'notification-delivery'}:
                result, followup_job_id = _execute_notification_job(app, job)
            else:
                raise ValueError('Unsupported background job type.')
            job.status = 'Complete'
            job.result_json = json.dumps(result)
            job.error = ''
            job.next_run_at = None
            job.locked_at = None
            job.locked_by = ''
            db.session.commit()
            if followup_job_id:
                enqueue_job(app, followup_job_id)
        except Exception as exc:
            job.error = str(exc)
            job.result_json = '{}'
            job.locked_at = None
            job.locked_by = ''
            if job.attempt_count < job.max_attempts:
                job.status = 'Queued'
                job.next_run_at = utcnow() + timedelta(seconds=_retry_delay(app.config, job.attempt_count))
            else:
                job.status = 'Failed'
                job.next_run_at = None
            db.session.commit()
        finally:
            clear_current_tenant()


def _queue_next_notification_retry(app, job, created_by_id):
    next_attempt_at = db.session.scalar(
        select(func.min(NotificationDelivery.next_attempt_at)).where(
            NotificationDelivery.status.in_(['pending', 'pending_configuration']),
            NotificationDelivery.attempt_count < int(os.getenv('NOTIFICATION_MAX_ATTEMPTS', '4')),
            NotificationDelivery.next_attempt_at.is_not(None),
        )
    )
    if not next_attempt_at:
        return None
    existing = db.session.scalar(
        select(BackgroundJob.id).where(
            BackgroundJob.job_type == 'notification-retry',
            BackgroundJob.status.in_(['Queued', 'Running']),
            BackgroundJob.id != job.id,
        ).limit(1)
    )
    if existing:
        return None
    followup = create_background_job(
        app,
        'notification-retry',
        job.tenant_id,
        created_by_id,
        payload={'source_job_id': job.id},
        next_run_at=next_attempt_at,
    )
    return followup.id


def _execute_notification_job(app, job):
    from .notifications import dispatch_scheduled_notifications, deliver_notification, retry_pending_deliveries

    try:
        payload = json.loads(job.payload_json or '{}')
    except (TypeError, ValueError):
        payload = {}

    if job.job_type == 'notification-dispatch':
        notification_ids = payload.get('notification_ids') if isinstance(payload.get('notification_ids'), list) else None
        items = dispatch_scheduled_notifications(notification_ids=notification_ids, limit=25)
        followup = _queue_next_notification_retry(app, job, job.created_by_id)
        return {'processed': len(items), 'notification_ids': [item.id for item in items]}, followup

    if job.job_type == 'notification-retry':
        items = retry_pending_deliveries(limit=25)
        followup = _queue_next_notification_retry(app, job, job.created_by_id)
        return {'processed': len(items), 'delivery_ids': [item.id for item in items]}, followup

    delivery_id = payload.get('delivery_id')
    delivery = db.session.get(NotificationDelivery, int(delivery_id)) if delivery_id else None
    if not delivery or not delivery.notification:
        raise ValueError('Notification delivery not found.')
    item = deliver_notification(delivery.notification, delivery.channel, delivery.recipient, existing_delivery=delivery)
    followup = _queue_next_notification_retry(app, job, job.created_by_id)
    return {'delivery_id': item.id, 'status': item.status}, followup


def enqueue_job(app, job_id):
    mode = str(app.config.get('BACKGROUND_JOB_MODE', 'thread')).lower()
    if mode == 'inline':
        execute_job(app, job_id)
        return
    if mode == 'external':
        # The external worker polls the durable BackgroundJob row. The web
        # process must not execute work in its request process.
        return
    with app.app_context():
        job = db.session.get(BackgroundJob, job_id)
        if job and job.next_run_at and job.next_run_at > utcnow():
            return
    executor.submit(execute_job, app, job_id)


def process_next_job(app, worker_id=None):
    """Claim and process one queued job for the external worker process."""
    worker_id = worker_id or f'worker-{uuid4().hex}'
    job_id = claim_next_job(app, worker_id)
    if not job_id:
        return False
    execute_job(app, job_id, worker_id=worker_id)
    return True


def run_worker(app, poll_interval=None, once=False, stop_event=None):
    """Run the database-backed worker loop outside the Flask web process."""
    interval = poll_interval
    if interval is None:
        interval = app.config.get('WORKER_POLL_INTERVAL_SECONDS', os.getenv('WORKER_POLL_INTERVAL_SECONDS', '5'))
    interval = max(0.5, float(interval))
    stop_event = stop_event or Event()
    worker_id = f'worker-{uuid4().hex}'

    while not stop_event.is_set():
        processed = process_next_job(app, worker_id=worker_id)
        if once:
            return
        if not processed:
            stop_event.wait(interval)
