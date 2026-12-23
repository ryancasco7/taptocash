"""Financial management, KPIs, net operating result, reconciliation, and CSV/Excel export."""

import csv
import io
from datetime import date, timedelta
from typing import Any

from openpyxl import Workbook
from sqlalchemy import func

from app.constants import LedgerAccountType, TransactionType, WithdrawalStatus
from app.extensions import db
from app.models.advertising import AdvertisingRevenue
from app.models.bots import BotPurchase
from app.models.finance import Transaction, Wallet
from app.models.game import DailyTapUsage
from app.models.user import User
from app.models.withdrawals import Withdrawal
from app.services.ledger_service import (
    get_account_balance,
    get_system_account,
    reconcile_wallet,
    verify_global_ledger_balance,
)
from app.services.settings_service import get_int
from app.utils.currency import format_php, units_to_decimal
from app.utils.time_utils import manila_today


def get_financial_overview() -> dict[str, Any]:
    """Compute platform-wide financial metrics directly from database & ledger.

    Formula:
        Net Operating Result = received_ad_revenue
                             - tap_rewards_expense
                             - referral_rewards_expense
                             - mission_rewards_expense
                             - payment_fees
                             - operating_expenses
    (Bot sales are reported separately and NOT treated as profit until liabilities/expenses are accounted for.)
    """
    avail_sum, pending_sum, reserved_sum, withdrawn_sum, bot_spent_sum = (
        db.session.query(
            func.coalesce(func.sum(Wallet.available_balance_units), 0),
            func.coalesce(func.sum(Wallet.pending_balance_units), 0),
            func.coalesce(func.sum(Wallet.reserved_balance_units), 0),
            func.coalesce(func.sum(Wallet.total_withdrawn_units), 0),
            func.coalesce(func.sum(Wallet.total_bot_spent_units), 0),
        ).one()
    )

    tap_expense = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_REWARD_EXPENSE), normal="DEBIT")
    ref_expense = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_REFERRAL_EXPENSE), normal="DEBIT")
    mission_expense = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_MISSION_EXPENSE), normal="DEBIT")
    fee_expense = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_FEE_EXPENSE), normal="DEBIT")
    cash_reserve = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_CASH_RESERVE), normal="DEBIT")
    received_ad_ledger = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_AD_REVENUE), normal="CREDIT")
    bot_revenue_ledger = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_BOT_REVENUE), normal="CREDIT")

    est_ad, fin_ad, rec_ad = (
        db.session.query(
            func.coalesce(func.sum(AdvertisingRevenue.estimated_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.finalized_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.received_units), 0),
        ).one()
    )

    operating_expenses = get_int("operating_expenses_units", 0)
    total_rewards_issued = tap_expense + ref_expense + mission_expense
    outstanding_liabilities = int(avail_sum) + int(pending_sum) + int(reserved_sum)

    received_revenue = int(received_ad_ledger)
    net_operating_result = (
        received_revenue
        - total_rewards_issued
        - int(fee_expense)
        - int(operating_expenses)
    )

    total_users = db.session.query(func.count(User.id)).filter_by(is_deleted=False).scalar() or 0
    today = manila_today()
    month_start = today.replace(day=1)
    active_today = (
        db.session.query(func.count(DailyTapUsage.id))
        .filter_by(usage_date=today)
        .scalar()
        or 0
    )
    active_month = (
        db.session.query(func.count(func.distinct(DailyTapUsage.user_id)))
        .filter(DailyTapUsage.usage_date >= month_start)
        .scalar()
        or 0
    )
    total_valid_taps, total_rejected_taps = (
        db.session.query(
            func.coalesce(func.sum(DailyTapUsage.valid_taps), 0),
            func.coalesce(func.sum(DailyTapUsage.rejected_taps), 0),
        ).one()
    )
    total_wd_requests = db.session.query(func.count(Withdrawal.id)).scalar() or 0
    pending_wd_count = (
        db.session.query(func.count(Withdrawal.id))
        .filter(Withdrawal.status.in_([
            WithdrawalStatus.PENDING.value,
            WithdrawalStatus.APPROVED.value,
            WithdrawalStatus.PROCESSING.value,
        ]))
        .scalar()
        or 0
    )
    paid_wd_count = (
        db.session.query(func.count(Withdrawal.id))
        .filter_by(status=WithdrawalStatus.PAID.value)
        .scalar()
        or 0
    )
    total_bot_purchases = db.session.query(func.count(BotPurchase.id)).scalar() or 0

    return {
        "total_users": int(total_users),
        "active_today": int(active_today),
        "active_month": int(active_month),
        "total_valid_taps": int(total_valid_taps),
        "total_rejected_taps": int(total_rejected_taps),
        "total_rewards_issued_units": int(total_rewards_issued),
        "tap_rewards_units": int(tap_expense),
        "referral_rewards_units": int(ref_expense),
        "mission_rewards_units": int(mission_expense),
        "available_user_balances_units": int(avail_sum),
        "pending_user_balances_units": int(pending_sum),
        "reserved_withdrawals_units": int(reserved_sum),
        "outstanding_liabilities_units": int(outstanding_liabilities),
        "total_paid_out_units": int(withdrawn_sum),
        "total_bot_sales_units": int(bot_revenue_ledger),
        "total_bot_purchases": int(total_bot_purchases),
        "estimated_ad_revenue_units": int(est_ad),
        "finalized_ad_revenue_units": int(fin_ad),
        "received_ad_revenue_units": int(received_ad_ledger),
        "unpaid_ad_revenue_units": max(0, int(fin_ad) - int(rec_ad)),
        "payment_fees_units": int(fee_expense),
        "operating_expenses_units": int(operating_expenses),
        "available_payout_reserve_units": int(cash_reserve),
        "net_operating_result_units": int(net_operating_result),
        "total_withdrawal_requests": int(total_wd_requests),
        "pending_withdrawals_count": int(pending_wd_count),
        "paid_withdrawals_count": int(paid_wd_count),
        "ledger_check": verify_global_ledger_balance(),
        # Reference alias
        "bot_spent_wallet_units": int(bot_spent_sum),
    }


