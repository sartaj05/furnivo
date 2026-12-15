import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import create_access_token, jwt_required
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash
from ..extensions import db
from ..models import LoginAttempt, MfaChallenge, MfaSetting, PasswordResetToken, RefreshSession, StaffInvitation, TenantMembership, User
from ..services.auth_email import auth_email_configured, send_auth_email
from ..models import utcnow
from ..tenancy import set_public_tenant
from ..utils import current_user, roles_required

auth_bp = Blueprint('auth', __name__)
_failed_logins = {}


def token_hash(value): return hashlib.sha256(value.encode()).hexdigest()


def auth_payload(user, status=200):
    token = create_access_token(
        identity=str(user.id),
        additional_claims={'role': user.role, 'name': user.name},
    )
    raw_refresh = secrets.token_urlsafe(48)
    session = RefreshSession(user_id=user.id, token_hash=token_hash(raw_refresh), expires_at=datetime.now(timezone.utc) + timedelta(days=current_app.config['REFRESH_TOKEN_DAYS']), user_agent=request.headers.get('User-Agent', ''), ip_address=request.remote_addr or '')
    db.session.add(session); db.session.commit()
    response = jsonify({'token': token, 'user': user.public_dict(), 'mode': 'api'})
    secure = current_app.config['ENVIRONMENT'] == 'production'
    response.set_cookie('access_token_cookie', token, httponly=True, secure=secure, samesite='Lax', max_age=int(current_app.config['JWT_ACCESS_TOKEN_EXPIRES'].total_seconds()))
    response.set_cookie('refresh_token', raw_refresh, httponly=True, secure=secure, samesite='Lax', max_age=current_app.config['REFRESH_TOKEN_DAYS'] * 86400)
    return response, status


def login_key(email):
    return f'{email}:{request.remote_addr or "unknown"}'


def login_lock(key):
    item = db.session.scalar(db.select(LoginAttempt).where(LoginAttempt.key == key))
    if not item or not item.locked_until: return None
    until = item.locked_until.replace(tzinfo=timezone.utc) if item.locked_until.tzinfo is None else item.locked_until
    if until <= datetime.now(timezone.utc):
        item.failed_attempts = 0
        item.locked_until = None
        db.session.commit()
        return None
    return item


def record_login_failure(key):
    item = db.session.scalar(db.select(LoginAttempt).where(LoginAttempt.key == key))
    if not item:
        item = LoginAttempt(key=key, failed_attempts=0)
        db.session.add(item)
    item.failed_attempts += 1
    if item.failed_attempts >= current_app.config.get('LOGIN_MAX_ATTEMPTS', 5):
        item.locked_until = datetime.now(timezone.utc) + timedelta(minutes=current_app.config.get('LOGIN_LOCKOUT_MINUTES', 15))
    db.session.commit()
    return item


def clear_login_failures(email):
    items = db.session.scalars(db.select(LoginAttempt).where(LoginAttempt.key.like(f'{email}:%'))).all()
    for item in items:
        item.failed_attempts = 0
        item.locked_until = None


def verification_link(token):
    base = current_app.config.get('PUBLIC_APP_URL', 'http://localhost:5173').rstrip('/')
    return f'{base}/#/verify-email?token={token}'


def reset_link(token):
    base = current_app.config.get('PUBLIC_APP_URL', 'http://localhost:5173').rstrip('/')
    return f'{base}/#/reset-password?token={token}'


def verification_email(user, raw_token):
    return send_auth_email(
        user.email,
        'Verify your Furnivo email address',
        f'Hello {user.name},\n\nVerify your Furnivo account using this link:\n{verification_link(raw_token)}\n\nThis link expires in 30 minutes.',
    )


