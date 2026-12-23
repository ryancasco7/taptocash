"""Anti-fraud signal detection and risk scoring service.

Policy:
    Automated signals NEVER confiscate legitimate user balances.
    Suspicious activity creates a FraudFlag for manual review.
"""

import uuid

from app.constants import FraudFlagStatus, FraudSeverity
from app.extensions import db
from app.models.system import FraudFlag
from app.models.user import User
from app.utils.time_utils import utcnow


def flag_user(
    user_id: uuid.UUID,
    flag_type: str,
    details: str,
    severity: FraudSeverity | str = FraudSeverity.MEDIUM,
    score_delta: int = 10,
    commit: bool = False,
) -> FraudFlag:
    sev = severity.value if isinstance(severity, FraudSeverity) else severity
    flag = FraudFlag(
        user_id=user_id,
        flag_type=flag_type,
        severity=sev,
        score_delta=score_delta,
        details=details,
        status=FraudFlagStatus.OPEN.value,
    )
    db.session.add(flag)

    user = db.session.get(User, user_id)
    if user:
        user.risk_score = min(100, user.risk_score + int(score_delta))

    if commit:
        db.session.commit()
    return flag


def check_duplicate_signup_ip(user_id: uuid.UUID, ip_address: str | None) -> None:
    if not ip_address or ip_address in {"127.0.0.1", "::1"}:
        return
    count = (
        db.session.query(User)
        .filter(User.last_login_ip == ip_address, User.id != user_id)
        .count()
    )
    if count >= 3:
        flag_user(
            user_id=user_id,
            flag_type="shared_signup_ip",
            details=f"IP address shared with {count} other account(s). Flagged for manual review.",
            severity=FraudSeverity.MEDIUM,
            score_delta=15,
        )


def resolve_flag(
    flag_id: uuid.UUID,
    status: str,
    admin_id: uuid.UUID,
    notes: str = "",
) -> FraudFlag | None:
    flag = db.session.get(FraudFlag, flag_id)
    if not flag:
        return None
    flag.status = status
    flag.reviewed_by_id = admin_id
    flag.reviewed_at = utcnow()
    flag.resolution_notes = notes
    db.session.commit()
    return flag
