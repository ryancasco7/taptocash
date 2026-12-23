# Deployment Guide (Docker, Gunicorn, Nginx, PostgreSQL, Redis)

## 1. Prepare Environment

Copy the committed template and replace every placeholder:
```bash
cp .env.example .env
```

Generate three independent application secrets (run separately):
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Set `SECRET_KEY`, `TAP_SIGNING_SECRET`, and `WEBHOOK_SIGNING_SECRET` to different generated values. Set `POSTGRES_PASSWORD` to a long random password. Production startup now rejects missing, short, placeholder, or development secrets and rejects SQLite.

**Important:** credentials that were ever committed to Git must be rotated at their issuing services. Removing a file in a new commit does not erase it from Git history or revoke a secret. Keep `.env` private and never commit it.

## 2. Launch Full Stack

```bash
docker compose up --build -d
```

Docker Compose intentionally fails if `POSTGRES_PASSWORD` is unset. Services include PostgreSQL, Redis, the Flask/Gunicorn web app, Celery worker/beat, and Nginx.

## 3. Create First Super Admin

```bash
docker compose exec web flask create-admin
```

## 4. Health & Reconciliation Checks

```bash
curl -f http://localhost/health
docker compose exec web flask reconcile-ledger
```

## 5. HTTPS and Reverse Proxy

Terminate TLS with a trusted load balancer or TLS-enabled Nginx configuration. Keep `SESSION_COOKIE_SECURE=true`. The included Nginx proxy overwrites forwarding headers and the Flask app trusts only the configured proxy hop count (`PROXY_FIX_X_FOR` and `PROXY_FIX_X_PROTO`). If you add or remove proxy layers, update those values deliberately.

## 6. Backups & Disaster Recovery

```bash
DATABASE_URL=postgresql+psycopg2://tapcash:<pass>@host:5432/tapcash ./scripts/backup.sh
DATABASE_URL=postgresql+psycopg2://tapcash:<pass>@host:5432/tapcash ./scripts/restore.sh backups/tapcash_YYYYMMDD_HHMMSS.sql.gz
flask reconcile-ledger
```

Schedule off-host backups and test restores periodically.

## 7. Tap Integrity Limitations

Tap session signatures are generated in the browser using a session secret delivered to that browser. This prevents accidental tampering and replay when combined with sequence checks, but it is not proof of a human tap and cannot defeat a modified client or determined automation. Keep server-side rate limits, daily caps, anomaly monitoring, and payout review enabled. Do not describe client-side HMAC as bot-proof.
