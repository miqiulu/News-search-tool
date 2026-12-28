"""日期窗口工具：所有业务日期均按配置时区解释。"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from .config import settings


def local_tz() -> ZoneInfo:
    return ZoneInfo(settings.ai.timezone)


def local_now() -> dt.datetime:
    return dt.datetime.now(local_tz())


def retention_start(now: dt.datetime | None = None) -> dt.datetime:
    """Return the first day of the previous calendar month at local midnight."""
    current = (now or local_now()).astimezone(local_tz())
    first_current = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    previous_day = first_current - dt.timedelta(days=1)
    return previous_day.replace(day=1)


def parse_date(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def month_bounds(month: str) -> tuple[dt.date, dt.date]:
    """Return first day and exclusive first day of next month."""
    first = dt.date.fromisoformat(f"{month}-01")
    next_month = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return first, next_month


def day_bounds(value: str) -> tuple[dt.datetime, dt.datetime]:
    day = parse_date(value)
    start = dt.datetime.combine(day, dt.time.min, tzinfo=local_tz())
    return start, start + dt.timedelta(days=1)


def recent_three_day_bounds(now: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    """Return the current and previous two Shanghai calendar days."""
    current = (now or local_now()).astimezone(local_tz())
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return today_start - dt.timedelta(days=2), current


def utc_sql(value: dt.datetime) -> str:
    """SQLite datetime-compatible UTC value."""
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def date_sql_bounds(value: str) -> tuple[str, str]:
    start, end = day_bounds(value)
    return utc_sql(start), utc_sql(end)


def parse_local_datetime(value: str) -> dt.datetime:
    """Parse an ISO local datetime, interpreting naive values in app timezone."""
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=local_tz())
    return parsed.astimezone(local_tz())


def month_sql_bounds(month: str) -> tuple[str, str]:
    first, next_month = month_bounds(month)
    tz = local_tz()
    return utc_sql(dt.datetime.combine(first, dt.time.min, tzinfo=tz)), utc_sql(
        dt.datetime.combine(next_month, dt.time.min, tzinfo=tz)
    )
