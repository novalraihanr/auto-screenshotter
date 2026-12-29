"""Core data models for the Auto Report Screenshotter."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator


class Platform(StrEnum):
    """Supported social media platforms."""

    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    YOUTUBE = "youtube"


class MonthYear(BaseModel):
    """Represents a month-year boundary (MM-YYYY)."""

    month: int = Field(ge=1, le=12)
    year: int = Field(ge=2000, le=2100)

    @property
    def ym_tuple(self) -> tuple[int, int]:
        """Return (year, month) for chronological comparison."""
        return (self.year, self.month)

    def __str__(self) -> str:
        return f"{self.month:02d}-{self.year}"

    def contains(self, target_date: date, end: MonthYear) -> bool:
        """Check if target_date's (year, month) falls within [self, end] inclusive."""
        target_ym = (target_date.year, target_date.month)
        return self.ym_tuple <= target_ym <= end.ym_tuple

    def is_before_range(self, target_date: date) -> bool:
        """Return True if target_date's (year, month) is strictly older than self."""
        return (target_date.year, target_date.month) < self.ym_tuple


class ScrapeTarget(BaseModel):
    """A single profile target to scrape."""

    platform: Platform
    profile_input: str = Field(min_length=1)

    @field_validator("profile_input")
    @classmethod
    def strip_input(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("profile_input cannot be blank")
        return cleaned


class PostItem(BaseModel):
    """A scraped and screenshotted social media post."""

    platform: Platform
    url: str
    published_date: date
    screenshot_path: Path | None = None
    caption: str | None = None
