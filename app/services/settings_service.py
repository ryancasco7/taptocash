"""Dynamic application settings backed by app_settings table with audit trail."""

import uuid

from app.constants import (
    DEFAULT_DAILY_TAP_LIMIT,
    DEFAULT_MAX_TAPS_PER_BATCH,
    DEFAULT_MAX_TAPS_PER_SECOND_MANUAL,
    DEFAULT_MIN_WITHDRAWAL_UNITS,
    DEFAULT_REFERRAL_M1_REWARD_UNITS,
    DEFAULT_REFERRAL_M1_TAPS,
    DEFAULT_REFERRAL_M2_REWARD_UNITS,
    DEFAULT_REFERRAL_M2_TAPS,
    DEFAULT_REQUIRE_VERIFIED_FOR_WITHDRAWAL,
    DEFAULT_RESERVE_MIN_UNITS,
    DEFAULT_REWARDS_PAUSED,
    DEFAULT_TAP_REWARD_UNITS,
    DEFAULT_TAP_SESSION_TTL_SECONDS,
)
from app.extensions import db
from app.models.system import AppSetting
from app.services.audit_service import log_admin_action

DEFAULT_SETTINGS: dict[str, tuple[str, str, str, str]] = {
    # key: (default_value, value_type, category, description)
    "tap_reward_units": (
        str(DEFAULT_TAP_REWARD_UNITS),
        "units",
        "game",
        "Reward credited per valid tap in internal units (1 unit = ₱0.0001).",
    ),
    "daily_tap_limit": (
        str(DEFAULT_DAILY_TAP_LIMIT),
        "int",
        "game",
        "Maximum valid taps allowed per user per Asia/Manila day (manual + bot combined).",
    ),
    "max_taps_per_batch": (
        str(DEFAULT_MAX_TAPS_PER_BATCH),
        "int",
        "game",
        "Maximum taps accepted in a single API batch submission.",
    ),
    "max_taps_per_second_manual": (
        str(DEFAULT_MAX_TAPS_PER_SECOND_MANUAL),
        "int",
        "game",
        "Upper threshold for manual taps/second before excess is rejected and scored.",
    ),
    "tap_session_ttl_seconds": (
        str(DEFAULT_TAP_SESSION_TTL_SECONDS),
        "int",
        "game",
        "Expiration window in seconds for authenticated tap sessions.",
    ),
    "min_withdrawal_units": (
        str(DEFAULT_MIN_WITHDRAWAL_UNITS),
        "units",
        "withdrawals",
        "Minimum withdrawal amount in internal units (500,000 units = ₱50.00).",
    ),
    "withdrawal_fee_units": (
        "0",
        "units",
        "withdrawals",
        "Flat withdrawal processing fee in internal units (deducted from payout).",
    ),
    "require_verified_for_withdrawal": (
        "true" if DEFAULT_REQUIRE_VERIFIED_FOR_WITHDRAWAL else "false",
        "bool",
        "withdrawals",
        "Require verified email address before submitting a withdrawal request.",
    ),
    "referral_m1_taps": (
        str(DEFAULT_REFERRAL_M1_TAPS),
        "int",
        "referrals",
        "Cumulative valid taps required for first referral milestone.",
    ),
    "referral_m1_reward_units": (
        str(DEFAULT_REFERRAL_M1_REWARD_UNITS),
        "units",
        "referrals",
        "Referrer reward for first milestone (10,000 units = ₱1.00).",
    ),
    "referral_m2_taps": (
        str(DEFAULT_REFERRAL_M2_TAPS),
        "int",
        "referrals",
        "Cumulative valid taps required for second referral milestone.",
    ),
    "referral_m2_reward_units": (
        str(DEFAULT_REFERRAL_M2_REWARD_UNITS),
        "units",
        "referrals",
        "Referrer reward for second milestone (20,000 units = ₱2.00).",
    ),
    "rewards_paused": (
        "true" if DEFAULT_REWARDS_PAUSED else "false",
        "bool",
        "finance",
        "Pause new reward credits when funding reserve is insufficient.",
    ),
    "enforce_reward_budget": (
        "false",
        "bool",
        "finance",
        "When enabled, new reward credits stop if active reward budget or reserve floor is exhausted.",
    ),
    "reserve_floor_units": (
        str(DEFAULT_RESERVE_MIN_UNITS),
        "units",
        "finance",
        "Minimum received cash reserve required before pausing new reward credits.",
    ),
    "operating_expenses_units": (
        "0",
        "units",
        "finance",
        "Recorded cumulative operating expenses in internal units for financial reporting.",
    ),
    "ads_enabled": (
        "false",
        "bool",
        "advertising",
        "Global switch for policy-approved advertising placements.",
    ),
    "maintenance_message": (
        "",
        "string",
        "general",
        "Optional banner message displayed to users across the platform.",
    ),
}


def ensure_default_settings() -> None:
    """Seed missing default settings without overwriting admin customizations."""
    existing_keys = {row[0] for row in db.session.query(AppSetting.key).all()}
    added = False
    for key, (val, vtype, cat, desc) in DEFAULT_SETTINGS.items():
        if key not in existing_keys:
            db.session.add(
                AppSetting(
                    key=key,
                    value=val,
                    value_type=vtype,
                    category=cat,
                    description=desc,
                )
            )
            added = True
    if added:
        db.session.commit()


def get_setting(key: str, default=None):
    row = db.session.query(AppSetting).filter_by(key=key).first()
    if row is None:
        if key in DEFAULT_SETTINGS:
            raw, vtype = DEFAULT_SETTINGS[key][0], DEFAULT_SETTINGS[key][1]
        else:
            return default
    else:
        raw, vtype = row.value, row.value_type

    if vtype in {"int", "units"}:
        try:
            return int(raw)
        except (TypeError, ValueError):
            return int(default or 0)
    if vtype == "bool":
        return str(raw).strip().lower() in {"1", "true", "yes", "on"}
    return raw


def get_int(key: str, default: int = 0) -> int:
    return int(get_setting(key, default))


def get_bool(key: str, default: bool = False) -> bool:
    return bool(get_setting(key, default))


def update_setting(key: str, value: str, admin_id: uuid.UUID | None = None) -> AppSetting:
    """Update a setting with validation and immutable audit log entry."""
    row = db.session.query(AppSetting).filter_by(key=key).first()
    if row is None:
        if key not in DEFAULT_SETTINGS:
            raise ValueError(f"Unknown setting key: {key}")
        _, vtype, cat, desc = DEFAULT_SETTINGS[key]
        row = AppSetting(key=key, value=str(value), value_type=vtype, category=cat, description=desc)
        db.session.add(row)
        old_val = None
    else:
        old_val = row.value

    if row.value_type in {"int", "units"}:
        parsed = int(str(value).strip())
        if parsed < 0:
            raise ValueError(f"Setting '{key}' cannot be negative.")
        normalized = str(parsed)
    elif row.value_type == "bool":
        normalized = "true" if str(value).strip().lower() in {"1", "true", "yes", "on"} else "false"
    else:
        normalized = str(value).strip()

    row.value = normalized
    row.updated_by_id = admin_id
    log_admin_action(
        admin_id=admin_id,
        action="setting.update",
        entity_type="app_setting",
        entity_id=key,
        old_value=old_val,
        new_value=normalized,
    )
    db.session.commit()
    return row