@auth_bp.post('/register')
def register():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get('name', '')).strip()
    email = str(payload.get('email', '')).strip().lower()
    password = str(payload.get('password', ''))

    if len(name) < 2 or '@' not in email or len(password) < 10 or not any(char.isupper() for char in password) or not any(char.islower() for char in password) or not any(char.isdigit() for char in password):
        return jsonify({'message': 'Use a valid name, email and a 10+ character password with upper, lower and numeric characters.'}), 400

    exists = db.session.scalar(db.select(User).where(func.lower(User.email) == email))
    if exists:
        return jsonify({'message': 'An account with this email already exists.'}), 409

    requires_verification = current_app.config.get('REQUIRE_EMAIL_VERIFICATION', False)
    if requires_verification and not auth_email_configured():
        return jsonify({'message': 'Email verification is required, but the authentication email provider is not configured.'}), 503
    raw_verification = secrets.token_urlsafe(32) if requires_verification else None
    user = User(
        name=name,
        email=email,
        password_hash=generate_password_hash(password),
        role='client',
        email_verified_at=None if requires_verification else utcnow(),
        email_verification_token_hash=token_hash(raw_verification) if raw_verification else None,
        email_verification_expires_at=datetime.now(timezone.utc) + timedelta(minutes=30) if raw_verification else None,
    )
    db.session.add(user)
    tenant = set_public_tenant(db.session, current_app.config.get('PUBLIC_TENANT_SLUG', 'furnivo-demo'))
    db.session.flush()
    db.session.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role='Client', status='Active'))
    user.active_tenant_id = tenant.id
    db.session.commit()
    if raw_verification:
        try:
            verification_email(user, raw_verification)
        except Exception:
            current_app.logger.exception('Unable to deliver account verification email.')
            return jsonify({'message': 'Account created, but the verification email could not be delivered. Request a new verification email.'}), 503
        return jsonify({'message': 'Account created. Check your email to verify the account before signing in.', 'email': user.email, 'mode': 'api'}), 201
    return auth_payload(user, 201)


@auth_bp.post('/verify-email')
def verify_email():
    raw_token = str((request.get_json(silent=True) or {}).get('token', '')).strip()
    item = db.session.scalar(db.select(User).where(User.email_verification_token_hash == token_hash(raw_token))) if raw_token else None
    expiry = item.email_verification_expires_at.replace(tzinfo=timezone.utc) if item and item.email_verification_expires_at and item.email_verification_expires_at.tzinfo is None else item.email_verification_expires_at if item else None
    if not item or item.email_verified_at or not expiry or expiry <= datetime.now(timezone.utc):
        return jsonify({'message': 'This verification link is invalid or expired.'}), 400
    item.email_verified_at = utcnow()
    item.email_verification_token_hash = None
    item.email_verification_expires_at = None
    db.session.commit()
    return jsonify({'message': 'Email verified. You can now sign in.', 'mode': 'api'})


@auth_bp.post('/resend-verification')
def resend_verification():
    email = str((request.get_json(silent=True) or {}).get('email', '')).strip().lower()
    response = {'message': 'If an unverified account matches that email, verification instructions are ready.', 'mode': 'api'}
    user = db.session.scalar(db.select(User).where(func.lower(User.email) == email, User.is_active.is_(True))) if email else None
    if not user or user.email_verified_at:
        return jsonify(response)
    raw_token = secrets.token_urlsafe(32)
    user.email_verification_token_hash = token_hash(raw_token)
    user.email_verification_expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)
    db.session.commit()
    if current_app.config.get('ENVIRONMENT') != 'production':
        response['verification_token'] = raw_token
    else:
        try:
            verification_email(user, raw_token)
        except Exception:
            current_app.logger.exception('Unable to deliver account verification email.')
    return jsonify(response)


@auth_bp.post('/accept-invite')
def accept_invite():
    payload = request.get_json(silent=True) or {}
    raw_token = str(payload.get('token', '')).strip()
    password = str(payload.get('password', ''))
    invitation = db.session.scalar(db.select(StaffInvitation).where(StaffInvitation.token_hash == token_hash(raw_token))) if raw_token else None
    if not invitation or not invitation.is_valid():
        return jsonify({'message': 'This staff invitation is invalid or expired.'}), 400
    if not valid_password(password):
        return jsonify({'message': 'Use a 10+ character password with upper, lower and numeric characters.'}), 400
    if db.session.scalar(db.select(User).where(func.lower(User.email) == invitation.email)):
        return jsonify({'message': 'An account with this email already exists.'}), 409
    user = User(name=invitation.name, email=invitation.email, password_hash=generate_password_hash(password), role=invitation.role, active_tenant_id=invitation.tenant_id, email_verified_at=utcnow())
    invitation.accepted_at = datetime.now(timezone.utc)
    db.session.add(user); db.session.flush()
    db.session.add(TenantMembership(tenant_id=invitation.tenant_id, user_id=user.id, role=invitation.role.title(), status='Active'))
    db.session.commit()
    return jsonify({'message': 'Invitation accepted. You can now sign in.', 'user': user.public_dict(), 'mode': 'api'})


