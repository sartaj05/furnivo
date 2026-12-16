import logging
import os
import signal
from threading import Event

from .app import app
from .services.jobs import run_worker, worker_status


def main():
    stop_event = Event()

    def stop_worker(_signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, stop_worker)
    signal.signal(signal.SIGINT, stop_worker)

    status = worker_status(app.config)
    logging.getLogger(__name__).info('Furnivo external worker started: %s', status)
    run_worker(
        app,
        poll_interval=app.config.get('WORKER_POLL_INTERVAL_SECONDS', 5),
        once=app.config.get('WORKER_ONCE', str(os.getenv('WORKER_ONCE', 'false')).lower() == 'true'),
        stop_event=stop_event,
    )


if __name__ == '__main__':
    main()
