import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from uuid import uuid4

from sqlalchemy import or_, select, update

from ..extensions import db
from ..models import BackgroundJob, Invoice, Order, Product, utcnow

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
        try:
            time.sleep(0.05)
            if job.job_type == 'catalog-reindex':
                result = {'indexed_products': db.session.scalar(db.select(db.func.count()).select_from(Product)) or 0}
            elif job.job_type == 'report-refresh':
                result = {
                    'orders': db.session.scalar(db.select(db.func.count()).select_from(Order)) or 0,
                    'invoices': db.session.scalar(db.select(db.func.count()).select_from(Invoice)) or 0,
                }
            else:
                raise ValueError('Unsupported background job type.')
            job.status = 'Complete'
            job.result_json = json.dumps(result)
            job.error = ''
            job.next_run_at = None
            job.locked_at = None
            job.locked_by = ''
            db.session.commit()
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


def enqueue_job(app, job_id):
    mode = str(app.config.get('BACKGROUND_JOB_MODE', 'thread')).lower()
    if mode == 'inline':
        execute_job(app, job_id)
        return
    if mode == 'external':
        # The external worker polls the durable BackgroundJob row. The web
        # process must not execute work in its request process.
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
