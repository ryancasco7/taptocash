"""In-app notifications and optional SMTP email delivery service."""

import logging
import smtplib
import uuid
from email.message import EmailMessage

from flask import current_app

from app.constants import NotificationType
from app.extensions import db
from app.models.system import Notification
from app.utils.time_utils import utcnow

logger = logging.getLogger(__name__)


def create_notification(
    user_id: uuid.UUID,
    notif_type: NotificationType | str,
    title: str,
    message: str,
    link_url: str | None = None,
    commit: bool = False,
) -> Notification:
    ntype = notif_type.value if isinstance(notif_type, NotificationType) else notif_type
    notif = Notification(
        user_id=user_id,
        notif_type=ntype,
        title=title[:120],
        message=message,
        link_url=link_url,
    )
    db.session.add(notif)
    if commit:
        db.session.commit()
    return notif


def mark_read(user_id: uuid.UUID, notif_id: uuid.UUID) -> bool:
    notif = db.session.query(Notification).filter_by(id=notif_id, user_id=user_id).first()
    if not notif:
        return False
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = utcnow()
        db.session.commit()
    return True


def mark_all_read(user_id: uuid.UUID) -> int:
    count = (
        db.session.query(Notification)
        .filter_by(user_id=user_id, is_read=False)
        .update({"is_read": True, "read_at": utcnow()})
    )
    db.session.commit()
    return count


def unread_count(user_id: uuid.UUID) -> int:
    return (
        db.session.query(Notification)
        .filter_by(user_id=user_id, is_read=False)
        .count()
    )


def send_email(to_email: str, subject: str, body_text: str) -> bool:
    """Send email via configured SMTP settings.

    Safe no-op returning False when SMTP is not configured (never fakes delivery).
    Never logs passwords or sensitive tokens.
    """
    server_host = current_app.config.get("MAIL_SERVER")
    if not server_host:
        logger.info("SMTP not configured; email to %s with subject '%s' skipped.", to_email, subject)
        return False

    port = int(current_app.config.get("MAIL_PORT", 587))
    use_tls = bool(current_app.config.get("MAIL_USE_TLS", True))
    username = current_app.config.get("MAIL_USERNAME", "")
    password = current_app.config.get("MAIL_PASSWORD", "")
    sender = current_app.config.get("MAIL_DEFAULT_SENDER", "no-reply@tapcash.example")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(server_host, port, timeout=10) as smtp:
            if use_tls:
                smtp.starttls()
            if username and password:
                smtp.login(username, password)
            smtp.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("Failed to send email to %s: %s", to_email, exc)
        return False
