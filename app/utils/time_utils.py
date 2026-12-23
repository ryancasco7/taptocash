"""Timezone utilities anchored to Asia/Manila (Philippine Standard Time, UTC+8)."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

MANILA_TZ = ZoneInfo("Asia/Manila")


def utcnow() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Ensure a datetime object is timezone-aware UTC (handles SQLite naive values)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def manila_now() -> datetime:
    """Return current datetime in Asia/Manila timezone."""
    return datetime.now(MANILA_TZ)


def manila_today() -> date:
    """Return current calendar date in Asia/Manila (for daily 12:00 AM reset)."""
    return manila_now().date()


def to_manila(dt: datetime | None) -> datetime | None:
    """Convert any datetime (assuming UTC if naive) to Asia/Manila."""
    utc_dt = ensure_utc(dt)
    if utc_dt is None:
        return None
    return utc_dt.astimezone(MANILA_TZ)


def next_manila_reset_utc() -> datetime:
    """Return the UTC timestamp of the next 12:00 AM Asia/Manila daily reset."""
    tomorrow = manila_today() + timedelta(days=1)
    reset_manila = datetime.combine(tomorrow, time.min, tzinfo=MANILA_TZ)
    return reset_manila.astimezone(timezone.utc)


def format_manila(dt: datetime | None, fmt: str = "%b %d, %Y %I:%M %p PHT") -> str:
    """Format a datetime for display in Philippine Time."""
    m = to_manila(dt)
    if m is None:
        return "—"
    return m.strftime(fmt)
