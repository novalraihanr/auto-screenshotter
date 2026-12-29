"""Job orchestration for scraping targets and generating the Word report."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path

from playwright.async_api import async_playwright

from auto_report.browser import launch_browser, new_context
from auto_report.models import MonthYear, Platform, PostItem, ScrapeTarget
from auto_report.report import build_docx_report
from auto_report.scrapers import (
    BaseScraper,
    FacebookScraper,
    InstagramScraper,
    YouTubeScraper,
)

SCRAPERS: dict[Platform, type[BaseScraper]] = {
    Platform.INSTAGRAM: InstagramScraper,
    Platform.FACEBOOK: FacebookScraper,
    Platform.YOUTUBE: YouTubeScraper,
}


async def run_scrape_job(
    targets: list[ScrapeTarget],
    start: MonthYear,
    end: MonthYear,
    job_dir: Path,
    progress_cb: Callable[[str], Awaitable[None]],
) -> tuple[Path, list[PostItem]]:
    """Run all targets, capture whole-window screenshots, and build report.docx."""
    screenshot_dir = job_dir / "screenshots"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    all_posts: list[PostItem] = []

    async with async_playwright() as pw:
        browser = await launch_browser(pw, headless=True)
        try:
            for target in targets:
                scraper = SCRAPERS[target.platform]()
                context = await new_context(browser, target.platform)
                page = await context.new_page()
                try:
                    await progress_cb(
                        f"[{target.platform.value}] Resolving profile '{target.profile_input}'..."
                    )
                    profile_url = await scraper.resolve_profile_url(page, target.profile_input)
                    await progress_cb(f"[{target.platform.value}] Resolved -> {profile_url}")

                    posts = await scraper.scrape_posts(
                        page=page,
                        profile_url=profile_url,
                        start=start,
                        end=end,
                        screenshot_dir=screenshot_dir,
                        progress_cb=progress_cb,
                    )
                    all_posts.extend(posts)
                    await progress_cb(
                        f"[{target.platform.value}] Done: {len(posts)} post(s) captured."
                    )
                except Exception as exc:  # noqa: BLE001
                    await progress_cb(f"[{target.platform.value}] Error: {exc}")
                finally:
                    await context.close()
        finally:
            await browser.close()

    report_path = job_dir / "report.docx"
    await progress_cb(f"Generating Word report ({len(all_posts)} total posts)...")
    build_docx_report(all_posts, report_path, start, end)
    await progress_cb(f"Report ready: {report_path.name}")
    return report_path, all_posts
