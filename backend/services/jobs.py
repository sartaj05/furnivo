import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from ..extensions import db
from ..models import BackgroundJob, Invoice, Order, Product

executor = ThreadPoolExecutor(max_workers=2)


def worker_status(config):
    mode = str(config.get('BACKGROUND_JOB_MODE', 'thread')).lower()
    if mode == 'external':
        return {
            'mode': 'external',
            'provider': 'database-polling-worker',
            'capacity': 1,
            'poll_interval_seconds': float(config.get('WORKER_POLL_INTERVAL_SECONDS', 5)),
            'retryable': True,
        }
    return {
        'mode': mode if mode in {'thread', 'inline'} else 'thread',
        'provider': 'local-thread-pool' if mode == 'thread' else 'inline',
        'capacity': 2 if mode == 'thread' else 1,
        'retryable': True,
    }


def execute_job(app, job_id):
    with app.app_context():
        job = db.session.get(BackgroundJob, job_id)
        if not job: return
        try:
            job.status = 'Running'; db.session.commit(); time.sleep(0.05)
            if job.job_type == 'catalog-reindex': result = {'indexed_products': db.session.scalar(db.select(db.func.count()).select_from(Product)) or 0}
            elif job.job_type == 'report-refresh': result = {'orders': db.session.scalar(db.select(db.func.count()).select_from(Order)) or 0, 'invoices': db.session.scalar(db.select(db.func.count()).select_from(Invoice)) or 0}
            else: raise ValueError('Unsupported background job type.')
            job.status = 'Complete'; job.result_json = json.dumps(result); db.session.commit()
        except Exception as exc:
            job.status = 'Failed'; job.error = str(exc); db.session.commit()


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


def process_next_job(app):
    """Process one queued job for the external worker process."""
    with app.app_context():
        job = db.session.scalar(
            db.select(BackgroundJob)
            .where(BackgroundJob.status == 'Queued')
            .order_by(BackgroundJob.id)
        )
        if not job:
            return False
        execute_job(app, job.id)
        return True


def run_worker(app, poll_interval=None, once=False, stop_event=None):
    """Run the database-backed worker loop outside the Flask web process."""
    interval = poll_interval
    if interval is None:
        interval = app.config.get('WORKER_POLL_INTERVAL_SECONDS', os.getenv('WORKER_POLL_INTERVAL_SECONDS', '5'))
    interval = max(0.5, float(interval))
    stop_event = stop_event or Event()

    while not stop_event.is_set():
        processed = process_next_job(app)
        if once:
            return
        if not processed:
            stop_event.wait(interval)
