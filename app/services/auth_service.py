"""Authentication, registration, email verification, password reset, and MFA service."""

import re
import uuid
from datetime import timedelta

from flask import current_app

from app.constants import (
    AccountStatus,
    DEFAULT_LOCKOUT_MINUTES,
    DEFAULT_MAX_FAILED_LOGINS,
    NotificationType,
    UserRole,
)
from app.extensions import db
from app.models.user import User, UserProfile, UserSession
from app.services.fraud_service import check_duplicate_signup_ip, flag_user
from app.services.ledger_service import ensure_user_wallet
from app.services.notification_service import create_notification, send_email
from app.utils.security import (
    create_timed_token,
    generate_referral_code,
    generate_token,
    generate_totp_secret,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
    verify_timed_token,
    verify_totp,
)
from app.utils.time_utils import utcnow

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """Raised on authentication/registration validation failures."""


def _generate_unique_referral_code() -> str:
    for _ in range(20):
        code = generate_referral_code(8)
        if not db.session.query(User.id).filter_by(referral_code=code).first():
            return code
    return generate_referral_code(10)


def register_user(
    *,
    username: str,
    email: str,
    password: str,
    confirm_password: str,
    referral_code: str | None = None,
    ip_address: str | None = None,
    role: str = UserRole.USER.value,
    email_verified: bool = False,
) -> tuple[User, str]:
    """Register a new TapCash user, initialize wallet/profile, and attach 1-level referral."""
    username = (username or "").strip()
    email = (email or "").strip().lower()
    referral_code = (referral_code or "").strip().upper() or None

    if not USERNAME_RE.match(username):
        raise AuthError("Username must be 3-30 characters using letters, numbers, or underscores.")
    if not EMAIL_RE.match(email):
        raise AuthError("Please enter a valid email address.")
    if password != confirm_password:
        raise AuthError("Passwords do not match.")
    ok, msg = validate_password_strength(password)
    if not ok:
        raise AuthError(msg)

    if db.session.query(User.id).filter(db.func.lower(User.username) == username.lower()).first():
        raise AuthError("That username is already taken.")
    if db.session.query(User.id).filter_by(email=email).first():
        raise AuthError("An account with that email address already exists.")

    referrer = None
    if referral_code:
        referrer = db.session.query(User).filter_by(referral_code=referral_code).first()
        if not referrer:
            raise AuthError("Invalid referral code. Leave it blank if you don't have one.")

    user = User(
        username=username,
        email=email,
        password_hash=hash_password(password),
        role=role,
        status=AccountStatus.ACTIVE.value,
        email_verified=email_verified,
        email_verified_at=utcnow() if email_verified else None,
        referral_code=_generate_unique_referral_code(),
        referred_by_id=referrer.id if referrer else None,
        last_login_ip=ip_address,
    )
    db.session.add(user)
    db.session.flush()

    profile = UserProfile(user_id=user.id, display_name=username)
    db.session.add(profile)
    ensure_user_wallet(user.id)

    if referrer:
        from app.services.referral_service import create_referral_relationship
        create_referral_relationship(
            referrer=referrer,
            referred_user=user,
            referral_code_used=referral_code,
            signup_ip=ip_address,
        )

    create_notification(
        user_id=user.id,
        notif_type=NotificationType.WELCOME,
        title="Welcome to TapCash!",
        message="Tap. Earn. Play. Visit the Tap Game to start earning Philippine Peso rewards.",
        link_url="/game",
    )

    if not email_verified:
        create_notification(
            user_id=user.id,
            notif_type=NotificationType.EMAIL_VERIFICATION,
            title="Verify your email address",
            message="Email verification is required before submitting GCash or Maya withdrawals.",
            link_url="/settings",
        )

    check_duplicate_signup_ip(user.id, ip_address)
    db.session.commit()

    verify_token = create_email_verification_token(user)
    verify_url = f"{current_app.config['APP_URL']}/auth/verify-email/{verify_token}"
    if not email_verified:
        send_email(
            to_email=user.email,
            subject="Verify your TapCash account",
            body_text=(
                f"Hi {user.username},\n\n"
                f"Welcome to TapCash! Please verify your email address using the link below:\n"
                f"{verify_url}\n\n"
                "This link expires in 24 hours.\n"
            ),
        )
    return user, verify_token


