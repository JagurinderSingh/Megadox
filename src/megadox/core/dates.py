"""Date and IST market-day helpers."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def today_ist() -> date:
    """Return today's date in Indian Standard Time (Asia/Kolkata)."""
    return datetime.now(IST).date()


def format_nse_date(target_date: date | None = None) -> str:
    """Format a date as DD-MM-YYYY for NSE endpoints."""
    d = target_date or today_ist()
    return d.strftime("%d-%m-%Y")


def is_weekend(target_date: date | None = None) -> bool:
    """Return True if the given date (default: today IST) is Saturday or Sunday."""
    d = target_date or today_ist()
    return d.weekday() >= 5
