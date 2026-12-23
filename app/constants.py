"""Core domain constants and enumerations for TapCash.

Financial precision rule:
    1 internal reward unit = ₱0.0001 (10,000 units = ₱1.00).
    All monetary values in the database, ledger, and business logic use integers.
"""

from enum import Enum

# Monetary precision
UNITS_PER_PHP = 10_000
PHP_SYMBOL = "₱"
DEFAULT_TIMEZONE = "Asia/Manila"

# Default configurable game & economy settings (in integer units unless noted)
DEFAULT_TAP_REWARD_UNITS = 1               # ₱0.0001 per valid tap
DEFAULT_DAILY_TAP_LIMIT = 10_000           # Max 10,000 taps/day (= ₱1.00)
DEFAULT_MIN_WITHDRAWAL_UNITS = 500_000     # ₱50.00
DEFAULT_REFERRAL_M1_TAPS = 1_000
DEFAULT_REFERRAL_M1_REWARD_UNITS = 10_000  # ₱1.00
DEFAULT_REFERRAL_M2_TAPS = 10_000
DEFAULT_REFERRAL_M2_REWARD_UNITS = 20_000  # ₱2.00
DEFAULT_RESERVE_MIN_UNITS = 0              # Pause credits if reserve below threshold when enabled
DEFAULT_REWARDS_PAUSED = False
DEFAULT_REQUIRE_VERIFIED_FOR_WITHDRAWAL = True
DEFAULT_TAP_SESSION_TTL_SECONDS = 1800     # 30 minutes
DEFAULT_MAX_TAPS_PER_BATCH = 50
DEFAULT_MAX_TAPS_PER_SECOND_MANUAL = 20
DEFAULT_MAX_FAILED_LOGINS = 5
DEFAULT_LOCKOUT_MINUTES = 15


class UserRole(str, Enum):
    USER = "user"
    SUPPORT_ADMIN = "support_admin"
    OPERATIONS_ADMIN = "operations_admin"
    FINANCE_ADMIN = "finance_admin"
    SUPER_ADMIN = "super_admin"

    @classmethod
    def admin_roles(cls) -> set[str]:
        return {
            cls.SUPPORT_ADMIN.value,
            cls.OPERATIONS_ADMIN.value,
            cls.FINANCE_ADMIN.value,
            cls.SUPER_ADMIN.value,
        }


ROLE_PERMISSIONS: dict[str, set[str]] = {
    UserRole.USER.value: set(),
    UserRole.SUPPORT_ADMIN.value: {
        "admin.dashboard",
        "users.view",
        "users.suspend",
        "support.manage",
        "fraud.view",
        "audit.view",
    },
    UserRole.OPERATIONS_ADMIN.value: {
        "admin.dashboard",
        "users.view",
        "users.suspend",
        "taps.view",
        "bots.manage",
        "referrals.view",
        "missions.manage",
        "ads.manage",
        "fraud.manage",
        "support.manage",
        "audit.view",
    },
    UserRole.FINANCE_ADMIN.value: {
        "admin.dashboard",
        "users.view",
        "wallets.view",
        "wallets.adjust",
        "withdrawals.view",
        "withdrawals.review",
        "withdrawals.payout",
        "ads.view",
        "ads.revenue",
        "finance.view",
        "finance.export",
        "finance.reconcile",
        "referrals.view",
        "audit.view",
    },
    UserRole.SUPER_ADMIN.value: {"*"},
}


class AccountStatus(str, Enum):
    ACTIVE = "active"
    PENDING_VERIFICATION = "pending_verification"
    SUSPENDED = "suspended"
    FLAGGED = "flagged"
    CLOSED = "closed"


