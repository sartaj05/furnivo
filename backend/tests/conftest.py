import pytest
from pathlib import Path
import tempfile
from backend.app import create_app

TEST_ROOT = Path(__file__).resolve().parent


class TestConfig:
    TESTING = True
    SECRET_KEY = 'test-secret-key-for-tests-only'
    JWT_SECRET_KEY = 'test-jwt-secret-key-for-tests-only'
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    FRONTEND_ORIGINS = ['*']
    AUTO_SEED = True
    RATE_LIMIT_PER_MINUTE = 1000
    DEFAULT_DEPOSIT_PERCENT = 30
    APP_VERSION = 'test'
    ENVIRONMENT = 'test'
    BACKGROUND_JOB_MODE = 'thread'
    WORKER_POLL_INTERVAL_SECONDS = 0.5
    REFRESH_TOKEN_DAYS = 30
    JWT_ACCESS_TOKEN_EXPIRES = __import__('datetime').timedelta(hours=1)
    JWT_TOKEN_LOCATION = ['headers', 'cookies']
    # Keep generated test artifacts out of the repository. This also avoids
    # Windows file-lock/permission issues when the test suite is rerun.
    BACKUP_FOLDER = str(Path(tempfile.gettempdir()) / 'furnivo-test-backups')
    UPLOAD_FOLDER = str(Path(tempfile.gettempdir()) / 'furnivo-test-uploads')


@pytest.fixture()
def app():
    return create_app(TestConfig)


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def admin_headers(client):
    response = client.post('/api/auth/login', json={'email': 'admin@furnivo.demo', 'password': 'admin123'})
    return {'Authorization': f"Bearer {response.json['token']}"}
