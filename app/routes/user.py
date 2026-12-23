"""Authenticated user portal routes (dashboard, game, wallet, bots, referrals, missions, support)."""

import uuid

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.forms import ProfileForm, SupportTicketForm, WithdrawalForm
from app.models.bots import BotPurchase, ClickerBot
from app.models.engagement import Achievement, UserAchievement
from app.models.finance import Transaction
from app.models.game import DailyTapUsage
from app.models.system import Notification, SupportTicket
from app.models.withdrawals import Withdrawal
from app.services.ad_service import get_active_approved_placements
from app.services.bot_service import (
    BotError,
    get_active_bot_for_user,
    purchase_bot,
    run_bot_tick_for_user,
    toggle_bot_pause,
)
from app.services.game_service import get_game_state
from app.services.ledger_service import ensure_user_wallet
from app.services.mission_service import claim_mission_reward, sync_user_missions
from app.services.notification_service import mark_all_read, mark_read
from app.services.referral_service import get_referral_summary
from app.services.settings_service import get_bool, get_int
from app.services.withdrawal_service import WithdrawalError, submit_withdrawal_request
from app.utils.currency import php_to_units
from app.utils.decorators import active_user_required
from app.utils.security import generate_reference
from app.utils.time_utils import manila_today

user_bp = Blueprint("user", __name__)


@user_bp.route("/dashboard")
@login_required
@active_user_required
def dashboard():
    game_state = get_game_state(current_user.id)
    wallet = ensure_user_wallet(current_user.id)
    ref_summary = get_referral_summary(current_user.id)
    recent_txs = (
        db.session.query(Transaction)
        .filter_by(user_id=current_user.id)
        .order_by(Transaction.created_at.desc())
        .limit(6)
        .all()
    )
    missions = sync_user_missions(current_user.id)[:4]
    unlocked_count = db.session.query(UserAchievement).filter_by(user_id=current_user.id).count()
    # Last 7 days earnings history
    days = (
        db.session.query(DailyTapUsage)
        .filter_by(user_id=current_user.id)
        .order_by(DailyTapUsage.usage_date.desc())
        .limit(7)
        .all()
    )
    days = list(reversed(days))
    chart_labels = [d.usage_date.strftime("%b %d") for d in days]
    chart_taps = [d.valid_taps for d in days]
    return render_template(
        "user/dashboard.html",
        state=game_state,
        wallet=wallet,
        ref_summary=ref_summary,
        recent_txs=recent_txs,
        missions=missions,
        unlocked_count=unlocked_count,
        chart_labels=chart_labels,
        chart_taps=chart_taps,
    )


@user_bp.route("/game")
@login_required
@active_user_required
def game():
    game_state = get_game_state(current_user.id)
    unlocked_count = db.session.query(UserAchievement).filter_by(user_id=current_user.id).count()
    approved_ads = get_active_approved_placements("game_banner") if get_bool("ads_enabled", False) else []
    rewards_paused = get_bool("rewards_paused", False)
    return render_template(
        "user/game.html",
        state=game_state,
        unlocked_count=unlocked_count,
        approved_ads=approved_ads,
        rewards_paused=rewards_paused,
    )


@user_bp.route("/wallet")
@login_required
@active_user_required
def wallet():
    w = ensure_user_wallet(current_user.id)
    txs = (
        db.session.query(Transaction)
        .filter_by(user_id=current_user.id)
        .order_by(Transaction.created_at.desc())
        .limit(10)
        .all()
    )
    return render_template(
        "user/wallet.html",
        wallet=w,
        transactions=txs,
        min_withdrawal_units=get_int("min_withdrawal_units", 500_000),
    )


