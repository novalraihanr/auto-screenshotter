"""Tests for MM-YYYY range parsing and social media date parsing."""

from datetime import date

import pytest

from auto_report.dates import parse_month_year, parse_month_year_range, parse_social_date


def test_parse_month_year_and_range() -> None:
    start, end = parse_month_year_range("11-2025", "02-2026")
    assert (start.year, start.month) == (2025, 11)
    assert (end.year, end.month) == (2026, 2)

    assert start.contains(date(2025, 11, 1), end)
    assert start.contains(date(2025, 12, 25), end)
    assert start.contains(date(2026, 2, 28), end)
    assert not start.contains(date(2025, 10, 31), end)
    assert not start.contains(date(2026, 3, 1), end)
    assert start.is_before_range(date(2025, 10, 15))
    assert not start.is_before_range(date(2025, 11, 1))


def test_parse_month_year_single_and_invalid() -> None:
    start, end = parse_month_year_range("03-2026")
    assert start == end
    assert parse_month_year("3/2026").month == 3

    with pytest.raises(ValueError):
        parse_month_year("13-2026")
    with pytest.raises(ValueError):
        parse_month_year_range("05-2026", "02-2026")


def test_parse_social_date_formats() -> None:
    ref = date(2026, 6, 15)

    assert parse_social_date(1767225600) == date(2026, 1, 1)  # 2026-01-01T00:00:00Z
    assert parse_social_date("2026-03-14T12:30:00Z") == date(2026, 3, 14)
    assert parse_social_date("Yesterday", reference=ref) == date(2026, 6, 14)
    assert parse_social_date("3 days ago", reference=ref) == date(2026, 6, 12)
    assert parse_social_date("2w", reference=ref) == date(2026, 6, 1)
    assert parse_social_date("2 months ago", reference=ref) == date(2026, 4, 15)
    assert parse_social_date("7mo ago", reference=ref) == date(2025, 11, 15)
    assert parse_social_date("1y ago", reference=ref) == date(2025, 6, 15)
    assert parse_social_date("Streamed 3w ago", reference=ref) == date(2026, 5, 25)
    assert parse_social_date("Streamed 1mo ago", reference=ref) == date(2026, 5, 15)
    assert parse_social_date("Streamed live on Mar 5, 2026", reference=ref) == date(2026, 3, 5)
    assert parse_social_date("May 12 at 10:30 AM", reference=ref) == date(2026, 5, 12)
    assert parse_social_date("110", reference=ref) is None
    assert parse_social_date("7:35", reference=ref) is None
    assert parse_social_date("1:01:36", reference=ref) is None
    assert parse_social_date("MEETING MINGGUAN SE2026", reference=ref) is None
    assert parse_social_date("Desember 2026", reference=ref) is None