@auth_bp.post('/login')
def login():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get('email', '')).strip().lower()
    password = str(payload.get('password', ''))

    key = login_key(email)
    locked = login_lock(key)
    if locked:
        until = locked.locked_until.replace(tzinfo=timezone.utc) if locked.locked_until.tzinfo is None else locked.locked_until
        return jsonify({'message': 'Too many failed attempts. Try again later.', 'retry_after_seconds': max(1, int((until - datetime.now(timezone.utc)).total_seconds()))}), 429
    user = db.session.scalar(db.select(User).where(func.lower(User.email) == email))
    if not user or not user.is_active or not check_password_hash(user.password_hash, password):
        record_login_failure(key)
        return jsonify({'message': 'Invalid email or password'}), 401
    _failed_logins.pop(key, None)
    clear_login_failures(email)
    if current_app.config.get('REQUIRE_EMAIL_VERIFICATION', False) and not user.email_verified_at:
        return jsonify({'message': 'Verify your email before signing in.', 'code': 'email_verification_required'}), 403
    if user.role == 'admin' and current_app.config.get('REQUIRE_MFA_FOR_ADMIN', False):
        setting = db.session.scalar(db.select(MfaSetting).where(MfaSetting.user_id == user.id))
        if not setting or not setting.enabled: return jsonify({'message': 'MFA is required for administrator accounts.', 'code': 'mfa_setup_required'}), 403

    setting = db.session.scalar(db.select(MfaSetting).where(MfaSetting.user_id == user.id))
    if setting and setting.enabled:
        code = f'{secrets.randbelow(1000000):06d}'
        challenge = MfaChallenge(user_id=user.id, code_hash=token_hash(code), expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
        db.session.add(challenge); db.session.commit()
        payload = {'mfa_required': True, 'challenge_id': challenge.id, 'mode': 'api'}
        if current_app.config['ENVIRONMENT'] != 'production':
            payload['demo_code'] = code
        else:
            if not auth_email_configured():
                return jsonify({'message': 'MFA email delivery is not configured.'}), 503
            try:
                send_auth_email(user.email, 'Your Furnivo sign-in code', f'Your one-time Furnivo sign-in code is {code}. It expires in 5 minutes.')
            except Exception:
                current_app.logger.exception('Unable to deliver MFA email.')
                return jsonify({'message': 'The MFA code could not be delivered. Try again shortly.'}), 503
        return jsonify(payload), 202
    return auth_payload(user)


def valid_password(password):
    return len(password) >= current_app.config.get('PASSWORD_MIN_LENGTH', 10) and any(char.isupper() for char in password) and any(char.islower() for char in password) and any(char.isdigit() for char in password)


@auth_bp.post('/forgot-password')
def forgot_password():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get('email', '')).strip().lower()
    user = db.session.scalar(db.select(User).where(func.lower(User.email) == email, User.is_active.is_(True))) if email else None
    response = {'message': 'If an active account matches that email, reset instructions are ready.', 'mode': 'api'}
    if user:
        raw_token = secrets.token_urlsafe(32)
        db.session.add(PasswordResetToken(user_id=user.id, token_hash=token_hash(raw_token), expires_at=datetime.now(timezone.utc) + timedelta(minutes=30)))
        db.session.commit()
        if current_app.config['ENVIRONMENT'] != 'production':
            response['reset_token'] = raw_token
        else:
            try:
                send_auth_email(user.email, 'Reset your Furnivo password', f'Use this secure link to reset your Furnivo password:\n{reset_link(raw_token)}\n\nThis link expires in 30 minutes.')
            except Exception:
                current_app.logger.exception('Unable to deliver password reset email.')
    return jsonify(response)


@auth_bp.post('/reset-password')
def reset_password():
    payload = request.get_json(silent=True) or {}
    raw_token = str(payload.get('token', '')).strip()
    password = str(payload.get('password', ''))
    if not raw_token or not valid_password(password):
        return jsonify({'message': 'Use a valid reset token and a 10+ character password with upper, lower and numeric characters.'}), 400
    item = db.session.scalar(db.select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash(raw_token)))
    if not item or not item.is_valid() or not item.user or not item.user.is_active:
        return jsonify({'message': 'This reset link is invalid or expired.'}), 400
    item.user.password_hash = generate_password_hash(password); item.used_at = datetime.now(timezone.utc)
    clear_login_failures(item.user.email)
    now = datetime.now(timezone.utc)
    for session in db.session.scalars(db.select(RefreshSession).where(RefreshSession.user_id == item.user_id, RefreshSession.revoked_at.is_(None))).all(): session.revoked_at = now
    db.session.commit()
    return jsonify({'message': 'Password updated. You can now sign in.', 'mode': 'api'})


@auth_bp.get('/me')
@jwt_required()
def me():
    user = current_user()
    if not user or not user.is_active:
        return jsonify({'message': 'Unauthorized'}), 401
    return jsonify({'user': user.public_dict(), 'mode': 'api'})


