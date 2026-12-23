"""Cryptographic, password hashing, MFA TOTP, and request signing utilities."""

import base64
import hashlib
import hmac
import io
import re
import secrets
from typing import Tuple

import pyotp
import qrcode
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)

# Simple common password denylist
_COMMON_PASSWORDS = {
    "password", "password123", "12345678", "123456789", "qwerty123",
    "tapcash123", "admin123", "letmein123", "welcome123",
}


def hash_password(password: str) -> str:
    """Hash a password with Argon2id."""
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against an Argon2id hash."""
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, TypeError):
        return False


def validate_password_strength(password: str) -> Tuple[bool, str]:
    """Validate password complexity requirements."""
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must be 128 characters or fewer."
    if password.lower() in _COMMON_PASSWORDS:
        return False, "This password is too common. Please choose a stronger password."
    if not re.search(r"[A-Z]", password):
        return False, "Password must include at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return False, "Password must include at least one lowercase letter."
    if not re.search(r"\d", password):
        return False, "Password must include at least one number."
    if not re.search(r"[^A-Za-z0-9]", password):
        return False, "Password must include at least one special character."
    return True, ""


def generate_token(length: int = 32) -> str:
    """Generate a URL-safe random token."""
    return secrets.token_urlsafe(length)


def generate_hex_secret(nbytes: int = 32) -> str:
    """Generate a random hexadecimal secret."""
    return secrets.token_hex(nbytes)


def generate_referral_code(length: int = 8) -> str:
    """Generate an easy-to-read uppercase referral code without ambiguous characters."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_reference(prefix: str = "TX") -> str:
    """Generate a unique human-readable reference code."""
    return f"{prefix}-{secrets.token_hex(5).upper()}"


def hash_token(token: str) -> str:
    """SHA-256 hash a token before storing in the database."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def sign_tap_batch(
    secret: str,
    session_id: str,
    sequence_number: int,
    tap_count: int,
    idempotency_key: str,
) -> str:
    """Compute HMAC-SHA256 signature for a tap batch submission."""
    message = f"{session_id}:{sequence_number}:{tap_count}:{idempotency_key}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_hmac_signature(secret: str, payload: str | bytes, signature: str) -> bool:
    """Constant-time HMAC-SHA256 verification."""
    if not secret or not signature:
        return False
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    expected = hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def create_timed_token(secret_key: str, salt: str, data: dict) -> str:
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(data, salt=salt)


def verify_timed_token(secret_key: str, salt: str, token: str, max_age: int = 86400) -> dict | None:
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        return serializer.loads(token, salt=salt, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def get_totp_uri(secret: str, email: str, issuer: str = "TapCash") -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=issuer)


def verify_totp(secret: str, code: str) -> bool:
    if not secret or not code:
        return False
    cleaned = re.sub(r"\s+", "", str(code))
    if not cleaned.isdigit() or len(cleaned) != 6:
        return False
    return pyotp.TOTP(secret).verify(cleaned, valid_window=1)


def generate_qr_data_uri(data: str) -> str:
    """Return a base64 PNG data URI for an authenticator QR code."""
    qr = qrcode.QRCode(version=1, box_size=5, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#070B18", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def mask_account_number(number: str) -> str:
    """Mask GCash/Maya phone number for safe display (e.g., 0917****678)."""
    if not number:
        return "—"
    cleaned = re.sub(r"\D", "", number)
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}{'*' * (len(cleaned) - 7)}{cleaned[-3:]}" if len(cleaned) >= 8 else f"****{cleaned[-3:]}"


def mask_email(email: str) -> str:
    """Partially mask an email address."""
    if not email or "@" not in email:
        return "—"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}***@{domain}"
    return f"{local[:2]}***@{domain}"
