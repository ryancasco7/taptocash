# Installation Guide (Beginner-Friendly)

## 1. Prerequisites
- Python 3.12+
- PostgreSQL 16 (recommended for staging/production) or SQLite (quick local development)
- Redis 7 (for Celery background tasks and distributed rate limiting)
- Docker & Docker Compose (optional, easiest full-stack setup)

## 2. Clone & Create Virtual Environment
```bash
git clone <your-repo-url> taptocash
cd taptocash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
```

## 3. Configure Environment Variables
```bash
cp .env.example .env
```
Generate strong secrets:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```
Set `SECRET_KEY`, `TAP_SIGNING_SECRET`, `WEBHOOK_SIGNING_SECRET`, and `DATABASE_URL` in `.env`.

### PostgreSQL Setup Example
```sql
CREATE USER tapcash WITH PASSWORD 'your_strong_password';
CREATE DATABASE tapcash OWNER tapcash;
```
Set:
```env
DATABASE_URL=postgresql+psycopg2://tapcash:your_strong_password@localhost:5432/tapcash
```

### Redis Setup Example
Start Redis locally (`sudo systemctl start redis-server` or Docker `docker run -p 6379:6379 redis:7-alpine`) and confirm:
```env
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/1
CELERY_RESULT_BACKEND=redis://localhost:6379/2
RATELIMIT_STORAGE_URI=redis://localhost:6379/3
```

## 4. Run Database Migrations & Bootstrap Defaults
```bash
export FLASK_APP=wsgi:app
flask db upgrade
flask bootstrap
```
`flask bootstrap` safely initializes system ledger accounts, default settings, the 4 ClickerBot packages, default missions (paid missions start inactive by default), and badge achievements without creating fake users or fake revenue.

## 5. Create the First Administrator
```bash
flask create-admin
```
Follow the prompts to create a `super_admin`. On first login to `/admin/`, you will be prompted to enroll TOTP MFA using Google Authenticator, Authy, or another authenticator app.

## 6. Start the Application
**Web Server (Development):**
```bash
flask run --host=0.0.0.0 --port=5000
```

**Celery Worker & Beat (Optional for automated ClickerBot background execution):**
```bash
celery -A celery_worker.celery_app worker --loglevel=info
celery -A celery_worker.celery_app beat --loglevel=info
```

## 7. Run Automated Tests
```bash
pytest
```
