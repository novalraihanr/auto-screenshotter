"""Instagram scraper (Posts & Reels, with Reels taken_at date detection)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Response
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from auto_report.browser import take_window_screenshot
from auto_report.dates import parse_social_date, parse_unix_timestamp
from auto_report.models import MonthYear, Platform, PostItem
from auto_report.scrapers.base import BaseScraper, ProgressCallback

_POST_PATH_RE = re.compile(r"^/(?:[^/]+/)?(?:p|reel|reels)/([A-Za-z0-9_-]+)/?")
_TAKEN_AT_RE = re.compile(r'"taken_at"\s*:\s*(\d{9,13})')
_UPLOAD_DATE_RE = re.compile(r'"uploadDate"\s*:\s*"([^"]+)"')
_TIME_DATETIME_RE = re.compile(r'<time[^>]+datetime=["\']([^"\']+)["\']', re.IGNORECASE)


def extract_shortcode(url: str) -> str | None:
    """Extract Instagram shortcode from a /p/ or /reel/ URL path."""
    path = url.split("instagram.com", 1)[-1].split("?", 1)[0]
    match = _POST_PATH_RE.match(path)
    return match.group(1) if match else None


def extract_instagram_dates_from_payload(data: Any) -> dict[str, date]:
    """Recursively walk an Instagram API/GraphQL JSON payload for shortcode -> date."""
    found: dict[str, date] = {}

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            code = node.get("code") or node.get("shortcode")
            ts = node.get("taken_at") or node.get("taken_at_timestamp")
            if isinstance(code, str) and isinstance(ts, (int, float)):
                found[code] = parse_unix_timestamp(ts)
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(data)
    return found


def extract_instagram_date_from_html(html: str) -> date | None:
    """Extract post/reel publish date from HTML (<time>, JSON-LD uploadDate, or taken_at)."""
    time_match = _TIME_DATETIME_RE.search(html)
    if time_match:
        parsed = parse_social_date(time_match.group(1))
        if parsed:
            return parsed

    upload_match = _UPLOAD_DATE_RE.search(html)
    if upload_match:
        parsed = parse_social_date(upload_match.group(1))
        if parsed:
            return parsed

    taken_match = _TAKEN_AT_RE.search(html)
    if taken_match:
        return parse_unix_timestamp(int(taken_match.group(1)))

    return None


class InstagramScraper(BaseScraper):
    """Scrapes Instagram profile posts and Reels within a month-year range."""

    platform = Platform.INSTAGRAM

    async def resolve_profile_url(self, page: Page, user_input: str) -> str:
        raw = user_input.strip()
        if raw.startswith(("http://", "https://")):
            return raw.rstrip("/") + "/"

        handle = raw.lstrip("@").strip()
        if " " not in handle:
            candidate = f"https://www.instagram.com/{handle}/"
            await page.goto(candidate, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)
            body_text = (await page.inner_text("body")).lower()
            if "sorry, this page isn't available" not in body_text:
                return candidate

        # Search via Instagram's topsearch endpoint
        search_url = f"https://www.instagram.com/web/search/topsearch/?query={quote(handle)}"
        resp = await page.request.get(search_url)
        if resp.ok:
            payload = await resp.json()
            users = payload.get("users", [])
            if users:
                username = users[0]["user"]["username"]
                return f"https://www.instagram.com/{username}/"

        raise ValueError(f"Could not resolve Instagram profile for '{user_input}'.")

    async def scrape_posts(
        self,
        page: Page,
        profile_url: str,
        start: MonthYear,
        end: MonthYear,
        screenshot_dir: Path,
        progress_cb: ProgressCallback,
    ) -> list[PostItem]:
        dates_by_code: dict[str, date] = {}

        async def _on_response(response: Response) -> None:
            url = response.url
            if not ("/graphql" in url or "/api/v1/" in url):
                return
            try:
                if "json" in (response.headers.get("content-type") or ""):
                    data = await response.json()
                    dates_by_code.update(extract_instagram_dates_from_payload(data))
            except (PlaywrightError, ValueError, KeyError, TypeError):
                return

        page.on("response", _on_response)
        try:
            seen_codes: set[str] = set()
            results: list[PostItem] = []

            tabs = [profile_url, f"{profile_url.rstrip('/')}/reels/"]
            for tab_url in tabs:
                await progress_cb(f"Instagram: scanning {tab_url}")
                await page.goto(tab_url, wait_until="domcontentloaded")
                try:
                    await page.wait_for_selector(
                        "main a[href*='/p/'], main a[href*='/reel/'], main a[href*='/reels/']",
                        timeout=8000,
                    )
                except PlaywrightTimeoutError:
                    pass
                await page.wait_for_timeout(1000)

                tab_items: dict[str, str] = {}
                stagnant_scrolls = 0
                last_count = 0
                for _ in range(25):
                    hrefs = await page.eval_on_selector_all(
                        "main a[href*='/p/'], main a[href*='/reel/'], main a[href*='/reels/']",
                        "els => els.map(e => e.getAttribute('href'))",
                    )
                    for href in hrefs:
                        if not href:
                            continue
                        code = extract_shortcode(href)
                        if code and code not in seen_codes and code not in tab_items:
                            kind = "reel" if "/reel" in href else "p"
                            tab_items[code] = f"https://www.instagram.com/{kind}/{code}/"

                    # Stop scrolling early if we already see items older than start
                    known_dates = [dates_by_code[c] for c in tab_items if c in dates_by_code]
                    if len(known_dates) > 6 and sum(
                        1 for d in known_dates[-6:] if start.is_before_range(d)
                    ) >= 4:
                        break

                    if len(tab_items) == last_count:
                        stagnant_scrolls += 1
                        if stagnant_scrolls >= 3:
                            break
                    else:
                        stagnant_scrolls = 0
                        last_count = len(tab_items)

                    await page.evaluate("window.scrollBy(0, window.innerHeight * 1.8)")
                    await page.wait_for_timeout(1500)

                await progress_cb(
                    f"Instagram: found {len(tab_items)} candidate items on tab; checking dates..."
                )

                # Scroll back to top so virtualized top tiles re-mount in the DOM
                await page.evaluate("window.scrollTo(0, 0)")
                await page.wait_for_timeout(1000)

                older_streak = 0
                nav_error_streak = 0
                for idx, (code, post_url) in enumerate(tab_items.items(), start=1):
                    seen_codes.add(code)
                    pub_date = dates_by_code.get(code)
                    if pub_date is not None and not start.contains(pub_date, end):
                        if idx > 3 and start.is_before_range(pub_date):
                            older_streak += 1
                            if older_streak >= 10:
                                await progress_cb("Instagram: reached posts older than range; stopping tab.")
                                break
                        continue

                    opened_via_click = False
                    try:
                        tile = await self._find_tile(page, code)
                        if tile is not None:
                            await tile.scroll_into_view_if_needed(timeout=4000)
                            await tile.click(timeout=5000)
                            opened_via_click = True
                            nav_error_streak = 0
                        else:
                            await progress_cb(f"Instagram: skipping {code} (tile not in grid)")
                            continue
                    except (PlaywrightError, PlaywrightTimeoutError) as exc:
                        nav_error_streak += 1
                        await progress_cb(f"Instagram: skipping {code} ({exc})")
                        if nav_error_streak >= 5:
                            await progress_cb(
                                "Instagram: repeated navigation errors; stopping tab early."
                            )
                            break
                        continue

                    try:
                        await page.wait_for_selector(
                            "div[role='dialog'] time[datetime], time[datetime], div[role='dialog']",
                            timeout=5000,
                        )
                    except PlaywrightTimeoutError:
                        pass
                    await page.wait_for_timeout(1200)

                    if pub_date is None:
                        pub_date = dates_by_code.get(code)
                    if pub_date is None:
                        time_el = await page.query_selector(
                            "div[role='dialog'] time[datetime], time[datetime]"
                        )
                        time_attr = await time_el.get_attribute("datetime") if time_el else None
                        pub_date = parse_social_date(time_attr)
                    if pub_date is None:
                        html = await page.content()
                        pub_date = extract_instagram_date_from_html(html)

                    if pub_date is None:
                        await progress_cb(f"Instagram: skipping {code} (date not detected)")
                    elif not start.contains(pub_date, end):
                        if idx > 3 and start.is_before_range(pub_date):
                            older_streak += 1
                            if older_streak >= 10:
                                await self._close_modal(page, tab_url, opened_via_click)
                                await progress_cb("Instagram: reached posts older than range; stopping tab.")
                                break
                    else:
                        older_streak = 0
                        shot_path = screenshot_dir / f"ig_{code}_{len(results) + 1}.png"
                        try:
                            await take_window_screenshot(page, shot_path)
                            results.append(
                                PostItem(
                                    platform=Platform.INSTAGRAM,
                                    url=post_url,
                                    published_date=pub_date,
                                    screenshot_path=shot_path,
                                )
                            )
                            await progress_cb(f"Instagram: captured {post_url} ({pub_date})")
                        except (PlaywrightError, PlaywrightTimeoutError) as exc:
                            await progress_cb(f"Instagram: screenshot failed for {code} ({exc})")

                    await self._close_modal(page, tab_url, opened_via_click)

            return results
        finally:
            page.remove_listener("response", _on_response)

    async def _find_tile(self, page: Page, code: str):
        """Find a post/reel tile in the virtualized grid, scrolling down if needed."""
        loc = page.locator(f"main a[href*='/{code}/']").first
        if await loc.count() > 0:
            return loc
        for _ in range(8):
            await page.evaluate("window.scrollBy(0, window.innerHeight * 1.2)")
            await page.wait_for_timeout(500)
            if await loc.count() > 0:
                return loc
        return None

    async def _close_modal(self, page: Page, tab_url: str, opened_via_click: bool) -> None:
        """Close the in-page post modal or navigate back to the profile tab."""
        try:
            if opened_via_click and await page.query_selector("div[role='dialog']"):
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(500)
                if await page.query_selector("div[role='dialog']"):
                    await page.go_back(wait_until="domcontentloaded")
                    await page.wait_for_timeout(600)
            elif page.url.rstrip("/") != tab_url.rstrip("/"):
                await page.go_back(wait_until="domcontentloaded")
                await page.wait_for_timeout(600)
        except (PlaywrightError, PlaywrightTimeoutError):
            await page.goto(tab_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(800)
