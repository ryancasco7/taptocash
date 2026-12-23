# TapCash Automated Testing Report

Date: 2026-12-23  
Environment: Python 3.12.16, Pytest 8.3.4, Playwright 1.50.0 + Google Chrome

## Summary

| Suite | Result | Details |
|---|---|---|
| Pytest Unit & Integration Suite | **33 passed, 0 failed** | Auth, Tap Engine, Double-Entry Ledger, Referrals, ClickerBots, Missions/Achievements, Withdrawals, Policy-Gated Ads/Finance, Admin RBAC/MFA, Security Headers/CSRF/SQLi/XSS, All-Route Smoke Tests |
| Code Coverage | **77%** overall | 100% on `constants.py`, `extensions.py`, `forms.py`, and core domain models (`advertising`, `engagement`, `game`, `referrals`, `system`, `withdrawals`) |
| Alembic Migration | **Passed** | `8436723e4579_initial_tapcash_30_table_schema.py` upgraded cleanly from empty DB + `flask bootstrap` + `flask reconcile-ledger` |
| Playwright E2E Browser Test | **Passed** | Full browser flow: Landing → Register → Dashboard → `/game` → 5 real coin taps signed via Web Crypto HMAC-SHA256 → `Verified +5 taps (₱0.0005)` → `/wallet` balance `₱0.0005` |

## Test Files Executed
- `tests/test_auth.py` — Registration, login, logout, duplicate checks, weak password rejection, email verification, password reset, account lockout (5 attempts)
- `tests/test_tap_engine.py` — Valid batch & exact PHP conversion, invalid HMAC signature rejection + risk flag, duplicate idempotency prevention, daily limit enforcement, expired session rejection
- `tests/test_wallet_ledger.py` — Integer unit conversion (`1 unit = ₱0.0001`), balanced double-entry & reconciliation, duplicate credit prevention, negative balance prevention, ORM immutability enforcement
- `tests/test_referrals.py` — Milestone 1 (1,000 taps → ₱1.00) & Milestone 2 (10,000 taps → ₱2.00) paid strictly once, self-referral rejection
- `tests/test_bots.py` — Wallet purchase, daily allowance enforcement on bots, expiry lifecycle, permanent license non-expiration & duplicate purchase block
- `tests/test_missions.py` — Daily login mission claim & double-claim prevention, badge achievement unlocks
- `tests/test_withdrawals.py` — Minimum ₱50 enforcement, funds reservation, duplicate active withdrawal guard, approve/processing/paid lifecycle with mandatory provider ref, rejection reversal refund
- `tests/test_ads_finance.py` — Policy gate preventing unapproved ad activation, estimated vs finalized vs received ad revenue accounting, net operating result formula
- `tests/test_admin_rbac.py` — Ordinary user HTTP 403 block, MFA enforcement for admin, Support Admin permission isolation, immutable audit log creation on setting changes
- `tests/test_security.py` — Security headers (CSP, X-Frame-Options, nosniff), CSRF enforcement, SQLi/XSS safety, `/health`, `/manifest.json`, `/sw.js`, `/offline`
- `tests/test_routes_smoke.py` — HTTP 200 verification across all 41 public, user, and admin routes
- `tests/test_e2e_browser.py` — Reusable Playwright E2E journey script (`TAPCASH_E2E_URL=... pytest tests/test_e2e_browser.py`)

## Issues Found & Fixed During Testing
1. **Alembic `NameError: name 'app' is not defined`**: Added `import app.models.base` to `migrations/script.py.mako` and initial migration for cross-dialect `GUID` column type.
2. **CSRF token cache on session rotation**: Added `g.pop("csrf_token", None)` alongside `session.clear()` on login and logout in `app/routes/auth.py`.
3. **Duplicate withdrawal test input**: Updated test amount from `50_000` (₱5.00) to `500_000` (₱50.00) so the active-withdrawal guard is exercised after passing the minimum threshold check.

## Notes on Unverified External Environments
- Live PostgreSQL 16 + Redis 7 + Docker Compose stack was created and configured but not executed in this container because PostgreSQL/Redis daemons are not running locally here; migrations were executed against SQLite using the cross-dialect `GUID` type.
- Live GCash/Maya payouts, SMTP email delivery, and live advertising provider SDKs are intentionally unconfigured pending external credentials and written policy approvals.
