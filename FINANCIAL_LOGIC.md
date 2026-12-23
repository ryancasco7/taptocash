# Financial Logic & Double-Entry Accounting

## Internal Unit Precision
TapCash stores **all** monetary amounts as `BigInteger` reward units to eliminate floating-point rounding errors:

- `1 internal unit = ₱0.0001`
- `100 taps = 100 units = ₱0.01`
- `1,000 taps = 1,000 units = ₱0.10`
- `10,000 taps = 10,000 units = ₱1.00`
- `500,000 units = ₱50.00` (default minimum withdrawal)

## Immutable Double-Entry Ledger
Every financial movement writes:
1. A `transactions` header row with unique `reference_no` and `idempotency_key`.
2. Balanced `ledger_entries` sharing an `entry_group_id` where `SUM(DEBIT) == SUM(CREDIT)`.

SQLAlchemy ORM `before_update` and `before_delete` event listeners reject any attempt to mutate or delete historical ledger entries.

### Sample Journal Postings
| Event | Debit | Credit |
|---|---|---|
| Tap Reward | `SYSTEM_REWARD_EXPENSE` | `USER_AVAILABLE` |
| Referral Bonus | `SYSTEM_REFERRAL_EXPENSE` | `USER_AVAILABLE` |
| Mission Reward | `SYSTEM_MISSION_EXPENSE` | `USER_AVAILABLE` |
| ClickerBot Purchase | `USER_AVAILABLE` | `SYSTEM_BOT_REVENUE` |
| Withdrawal Request | `USER_AVAILABLE` | `USER_RESERVED` |
| Withdrawal Paid | `USER_RESERVED` | `SYSTEM_PAYOUT_CLEARING` |
| Withdrawal Rejected / Failed | `USER_RESERVED` | `USER_AVAILABLE` |
| Received Ad Revenue | `SYSTEM_CASH_RESERVE` | `SYSTEM_AD_REVENUE` |
| Admin Adjustment (+) | `SYSTEM_ADJUSTMENT_OFFSET` | `USER_AVAILABLE` |
| Admin Adjustment (-) | `USER_AVAILABLE` | `SYSTEM_ADJUSTMENT_OFFSET` |

## Net Operating Result Formula
```
Net Operating Result =
    Received Ad Revenue
  - Tap Rewards Expense
  - Referral Rewards Expense
  - Mission Rewards Expense
  - Payment Processing Fees
  - Operating Expenses
```
ClickerBot sales are tracked separately as gross revenue and are **never** classified as profit until expenses and outstanding user liabilities are accounted for. Estimated advertising revenue is **never** included in received revenue or available payout reserves.

## Reconciliation
Run `flask reconcile-ledger` or inspect **Admin → Wallet Management** to verify every user wallet projection matches `ledger_entries` and that global debits equal global credits.