@auth_bp.post('/refresh')
def refresh():
    raw = request.cookies.get('refresh_token') or str((request.get_json(silent=True) or {}).get('refresh_token', ''))
    session = db.session.scalar(db.select(RefreshSession).where(RefreshSession.token_hash == token_hash(raw))) if raw else None
    now = datetime.now(timezone.utc)
    expiry = session.expires_at.replace(tzinfo=timezone.utc) if session and session.expires_at and session.expires_at.tzinfo is None else session.expires_at if session else None
    if not session or session.revoked_at or expiry <= now or not session.user.is_active:
        return jsonify({'message': 'Refresh session is invalid or expired.'}), 401
    session.revoked_at = now
    return auth_payload(session.user)


@auth_bp.post('/logout')
def logout():
    raw = request.cookies.get('refresh_token') or str((request.get_json(silent=True) or {}).get('refresh_token', ''))
    session = db.session.scalar(db.select(RefreshSession).where(RefreshSession.token_hash == token_hash(raw))) if raw else None
    if session: session.revoked_at = datetime.now(timezone.utc); db.session.commit()
    response = jsonify({'ok': True, 'mode': 'api'}); response.delete_cookie('access_token_cookie'); response.delete_cookie('refresh_token'); return response


@auth_bp.post('/sessions/revoke-all')
@roles_required('admin', 'sales', 'designer', 'client')
def revoke_all_sessions():
    now = datetime.now(timezone.utc)
    for session in db.session.scalars(db.select(RefreshSession).where(RefreshSession.user_id == current_user().id, RefreshSession.revoked_at.is_(None))).all(): session.revoked_at = now
    db.session.commit(); return jsonify({'ok': True, 'mode': 'api'})


@auth_bp.get('/security')
@roles_required('admin', 'sales', 'designer', 'client')
def security_status():
    setting = db.session.scalar(db.select(MfaSetting).where(MfaSetting.user_id == current_user().id)); sessions = db.session.scalars(db.select(RefreshSession).where(RefreshSession.user_id == current_user().id).order_by(RefreshSession.id.desc()).limit(10)).all()
    return jsonify({'mfa_enabled': bool(setting and setting.enabled), 'mfa_method': setting.method if setting else None, 'sessions': [session.to_dict() for session in sessions], 'policy': {'mfa_required_for_admin': current_app.config.get('REQUIRE_MFA_FOR_ADMIN', False), 'max_login_attempts': current_app.config.get('LOGIN_MAX_ATTEMPTS', 5), 'lockout_minutes': current_app.config.get('LOGIN_LOCKOUT_MINUTES', 15), 'minimum_password_length': current_app.config.get('PASSWORD_MIN_LENGTH', 10)}, 'mode': 'api'})


@auth_bp.post('/mfa/enable')
@roles_required('admin', 'sales', 'designer', 'client')
def enable_mfa():
    setting = db.session.scalar(db.select(MfaSetting).where(MfaSetting.user_id == current_user().id))
    if not setting: setting = MfaSetting(user_id=current_user().id); db.session.add(setting)
    setting.enabled = True
    setting.method = 'email-otp' if current_app.config.get('ENVIRONMENT') == 'production' else 'demo-otp'
    db.session.commit(); return jsonify({'enabled': True, 'method': setting.method, 'message': 'MFA enabled. Future logins require a one-time code.', 'mode': 'api'})


@auth_bp.post('/mfa/disable')
@roles_required('admin', 'sales', 'designer', 'client')
def disable_mfa():
    if current_user().role == 'admin' and current_app.config.get('REQUIRE_MFA_FOR_ADMIN', False):
        return jsonify({'message': 'Administrator MFA is required by the production security policy.'}), 400
    setting = db.session.scalar(db.select(MfaSetting).where(MfaSetting.user_id == current_user().id))
    if setting: setting.enabled = False; db.session.commit()
    return jsonify({'enabled': False, 'mode': 'api'})


@auth_bp.post('/mfa/verify')
def verify_mfa():
    payload = request.get_json(silent=True) or {}; challenge = db.session.get(MfaChallenge, int(payload.get('challenge_id'))) if payload.get('challenge_id') else None
    expiry = challenge.expires_at.replace(tzinfo=timezone.utc) if challenge and challenge.expires_at and challenge.expires_at.tzinfo is None else challenge.expires_at if challenge else None
    if not challenge or challenge.consumed_at or expiry <= datetime.now(timezone.utc) or challenge.code_hash != token_hash(str(payload.get('code', '')).strip()): return jsonify({'message': 'Invalid or expired MFA code.'}), 401
    challenge.consumed_at = datetime.now(timezone.utc); db.session.commit(); return auth_payload(challenge.user)
