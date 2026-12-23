"""Flask application factory for TapCash."""

import logging
import os
import uuid

import click
from flask import Flask, render_template, request
from flask_login import current_user
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import CONFIG_MAP, ProductionConfig
from app.constants import UserRole
from app.extensions import csrf, db, limiter, login_manager, migrate
from app.utils.currency import format_php, format_php_exact
from app.utils.decorators import has_permission
from app.utils.security import mask_account_number, mask_email
from app.utils.time_utils import format_manila


def create_app(config_name: str | None = None) -> Flask:
    env = (config_name or os.getenv("FLASK_ENV") or "development").lower()
    config_cls = CONFIG_MAP.get(env, CONFIG_MAP["development"])
    if env == "production":
        ProductionConfig.validate()

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(config_cls)
    # ProxyFix must only trust the known reverse-proxy hop count. Do not read
    # X-Forwarded-For directly in route handlers.
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=app.config["PROXY_FIX_X_FOR"],
        x_proto=app.config["PROXY_FIX_X_PROTO"],
        x_host=0,
    )

    logging.basicConfig(
        level=logging.INFO if not app.debug else logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    from app import models  # noqa: F401
    from app.models.user import User

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, uuid.UUID(user_id))
        except (ValueError, TypeError):
            return None

    from app.routes.admin import admin_bp
    from app.routes.api import api_bp
    from app.routes.auth import auth_bp
    from app.routes.public import public_bp
    from app.routes.user import user_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        # Keep inline scripts/styles for the current templates, but remove
        # unsafe-eval. A nonce-based CSP can replace unsafe-inline after the
        # remaining inline template scripts are migrated.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://cdn.jsdelivr.net https://unpkg.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';",
        )
        if env == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    app.jinja_env.filters["php"] = format_php
    app.jinja_env.filters["php_exact"] = format_php_exact
    app.jinja_env.filters["manila"] = format_manila
    app.jinja_env.filters["mask_acct"] = mask_account_number
    app.jinja_env.filters["mask_email"] = mask_email

    @app.context_processor
    def inject_globals():
        from app.services.notification_service import unread_count
        from app.services.settings_service import get_setting

        notif_unread = 0
        maintenance = ""
        try:
            if current_user.is_authenticated:
                notif_unread = unread_count(current_user.id)
            maintenance = get_setting("maintenance_message", "") or ""
        except Exception:
            pass
        return {
            "app_name": app.config["APP_NAME"],
            "unread_notifications": notif_unread,
            "maintenance_message": maintenance,
            "has_permission": has_permission,
        }

    @app.errorhandler(403)
    def forbidden(_err):
        if request.path.startswith("/api/"):
            return {"ok": False, "error": "Forbidden"}, 403
        return render_template("public/error.html", code=403, title="Access Denied", message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return {"ok": False, "error": "Not found"}, 404
        return render_template("public/error.html", code=404, title="Page Not Found", message="The page you requested could not be found."), 404

    @app.errorhandler(429)
    def rate_limited(_err):
        if request.path.startswith("/api/"):
            return {"ok": False, "error": "Too many requests. Please slow down."}, 429
        return render_template("public/error.html", code=429, title="Too Many Requests", message="Please wait a moment before trying again."), 429

    @app.errorhandler(500)
    def server_error(_err):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return {"ok": False, "error": "Internal server error"}, 500
        return render_template("public/error.html", code=500, title="Server Error", message="An unexpected error occurred. Please try again later."), 500

    _register_cli(app)
    return app


def _register_cli(app: Flask) -> None:
    @app.cli.command("bootstrap")
    def bootstrap_cmd():
        """Initialize system ledger accounts, default settings, bots, missions, and achievements."""
        from app.services.bot_service import ensure_default_bots
        from app.services.ledger_service import ensure_system_accounts
        from app.services.mission_service import ensure_default_missions_and_achievements
        from app.services.settings_service import ensure_default_settings

        ensure_system_accounts()
        ensure_default_settings()
        ensure_default_bots()
        ensure_default_missions_and_achievements()
        click.echo("TapCash core defaults bootstrapped successfully.")

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.option("--email", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    @click.option("--role", default=UserRole.SUPER_ADMIN.value, type=click.Choice(sorted(UserRole.admin_roles())))
    def create_admin_cmd(username: str, email: str, password: str, role: str):
        """Create a real administrator account (MFA enrollment required on first login)."""
        from app.services.auth_service import AuthError, register_user
        from app.services.ledger_service import ensure_system_accounts
        from app.services.settings_service import ensure_default_settings

        ensure_system_accounts()
        ensure_default_settings()
        try:
            user, _ = register_user(
                username=username,
                email=email,
                password=password,
                confirm_password=password,
                role=role,
                email_verified=True,
            )
            click.echo(f"Created admin user '{user.username}' with role '{user.role}'.")
        except AuthError as exc:
            click.echo(f"Error: {exc}", err=True)
            raise SystemExit(1)

    @app.cli.command("reconcile-ledger")
    def reconcile_ledger_cmd():
        """Run global ledger balance and wallet reconciliation checks."""
        from app.services.finance_service import run_all_wallet_reconciliations
        result = run_all_wallet_reconciliations()
        click.echo(f"Checked {result['checked']} wallets | Mismatches: {result['mismatch_count']}")
        click.echo(f"Global Ledger Balanced: {result['global_ledger']['is_balanced']} "
                   f"(Debits={result['global_ledger']['total_debits_units']}, "
                   f"Credits={result['global_ledger']['total_credits_units']})")
