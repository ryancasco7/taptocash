"""Route authorization, RBAC, and MFA enforcement decorators."""

from functools import wraps
from flask import abort, current_app, flash, jsonify, redirect, request, session, url_for
from flask_login import current_user

from app.constants import AccountStatus, ROLE_PERMISSIONS, UserRole


def has_permission(user, permission: str) -> bool:
    """Check whether a user's role grants a specific permission."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    perms = ROLE_PERMISSIONS.get(user.role, set())
    return "*" in perms or permission in perms


def _wants_json() -> bool:
    return request.path.startswith("/api/") or request.is_json or (
        request.accept_mimetypes.best == "application/json"
        and request.accept_mimetypes.quality("text/html") < 1
    )


def active_user_required(fn):
    """Ensure the authenticated user is not suspended or closed."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            if _wants_json():
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("auth.login", next=request.path))
        if current_user.status in {AccountStatus.SUSPENDED.value, AccountStatus.CLOSED.value}:
            if _wants_json():
                return jsonify({"error": "Account is suspended or closed."}), 403
            flash("Your account is currently suspended. Please contact support.", "danger")
            return redirect(url_for("public.support_info"))
        return fn(*args, **kwargs)
    return wrapper


def admin_required(permission: str | None = None):
    """Require an admin role, MFA verification (when enforced), and optional permission."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                if _wants_json():
                    return jsonify({"error": "Authentication required."}), 401
                return redirect(url_for("auth.login", next=request.path))

            if current_user.role not in UserRole.admin_roles():
                if _wants_json():
                    return jsonify({"error": "Administrator access required."}), 403
                abort(403)

            if current_user.status != AccountStatus.ACTIVE.value:
                if _wants_json():
                    return jsonify({"error": "Admin account is not active."}), 403
                abort(403)

            mfa_required = current_app.config.get("ADMIN_MFA_REQUIRED", True)
            if mfa_required:
                if not current_user.mfa_enabled:
                    if _wants_json():
                        return jsonify({"error": "MFA setup is required for administrator access."}), 403
                    flash("Multi-factor authentication is required for administrator accounts.", "warning")
                    return redirect(url_for("auth.mfa_setup"))
                if not session.get("mfa_verified_for") == str(current_user.id):
                    if _wants_json():
                        return jsonify({"error": "MFA verification required."}), 403
                    return redirect(url_for("auth.mfa_verify", next=request.path))

            if permission and not has_permission(current_user, permission):
                if _wants_json():
                    return jsonify({"error": f"Missing required permission: {permission}"}), 403
                flash("You do not have permission to access this section.", "danger")
                return redirect(url_for("admin.dashboard"))

            return fn(*args, **kwargs)
        return wrapper
    return decorator