def get_period_summary(days: int = 7) -> list[dict[str, Any]]:
    """Aggregate daily taps and earned rewards for the last N Asia/Manila days."""
    today = manila_today()
    start = today - timedelta(days=days - 1)
    rows = (
        db.session.query(
            DailyTapUsage.usage_date,
            func.coalesce(func.sum(DailyTapUsage.valid_taps), 0),
            func.coalesce(func.sum(DailyTapUsage.manual_taps), 0),
            func.coalesce(func.sum(DailyTapUsage.bot_taps), 0),
            func.coalesce(func.sum(DailyTapUsage.earned_units), 0),
            func.count(func.distinct(DailyTapUsage.user_id)),
        )
        .filter(DailyTapUsage.usage_date >= start)
        .group_by(DailyTapUsage.usage_date)
        .all()
    )
    by_day = {r[0]: r for r in rows}
    series = []
    for i in range(days):
        d = start + timedelta(days=i)
        r = by_day.get(d)
        series.append({
            "date": d.isoformat(),
            "label": d.strftime("%b %d"),
            "valid_taps": int(r[1]) if r else 0,
            "manual_taps": int(r[2]) if r else 0,
            "bot_taps": int(r[3]) if r else 0,
            "earned_units": int(r[4]) if r else 0,
            "earned_php": float(units_to_decimal(int(r[4]) if r else 0)),
            "active_users": int(r[5]) if r else 0,
        })
    return series


def run_all_wallet_reconciliations(limit: int = 500) -> dict[str, Any]:
    users = db.session.query(User.id).limit(limit).all()
    mismatches = []
    for (uid,) in users:
        res = reconcile_wallet(uid)
        if not res["is_balanced"]:
            mismatches.append(res)
    return {
        "checked": len(users),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "global_ledger": verify_global_ledger_balance(),
    }


