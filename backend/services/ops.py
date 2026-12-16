import hashlib
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse


def _database_uri(app):
    return str(app.config.get('SQLALCHEMY_DATABASE_URI', ''))


def _retention_days(app):
    try:
        return max(1, int(app.config.get('BACKUP_RETENTION_DAYS', os.getenv('BACKUP_RETENTION_DAYS', '30'))))
    except (TypeError, ValueError):
        return 30


def _backup_bucket(app):
    return str(app.config.get('BACKUP_S3_BUCKET') or os.getenv('BACKUP_S3_BUCKET', '')).strip()


def _backup_prefix(app):
    return str(app.config.get('BACKUP_S3_PREFIX') or os.getenv('BACKUP_S3_PREFIX', 'furnivo/database')).strip('/')


def _safe_filename(filename):
    value = str(filename or '')
    path = Path(value)
    return value if value and path.name == value and value not in {'.', '..'} else None


def _s3_client(app):
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError('boto3 is required for durable backup storage.') from exc
    kwargs = {}
    region = str(app.config.get('BACKUP_S3_REGION') or os.getenv('BACKUP_S3_REGION', '')).strip()
    endpoint = str(app.config.get('BACKUP_S3_ENDPOINT_URL') or os.getenv('BACKUP_S3_ENDPOINT_URL', '')).strip()
    if region:
        kwargs['region_name'] = region
    if endpoint:
        kwargs['endpoint_url'] = endpoint
    return boto3.client('s3', **kwargs)


def _s3_key(app, filename):
    prefix = _backup_prefix(app)
    return f'{prefix}/{filename}' if prefix else filename


def _s3_configured(app):
    return bool(_backup_bucket(app))


def _production_like(app):
    return str(app.config.get('ENVIRONMENT', os.getenv('ENVIRONMENT', 'development'))).lower() in {'staging', 'production'}


def _backup_target(app, suffix):
    folder = Path(app.config['BACKUP_FOLDER'])
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    return folder / f'furnivo-{stamp}{suffix}'


def _prune_local_backups(app, cutoff):
    folder = Path(app.config['BACKUP_FOLDER'])
    removed = 0
    for path in folder.iterdir() if folder.exists() else []:
        if not path.is_file() or path.name == '.gitkeep':
            continue
        if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < cutoff:
            path.unlink()
            removed += 1
    return removed


def _prune_remote_backups(app, cutoff):
    if not _s3_configured(app):
        return 0
    client = _s3_client(app)
    bucket = _backup_bucket(app)
    prefix = f'{_backup_prefix(app)}/' if _backup_prefix(app) else ''
    removed = 0
    paginator = client.get_paginator('list_objects_v2')
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get('Contents', []):
            modified = item.get('LastModified')
            if modified and modified < cutoff:
                client.delete_object(Bucket=bucket, Key=item['Key'])
                removed += 1
    return removed


def prune_backups(app):
    cutoff = datetime.now(timezone.utc) - timedelta(days=_retention_days(app))
    return {
        'local_removed': _prune_local_backups(app, cutoff),
        'remote_removed': _prune_remote_backups(app, cutoff),
        'retention_days': _retention_days(app),
    }


def _upload_backup(app, target):
    bucket = _backup_bucket(app)
    if not bucket:
        if _production_like(app):
            raise RuntimeError('BACKUP_S3_BUCKET is required for durable production backups.')
        return {'storage': 'local', 's3_key': ''}
    client = _s3_client(app)
    key = _s3_key(app, target.name)
    extra_args = {'ServerSideEncryption': os.getenv('BACKUP_S3_SSE', 'AES256')}
    client.upload_file(str(target), bucket, key, ExtraArgs=extra_args)
    return {'storage': 's3', 's3_key': key, 'bucket': bucket}


def backup_database(app):
    uri = _database_uri(app)
    if uri.startswith('sqlite:///'):
        source = Path(uri.replace('sqlite:///', '', 1))
        if not source.is_absolute():
            source = Path(app.root_path).parent / source
        if not source.exists():
            raise RuntimeError('SQLite database file does not exist yet.')
        target = _backup_target(app, '.db')
        shutil.copy2(source, target)
    elif uri.startswith(('postgresql://', 'postgresql+psycopg://', 'postgres://')):
        target = _backup_target(app, '.dump')
        try:
            subprocess.run(['pg_dump', uri, '--format=custom', '--file', str(target)], check=True, capture_output=True, text=True, timeout=120)
        except FileNotFoundError as exc:
            raise RuntimeError('pg_dump is required for PostgreSQL backups.') from exc
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(exc.stderr.strip() or 'PostgreSQL backup failed.') from exc
    elif uri.startswith(('mysql://', 'mysql+pymysql://')):
        target = _backup_target(app, '.sql')
        parsed = urlparse(uri.replace('mysql+pymysql://', 'mysql://', 1))
        database = parsed.path.lstrip('/')
        command = ['mysqldump', f'--host={parsed.hostname}', f'--port={parsed.port or 3306}', f'--user={parsed.username}', database]
        try:
            with target.open('w', encoding='utf-8') as stream:
                subprocess.run(command, stdout=stream, stderr=subprocess.PIPE, check=True, text=True, timeout=120)
        except FileNotFoundError as exc:
            raise RuntimeError('mysqldump is required for MySQL backups.') from exc
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(exc.stderr.strip() or 'MySQL backup failed.') from exc
    else:
        raise RuntimeError('Unsupported database backup driver.')

    storage = _upload_backup(app, target)
    retention = prune_backups(app)
    return {
        'filename': target.name,
        'path': str(target),
        'size_bytes': target.stat().st_size,
        'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
        'created_at': datetime.now(timezone.utc).isoformat(),
        **storage,
        'retention': retention,
    }