def authenticate_user(
    identifier: str,
    password: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> User:
    """Verify credentials with account lockout protection."""
    ident = (identifier or "").strip()
    if not ident or not password:
        raise AuthError("Email/username and password are required.")

    user = (
        db.session.query(User)
        .filter(
            (db.func.lower(User.email) == ident.lower())
            | (db.func.lower(User.username) == ident.lower())
        )
        .first()
    )

    if not user or user.is_deleted:
        raise AuthError("Invalid email/username or password.")

    if user.is_locked:
        raise AuthError("Account temporarily locked due to repeated failed login attempts. Try again later.")

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= DEFAULT_MAX_FAILED_LOGINS:
            user.locked_until = utcnow() + timedelta(minutes=DEFAULT_LOCKOUT_MINUTES)
            create_notification(
                user_id=user.id,
                notif_type=NotificationType.SECURITY_ALERT,
                title="Account temporarily locked",
                message=f"Multiple failed login attempts detected. Your account is locked for {DEFAULT_LOCKOUT_MINUTES} minutes.",
                link_url="/settings",
            )
            flag_user(
                user_id=user.id,
                flag_type="repeated_failed_logins",
                details=f"Account locked after {user.failed_login_attempts} failed login attempts from {ip_address}.",
                score_delta=5,
            )
        db.session.commit()
        raise AuthError("Invalid email/username or password.")

    if user.status == AccountStatus.CLOSED.value:
        raise AuthError("This account has been closed.")

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = utcnow()
    user.last_login_ip = ip_address

    raw_token = generate_token(32)
    sess = UserSession(
        user_id=user.id,
        session_token_hash=hash_token(raw_token),
        ip_address=ip_address,
        user_agent=(user_agent or "")[:255],
        expires_at=utcnow() + current_app.config["PERMANENT_SESSION_LIFETIME"],
    )
    db.session.add(sess)
    db.session.commit()
    return user


def create_email_verification_token(user: User) -> str:
    return create_timed_token(
        current_app.config["SECRET_KEY"],
        salt="email-verify",
        data={"user_id": str(user.id), "email": user.email},
    )


def confirm_email_verification(token: str) -> User:
    data = verify_timed_token(
        current_app.config["SECRET_KEY"], salt="email-verify", token=token, max_age=86400
    )
    if not data:
        raise AuthError("Verification link is invalid or has expired.")
    user = db.session.get(User, uuid.UUID(data["user_id"]))
    if not user or user.email != data.get("email"):
        raise AuthError("Invalid verification link.")
    if not user.email_verified:
        user.email_verified = True
        user.email_verified_at = utcnow()
        db.session.commit()
    return user


def create_password_reset_token(email: str) -> str | None:
    user = db.session.query(User).filter_by(email=email.strip().lower()).first()
    if not user or user.is_deleted:
        return None
    token = create_timed_token(
        current_app.config["SECRET_KEY"],
        salt="password-reset",
        data={"user_id": str(user.id), "ph": user.password_hash[-16:]},
    )
    reset_url = f"{current_app.config['APP_URL']}/auth/reset-password/{token}"
    send_email(
        to_email=user.email,
        subject="Reset your TapCash password",
        body_text=(
            f"Hi {user.username},\n\n"
            f"Reset your password using the link below (expires in 1 hour):\n"
            f"{reset_url}\n\n"
            "If you did not request this, you can safely ignore this email.\n"
        ),
    )
    return token


def reset_password_with_token(token: str, new_password: str, confirm_password: str) -> User:
    data = verify_timed_token(
        current_app.config["SECRET_KEY"], salt="password-reset", token=token, max_age=3600
    )
    if not data:
        raise AuthError("Password reset link is invalid or has expired.")
    user = db.session.get(User, uuid.UUID(data["user_id"]))
    if not user or user.password_hash[-16:] != data.get("ph"):
        raise AuthError("Password reset link is no longer valid.")
    if new_password != confirm_password:
        raise AuthError("Passwords do not match.")
    ok, msg = validate_password_strength(new_password)
    if not ok:
        raise AuthError(msg)

    user.password_hash = hash_password(new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    # Revoke active sessions
    db.session.query(UserSession).filter_by(user_id=user.id, is_revoked=False).update(
        {"is_revoked": True}
    )
    create_notification(
        user_id=user.id,
        notif_type=NotificationType.SECURITY_ALERT,
        title="Password changed",
        message="Your password was successfully reset. All other active sessions have been revoked.",
        link_url="/settings",
    )
    db.session.commit()
    return user


def start_mfa_setup(user: User) -> str:
    if not user.mfa_secret:
        user.mfa_secret = generate_totp_secret()
        db.session.commit()
    return user.mfa_secret


def enable_mfa(user: User, code: str) -> bool:
    if not user.mfa_secret or not verify_totp(user.mfa_secret, code):
        return False
    user.mfa_enabled = True
    db.session.commit()
    return True