@user_bp.route("/transactions")
@login_required
@active_user_required
def transactions():
    tx_type = request.args.get("type", "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    q = db.session.query(Transaction).filter_by(user_id=current_user.id)
    if tx_type:
        q = q.filter_by(tx_type=tx_type)
    pagination = q.order_by(Transaction.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template("user/transactions.html", pagination=pagination, tx_type=tx_type)


@user_bp.route("/withdraw", methods=["GET", "POST"])
@login_required
@active_user_required
def withdraw():
    w = ensure_user_wallet(current_user.id)
    min_units = get_int("min_withdrawal_units", 500_000)
    fee_units = get_int("withdrawal_fee_units", 0)
    require_verified = get_bool("require_verified_for_withdrawal", True)
    form = WithdrawalForm()

    if form.validate_on_submit():
        try:
            amount_units = php_to_units(form.amount_php.data)
            ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
            idem = request.form.get("idempotency_key") or None
            wd = submit_withdrawal_request(
                user=current_user,
                amount_units=amount_units,
                method_code=form.method_code.data,
                account_name=form.account_name.data,
                account_number=form.account_number.data,
                confirmed=bool(form.confirmed.data),
                idempotency_key=idem,
                ip_address=ip,
            )
            flash(f"Withdrawal request {wd.reference_no} submitted and funds reserved for review.", "success")
            return redirect(url_for("user.withdraw"))
        except (ValueError, WithdrawalError) as exc:
            flash(str(exc), "danger")

    history = (
        db.session.query(Withdrawal)
        .filter_by(user_id=current_user.id)
        .order_by(Withdrawal.created_at.desc())
        .all()
    )
    return render_template(
        "user/withdraw.html",
        wallet=w,
        form=form,
        history=history,
        min_units=min_units,
        fee_units=fee_units,
        require_verified=require_verified,
        new_idempotency_key=str(uuid.uuid4()),
    )


@user_bp.route("/bots")
@login_required
@active_user_required
def bot_shop():
    bots = (
        db.session.query(ClickerBot)
        .filter_by(is_enabled=True)
        .order_by(ClickerBot.sort_order.asc())
        .all()
    )
    wallet = ensure_user_wallet(current_user.id)
    active_bot = get_active_bot_for_user(current_user.id)
    return render_template(
        "user/bot_shop.html",
        bots=bots,
        wallet=wallet,
        active_bot=active_bot,
        daily_limit=get_int("daily_tap_limit", 10_000),
    )


@user_bp.route("/bots/<uuid:bot_id>/purchase", methods=["POST"])
@login_required
@active_user_required
def bot_purchase(bot_id):
    try:
        purchase = purchase_bot(
            user=current_user,
            bot_id=bot_id,
            idempotency_key=request.form.get("idempotency_key") or None,
        )
        flash(f"{purchase.bot.name} purchased and activated (Ref: {purchase.reference_no}).", "success")
        return redirect(url_for("user.my_bots"))
    except BotError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("user.bot_shop"))


@user_bp.route("/my-bots")
@login_required
@active_user_required
def my_bots():
    active_bot = get_active_bot_for_user(current_user.id)
    purchases = (
        db.session.query(BotPurchase)
        .filter_by(user_id=current_user.id)
        .order_by(BotPurchase.created_at.desc())
        .all()
    )
    usage = (
        db.session.query(DailyTapUsage)
        .filter_by(user_id=current_user.id, usage_date=manila_today())
        .first()
    )
    return render_template(
        "user/my_bots.html",
        active_bot=active_bot,
        purchases=purchases,
        today_bot_taps=usage.bot_taps if usage else 0,
        today_valid_taps=usage.valid_taps if usage else 0,
        daily_limit=get_int("daily_tap_limit", 10_000),
    )


@user_bp.route("/my-bots/<uuid:purchase_id>/toggle", methods=["POST"])
@login_required
@active_user_required
def bot_toggle(purchase_id):
    try:
        p = toggle_bot_pause(current_user.id, purchase_id)
        flash(f"{p.bot.name} status updated to {p.status.upper()}.", "info")
    except BotError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("user.my_bots"))


@user_bp.route("/my-bots/sync", methods=["POST"])
@login_required
@active_user_required
def bot_sync():
    res = run_bot_tick_for_user(current_user)
    if res.get("accepted_taps", 0) > 0:
        flash(f"ClickerBot credited {res['accepted_taps']:,} valid taps ({res['earned_php']}).", "success")
    else:
        reason = res.get("reason", "no_taps_due").replace("_", " ")
        flash(f"Bot sync complete ({reason}).", "info")
    return redirect(url_for("user.my_bots"))


