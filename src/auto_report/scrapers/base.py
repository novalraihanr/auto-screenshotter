"""Base scraper interface for social media platforms."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from pathlib import Path

from playwright.async_api import Page

from auto_report.models import MonthYear, Platform, PostItem

ProgressCallback = Callable[[str], Awaitable[None]]


class BaseScraper(ABC):
    """Abstract base class for platform-specific scrapers."""

    platform: Platform

    @abstractmethod
    async def resolve_profile_url(self, page: Page, user_input: str) -> str:
        """Resolve a URL, @username, or search query into a canonical profile URL."""

    @abstractmethod
    async def scrape_posts(
        self,
        page: Page,
        profile_url: str,
        start: MonthYear,
        end: MonthYear,
        screenshot_dir: Path,
        progress_cb: ProgressCallback,
    ) -> list[PostItem]:
        """Scrape posts in [start, end] and capture whole-window screenshots."""
