"""Secure administrator dashboard routes (all 14 modules) with RBAC + MFA + audit logging."""

import uuid
from datetime import date

from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user
from sqlalchemy import func

from app.constants import (
    AccountStatus,
    AdApprovalStatus,
    AdRevenuePaymentStatus,
    BotLicenseType,
    NotificationType,
    UserRole,
    WithdrawalStatus,
)
from app.extensions import db
from app.models.advertising import (
    AdvertisingPlacement,
    AdvertisingProvider,
    AdvertisingRevenue,
)
from app.models.bots import BotPurchase, ClickerBot
from app.models.engagement import Mission
from app.models.finance import RewardBudget, Transaction, Wallet
from app.models.game import DailyTapUsage, TapRecord
from app.models.referrals import Referral
from app.models.system import AdminLog, AppSetting, FraudFlag, SupportTicket
from app.models.user import User
from app.models.withdrawals import Withdrawal
from app.services.ad_service import (
    AdPolicyError,
    get_ad_revenue_summary,
    record_ad_revenue_report,
    set_provider_approval,
)
from app.services.audit_service import log_admin_action
from app.services.auth_service import AuthError, register_user
from app.services.finance_service import (
    export_financial_excel,
    export_transactions_csv,
    get_financial_overview,
    get_period_summary,
    run_all_wallet_reconciliations,
)
from app.services.fraud_service import resolve_flag
from app.services.ledger_service import (
    LedgerError,
    admin_adjust_wallet,
    reconcile_wallet,
)
from app.services.notification_service import create_notification
from app.services.settings_service import update_setting
from app.services.withdrawal_service import (
    WithdrawalError,
    approve_withdrawal,
    confirm_withdrawal_paid,
    mark_withdrawal_processing,
    reject_or_fail_withdrawal,
)
from app.utils.currency import format_php, php_to_units
from app.utils.decorators import admin_required
from app.utils.time_utils import manila_today, utcnow

