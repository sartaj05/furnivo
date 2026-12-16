import logging


logger = logging.getLogger(__name__)


def init_error_tracking(config):
    """Initialize Sentry when a DSN is configured.

    Local development and tests deliberately remain dependency-safe: without a
    DSN, or when the optional SDK has not been installed yet, the application
    continues to run with error tracking marked as disabled.
    """
    dsn = str(config.get('SENTRY_DSN', '') or '').strip()
    status = {
        'provider': 'sentry' if dsn else 'disabled',
        'enabled': False,
    }
    if not dsn:
        return status

    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
    except ImportError:
        logger.warning('Sentry DSN is configured but sentry-sdk is not installed.')
        status.update({'provider': 'sentry', 'error': 'sdk_not_installed'})
        return status

    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=config.get('SENTRY_ENVIRONMENT') or config.get('ENVIRONMENT', 'development'),
            integrations=[FlaskIntegration()],
            traces_sample_rate=float(config.get('SENTRY_TRACES_SAMPLE_RATE', 0.0) or 0.0),
            send_default_pii=False,
        )
    except Exception:
        logger.exception('Sentry initialization failed.')
        status.update({'provider': 'sentry', 'error': 'initialization_failed'})
        return status

    status['enabled'] = True
    return status


def capture_exception(error):
    """Capture an exception when the optional Sentry SDK is available."""
    try:
        import sentry_sdk
        sentry_sdk.capture_exception(error)
    except ImportError:
        return False
    except Exception:
        logger.exception('Error tracking capture failed.')
        return False
    return True
