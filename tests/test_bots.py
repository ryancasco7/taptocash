"""ClickerBot purchase, activation, expiry, permanent license, and daily cap tests."""

from datetime import timedelta
import pytest

from app.constants import BotPurchaseStatus, TransactionType
from app.extensions import db
from app.models.bots import ClickerBot
from app.services.bot_service import (
    BotError,
    expire_outdated_bots,
    get_active_bot_for_user,
    purchase_bot,
    run_bot_tick_for_user,
)
from app.services.ledger_service import credit_user_reward, ensure_user_wallet
from app.services.settings_service import update_setting
from app.utils.time_utils import utcnow


def test_bot_purchase_and_daily_cap(app, make_user):
    user, _ = make_user()
    starter = db.session.query(ClickerBot).filter_by(code="BOT_STARTER").one()

    # Insufficient balance fails
    with pytest.raises(BotError):
        purchase_bot(user=user, bot_id=starter.id)

    # Fund wallet and buy starter
    credit_user_reward(
        user_id=user.id, amount_units=200_000, tx_type=TransactionType.TAP_REWARD,
        description="Seed", idempotency_key="bot-seed-1", commit=True,
    )
    purchase = purchase_bot(user=user, bot_id=starter.id)
    assert purchase.status == BotPurchaseStatus.ACTIVE.value
    assert ensure_user_wallet(user.id).available_balance_units == 200_000 - starter.price_units

    # Set low daily cap and simulate 200s elapsed -> capped at daily limit
    update_setting("daily_tap_limit", "50")
    purchase.last_tick_at = utcnow() - timedelta(seconds=200)
    db.session.commit()
    res = run_bot_tick_for_user(user)
    assert res["accepted_taps"] == 50

    # Expire bot subscription
    purchase.expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    assert expire_outdated_bots() == 1
    assert get_active_bot_for_user(user.id) is None


def test_permanent_bot_license_does_not_expire(app, make_user):
    user, _ = make_user()
    perm = db.session.query(ClickerBot).filter_by(code="BOT_PERMANENT").one()
    credit_user_reward(
        user_id=user.id, amount_units=2_000_000, tx_type=TransactionType.TAP_REWARD,
        description="Seed", idempotency_key="perm-seed-1", commit=True,
    )
    p = purchase_bot(user=user, bot_id=perm.id)
    assert p.is_permanent is True
    assert p.expires_at is None
    assert expire_outdated_bots() == 0
    assert get_active_bot_for_user(user.id).id == p.id
    # Cannot buy duplicate active permanent license
    with pytest.raises(BotError, match="already own"):
        purchase_bot(user=user, bot_id=perm.id)
