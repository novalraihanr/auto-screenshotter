"""YouTube scraper (Regular Videos and Shorts) within a month-year range."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from auto_report.browser import take_window_screenshot
from auto_report.dates import parse_social_date
from auto_report.models import MonthYear, Platform, PostItem
from auto_report.scrapers.base import BaseScraper, ProgressCallback

_META_DATE_RE = re.compile(
    r'<meta[^>]+itemprop=["\']datePublished["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_PUBLISH_DATE_JSON_RE = re.compile(r'"publishDate"\s*:\s*"(\d{4}-\d{2}-\d{2})"')
_DATE_TEXT_JSON_RE = re.compile(r'"dateText"\s*:\s*\{\s*"simpleText"\s*:\s*"([^"]+)"')
_VALID_WATCH_RE = re.compile(r"^/watch\?v=([A-Za-z0-9_-]{6,})")
_VALID_SHORTS_RE = re.compile(r"^/shorts/([A-Za-z0-9_-]{6,})")


def normalize_youtube_video_url(href: str) -> str | None:
    """Normalize a YouTube /watch or /shorts link, rejecting nav links like /shorts/."""
    if not href:
        return None
    path = href
    if path.startswith(("http://", "https://")):
        idx = path.find("youtube.com/")
        if idx == -1:
            return None
        path = path[idx + len("youtube.com") :]
    if _VALID_SHORTS_RE.match(path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        return f"https://www.youtube.com{clean}"
    watch_match = _VALID_WATCH_RE.match(path)
    if watch_match:
        return f"https://www.youtube.com/watch?v={watch_match.group(1)}"
    return None


def extract_youtube_date_from_html(html: str) -> date | None:
    """Extract exact publish date from YouTube watch or Shorts HTML."""
    for pattern in (_META_DATE_RE, _PUBLISH_DATE_JSON_RE, _DATE_TEXT_JSON_RE):
        match = pattern.search(html)
        if match:
            parsed = parse_social_date(match.group(1))
            if parsed:
                return parsed
    return None


class YouTubeScraper(BaseScraper):
    """Scrapes YouTube regular videos and Shorts within a month-year range."""

    platform = Platform.YOUTUBE

    async def resolve_profile_url(self, page: Page, user_input: str) -> str:
        raw = user_input.strip()
        if raw.startswith(("http://", "https://")):
            return raw.rstrip("/")

        if raw.startswith("@") and " " not in raw:
            return f"https://www.youtube.com/{raw}"

        # Search YouTube channels (sp=EgIQAg%3D%3D filters to Channels)
        search_url = f"https://www.youtube.com/results?search_query={quote(raw)}&sp=EgIQAg%253D%253D"
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)

        href = await page.eval_on_selector(
            "ytd-channel-renderer a#main-link",
            "el => el ? el.getAttribute('href') : null",
        )
        if href:
            return f"https://www.youtube.com{href.rstrip('/')}"

        raise ValueError(f"Could not resolve YouTube channel for '{user_input}'.")

    async def scrape_posts(
        self,
        page: Page,
        profile_url: str,
        start: MonthYear,
        end: MonthYear,
        screenshot_dir: Path,
        progress_cb: ProgressCallback,
    ) -> list[PostItem]:
        base = re.sub(r"/(?:videos|shorts|streams|featured|playlists)$", "", profile_url.rstrip("/"))
        candidates: dict[str, date | None] = {}

        # 1. Collect Regular Videos (/videos)
        await self._collect_tab(page, f"{base}/videos", tab_kind="videos", start=start, candidates=candidates, progress_cb=progress_cb)
        # 2. Collect YouTube Shorts (/shorts)
        await self._collect_tab(page, f"{base}/shorts", tab_kind="shorts", start=start, candidates=candidates, progress_cb=progress_cb)
        # 3. Collect YouTube Live streams (/streams)
        await self._collect_tab(page, f"{base}/streams", tab_kind="streams", start=start, candidates=candidates, progress_cb=progress_cb)

        await progress_cb(f"YouTube: found {len(candidates)} candidate videos/shorts; verifying dates...")
        results: list[PostItem] = []

        for idx, (video_url, approx_date) in enumerate(candidates.items(), start=1):
            try:
                await page.goto(video_url, wait_until="domcontentloaded")
                try:
                    await page.wait_for_selector(
                        "meta[itemprop='datePublished'], #movie_player, ytd-reel-video-renderer",
                        timeout=8000,
                    )
                except PlaywrightTimeoutError:
                    pass
                await page.wait_for_timeout(1200)

                meta_date = await page.eval_on_selector(
                    "meta[itemprop='datePublished']",
                    "el => el ? el.getAttribute('content') : null",
                ) if await page.query_selector("meta[itemprop='datePublished']") else None
                pub_date = parse_social_date(meta_date)

                if pub_date is None:
                    pub_date = extract_youtube_date_from_html(await page.content())
                if pub_date is None:
                    pub_date = approx_date

                if pub_date is None:
                    await progress_cb(f"YouTube: skipping {video_url} (date not detected)")
                    continue
                if not start.contains(pub_date, end):
                    continue

                shot_path = screenshot_dir / f"yt_{idx}.png"
                await take_window_screenshot(page, shot_path)
            except (PlaywrightError, PlaywrightTimeoutError) as exc:
                await progress_cb(f"YouTube: skipping {video_url} ({exc})")
                continue
            results.append(
                PostItem(
                    platform=Platform.YOUTUBE,
                    url=video_url,
                    published_date=pub_date,
                    screenshot_path=shot_path,
                )
            )
            await progress_cb(f"YouTube: captured {video_url} ({pub_date})")

        return results

    async def _collect_tab(
        self,
        page: Page,
        tab_url: str,
        tab_kind: Literal["videos", "shorts", "streams"],
        start: MonthYear,
        candidates: dict[str, date | None],
        progress_cb: ProgressCallback,
    ) -> None:
        label = {"videos": "Videos", "shorts": "Shorts", "streams": "Live"}[tab_kind]
        is_shorts = tab_kind == "shorts"
        await progress_cb(f"YouTube: scanning {label} at {tab_url}")
        await page.goto(tab_url, wait_until="domcontentloaded")
        try:
            await page.wait_for_selector(
                "ytd-rich-item-renderer, ytd-grid-video-renderer",
                timeout=10000,
            )
        except PlaywrightTimeoutError:
            await progress_cb(f"YouTube: no {label} grid items rendered at {tab_url}")
            return
        await page.wait_for_timeout(1000)

        stagnant = 0
        last_count = 0
        before_count = len(candidates)
        for _ in range(20):
            if is_shorts:
                items = await page.evaluate(
                    """() => Array.from(document.querySelectorAll("ytd-rich-item-renderer a[href*='/shorts/']"))
                        .map(a => ({ href: a.getAttribute('href') || '', meta: '' }))"""
                )
            else:
                items = await page.evaluate(
                    """() => Array.from(document.querySelectorAll("ytd-rich-item-renderer, ytd-grid-video-renderer")).map(el => {
                        const a = el.querySelector("a#video-title-link, a#thumbnail, a[href*='/watch?v=']");
                        const spans = Array.from(
                            el.querySelectorAll("yt-content-metadata-view-model span, #metadata-line span, .inline-metadata-item")
                        ).map(s => (s.innerText || '').trim()).filter(Boolean);
                        return { href: a ? (a.getAttribute('href') || '') : '', metaLines: spans };
                    })"""
                )

            older_streak = 0
            for item in items:
                full_url = normalize_youtube_video_url(item["href"])
                if not full_url:
                    continue
                approx = None
                for seg in item.get("metaLines", []):
                    approx = parse_social_date(seg)
                    if approx is not None:
                        break
                # Use a 1-month grace window on approximate dates (e.g. "7mo ago")
                if approx:
                    start_total = start.year * 12 + (start.month - 1)
                    approx_total = approx.year * 12 + (approx.month - 1)
                    if approx_total < start_total - 1:
                        older_streak += 1
                        continue
                if full_url not in candidates:
                    candidates[full_url] = approx

            if older_streak >= 5:
                break

            if len(candidates) == last_count:
                stagnant += 1
                if stagnant >= 3:
                    break
            else:
                stagnant = 0
                last_count = len(candidates)

            await page.evaluate("window.scrollBy(0, window.innerHeight * 2)")
            await page.wait_for_timeout(1400)

        await progress_cb(f"YouTube: found {len(candidates) - before_count} candidate {label}")
