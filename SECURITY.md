# Security & Anti-Fraud Architecture

## Authentication & Access Control
- **Password Hashing**: Argon2id (`argon2-cffi`, time_cost=2, memory_cost=65536 KiB).
- **Password Policy**: 8–128 characters, uppercase, lowercase, digit, special character, common password denylist.
- **Account Lockout**: Automatic 15-minute lock after 5 consecutive failed login attempts.
- **Admin MFA**: RFC 6238 TOTP required for admin endpoints (`ADMIN_MFA_REQUIRED=true` in production).
- **RBAC**: `user`, `support_admin`, `operations_admin`, `finance_admin`, `super_admin`. Ordinary users receive HTTP `403` on all `/admin` endpoints.
- **Cookies**: `HttpOnly`, `SameSite=Lax`, `Secure` (production HTTPS).

## Application Security
- CSRF protection via Flask-WTF across HTML forms and API JSON endpoints (`X-CSRFToken`).
- SQLAlchemy parameterized queries (prevents SQL injection).
- Jinja2 auto-escaping (prevents XSS).
- Security headers: `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and `Strict-Transport-Security` (production).
- Environment-variable secret management; zero hardcoded production credentials.

## Anti-Fraud & Game Integrity
- Authenticated, expiring tap sessions with HMAC-SHA256 batch signatures.
- Strictly increasing sequence numbers & unique idempotency keys.
- Server-side batch caps, burst-rate checks, and daily `Asia/Manila` allowance enforcement.
- Aggregated batch storage in `tap_records`.
- Duplicate IP & shared GCash/Maya payout account hash detection.
- **Manual Review Principle**: Fraud signals raise a `FraudFlag` and increment `risk_score`; TapCash **never** automatically confiscates legitimate user balances based solely on an unverified automated signal.

## Privacy (Philippines Data Privacy Act Alignment)
- Masked GCash/Maya numbers and emails in UI and notifications.
- Service worker explicitly excludes `/api/`, `/admin`, `/wallet`, `/withdraw`, `/transactions`, and `/auth` from offline caches.
- Passwords, secret keys, and full payment credentials are never written to notifications or logs.
