import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _database_uri():
    url = os.getenv('DATABASE_URL', f"sqlite:///{BASE_DIR / 'furnivo.db'}")
    # Normalize legacy Heroku-style PostgreSQL URLs.
    if url.startswith('postgres://'):
        url = url.replace('postgres://', 'postgresql://', 1)
    return url


class Config:
    APP_VERSION = os.getenv('APP_VERSION', 'furnivo-v3')
    ENVIRONMENT = os.getenv('ENVIRONMENT', 'development')
    SECRET_KEY = os.getenv('SECRET_KEY', 'local-development-secret-change-before-production-please')
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY', 'local-jwt-secret-change-before-production-please')
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(seconds=int(os.getenv('JWT_ACCESS_TOKEN_EXPIRES', '3600')))
    REFRESH_TOKEN_DAYS = int(os.getenv('REFRESH_TOKEN_DAYS', '30'))
    JWT_TOKEN_LOCATION = ['headers', 'cookies']
    JWT_COOKIE_SECURE = os.getenv('ENVIRONMENT', 'development') == 'production'
    MAX_CONTENT_LENGTH = int(os.getenv('MAX_CONTENT_LENGTH', str(8 * 1024 * 1024)))
    UPLOAD_FOLDER = os.getenv('UPLOAD_FOLDER', str(BASE_DIR / 'uploads'))
    FRONTEND_ORIGINS = [
        origin.strip()
        for origin in os.getenv('FRONTEND_ORIGINS', '*').split(',')
        if origin.strip()
    ]
    CLOUDINARY_URL = os.getenv('CLOUDINARY_URL', '')
    CLOUDINARY_FOLDER = os.getenv('CLOUDINARY_FOLDER', 'furnivo')
    REQUIRE_CLOUD_STORAGE = os.getenv('REQUIRE_CLOUD_STORAGE', 'true' if ENVIRONMENT in {'staging', 'production'} else 'false').lower() == 'true'
    AUTO_SEED = os.getenv('AUTO_SEED', 'true').lower() == 'true'
    RATE_LIMIT_PER_MINUTE = int(os.getenv('RATE_LIMIT_PER_MINUTE', '120'))
    DEFAULT_DEPOSIT_PERCENT = int(os.getenv('DEFAULT_DEPOSIT_PERCENT', '30'))
    PUBLIC_TENANT_SLUG = os.getenv('PUBLIC_TENANT_SLUG', 'furnivo-demo')
    PUBLIC_APP_URL = os.getenv('PUBLIC_APP_URL', 'http://localhost:5173')
    REQUIRE_EMAIL_VERIFICATION = os.getenv('REQUIRE_EMAIL_VERIFICATION', 'true' if ENVIRONMENT == 'production' else 'false').lower() == 'true'
    REQUIRE_MFA_FOR_ADMIN = os.getenv('REQUIRE_MFA_FOR_ADMIN', 'true' if ENVIRONMENT == 'production' else 'false').lower() == 'true'
    BACKUP_FOLDER = os.getenv('BACKUP_FOLDER', str(BASE_DIR / 'backups'))
    BACKUP_RETENTION_DAYS = int(os.getenv('BACKUP_RETENTION_DAYS', '30'))
    BACKUP_S3_BUCKET = os.getenv('BACKUP_S3_BUCKET', '')
    BACKUP_S3_PREFIX = os.getenv('BACKUP_S3_PREFIX', 'furnivo/database').strip('/')
    BACKUP_S3_REGION = os.getenv('BACKUP_S3_REGION', '')
    BACKUP_S3_ENDPOINT_URL = os.getenv('BACKUP_S3_ENDPOINT_URL', '')
    EINVOICE_PROVIDER = os.getenv('EINVOICE_PROVIDER', 'demo')
    BACKGROUND_JOB_MODE = os.getenv('BACKGROUND_JOB_MODE', 'thread').lower()
    WORKER_POLL_INTERVAL_SECONDS = float(os.getenv('WORKER_POLL_INTERVAL_SECONDS', '5'))
    WORKER_ONCE = os.getenv('WORKER_ONCE', 'false').lower() == 'true'
    WORKER_MAX_ATTEMPTS = int(os.getenv('WORKER_MAX_ATTEMPTS', '3'))
    WORKER_LOCK_TIMEOUT_SECONDS = int(os.getenv('WORKER_LOCK_TIMEOUT_SECONDS', '300'))
    WORKER_RETRY_BASE_SECONDS = int(os.getenv('WORKER_RETRY_BASE_SECONDS', '30'))
    SENTRY_DSN = os.getenv('SENTRY_DSN', '')
    SENTRY_ENVIRONMENT = os.getenv('SENTRY_ENVIRONMENT', ENVIRONMENT)
    SENTRY_TRACES_SAMPLE_RATE = float(os.getenv('SENTRY_TRACES_SAMPLE_RATE', '0.0'))
    LOGIN_MAX_ATTEMPTS = int(os.getenv('LOGIN_MAX_ATTEMPTS', '5'))
    LOGIN_LOCKOUT_MINUTES = int(os.getenv('LOGIN_LOCKOUT_MINUTES', '15'))
    PASSWORD_MIN_LENGTH = int(os.getenv('PASSWORD_MIN_LENGTH', '10'))
