# TapCash REST API v1 Documentation

Base URL: `/api/v1`  
Authentication: Authenticated Flask session cookie.  
CSRF Protection: Pass `X-CSRFToken` header (read from `<meta name="csrf-token">`) on all `POST` requests.

## Health Check
- `GET /health` — Returns service and database connectivity status (`200 ok` / `503 degraded`).

## Game Engine
- `GET /api/v1/game/state` — Returns authoritative server-side wallet balance, today's taps, daily limit, remaining allowance, level, XP, and active ClickerBot status.
- `POST /api/v1/game/session` — Creates a new expiring authenticated tap session returning `session_id`, `session_secret`, `expires_at`, `last_sequence`, and `state`.
- `POST /api/v1/game/tap` — Submits a signed aggregated tap batch:
  ```json
  {
    "session_id": "<uuid>",
    "sequence_number": 1,
    "tap_count": 15,
    "idempotency_key": "<unique-key>",
    "signature": "<hmac-sha256 hex of session_id:sequence_number:tap_count:idempotency_key>"
  }
  ```
  Returns accepted/rejected counts, exact earned PHP, updated `state`, and any newly unlocked achievements.

## Wallet & Ledger
- `GET /api/v1/wallet` — Returns integer unit and PHP balances (available, pending, reserved, lifetime, tap, referral, mission, withdrawn).
- `GET /api/v1/transactions?limit=25` — Lists recent ledger-backed transactions.

## ClickerBots
- `GET /api/v1/bots` — Lists enabled official ClickerBot tiers.
- `POST /api/v1/bots/<bot_id>/purchase` — Atomically purchases a ClickerBot from available wallet balance. Optional `{"idempotency_key": "..."}`.
- `POST /api/v1/bots/tick` — Executes authorized backend ClickerBot taps based on elapsed time, capped by daily allowance.

## Referrals
- `GET /api/v1/referrals` — Returns referral code, invited count, qualified users, pending/confirmed bonuses.

## Missions
- `GET /api/v1/missions` — Lists active missions with current period progress.
- `POST /api/v1/missions/<mission_id>/claim` — Claims a completed mission reward respecting budget and max claim caps.

## Withdrawals
- `GET /api/v1/withdrawals` — Lists user withdrawal history.
- `POST /api/v1/withdrawals` — Submits a withdrawal request and reserves funds:
  ```json
  {
    "amount_php": "50.00",
    "method_code": "gcash",
    "account_name": "Juan Dela Cruz",
    "account_number": "09171234567",
    "confirmed": true,
    "idempotency_key": "<optional-unique-key>"
  }
  ```

## Notifications
- `GET /api/v1/notifications` — Lists latest 20 in-app notifications.
