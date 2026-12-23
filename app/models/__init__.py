"""Database model exports for TapCash (30 core domain tables)."""

from app.models.advertising import (
    AdvertisingPlacement,
    AdvertisingProvider,
    AdvertisingRevenue,
)
from app.models.bots import BotPurchase, ClickerBot
from app.models.engagement import (
    Achievement,
    Mission,
    UserAchievement,
    UserMission,
)
from app.models.finance import (
    LedgerAccount,
    LedgerEntry,
    RewardBudget,
    Transaction,
    Wallet,
)
from app.models.game import DailyTapUsage, TapRecord, TapSession
from app.models.referrals import Referral, ReferralMilestone
from app.models.system import (
    AdminLog,
    AppSetting,
    FraudFlag,
    Notification,
    SupportTicket,
)
from app.models.user import User, UserProfile, UserSession
from app.models.withdrawals import PaymentMethod, PayoutAttempt, Withdrawal

__all__ = [
    "User",
    "UserProfile",
    "UserSession",
    "Wallet",
    "LedgerAccount",
    "LedgerEntry",
    "Transaction",
    "RewardBudget",
    "TapSession",
    "TapRecord",
    "DailyTapUsage",
    "ClickerBot",
    "BotPurchase",
    "Referral",
    "ReferralMilestone",
    "PaymentMethod",
    "Withdrawal",
    "PayoutAttempt",
    "Mission",
    "UserMission",
    "Achievement",
    "UserAchievement",
    "AdvertisingProvider",
    "AdvertisingPlacement",
    "AdvertisingRevenue",
    "AppSetting",
    "FraudFlag",
    "AdminLog",
    "Notification",
    "SupportTicket",
]
