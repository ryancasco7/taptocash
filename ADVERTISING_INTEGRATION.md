# Advertising Integration Guide

## Policy Gate (Mandatory)
TapCash is a **cash-rewards** platform. Do **not** assume standard ad networks permit cash rewards for viewing or interacting with ads.

Before activating any provider or placement:
1. Obtain **written confirmation** from the ad provider stating that TapCash's exact business model is permitted under their current publisher policies.
2. Register the provider in **Admin → Advertising** (starts in `PENDING_REVIEW`, `is_active = false`).
3. Record the `policy_reference_url` and written approval notes.
4. Set `approval_status = approved`, check **Written Policy Confirmed**, and activate. The backend enforces this gate inside `set_provider_approval()`.

## Strictly Prohibited Practices
- Paying users to click advertisements.
- Generating artificial impressions or encouraging accidental clicks.
- Using ClickerBots or any automation to interact with ads.
- Counting **estimated** ad revenue as confirmed cash or payout reserve availability.

## Revenue Lifecycle
`AdvertisingRevenue` tracks three distinct values:
1. `estimated_units` — Unconfirmed dashboard estimate (NOT posted to ledger).
2. `finalized_units` — Invoice/statement finalized by provider (shows unpaid receivable).
3. `received_units` — Actual cleared payment received; **only** `payment_status = received` posts a `DEBIT SYSTEM_CASH_RESERVE / CREDIT SYSTEM_AD_REVENUE` journal entry.
