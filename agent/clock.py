"""UTC timestamps as strings: YYYY-MM-DDTHH:MM:SSZ, seconds precision."""

from __future__ import annotations

from datetime import UTC, datetime

_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def iso_z(dt: datetime) -> str:
    """Format an aware datetime as YYYY-MM-DDTHH:MM:SSZ (UTC)."""
    return dt.astimezone(UTC).strftime(_ISO_FORMAT)


def parse_iso_z(s: str) -> datetime:
    """Parse a YYYY-MM-DDTHH:MM:SSZ string into an aware UTC datetime."""
    return datetime.strptime(s, _ISO_FORMAT).replace(tzinfo=UTC)


def server_now(now: datetime | None = None) -> datetime:
    """The given time, or the server clock; a naive datetime is refused."""
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now