def export_transactions_csv(limit: int = 5000) -> str:
    txs = db.session.query(Transaction).order_by(Transaction.created_at.desc()).limit(limit).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Reference No", "User ID", "Type", "Status",
        "Amount (Units)", "Amount (PHP)", "Description", "Created At (UTC)",
    ])
    for tx in txs:
        writer.writerow([
            tx.reference_no,
            str(tx.user_id) if tx.user_id else "SYSTEM",
            tx.tx_type,
            tx.status,
            tx.amount_units,
            format_php(tx.amount_units, decimals=4, include_symbol=False),
            tx.description,
            tx.created_at.isoformat() if tx.created_at else "",
        ])
    return buf.getvalue()


def export_financial_excel() -> bytes:
    """Export financial summary and recent ledger transactions as an Excel workbook."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Financial Summary"
    overview = get_financial_overview()

    ws.append(["Metric", "Units (1=₱0.0001)", "PHP / Count"])
    rows = [
        ("Total Users", "", overview["total_users"]),
        ("Active Users Today", "", overview["active_today"]),
        ("Total Valid Taps", "", overview["total_valid_taps"]),
        ("Total Rewards Issued", overview["total_rewards_issued_units"], format_php(overview["total_rewards_issued_units"], 4)),
        ("Tap Rewards Expense", overview["tap_rewards_units"], format_php(overview["tap_rewards_units"], 4)),
        ("Referral Rewards Expense", overview["referral_rewards_units"], format_php(overview["referral_rewards_units"], 4)),
        ("Mission Rewards Expense", overview["mission_rewards_units"], format_php(overview["mission_rewards_units"], 4)),
        ("Available User Balances", overview["available_user_balances_units"], format_php(overview["available_user_balances_units"], 4)),
        ("Reserved Withdrawals", overview["reserved_withdrawals_units"], format_php(overview["reserved_withdrawals_units"], 4)),
        ("Outstanding Liabilities", overview["outstanding_liabilities_units"], format_php(overview["outstanding_liabilities_units"], 4)),
        ("Total Paid Out", overview["total_paid_out_units"], format_php(overview["total_paid_out_units"], 4)),
        ("ClickerBot Sales (Gross)", overview["total_bot_sales_units"], format_php(overview["total_bot_sales_units"], 4)),
        ("Estimated Ad Revenue", overview["estimated_ad_revenue_units"], format_php(overview["estimated_ad_revenue_units"], 4)),
        ("Finalized Ad Revenue", overview["finalized_ad_revenue_units"], format_php(overview["finalized_ad_revenue_units"], 4)),
        ("Received Ad Revenue", overview["received_ad_revenue_units"], format_php(overview["received_ad_revenue_units"], 4)),
        ("Payment Processing Fees", overview["payment_fees_units"], format_php(overview["payment_fees_units"], 4)),
        ("Operating Expenses", overview["operating_expenses_units"], format_php(overview["operating_expenses_units"], 4)),
        ("Available Payout Reserve", overview["available_payout_reserve_units"], format_php(overview["available_payout_reserve_units"], 4)),
        ("Net Operating Result", overview["net_operating_result_units"], format_php(overview["net_operating_result_units"], 4)),
    ]
    for r in rows:
        ws.append(list(r))

    ws_tx = wb.create_sheet("Transactions")
    ws_tx.append(["Reference No", "User ID", "Type", "Status", "Units", "PHP", "Description", "Created At"])
    txs = db.session.query(Transaction).order_by(Transaction.created_at.desc()).limit(2000).all()
    for tx in txs:
        ws_tx.append([
            tx.reference_no,
            str(tx.user_id) if tx.user_id else "SYSTEM",
            tx.tx_type,
            tx.status,
            tx.amount_units,
            float(units_to_decimal(tx.amount_units)),
            tx.description,
            tx.created_at.isoformat() if tx.created_at else "",
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
