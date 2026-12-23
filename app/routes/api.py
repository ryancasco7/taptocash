"""JSON REST API v1 endpoints for game engine, wallet, bots, referrals, missions, and withdrawals."""

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required
from pydantic import ValidationError

from app.extensions import db, limiter
from app.models.bots import ClickerBot
from app.models.finance import Transaction
from app.models.system import Notification
from app.models.withdrawals import Withdrawal
from app.schemas.validators import TapBatchSchema, WithdrawalRequestSchema
from app.services.bot_service import BotError, purchase_bot, run_bot_tick_for_user
from app.services.game_service import (
    TapEngineError,
    create_tap_session,
    get_game_state,
    submit_manual_tap_batch,
)
from app.services.ledger_service import ensure_user_wallet
from app.services.mission_service import claim_mission_reward, sync_user_missions
from app.services.referral_service import get_referral_summary
from app.services.withdrawal_service import WithdrawalError, submit_withdrawal_request
from app.utils.currency import format_php, format_php_exact, php_to_units
from app.utils.decorators import active_user_required

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")


def _client_ip() -> str:
    """Return the address normalized by the configured trusted-proxy middleware."""
    return (request.remote_addr or "")[:64]


@api_bp.route("/game/state", methods=["GET"])
@login_required
@active_user_required
def game_state():
    return jsonify({"ok": True, "state": get_game_state(current_user.id)})


@api_bp.route("/game/session", methods=["POST"])
@login_required
@active_user_required
@limiter.limit("30 per minute")
def start_tap_session():
    try:
        sess = create_tap_session(
            current_user,
            ip_address=_client_ip(),
            user_agent=request.user_agent.string or "",
        )
        return jsonify({
            "ok": True,
            "session_id": str(sess.id),
            "session_secret": sess.session_secret,
            "expires_at": sess.expires_at.isoformat(),
            "last_sequence": sess.last_sequence,
            "state": get_game_state(current_user.id),
        })
    except TapEngineError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/game/tap", methods=["POST"])
@login_required
@active_user_required
@limiter.limit("120 per minute")
def submit_taps():
    payload = request.get_json(silent=True) or {}
    try:
        data = TapBatchSchema(**payload)
    except ValidationError as exc:
        return jsonify({"ok": False, "error": "Invalid tap batch payload.", "details": exc.errors()}), 422

    try:
        result = submit_manual_tap_batch(
            user=current_user,
            session_id=data.session_id,
            sequence_number=data.sequence_number,
            tap_count=data.tap_count,
            idempotency_key=data.idempotency_key,
            signature=data.signature,
            ip_address=_client_ip(),
        )
        return jsonify(result)
    except TapEngineError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