class TransactionType(str, Enum):
    TAP_REWARD = "TAP_REWARD"
    REFERRAL_REWARD = "REFERRAL_REWARD"
    MISSION_REWARD = "MISSION_REWARD"
    BOT_PURCHASE = "BOT_PURCHASE"
    WITHDRAWAL_REQUEST = "WITHDRAWAL_REQUEST"
    WITHDRAWAL_PAID = "WITHDRAWAL_PAID"
    WITHDRAWAL_REJECTED = "WITHDRAWAL_REJECTED"
    WITHDRAWAL_REVERSAL = "WITHDRAWAL_REVERSAL"
    ADMIN_ADJUSTMENT = "ADMIN_ADJUSTMENT"
    AD_REVENUE = "AD_REVENUE"
    PAYMENT_FEE = "PAYMENT_FEE"
    OPERATING_EXPENSE = "OPERATING_EXPENSE"


class TransactionStatus(str, Enum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REVERSED = "REVERSED"


class LedgerDirection(str, Enum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class LedgerAccountType(str, Enum):
    # Per-user accounts
    USER_AVAILABLE = "USER_AVAILABLE"
    USER_PENDING = "USER_PENDING"
    USER_RESERVED = "USER_RESERVED"
    # System accounts
    SYSTEM_REWARD_EXPENSE = "SYSTEM_REWARD_EXPENSE"
    SYSTEM_REFERRAL_EXPENSE = "SYSTEM_REFERRAL_EXPENSE"
    SYSTEM_MISSION_EXPENSE = "SYSTEM_MISSION_EXPENSE"
    SYSTEM_BOT_REVENUE = "SYSTEM_BOT_REVENUE"
    SYSTEM_AD_REVENUE = "SYSTEM_AD_REVENUE"
    SYSTEM_PAYOUT_CLEARING = "SYSTEM_PAYOUT_CLEARING"
    SYSTEM_FEE_EXPENSE = "SYSTEM_FEE_EXPENSE"
    SYSTEM_OPERATING_EXPENSE = "SYSTEM_OPERATING_EXPENSE"
    SYSTEM_ADJUSTMENT_OFFSET = "SYSTEM_ADJUSTMENT_OFFSET"
    SYSTEM_CASH_RESERVE = "SYSTEM_CASH_RESERVE"


class TapSource(str, Enum):
    MANUAL = "manual"
    BOT = "bot"


class BotLicenseType(str, Enum):
    SUBSCRIPTION = "subscription"   # 30-day recurring/renewable access
    ONE_TIME = "one_time"           # One-time fixed-duration purchase
    PERMANENT = "permanent"         # Permanent license


class BotPurchaseStatus(str, Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    PAUSED = "paused"


class WithdrawalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    PROCESSING = "PROCESSING"
    PAID = "PAID"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class PaymentMethodCode(str, Enum):
    GCASH = "gcash"
    MAYA = "maya"


class ReferralMilestoneStatus(str, Enum):
    PENDING = "pending"
    QUALIFIED = "qualified"
    PAID = "paid"
    BLOCKED = "blocked"


class AdApprovalStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class AdRevenuePaymentStatus(str, Enum):
    ESTIMATED = "estimated"
    FINALIZED = "finalized"
    INVOICED = "invoiced"
    RECEIVED = "received"
    DISPUTED = "disputed"


class FraudSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FraudFlagStatus(str, Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class NotificationType(str, Enum):
    WELCOME = "welcome"
    EMAIL_VERIFICATION = "email_verification"
    TAP_MILESTONE = "tap_milestone"
    MISSION_COMPLETED = "mission_completed"
    REFERRAL_BONUS = "referral_bonus"
    BOT_PURCHASED = "bot_purchased"
    BOT_EXPIRING = "bot_expiring"
    WITHDRAWAL_REQUESTED = "withdrawal_requested"
    WITHDRAWAL_APPROVED = "withdrawal_approved"
    WITHDRAWAL_REJECTED = "withdrawal_rejected"
    WITHDRAWAL_PAID = "withdrawal_paid"
    SECURITY_ALERT = "security_alert"
    SYSTEM = "system"
