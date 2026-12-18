from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo


def parse_frame_ts(ts: str, property_tz: str = "Asia/Kolkata") -> datetime:
    """Parse an ISO-8601 frame timestamp into the property's local timezone.

    Time always comes from the frame, never from the host wall clock.
    """
    if not ts or not isinstance(ts, str):
        raise ValueError("Frame timestamp must be a non-empty ISO-8601 string")
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    tz = ZoneInfo(property_tz)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def format_hhmm(dt: datetime) -> str:
    """Format a timezone-aware datetime as HH:MM in its local timezone."""
    return dt.strftime("%H:%M")


def is_business_hours(dt: datetime, start_hour: int = 8, end_hour: int = 19) -> bool:
    """Return True when local frame time falls inside [start_hour, end_hour)."""
    return start_hour <= dt.hour < end_hour
