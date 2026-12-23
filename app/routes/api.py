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
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
        ua = request.user_agent.string or ""
        sess = create_tap_session(current_user, ip_address=ip, user_agent=ua)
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
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
        result = submit_manual_tap_batch(
            user=current_user,
            session_id=data.session_id,
            sequence_number=data.sequence_number,
            tap_count=data.tap_count,
            idempotency_key=data.idempotency_key,
            signature=data.signature,
            ip_address=ip,
        )
        return jsonify(result)
    except TapEngineError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/wallet", methods=["GET"])
@login_required
@active_user_required
def wallet_info():
    w = ensure_user_wallet(current_user.id)
    return jsonify({
        "ok": True,
        "wallet": {
            "available_units": w.available_balance_units,
            "available_php": format_php(w.available_balance_units),
            "available_php_exact": format_php_exact(w.available_balance_units),
            "pending_units": w.pending_balance_units,
            "reserved_units": w.reserved_balance_units,
            "lifetime_earnings_units": w.lifetime_earnings_units,
            "tap_earnings_units": w.tap_earnings_units,
            "referral_earnings_units": w.referral_earnings_units,
            "mission_earnings_units": w.mission_earnings_units,
            "total_withdrawn_units": w.total_withdrawn_units,
        },
    })


@api_bp.route("/transactions", methods=["GET"])
@login_required
@active_user_required
def list_transactions():
    limit = min(100, max(1, request.args.get("limit", 25, type=int)))
    txs = (
        db.session.query(Transaction)
        .filter_by(user_id=current_user.id)
        .order_by(Transaction.created_at.desc())
        .limit(limit)
        .all()
    )
    return jsonify({
        "ok": True,
        "transactions": [
            {
                "id": str(t.id),
                "reference_no": t.reference_no,
                "type": t.tx_type,
                "status": t.status,
                "amount_units": t.amount_units,
                "amount_php": format_php_exact(t.amount_units),
                "description": t.description,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in txs
        ],
    })


@api_bp.route("/bots", methods=["GET"])
@login_required
@active_user_required
def list_bots():
    bots = db.session.query(ClickerBot).filter_by(is_enabled=True).order_by(ClickerBot.sort_order.asc()).all()
    return jsonify({
        "ok": True,
        "bots": [
            {
                "id": str(b.id),
                "code": b.code,
                "name": b.name,
                "taps_per_second": b.taps_per_second,
                "duration_days": b.duration_days,
                "is_permanent": b.is_permanent,
                "price_units": b.price_units,
                "price_php": format_php(b.price_units),
            }
            for b in bots
        ],
    })


@api_bp.route("/bots/<uuid:bot_id>/purchase", methods=["POST"])
@login_required
@active_user_required
def api_purchase_bot(bot_id):
    payload = request.get_json(silent=True) or {}
    try:
        p = purchase_bot(
            user=current_user,
            bot_id=bot_id,
            idempotency_key=payload.get("idempotency_key"),
        )
        return jsonify({
            "ok": True,
            "purchase_id": str(p.id),
            "reference_no": p.reference_no,
            "status": p.status,
            "expires_at": p.expires_at.isoformat() if p.expires_at else None,
        }), 201
    except BotError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/bots/tick", methods=["POST"])
@login_required
@active_user_required
@limiter.limit("30 per minute")
def api_bot_tick():
    return jsonify(run_bot_tick_for_user(current_user))


@api_bp.route("/referrals", methods=["GET"])
@login_required
@active_user_required
def api_referrals():
    summary = get_referral_summary(current_user.id)
    return jsonify({
        "ok": True,
        "referral_code": current_user.referral_code,
        "total_invited": summary["total_invited"],
        "qualified_users": summary["qualified_users"],
        "pending_units": summary["pending_units"],
        "confirmed_units": summary["confirmed_units"],
    })


@api_bp.route("/missions", methods=["GET"])
@login_required
@active_user_required
def api_missions():
    items = sync_user_missions(current_user.id)
    return jsonify({
        "ok": True,
        "missions": [
            {
                "id": str(m.id),
                "code": m.code,
                "title": m.title,
                "target": m.target_value,
                "progress": um.progress_value,
                "reward_units": m.reward_units,
                "is_completed": um.is_completed,
                "is_claimed": um.is_claimed,
            }
            for m, um in items
        ],
    })


@api_bp.route("/missions/<uuid:mission_id>/claim", methods=["POST"])
@login_required
@active_user_required
def api_claim_mission(mission_id):
    ok, msg = claim_mission_reward(current_user.id, mission_id)
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)


@api_bp.route("/withdrawals", methods=["GET", "POST"])
@login_required
@active_user_required
def api_withdrawals():
    if request.method == "GET":
        rows = (
            db.session.query(Withdrawal)
            .filter_by(user_id=current_user.id)
            .order_by(Withdrawal.created_at.desc())
            .all()
        )
        return jsonify({
            "ok": True,
            "withdrawals": [
                {
                    "id": str(w.id),
                    "reference_no": w.reference_no,
                    "method": w.method_code,
                    "amount_units": w.amount_units,
                    "amount_php": format_php(w.amount_units),
                    "status": w.status,
                    "created_at": w.created_at.isoformat() if w.created_at else None,
                }
                for w in rows
            ],
        })

    payload = request.get_json(silent=True) or {}
    try:
        data = WithdrawalRequestSchema(**payload)
        units = php_to_units(data.amount_php)
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
        wd = submit_withdrawal_request(
            user=current_user,
            amount_units=units,
            method_code=data.method_code,
            account_name=data.account_name,
            account_number=data.account_number,
            confirmed=data.confirmed,
            idempotency_key=data.idempotency_key,
            ip_address=ip,
        )
        return jsonify({
            "ok": True,
            "withdrawal_id": str(wd.id),
            "reference_no": wd.reference_no,
            "status": wd.status,
            "amount_units": wd.amount_units,
        }), 201
    except ValidationError as exc:
        return jsonify({"ok": False, "error": "Validation failed.", "details": exc.errors()}), 422
    except (ValueError, WithdrawalError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@api_bp.route("/notifications", methods=["GET"])
@login_required
def api_notifications():
    items = (
        db.session.query(Notification)
        .filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )
    return jsonify({
        "ok": True,
        "notifications": [
            {
                "id": str(n.id),
                "type": n.notif_type,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in items
        ],
    })