@user_bp.route("/referrals")
@login_required
@active_user_required
def referrals():
    summary = get_referral_summary(current_user.id)
    referral_url = f"{current_app.config['APP_URL']}/register?REF={current_user.referral_code}"
    return render_template(
        "user/referrals.html",
        summary=summary,
        referral_url=referral_url,
        m1_taps=get_int("referral_m1_taps", 1_000),
        m1_reward=get_int("referral_m1_reward_units", 10_000),
        m2_taps=get_int("referral_m2_taps", 10_000),
        m2_reward=get_int("referral_m2_reward_units", 20_000),
    )


@user_bp.route("/missions")
@login_required
@active_user_required
def missions():
    items = sync_user_missions(current_user.id)
    return render_template("user/missions.html", missions=items)


@user_bp.route("/missions/<uuid:mission_id>/claim", methods=["POST"])
@login_required
@active_user_required
def mission_claim(mission_id):
    ok, msg = claim_mission_reward(current_user.id, mission_id)
    flash(msg, "success" if ok else "warning")
    return redirect(url_for("user.missions"))


@user_bp.route("/achievements")
@login_required
@active_user_required
def achievements():
    all_ach = db.session.query(Achievement).filter_by(is_active=True).order_by(Achievement.criteria_value.asc()).all()
    unlocked = {
        ua.achievement_id: ua
        for ua in db.session.query(UserAchievement).filter_by(user_id=current_user.id).all()
    }
    return render_template(
        "user/achievements.html",
        achievements=all_ach,
        unlocked=unlocked,
        profile=current_user.profile,
    )


@user_bp.route("/notifications")
@login_required
@active_user_required
def notifications():
    items = (
        db.session.query(Notification)
        .filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return render_template("user/notifications.html", notifications=items)


@user_bp.route("/notifications/<uuid:notif_id>/read", methods=["POST"])
@login_required
def notification_read(notif_id):
    mark_read(current_user.id, notif_id)
    return redirect(url_for("user.notifications"))


@user_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def notifications_read_all():
    mark_all_read(current_user.id)
    flash("All notifications marked as read.", "info")
    return redirect(url_for("user.notifications"))


@user_bp.route("/profile", methods=["GET", "POST"])
@login_required
@active_user_required
def profile():
    p = current_user.profile
    form = ProfileForm(obj=p)
    if form.validate_on_submit():
        p.display_name = (form.display_name.data or current_user.username).strip()
        p.full_name = (form.full_name.data or "").strip()
        p.phone_number = (form.phone_number.data or "").strip()
        p.bio = (form.bio.data or "").strip()
        p.email_notifications = bool(form.email_notifications.data)
        db.session.commit()
        flash("Profile updated successfully.", "success")
        return redirect(url_for("user.profile"))
    return render_template("user/profile.html", form=form, profile=p)


@user_bp.route("/settings")
@login_required
@active_user_required
def settings():
    return render_template("user/settings.html")


@user_bp.route("/support", methods=["GET", "POST"])
@login_required
def support():
    form = SupportTicketForm()
    if request.method == "GET":
        form.email.data = current_user.email
    if form.validate_on_submit():
        ticket = SupportTicket(
            reference_no=generate_reference("SUP"),
            user_id=current_user.id,
            email=form.email.data.strip().lower(),
            subject=form.subject.data.strip(),
            category=form.category.data,
            message=form.message.data.strip(),
        )
        db.session.add(ticket)
        db.session.commit()
        flash(f"Support ticket {ticket.reference_no} submitted. Our team will respond shortly.", "success")
        return redirect(url_for("user.support"))
    tickets = (
        db.session.query(SupportTicket)
        .filter_by(user_id=current_user.id)
        .order_by(SupportTicket.created_at.desc())
        .all()
    )
    return render_template("user/support.html", form=form, tickets=tickets)
