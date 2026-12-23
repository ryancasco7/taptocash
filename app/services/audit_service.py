"""Admin audit logging service."""

import json
import uuid
from typing import Any

from flask import has_request_context, request

from app.extensions import db
from app.models.system import AdminLog


def log_admin_action(
    admin_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    old_value: Any = None,
    new_value: Any = None,
    commit: bool = False,
) -> AdminLog:
    """Create an immutable audit log record for an administrator action."""
    def _serialize(val: Any) -> str | None:
        if val is None:
            return None
        if isinstance(val, str):
            return val
        return json.dumps(val, default=str, sort_keys=True)

    ip_address = None
    user_agent = None
    if has_request_context():
        ip_address = request.headers.get("X-Forwarded-For", request.remote_addr or "")[:64]
        user_agent = (request.user_agent.string or "")[:255]

    entry = AdminLog(
        admin_id=admin_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        old_value=_serialize(old_value),
        new_value=_serialize(new_value),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry
