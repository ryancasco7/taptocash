# TapCash — Tap. Earn. Play.

Complete full-stack **Tap-to-Earn Gaming and Rewards Platform** built for the Philippines (Currency: Philippine Peso `PHP`, Timezone: `Asia/Manila`).

## Highlights

- **Backend**: Python 3.12+, Flask (Application Factory), SQLAlchemy 2.0, Flask-Migrate (Alembic), Flask-Login, Flask-WTF (CSRF), Flask-Limiter, Pydantic v2, Celery + Redis.
- **Database**: PostgreSQL in production (`psycopg2-binary`), cross-dialect UUID primary keys, 30 domain tables, immutable double-entry ledger.
- **Frontend**: Responsive dark navy & deep purple gaming-fintech UI with Tailwind CSS, Alpine.js, Lucide icons, Chart.js, and installable **PWA** (Manifest + Service Worker + Offline fallback).
- **Security**: Argon2id password hashing, TOTP MFA for admins, HMAC-SHA256 signed tap batches, idempotency keys, account lockout protection, RBAC across 5 roles, immutable audit logging, and strict CSP/security headers.
- **Financial Responsibility**: Integer reward units (`1 unit = ₱0.0001`), policy-gated advertising abstraction, honest unconfigured GCash/Maya payment adapters (never fabricates payouts), reward reserve/budget controls, and full CSV/Excel reporting.

## Quick Start (Local Development)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Run migrations and seed safe defaults (settings, system ledger accounts, ClickerBots, achievements)
export FLASK_APP=wsgi:app
export FLASK_ENV=development
export DATABASE_URL=sqlite:///tapcash_dev.db
flask db upgrade
flask bootstrap

# Create your first Super Admin account
flask create-admin

# Start development server
flask run --host=0.0.0.0 --port=5000
```

## Quick Start (Docker Compose — Production Stack)

```bash
cp .env.example .env
# Edit .env with strong SECRET_KEY, TAP_SIGNING_SECRET, WEBHOOK_SIGNING_SECRET, and PostgreSQL password
docker compose up --build -d
docker compose exec web flask create-admin
```

Visit `http://localhost` (proxied via Nginx).

## Running Automated Tests

```bash
.venv/bin/pytest
```

## Documentation Index

1. [INSTALLATION.md](INSTALLATION.md) — Beginner-friendly setup guide
2. [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) — All 30 tables & Mermaid ERD
3. [API_DOCUMENTATION.md](API_DOCUMENTATION.md) — REST API v1 reference
4. [ADMIN_GUIDE.md](ADMIN_GUIDE.md) — Admin console, RBAC, and MFA operations
5. [USER_GUIDE.md](USER_GUIDE.md) — Playing, referrals, ClickerBots, withdrawals
6. [SECURITY.md](SECURITY.md) — Threat controls, anti-fraud, Philippine privacy alignment
7. [DEPLOYMENT.md](DEPLOYMENT.md) — Docker, Nginx, HTTPS, backups & disaster recovery
8. [FINANCIAL_LOGIC.md](FINANCIAL_LOGIC.md) — Double-entry ledger & net operating result formula
9. [ADVERTISING_INTEGRATION.md](ADVERTISING_INTEGRATION.md) — Policy-gated ad provider rules
10. [TESTING_REPORT.md](TESTING_REPORT.md) — Automated test coverage and results