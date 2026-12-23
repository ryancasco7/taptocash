"""Public marketing, policy, disclosure, PWA, and health-check routes."""

from flask import Blueprint, current_app, jsonify, render_template, send_from_directory
from sqlalchemy import text

from app.extensions import db
from app.models.bots import ClickerBot
from app.services.settings_service import get_int
from app.utils.time_utils import utcnow

public_bp = Blueprint("public", __name__)


@public_bp.route("/")
def landing():
    bots = (
        db.session.query(ClickerBot)
        .filter_by(is_enabled=True)
        .order_by(ClickerBot.sort_order.asc())
        .all()
    )
    return render_template(
        "public/landing.html",
        bots=bots,
        tap_reward_units=get_int("tap_reward_units", 1),
        daily_tap_limit=get_int("daily_tap_limit", 10_000),
        min_withdrawal_units=get_int("min_withdrawal_units", 500_000),
        m1_reward_units=get_int("referral_m1_reward_units", 10_000),
        m2_reward_units=get_int("referral_m2_reward_units", 20_000),
    )


@public_bp.route("/about")
def about():
    return render_template("public/about.html")


@public_bp.route("/how-it-works")
def how_it_works():
    return render_template(
        "public/how_it_works.html",
        tap_reward_units=get_int("tap_reward_units", 1),
        daily_tap_limit=get_int("daily_tap_limit", 10_000),
        min_withdrawal_units=get_int("min_withdrawal_units", 500_000),
    )


@public_bp.route("/faq")
def faq():
    return render_template(
        "public/faq.html",
        min_withdrawal_units=get_int("min_withdrawal_units", 500_000),
        daily_tap_limit=get_int("daily_tap_limit", 10_000),
    )


@public_bp.route("/terms")
def terms():
    return render_template("public/terms.html")


@public_bp.route("/privacy")
def privacy():
    return render_template("public/privacy.html")


@public_bp.route("/disclosures")
def disclosures():
    return render_template("public/disclosures.html")


@public_bp.route("/support-info")
def support_info():
    return render_template("public/support_info.html")


@public_bp.route("/offline")
def offline():
    return render_template("public/offline.html")


@public_bp.route("/manifest.json")
def manifest():
    return send_from_directory(current_app.static_folder, "manifest.json", mimetype="application/manifest+json")


@public_bp.route("/sw.js")
def service_worker():
    resp = send_from_directory(current_app.static_folder, "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@public_bp.route("/health")
def health():
    db_ok = True
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    status_code = 200 if db_ok else 503
    return jsonify({
        "status": "ok" if db_ok else "degraded",
        "service": "tapcash",
        "database": "connected" if db_ok else "error",
        "timestamp": utcnow().isoformat(),
    }), status_code
