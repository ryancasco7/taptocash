# Database Schema & Entity Relationship Diagram

All 30 tables use UUID primary keys (native PostgreSQL `UUID`, cross-dialect `CHAR(36)` on SQLite), `created_at` / `updated_at` UTC timestamps, foreign keys, check constraints, and targeted indexes.

## Table Inventory (30 Tables)
1. `users` — Accounts, Argon2id hashes, roles, status, MFA secret, lockout counters, referral code
2. `user_profiles` — Display info, lifetime taps, manual/bot split, XP, level, streak
3. `user_sessions` — Active login session tracking and revocation
4. `wallets` — Cached projection of available, pending, reserved, withdrawn, and earnings units (`>= 0` checks)
5. `ledger_accounts` — System accounts and per-user sub-accounts (`USER_AVAILABLE`, `USER_PENDING`, `USER_RESERVED`)
6. `transactions` — Business-level financial events with unique `reference_no` and `idempotency_key`
7. `ledger_entries` — **Immutable** double-entry `DEBIT` / `CREDIT` lines (`SUM(DEBIT) == SUM(CREDIT)`)
8. `reward_budgets` — Approved funding budgets and reserve floors
9. `tap_sessions` — Authenticated HMAC-signed expiring tap sessions
10. `tap_records` — Aggregated tap batches (never 1 row per individual tap)
11. `daily_tap_usage` — Per-user, per-`Asia/Manila`-date accumulator (manual + bot + rejected)
12. `clicker_bots` — Official bot packages and configurable pricing/speed/duration
13. `bot_purchases` — User bot subscriptions, one-time purchases, permanent licenses
14. `referrals` — Strict one-level referral links (`referrer_id != referred_user_id`)
15. `referral_milestones` — Milestone 1 (1,000 taps → ₱1) and Milestone 2 (10,000 taps → ₱2) unique payouts
16. `payment_methods` — User GCash/Maya payout destinations (hashed for duplicate detection)
17. `withdrawals` — Payout requests with status workflow and reservation/settlement tx references
18. `payout_attempts` — External provider attempt audit trail
19. `missions` — Configurable missions with reward, budget cap, claim cap, and date windows
20. `user_missions` — Per-user mission progress and claim state
21. `achievements` — Badge and XP milestone definitions
22. `user_achievements` — Unlocked badges per user
23. `advertising_providers` — Ad networks with explicit written policy approval status
24. `advertising_placements` — Ad units gated by provider approval
25. `advertising_revenue` — Estimated, finalized, and actually received revenue reports
26. `app_settings` — Runtime configurable platform settings
27. `fraud_flags` — Manual-review risk signals (no automatic confiscation)
28. `admin_logs` — Immutable audit log of admin actions and setting changes
29. `notifications` — In-app notification center items
30. `support_tickets` — Help center tickets and admin responses

## Entity Relationship Diagram

```mermaid
erDiagram
    users ||--|| user_profiles : has
    users ||--|| wallets : owns
    users ||--o{ user_sessions : authenticates
    users ||--o{ tap_sessions : starts
    users ||--o{ tap_records : generates
    users ||--o{ daily_tap_usage : tracks
    users ||--o{ transactions : records
    users ||--o{ bot_purchases : buys
    clicker_bots ||--o{ bot_purchases : defines
    transactions ||--|{ ledger_entries : posts
    ledger_accounts ||--o{ ledger_entries : balances
    users ||--o{ referrals : refers
    referrals ||--o{ referral_milestones : unlocks
    users ||--o{ payment_methods : saves
    users ||--o{ withdrawals : requests
    withdrawals ||--o{ payout_attempts : attempts
    users ||--o{ user_missions : tracks
    missions ||--o{ user_missions : assigns
    users ||--o{ user_achievements : unlocks
    achievements ||--o{ user_achievements : grants
    advertising_providers ||--o{ advertising_placements : owns
    advertising_providers ||--o{ advertising_revenue : reports
    users ||--o{ fraud_flags : flagged
    users ||--o{ admin_logs : audits
    users ||--o{ notifications : receives
    users ||--o{ support_tickets : opens
```
