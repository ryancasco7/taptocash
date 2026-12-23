# Administrator Guide

Access the Admin Console at `/admin/`. All administrator accounts must enable TOTP MFA in production.

## Role Permissions
- **support_admin**: View dashboard/users, suspend/restore users, view fraud flags, manage support tickets, view audit logs.
- **operations_admin**: Support permissions plus tap monitoring, ClickerBot management, referrals, missions, ads policy management, fraud resolution.
- **finance_admin**: Dashboard/user view, wallet monitoring & audited adjustments, withdrawal review/payout verification, ad revenue recording, financial reports/exports, reconciliation.
- **super_admin**: Full platform access including System Settings and Admin User creation.

## Withdrawal Workflow
1. User submits withdrawal → funds immediately move from `USER_AVAILABLE` to `USER_RESERVED`.
2. Finance Admin reviews account, risk score, fraud flags, and masked GCash/Maya details.
3. Click **Approve** → status `APPROVED`.
4. Click **Mark Processing** → invokes payout adapter (displays manual instruction when unconfigured).
5. Transfer funds via your verified GCash/Maya business account, then enter the **official confirmation reference** and click **Confirm Paid**.
6. If rejected or failed, enter a clear reason and click **Reject & Refund** — funds automatically return to `USER_AVAILABLE` via an immutable ledger reversal.

## Audited Changes
Every setting change, wallet adjustment, bot edit, provider policy update, and withdrawal transition is recorded permanently in **Admin → Audit Logs**.
