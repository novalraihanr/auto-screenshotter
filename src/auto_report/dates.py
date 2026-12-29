"""Date parsing utilities for MM-YYYY ranges and social media timestamps."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

from dateutil import parser as dateutil_parser

from auto_report.models import MonthYear

_MM_YYYY_RE = re.compile(r"^\s*(0?[1-9]|1[0-2])\s*[-/]\s*(\d{4})\s*$")
_RELATIVE_FULL_RE = re.compile(
    r"(?:streamed\s+|premiered\s+|published\s+)?(\d+)\s*"
    r"(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|wks?|w|months?|mos?|mo|years?|yrs?|y)\s+ago",
    re.IGNORECASE,
)
_RELATIVE_SHORT_RE = re.compile(r"^\s*(\d+)\s*([smhdwy])\s*$", re.IGNORECASE)
_JUST_NOW_RE = re.compile(r"^\s*(?:just\s+now|now|today)\s*$", re.IGNORECASE)
_YESTERDAY_RE = re.compile(r"^\s*yesterday\b", re.IGNORECASE)
_DURATION_OR_CLOCK_RE = re.compile(r"^\s*\d{1,2}:\d{2}(?::\d{2})?\s*$")
_EXPLICIT_DATE_HINT_RE = re.compile(
    r"(?:\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\d{1,4}[-/]\d{1,2})",
    re.IGNORECASE,
)


def parse_month_year(value: str) -> MonthYear:
    """Parse a 'MM-YYYY' (or 'MM/YYYY') string into a MonthYear."""
    match = _MM_YYYY_RE.match(value)
    if not match:
        raise ValueError(f"Invalid month-year format '{value}'. Expected MM-YYYY (e.g. 03-2026).")
    return MonthYear(month=int(match.group(1)), year=int(match.group(2)))


def parse_month_year_range(start_str: str, end_str: str | None = None) -> tuple[MonthYear, MonthYear]:
    """Parse start and optional end MM-YYYY strings and validate ordering."""
    start = parse_month_year(start_str)
    end = parse_month_year(end_str) if end_str and end_str.strip() else start
    if end.ym_tuple < start.ym_tuple:
        raise ValueError(f"End date {end} cannot be earlier than start date {start}.")
    return start, end


def _subtract_months(ref: date, months: int) -> date:
    """Subtract calendar months from a date, clamping day to month end."""
    total_months = ref.year * 12 + (ref.month - 1) - months
    year, month_idx = divmod(total_months, 12)
    month = month_idx + 1
    # Clamp day to 28 to avoid month-length overflow; we filter by month-year anyway
    return date(year, month, min(ref.day, 28))


def parse_unix_timestamp(ts: float) -> date:
    """Convert a Unix timestamp (seconds or milliseconds) to UTC date."""
    if ts > 1e12:
        ts = ts / 1000.0
    return datetime.fromtimestamp(ts, tz=UTC).date()


def parse_social_date(raw: str | float | None, reference: date | None = None) -> date | None:
    """Parse a social media date from Unix timestamp, ISO string, human date, or relative text."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return parse_unix_timestamp(raw)

    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit() and 9 <= len(text) <= 13:
        return parse_unix_timestamp(int(text))
    if text.isdigit() or _DURATION_OR_CLOCK_RE.match(text):
        return None

    ref = reference or date.today()

    if _JUST_NOW_RE.match(text):
        return ref
    if _YESTERDAY_RE.match(text):
        return ref - timedelta(days=1)

    rel_full = _RELATIVE_FULL_RE.search(text)
    if rel_full:
        amount = int(rel_full.group(1))
        unit = _normalize_unit(rel_full.group(2))
        return _apply_relative_offset(ref, amount, unit)

    rel_short = _RELATIVE_SHORT_RE.match(text)
    if rel_short:
        amount = int(rel_short.group(1))
        unit_map = {
            "s": "second",
            "m": "minute",
            "h": "hour",
            "d": "day",
            "w": "week",
            "y": "year",
        }
        return _apply_relative_offset(ref, amount, unit_map[rel_short.group(2).lower()])

    # Strip common prefixes like "Premiered ", "Streamed live on "
    cleaned = re.sub(
        r"^(?:premiered|streamed\s+live\s+on|published\s+on|on)\s+",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Remove Facebook-style " at 10:30 AM"
    cleaned = re.sub(r"\s+at\s+\d{1,2}:\d{2}(?:\s*[AP]M)?", "", cleaned, flags=re.IGNORECASE)

    if not _EXPLICIT_DATE_HINT_RE.search(cleaned):
        return None

    try:
        default_dt = datetime(ref.year, 1, 1)
        parsed = dateutil_parser.parse(cleaned, default=default_dt, fuzzy=True)
        parsed_date = parsed.date()
        # If the string had no explicit year and parsed date is in the future, roll back 1 year
        if not re.search(r"\b\d{4}\b", cleaned) and parsed_date > ref + timedelta(days=2):
            parsed_date = parsed_date.replace(year=parsed_date.year - 1)
        return parsed_date
    except (ValueError, OverflowError):
        return None


def _normalize_unit(raw_unit: str) -> str:
    u = raw_unit.lower()
    if u in ("s", "sec", "secs", "second", "seconds"):
        return "second"
    if u in ("m", "min", "mins", "minute", "minutes"):
        return "minute"
    if u in ("h", "hr", "hrs", "hour", "hours"):
        return "hour"
    if u in ("d", "day", "days"):
        return "day"
    if u in ("w", "wk", "wks", "week", "weeks"):
        return "week"
    if u in ("mo", "mos", "month", "months"):
        return "month"
    return "year"


def _apply_relative_offset(ref: date, amount: int, unit: str) -> date:
    if unit in ("second", "minute", "hour"):
        return ref
    if unit == "day":
        return ref - timedelta(days=amount)
    if unit == "week":
        return ref - timedelta(weeks=amount)
    if unit == "month":
        return _subtract_months(ref, amount)
    if unit == "year":
        return _subtract_months(ref, amount * 12)
    return ref
