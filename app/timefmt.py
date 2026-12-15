"""Show times in the configured zone (default Europe/Warsaw). The database stores naive UTC."""
from datetime import datetime, timezone

from . import config

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(config.TIMEZONE)
except Exception:  # noqa: BLE001  (unknown zone name or no tz database installed)
    TZ = timezone.utc


def to_local(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(TZ)


def local(value, fmt: str = "%Y-%m-%d %H:%M %Z") -> str:
    """Jinja filter: naive UTC datetime or ISO string -> '2026-12-15 03:44 CET'; empty input -> ''."""
    d = to_local(value)
    return d.strftime(fmt) if d else ""
