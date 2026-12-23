# Deployment Guide (Docker, Gunicorn, Nginx, PostgreSQL, Redis)

## 1. Prepare Environment
Copy `.env.example` to `.env` on your server and set production values:
```env
FLASK_ENV=production
APP_URL=https://tapcash.yourdomain.com
SECRET_KEY=<64-hex-random>
TAP_SIGNING_SECRET=<64-hex-random>
WEBHOOK_SIGNING_SECRET=<64-hex-random>
POSTGRES_DB=tapcash
POSTGRES_USER=tapcash
POSTGRES_PASSWORD=<strong-password>
SESSION_COOKIE_SECURE=true
```

## 2. Launch Full Stack
```bash
docker compose up --build -d
```
Services started:
- `db` — PostgreSQL 16 with persistent volume
- `redis` — Redis 7 (AOF enabled)
- `web` — Gunicorn serving TapCash Flask app (automatically runs `flask db upgrade && flask bootstrap` on startup)
- `worker` — Celery background worker
- `beat` — Celery scheduler (bot ticks every 60s, bot expiration every 5m)
- `nginx` — Reverse proxy on port 80 (add Certbot/TLS termination in front or mount SSL certs for HTTPS)

## 3. Create First Super Admin
```bash
docker compose exec web flask create-admin
```

## 4. Health & Reconciliation Checks
```bash
curl -f http://localhost/health
docker compose exec web flask reconcile-ledger
```

## 5. Enable HTTPS
Terminate TLS using Certbot/Let's Encrypt, Cloudflare Proxy, or a cloud load balancer forwarding `X-Forwarded-Proto: https` to Nginx. Keep `SESSION_COOKIE_SECURE=true` in production.

## 6. Database Backups & Disaster Recovery
**Backup:**
```bash
DATABASE_URL=postgresql+psycopg2://tapcash:<pass>@host:5432/tapcash ./scripts/backup.sh
```
**Restore:**
```bash
DATABASE_URL=postgresql+psycopg2://tapcash:<pass>@host:5432/tapcash ./scripts/restore.sh backups/tapcash_YYYYMMDD_HHMMSS.sql.gz
flask reconcile-ledger
```
Schedule daily backups off-host and test restores periodically.