import io

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/")
@admin_required("admin.dashboard")
def dashboard():
    overview = get_financial_overview()
    series_7d = get_period_summary(7)
    recent_wds = (
        db.session.query(Withdrawal)
        .filter_by(status=WithdrawalStatus.PENDING.value)
        .order_by(Withdrawal.created_at.asc())
        .limit(5)
        .all()
    )
    open_flags = (
        db.session.query(FraudFlag)
        .filter_by(status="open")
        .order_by(FraudFlag.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "admin/dashboard.html",
        overview=overview,
        series=series_7d,
        recent_wds=recent_wds,
        open_flags=open_flags,
    )


# 2. User Management
@admin_bp.route("/users")
@admin_required("users.view")
def users():
    q_text = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()
    page = max(1, request.args.get("page", 1, type=int))

    q = db.session.query(User).filter_by(is_deleted=False)
    if q_text:
        like = f"%{q_text}%"
        q = q.filter((User.username.ilike(like)) | (User.email.ilike(like)) | (User.referral_code.ilike(like)))
    if status:
        q = q.filter_by(status=status)

    pagination = q.order_by(User.created_at.desc()).paginate(page=page, per_page=25, error_out=False)
    return render_template("admin/users.html", pagination=pagination, q_text=q_text, status=status)


@admin_bp.route("/users/<uuid:user_id>")
@admin_required("users.view")
def user_detail(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "warning")
        return redirect(url_for("admin.users"))
    txs = db.session.query(Transaction).filter_by(user_id=user.id).order_by(Transaction.created_at.desc()).limit(30).all()
    taps = db.session.query(DailyTapUsage).filter_by(user_id=user.id).order_by(DailyTapUsage.usage_date.desc()).limit(14).all()
    bots = db.session.query(BotPurchase).filter_by(user_id=user.id).order_by(BotPurchase.created_at.desc()).all()
    refs = db.session.query(Referral).filter_by(referrer_id=user.id).all()
    flags = db.session.query(FraudFlag).filter_by(user_id=user.id).order_by(FraudFlag.created_at.desc()).all()
    reconciliation = reconcile_wallet(user.id)
    return render_template(
        "admin/user_detail.html",
        user=user,
        transactions=txs,
        daily_taps=taps,
        bots=bots,
        referrals=refs,
        flags=flags,
        reconciliation=reconciliation,
    )


@admin_bp.route("/users/<uuid:user_id>/status", methods=["POST"])
@admin_required("users.suspend")
def user_status(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "warning")
        return redirect(url_for("admin.users"))
    if user.role == UserRole.SUPER_ADMIN.value and current_user.role != UserRole.SUPER_ADMIN.value:
        flash("Cannot modify a Super Admin account.", "danger")
        return redirect(url_for("admin.user_detail", user_id=user.id))

    new_status = request.form.get("status", "").strip()
    reason = request.form.get("reason", "").strip()
    if new_status not in {s.value for s in AccountStatus}:
        flash("Invalid status.", "danger")
        return redirect(url_for("admin.user_detail", user_id=user.id))

    old_status = user.status
    user.status = new_status
    log_admin_action(
        admin_id=current_user.id,
        action="user.status_change",
        entity_type="user",
        entity_id=user.id,
        old_value=old_status,
        new_value={"status": new_status, "reason": reason},
    )
    if new_status == AccountStatus.SUSPENDED.value:
        create_notification(
            user_id=user.id,
            notif_type=NotificationType.SECURITY_ALERT,
            title="Account Suspended",
            message=f"Your account has been suspended for review. Reason: {reason or 'Policy review'}.",
            link_url="/support",
        )
    db.session.commit()
    flash(f"User status updated to {new_status}.", "success")
    return redirect(url_for("admin.user_detail", user_id=user.id))


# 3. Tap Monitoring
@admin_bp.route("/taps")
@admin_required("taps.view")
def taps():
    records = db.session.query(TapRecord).order_by(TapRecord.created_at.desc()).limit(50).all()
    daily = db.session.query(DailyTapUsage).order_by(DailyTapUsage.usage_date.desc(), DailyTapUsage.valid_taps.desc()).limit(30).all()
    series = get_period_summary(14)
    return render_template("admin/taps.html", records=records, daily=daily, series=series)


# 4. Wallet Monitoring & Audited Adjustments
@admin_bp.route("/wallets", methods=["GET", "POST"])
@admin_required("wallets.view")
def wallets():
    if request.method == "POST":
        return redirect(url_for("admin.wallets"))
    page = max(1, request.args.get("page", 1, type=int))
    pagination = (
        db.session.query(Wallet, User)
        .join(User, Wallet.user_id == User.id)
        .order_by(Wallet.available_balance_units.desc())
        .paginate(page=page, per_page=25, error_out=False)
    )
    recent_txs = db.session.query(Transaction).order_by(Transaction.created_at.desc()).limit(25).all()
    reconcile_summary = run_all_wallet_reconciliations(limit=200)
    return render_template(
        "admin/wallets.html",
        pagination=pagination,
        recent_txs=recent_txs,
        reconcile=reconcile_summary,
    )


@admin_bp.route("/wallets/<uuid:user_id>/adjust", methods=["POST"])
@admin_required("wallets.adjust")
def wallet_adjust(user_id):
    direction = request.form.get("direction", "credit")
    amount_php = request.form.get("amount_php", "0")
    reason = request.form.get("reason", "").strip()
    try:
        units = php_to_units(amount_php)
        signed = units if direction == "credit" else -units
        tx = admin_adjust_wallet(
            user_id=user_id,
            signed_amount_units=signed,
            reason=reason,
            admin_id=current_user.id,
        )
        log_admin_action(
            admin_id=current_user.id,
            action="wallet.adjust",
            entity_type="wallet",
            entity_id=user_id,
            new_value={"direction": direction, "units": units, "reason": reason, "tx_ref": tx.reference_no},
            commit=True,
        )
        flash(f"Audited adjustment recorded ({tx.reference_no}).", "success")
    except (ValueError, LedgerError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.user_detail", user_id=user_id))


# 5. Withdrawal Management
@admin_bp.route("/withdrawals")
@admin_required("withdrawals.view")
def withdrawals():
    status = request.args.get("status", "").strip()
    q = db.session.query(Withdrawal)
    if status:
        q = q.filter_by(status=status)
    rows = q.order_by(Withdrawal.created_at.desc()).limit(100).all()
    counts = dict(
        db.session.query(Withdrawal.status, func.count(Withdrawal.id))
        .group_by(Withdrawal.status)
        .all()
    )
    return render_template("admin/withdrawals.html", withdrawals=rows, status=status, counts=counts)


@admin_bp.route("/withdrawals/<uuid:wd_id>/action", methods=["POST"])
@admin_required("withdrawals.review")
def withdrawal_action(wd_id):
    action = request.form.get("action", "")
    notes = request.form.get("notes", "").strip()
    provider_ref = request.form.get("provider_reference", "").strip()
    try:
        if action == "approve":
            approve_withdrawal(wd_id, current_user.id, notes=notes)
            flash("Withdrawal approved.", "success")
        elif action == "processing":
            _, msg = mark_withdrawal_processing(wd_id, current_user.id, notes=notes)
            flash(f"Marked as PROCESSING. {msg}", "info")
        elif action == "paid":
            confirm_withdrawal_paid(wd_id, current_user.id, provider_reference=provider_ref, notes=notes)
            flash("Withdrawal verified PAID and settled in ledger.", "success")
        elif action == "reject":
            reject_or_fail_withdrawal(wd_id, current_user.id, reason=notes, mark_failed=False)
            flash("Withdrawal rejected and reserved funds returned to user wallet.", "warning")
        elif action == "fail":
            reject_or_fail_withdrawal(wd_id, current_user.id, reason=notes, mark_failed=True)
            flash("Withdrawal marked FAILED and reserved funds reversed to user wallet.", "warning")
        else:
            flash("Unknown withdrawal action.", "danger")
    except WithdrawalError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.withdrawals"))


# 6. ClickerBot Management
@admin_bp.route("/bots", methods=["GET", "POST"])
@admin_required("bots.manage")
def bots():
    if request.method == "POST":
        action = request.form.get("action", "update")
        if action == "create":
            try:
                price_units = php_to_units(request.form.get("price_php", "0"))
                is_perm = request.form.get("is_permanent") == "on"
                dur = None if is_perm else int(request.form.get("duration_days", "30"))
                bot = ClickerBot(
                    code=request.form.get("code", "").strip().upper(),
                    name=request.form.get("name", "").strip(),
                    description=request.form.get("description", "").strip(),
                    taps_per_second=max(1, int(request.form.get("taps_per_second", "1"))),
                    duration_days=dur,
                    license_type=BotLicenseType.PERMANENT.value if is_perm else request.form.get("license_type", "subscription"),
                    price_units=price_units,
                    is_permanent=is_perm,
                    is_enabled=request.form.get("is_enabled") == "on",
                    sort_order=int(request.form.get("sort_order", "10")),
                    badge_color=request.form.get("badge_color", "violet"),
                )
                db.session.add(bot)
                db.session.flush()
                log_admin_action(
                    admin_id=current_user.id,
                    action="bot.create",
                    entity_type="clicker_bot",
                    entity_id=bot.id,
                    new_value={"code": bot.code, "price_units": price_units, "tps": bot.taps_per_second},
                )
                db.session.commit()
                flash(f"Bot package '{bot.name}' created.", "success")
            except Exception as exc:
                db.session.rollback()
                flash(f"Could not create bot: {exc}", "danger")
        elif action == "update":
            bot = db.session.get(ClickerBot, uuid.UUID(request.form["bot_id"]))
            if bot:
                old = {"price_units": bot.price_units, "tps": bot.taps_per_second, "enabled": bot.is_enabled}
                try:
                    bot.price_units = php_to_units(request.form.get("price_php", "0"))
                    bot.taps_per_second = max(1, int(request.form.get("taps_per_second", bot.taps_per_second)))
                    bot.is_enabled = request.form.get("is_enabled") == "on"
                    if not bot.is_permanent:
                        bot.duration_days = max(1, int(request.form.get("duration_days", bot.duration_days or 30)))
                    log_admin_action(
                        admin_id=current_user.id,
                        action="bot.update",
                        entity_type="clicker_bot",
                        entity_id=bot.id,
                        old_value=old,
                        new_value={"price_units": bot.price_units, "tps": bot.taps_per_second, "enabled": bot.is_enabled},
                    )
                    db.session.commit()
                    flash(f"Updated {bot.name}.", "success")
                except ValueError as exc:
                    flash(str(exc), "danger")
        return redirect(url_for("admin.bots"))

    catalog = db.session.query(ClickerBot).order_by(ClickerBot.sort_order.asc()).all()
    purchases = db.session.query(BotPurchase).order_by(BotPurchase.created_at.desc()).limit(50).all()
    return render_template("admin/bots.html", bots=catalog, purchases=purchases)


# 7. Referral Management
@admin_bp.route("/referrals")
@admin_required("referrals.view")
def referrals():
    refs = db.session.query(Referral).order_by(Referral.created_at.desc()).limit(100).all()
    return render_template("admin/referrals.html", referrals=refs)


# 8. Mission Management
@admin_bp.route("/missions", methods=["GET", "POST"])
@admin_required("missions.manage")
def missions():
    if request.method == "POST":
        action = request.form.get("action", "update")
        if action == "update":
            m = db.session.get(Mission, uuid.UUID(request.form["mission_id"]))
            if m:
                try:
                    m.reward_units = php_to_units(request.form.get("reward_php", "0"))
                    m.budget_units = php_to_units(request.form.get("budget_php", "0"))
                    m.is_active = request.form.get("is_active") == "on"
                    log_admin_action(
                        admin_id=current_user.id,
                        action="mission.update",
                        entity_type="mission",
                        entity_id=m.id,
                        new_value={"reward_units": m.reward_units, "budget_units": m.budget_units, "is_active": m.is_active},
                    )
                    db.session.commit()
                    flash(f"Mission '{m.title}' updated.", "success")
                except ValueError as exc:
                    flash(str(exc), "danger")
        elif action == "create":
            try:
                m = Mission(
                    code=request.form.get("code", "").strip().upper(),
                    title=request.form.get("title", "").strip(),
                    description=request.form.get("description", "").strip(),
                    mission_type=request.form.get("mission_type", "daily_taps"),
                    target_value=max(1, int(request.form.get("target_value", "500"))),
                    reward_units=php_to_units(request.form.get("reward_php", "0")),
                    budget_units=php_to_units(request.form.get("budget_php", "0")),
                    is_repeatable_daily=request.form.get("is_repeatable_daily") == "on",
                    is_active=False,  # Always start inactive until budget reviewed
                )
                db.session.add(m)
                db.session.commit()
                flash(f"Mission '{m.title}' created (inactive by default until reviewed).", "success")
            except Exception as exc:
                db.session.rollback()
                flash(f"Error creating mission: {exc}", "danger")
        return redirect(url_for("admin.missions"))

    items = db.session.query(Mission).order_by(Mission.created_at.desc()).all()
    return render_template("admin/missions.html", missions=items)


# 9. Advertising Management
@admin_bp.route("/ads", methods=["GET", "POST"])
@admin_required("ads.view")
def ads():
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "add_provider":
                p = AdvertisingProvider(
                    name=request.form.get("name", "").strip(),
                    code=request.form.get("code", "").strip().lower(),
                    approval_status=AdApprovalStatus.PENDING_REVIEW.value,
                    written_policy_confirmed=False,
                    policy_reference_url=request.form.get("policy_reference_url", "").strip() or None,
                    policy_notes=request.form.get("policy_notes", "").strip() or None,
                    is_active=False,
                )
                db.session.add(p)
                db.session.commit()
                flash(f"Provider '{p.name}' registered in PENDING_REVIEW status.", "success")
            elif action == "update_provider":
                set_provider_approval(
                    uuid.UUID(request.form["provider_id"]),
                    approval_status=request.form.get("approval_status", "pending_review"),
                    written_policy_confirmed=request.form.get("written_policy_confirmed") == "on",
                    is_active=request.form.get("is_active") == "on",
                    policy_reference_url=request.form.get("policy_reference_url", "").strip() or None,
                    policy_notes=request.form.get("policy_notes", "").strip() or None,
                    admin_id=current_user.id,
                )
                flash("Provider policy status updated.", "success")
            elif action == "add_placement":
                pl = AdvertisingPlacement(
                    provider_id=uuid.UUID(request.form["provider_id"]),
                    placement_id=request.form.get("placement_id", "").strip(),
                    name=request.form.get("name", "").strip(),
                    placement_type=request.form.get("placement_type", "banner"),
                    screen_location=request.form.get("screen_location", "non_incentivized"),
                    is_active=False,
                )
                db.session.add(pl)
                db.session.commit()
                flash(f"Placement '{pl.name}' created.", "success")
            elif action == "record_revenue":
                record_ad_revenue_report(
                    provider_id=uuid.UUID(request.form["provider_id"]),
                    placement_id=uuid.UUID(request.form["placement_id"]) if request.form.get("placement_id") else None,
                    report_date=date.fromisoformat(request.form.get("report_date") or manila_today().isoformat()),
                    impressions=int(request.form.get("impressions") or 0),
                    estimated_units=php_to_units(request.form.get("estimated_php") or "0"),
                    finalized_units=php_to_units(request.form.get("finalized_php") or "0"),
                    received_units=php_to_units(request.form.get("received_php") or "0"),
                    payment_status=request.form.get("payment_status", AdRevenuePaymentStatus.ESTIMATED.value),
                    reference_no=request.form.get("reference_no", "").strip() or None,
                    notes=request.form.get("notes", "").strip() or None,
                    admin_id=current_user.id,
                )
                flash("Advertising revenue report recorded.", "success")
        except (ValueError, AdPolicyError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        return redirect(url_for("admin.ads"))

    providers = db.session.query(AdvertisingProvider).order_by(AdvertisingProvider.created_at.desc()).all()
    placements = db.session.query(AdvertisingPlacement).order_by(AdvertisingPlacement.created_at.desc()).all()
    revenues = db.session.query(AdvertisingRevenue).order_by(AdvertisingRevenue.report_date.desc()).limit(50).all()
    summary = get_ad_revenue_summary()
    return render_template(
        "admin/ads.html",
        providers=providers,
        placements=placements,
        revenues=revenues,
        summary=summary,
        today=manila_today().isoformat(),
    )


# 10. Financial Management & Exports
@admin_bp.route("/finance", methods=["GET", "POST"])
@admin_required("finance.view")
def finance():
    if request.method == "POST":
        try:
            b = RewardBudget(
                name=request.form.get("name", "Global Reserve Budget").strip(),
                budget_type="global",
                allocated_units=php_to_units(request.form.get("allocated_php", "0")),
                reserve_floor_units=php_to_units(request.form.get("reserve_floor_php", "0")),
                is_active=True,
                notes=request.form.get("notes", "").strip(),
                updated_by_id=current_user.id,
            )
            db.session.add(b)
            log_admin_action(
                admin_id=current_user.id,
                action="reward_budget.create",
                entity_type="reward_budget",
                entity_id=b.name,
                new_value={"allocated_units": b.allocated_units, "reserve_floor_units": b.reserve_floor_units},
            )
            db.session.commit()
            flash("Reward budget created.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("admin.finance"))

    overview = get_financial_overview()
    series_30d = get_period_summary(30)
    budgets = db.session.query(RewardBudget).order_by(RewardBudget.created_at.desc()).all()
    return render_template("admin/finance.html", overview=overview, series=series_30d, budgets=budgets)


@admin_bp.route("/finance/export/csv")
@admin_required("finance.export")
def finance_export_csv():
    csv_data = export_transactions_csv()
    log_admin_action(admin_id=current_user.id, action="finance.export_csv", entity_type="report", commit=True)
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=tapcash_transactions.csv"},
    )


@admin_bp.route("/finance/export/excel")
@admin_required("finance.export")
def finance_export_excel():
    xlsx = export_financial_excel()
    log_admin_action(admin_id=current_user.id, action="finance.export_excel", entity_type="report", commit=True)
    return send_file(
        io.BytesIO(xlsx),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="tapcash_financial_report.xlsx",
    )


# 11. Fraud Monitoring
@admin_bp.route("/fraud", methods=["GET", "POST"])
@admin_required("fraud.view")
def fraud():
    if request.method == "POST":
        flag_id = uuid.UUID(request.form["flag_id"])
        status = request.form.get("status", "dismissed")
        notes = request.form.get("notes", "").strip()
        resolve_flag(flag_id, status, current_user.id, notes)
        log_admin_action(
            admin_id=current_user.id,
            action="fraud_flag.resolve",
            entity_type="fraud_flag",
            entity_id=flag_id,
            new_value={"status": status, "notes": notes},
            commit=True,
        )
        flash("Fraud flag updated.", "success")
        return redirect(url_for("admin.fraud"))

    status = request.args.get("status", "").strip()
    q = db.session.query(FraudFlag)
    if status:
        q = q.filter_by(status=status)
    flags = q.order_by(FraudFlag.created_at.desc()).limit(100).all()
    tickets = db.session.query(SupportTicket).order_by(SupportTicket.created_at.desc()).limit(30).all()
    return render_template("admin/fraud.html", flags=flags, status=status, tickets=tickets)


@admin_bp.route("/support/<uuid:ticket_id>/reply", methods=["POST"])
@admin_required("support.manage")
def support_reply(ticket_id):
    ticket = db.session.get(SupportTicket, ticket_id)
    if ticket:
        ticket.admin_reply = request.form.get("reply", "").strip()
        ticket.status = request.form.get("status", "resolved")
        ticket.assigned_to_id = current_user.id
        if ticket.status == "resolved":
            ticket.resolved_at = utcnow()
        db.session.commit()
        flash(f"Updated support ticket {ticket.reference_no}.", "success")
    return redirect(url_for("admin.fraud"))


# 12. System Settings
@admin_bp.route("/settings", methods=["GET", "POST"])
@admin_required("*")
def settings():
    if request.method == "POST":
        updated = 0
        for key, value in request.form.items():
            if key in {"csrf_token"}:
                continue
            try:
                existing = db.session.query(AppSetting).filter_by(key=key).first()
                if existing and existing.value != value:
                    update_setting(key, value, admin_id=current_user.id)
                    updated += 1
            except ValueError as exc:
                flash(str(exc), "danger")
        if updated:
            flash(f"Updated {updated} setting(s). All changes logged to Audit Logs.", "success")
        else:
            flash("No settings changed.", "info")
        return redirect(url_for("admin.settings"))

    all_settings = db.session.query(AppSetting).order_by(AppSetting.category.asc(), AppSetting.key.asc()).all()
    grouped: dict[str, list[AppSetting]] = {}
    for s in all_settings:
        grouped.setdefault(s.category, []).append(s)
    return render_template("admin/settings.html", grouped=grouped)


# 13. Admin User Management
@admin_bp.route("/admins", methods=["GET", "POST"])
@admin_required("*")
def admins():
    if request.method == "POST":
        try:
            role = request.form.get("role", UserRole.SUPPORT_ADMIN.value)
            if role not in UserRole.admin_roles():
                raise AuthError("Invalid administrator role.")
            user, _ = register_user(
                username=request.form.get("username", ""),
                email=request.form.get("email", ""),
                password=request.form.get("password", ""),
                confirm_password=request.form.get("confirm_password", ""),
                role=role,
                email_verified=True,
            )
            log_admin_action(
                admin_id=current_user.id,
                action="admin_user.create",
                entity_type="user",
                entity_id=user.id,
                new_value={"username": user.username, "role": role},
                commit=True,
            )
            flash(f"Admin account '{user.username}' ({role}) created. MFA setup required on login.", "success")
        except AuthError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("admin.admins"))

    admin_users = (
        db.session.query(User)
        .filter(User.role.in_(list(UserRole.admin_roles())))
        .order_by(User.created_at.asc())
        .all()
    )
    return render_template("admin/admins.html", admins=admin_users, roles=sorted(UserRole.admin_roles()))


# 14. Audit Logs
@admin_bp.route("/audit-logs")
@admin_required("audit.view")
def audit_logs():
    action = request.args.get("action", "").strip()
    q = db.session.query(AdminLog)
    if action:
        q = q.filter(AdminLog.action.ilike(f"%{action}%"))
    logs = q.order_by(AdminLog.created_at.desc()).limit(150).all()
    return render_template("admin/audit_logs.html", logs=logs, action_filter=action)
