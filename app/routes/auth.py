"""Authentication, email verification, password reset, and MFA routes."""

from urllib.parse import urlparse

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import limiter
from app.forms.forms import (
    LoginForm,
    MFAVerifyForm,
    RegisterForm,
    ResetPasswordForm,
    ResetRequestForm,
)
from app.services.auth_service import (
    AuthError,
    authenticate_user,
    confirm_email_verification,
    create_email_verification_token,
    create_password_reset_token,
    enable_mfa,
    register_user,
    reset_password_with_token,
    start_mfa_setup,
)
from app.services.notification_service import send_email
from app.utils.security import generate_qr_data_uri, get_totp_uri, verify_totp

auth_bp = Blueprint("auth", __name__)


def _safe_next(target: str | None) -> str | None:
    if not target:
        return None
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/"):
        return None
    return target


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def register():
    if current_user.is_authenticated:
        return redirect(url_for("user.dashboard"))

    form = RegisterForm()
    ref_from_query = request.args.get("ref") or request.args.get("REF") or ""
    if request.method == "GET" and ref_from_query:
        form.referral_code.data = ref_from_query.upper()

    if form.validate_on_submit():
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
        try:
            user, _ = register_user(
                username=form.username.data,
                email=form.email.data,
                password=form.password.data,
                confirm_password=form.confirm_password.data,
                referral_code=form.referral_code.data,
                ip_address=ip,
            )
            login_user(user)
            flash("Welcome to TapCash! Your account is ready. Please verify your email before withdrawing.", "success")
            return redirect(url_for("user.dashboard"))
        except AuthError as exc:
            flash(str(exc), "danger")

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("15 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.is_admin else url_for("user.dashboard"))

    form = LoginForm()
    if form.validate_on_submit():
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
        ua = request.user_agent.string or ""
        try:
            user = authenticate_user(
                identifier=form.identifier.data,
                password=form.password.data,
                ip_address=ip,
                user_agent=ua,
            )
            session.clear()
            g.pop("csrf_token", None)
            login_user(user, remember=bool(form.remember_me.data))
            session.permanent = True

            next_url = _safe_next(request.args.get("next"))
            if user.is_admin:
                if user.mfa_enabled:
                    return redirect(url_for("auth.mfa_verify", next=next_url or url_for("admin.dashboard")))
                return redirect(next_url or url_for("admin.dashboard"))
            return redirect(next_url or url_for("user.dashboard"))
        except AuthError as exc:
            flash(str(exc), "danger")

    return render_template("auth/login.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    session.clear()
    g.pop("csrf_token", None)
    flash("You have been logged out safely.", "info")
    return redirect(url_for("public.landing"))


@auth_bp.route("/auth/verify-email/<token>")
def verify_email(token: str):
    try:
        confirm_email_verification(token)
        flash("Your email address has been verified! You are now eligible to request withdrawals once you reach the minimum threshold.", "success")
    except AuthError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("user.settings") if current_user.is_authenticated else url_for("auth.login"))


@auth_bp.route("/auth/resend-verification", methods=["POST"])
@login_required
@limiter.limit("3 per hour")
def resend_verification():
    if current_user.email_verified:
        flash("Your email is already verified.", "info")
        return redirect(url_for("user.settings"))
    token = create_email_verification_token(current_user)
    from flask import current_app
    url = f"{current_app.config['APP_URL']}/auth/verify-email/{token}"
    sent = send_email(
        to_email=current_user.email,
        subject="Verify your TapCash email",
        body_text=f"Verify your email here:\n{url}\n",
    )
    if sent:
        flash("A new verification email has been sent.", "success")
    else:
        flash("SMTP email delivery is not configured in this environment. Contact an administrator to configure SMTP.", "warning")
    return redirect(url_for("user.settings"))


@auth_bp.route("/auth/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def forgot_password():
    form = ResetRequestForm()
    if form.validate_on_submit():
        create_password_reset_token(form.email.data)
        flash("If an account matches that email address, password reset instructions have been sent.", "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html", form=form)


@auth_bp.route("/auth/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    form = ResetPasswordForm()
    if form.validate_on_submit():
        try:
            reset_password_with_token(token, form.password.data, form.confirm_password.data)
            flash("Your password has been updated. Please log in with your new password.", "success")
            return redirect(url_for("auth.login"))
        except AuthError as exc:
            flash(str(exc), "danger")
    return render_template("auth/reset_password.html", form=form)


@auth_bp.route("/auth/mfa/setup", methods=["GET", "POST"])
@login_required
def mfa_setup():
    secret = start_mfa_setup(current_user)
    uri = get_totp_uri(secret, current_user.email, issuer="TapCash")
    qr_uri = generate_qr_data_uri(uri)
    form = MFAVerifyForm()
    if form.validate_on_submit():
        if enable_mfa(current_user, form.code.data):
            session["mfa_verified_for"] = str(current_user.id)
            flash("Two-factor authentication (TOTP) is now enabled.", "success")
            return redirect(url_for("admin.dashboard") if current_user.is_admin else url_for("user.settings"))
        flash("Invalid authenticator code. Please try again.", "danger")
    return render_template("auth/mfa_setup.html", form=form, secret=secret, qr_uri=qr_uri)


@auth_bp.route("/auth/mfa/verify", methods=["GET", "POST"])
@login_required
@limiter.limit("10 per minute")
def mfa_verify():
    if not current_user.mfa_enabled:
        return redirect(url_for("auth.mfa_setup"))
    form = MFAVerifyForm()
    next_url = _safe_next(request.args.get("next"))
    if form.validate_on_submit():
        if verify_totp(current_user.mfa_secret, form.code.data):
            session["mfa_verified_for"] = str(current_user.id)
            return redirect(next_url or (url_for("admin.dashboard") if current_user.is_admin else url_for("user.dashboard")))
        flash("Invalid 6-digit code. Please check your authenticator app.", "danger")
    return render_template("auth/mfa_verify.html", form=form)