def list_backups(app):
    folder = Path(app.config['BACKUP_FOLDER'])
    folder.mkdir(parents=True, exist_ok=True)
    items = []
    local_names = set()
    for path in sorted(folder.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if not path.is_file() or path.name == '.gitkeep':
            continue
        local_names.add(path.name)
        items.append({'filename': path.name, 'size_bytes': path.stat().st_size, 'created_at': datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(), 'storage': 's3' if _s3_configured(app) else 'local'})
    if _s3_configured(app):
        client = _s3_client(app)
        prefix = f'{_backup_prefix(app)}/' if _backup_prefix(app) else ''
        for page in client.get_paginator('list_objects_v2').paginate(Bucket=_backup_bucket(app), Prefix=prefix):
            for item in page.get('Contents', []):
                filename = item['Key'].rsplit('/', 1)[-1]
                if filename in local_names:
                    continue
                items.append({'filename': filename, 'size_bytes': item.get('Size', 0), 'created_at': item['LastModified'].astimezone(timezone.utc).isoformat() if item.get('LastModified') else '', 'storage': 's3'})
    return sorted(items, key=lambda item: item.get('created_at', ''), reverse=True)


def backup_path(app, filename):
    filename = _safe_filename(filename)
    if not filename:
        return None
    folder = Path(app.config['BACKUP_FOLDER']).resolve()
    candidate = (folder / filename).resolve()
    if candidate.parent != folder or not candidate.is_file():
        return None
    return candidate


def _materialize_backup(app, filename):
    local = backup_path(app, filename)
    if local:
        return local
    filename = _safe_filename(filename)
    if not filename or not _s3_configured(app):
        return None
    target = Path(app.config['BACKUP_FOLDER']).resolve() / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        _s3_client(app).download_file(_backup_bucket(app), _s3_key(app, filename), str(target))
    except Exception:
        if target.exists():
            target.unlink()
        return None
    return target if target.is_file() else None


def verify_backup(app, filename):
    path = _materialize_backup(app, filename)
    if not path:
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {'filename': path.name, 'size_bytes': path.stat().st_size, 'sha256': digest, 'valid': path.stat().st_size > 0, 'storage': 's3' if _s3_configured(app) else 'local'}


def restore_test_backup(app, filename):
    path = _materialize_backup(app, filename)
    if not path:
        return None
    uri = _database_uri(app)
    if uri.startswith('sqlite:///'):
        try:
            with sqlite3.connect(path) as connection:
                result = connection.execute('PRAGMA integrity_check').fetchone()[0]
                tables = connection.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            raise RuntimeError(f'SQLite restore verification failed: {exc}') from exc
        return {'filename': path.name, 'valid': result == 'ok', 'mode': 'sqlite_integrity_check', 'tables': int(tables), 'detail': result}
    if uri.startswith(('postgresql://', 'postgresql+psycopg://', 'postgres://')):
        try:
            result = subprocess.run(['pg_restore', '--list', str(path)], check=True, capture_output=True, text=True, timeout=120)
        except FileNotFoundError as exc:
            raise RuntimeError('pg_restore is required for PostgreSQL restore verification.') from exc
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(exc.stderr.strip() or 'PostgreSQL restore verification failed.') from exc
        entries = [line for line in result.stdout.splitlines() if line.strip() and not line.startswith(';')]
        return {'filename': path.name, 'valid': bool(entries), 'mode': 'pg_restore_list', 'entries': len(entries)}
    if uri.startswith(('mysql://', 'mysql+pymysql://')):
        return {'filename': path.name, 'valid': path.stat().st_size > 0, 'mode': 'mysql_dump_integrity', 'detail': 'Non-empty SQL dump; run mysql import against staging for a full restore drill.'}
    raise RuntimeError('Unsupported database restore verification driver.')


def restore_backup(app, filename):
    uri = _database_uri(app)
    if not uri.startswith('sqlite:///') or uri.endswith(':memory:'):
        raise RuntimeError('Automatic restore is available for SQLite. Use the restore-test endpoint before pg_restore or mysql import against staging.')
    source = _materialize_backup(app, filename)
    if not source:
        raise FileNotFoundError('Backup file not found.')
    target = Path(uri.replace('sqlite:///', '', 1))
    if not target.is_absolute():
        target = Path(app.root_path).parent / target
    safety = backup_database(app)
    shutil.copy2(source, target)
    return {'restored': source.name, 'target': str(target), 'safety_backup': safety['filename'], 'restored_at': datetime.now(timezone.utc).isoformat()}
