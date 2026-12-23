"""Background jobs for ClickerBot execution, subscription expiration, and reconciliation."""

from celery import shared_task

from app.constants import BotPurchaseStatus
from app.extensions import db
from app.models.bots import BotPurchase
from app.models.user import User
from app.services.bot_service import expire_outdated_bots, run_bot_tick_for_user
from app.services.finance_service import run_all_wallet_reconciliations


@shared_task
def expire_bots_task() -> dict:
    count = expire_outdated_bots()
    return {"expired_count": count}


@shared_task
def run_all_active_bots_task() -> dict:
    user_ids = [
        row[0]
        for row in db.session.query(BotPurchase.user_id)
        .filter_by(status=BotPurchaseStatus.ACTIVE.value)
        .distinct()
        .all()
    ]
    total_taps = 0
    processed = 0
    for uid in user_ids:
        user = db.session.get(User, uid)
        if not user or not user.is_active:
            continue
        res = run_bot_tick_for_user(user)
        total_taps += int(res.get("accepted_taps", 0))
        processed += 1
    return {"users_processed": processed, "total_bot_taps": total_taps}


@shared_task
def reconcile_wallets_task() -> dict:
    return run_all_wallet_reconciliations(limit=1000)
