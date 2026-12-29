"""Facebook scraper for profile/page posts within a month-year range."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from urllib.parse import quote

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from auto_report.browser import take_window_screenshot
from auto_report.dates import parse_social_date, parse_unix_timestamp
from auto_report.models import MonthYear, Platform, PostItem
from auto_report.scrapers.base import BaseScraper, ProgressCallback

_FB_POST_URL_RE = re.compile(
    r"https?://(?:www\.|m\.)?facebook\.com/(?:[^/]+/(?:posts|videos|photos)/[^/?#]+|permalink\.php\?[^\"'\s]+|reel/\d+)",
    re.IGNORECASE,
)
_CREATION_TIME_RE = re.compile(r'"(?:creation_time|publish_time)"\s*:\s*(\d{9,13})')


def normalize_fb_post_url(href: str) -> str | None:
    """Normalize a Facebook post/reel/video link and strip tracking query params."""
    if not href:
        return None
    if href.startswith("/"):
        href = f"https://www.facebook.com{href}"
    if "permalink.php" in href:
        # Keep story_fbid and id query params
        base, _, query = href.partition("?")
        kept = [p for p in query.split("&") if p.startswith(("story_fbid=", "id="))]
        return f"{base}?{'&'.join(kept)}" if kept else None
    clean = href.split("?", 1)[0].split("#", 1)[0]
    if any(seg in clean for seg in ("/posts/", "/reel/", "/videos/")):
        return clean
    return None


def extract_facebook_date_from_html(html: str) -> date | None:
    """Fallback parser for Facebook post pages using creation_time or <abbr> timestamps."""
    utime = re.search(r'data-utime=["\'](\d{9,13})["\']', html)
    if utime:
        return parse_unix_timestamp(int(utime.group(1)))
    ctime = _CREATION_TIME_RE.search(html)
    if ctime:
        return parse_unix_timestamp(int(ctime.group(1)))
    return None


class FacebookScraper(BaseScraper):
    """Scrapes Facebook profile or page posts within a month-year range."""

    platform = Platform.FACEBOOK

    async def resolve_profile_url(self, page: Page, user_input: str) -> str:
        raw = user_input.strip()
        if raw.startswith(("http://", "https://")):
            return raw.rstrip("/")

        handle = raw.lstrip("@").strip()
        if " " not in handle:
            candidate = f"https://www.facebook.com/{handle}"
            await page.goto(candidate, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)
            title = (await page.title()).lower()
            if "page not found" not in title and "content isn't available" not in title:
                return candidate

        # Fallback: Facebook search for pages/profiles
        search_url = f"https://www.facebook.com/search/pages/?q={quote(handle)}"
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        href = await page.eval_on_selector(
            "div[role='main'] a[role='presentation'], div[role='main'] a[href*='facebook.com/']",
            "el => el ? el.getAttribute('href') : null",
        )
        if href:
            return href.split("?", 1)[0].rstrip("/")

        raise ValueError(f"Could not resolve Facebook profile for '{user_input}'.")

    async def scrape_posts(
        self,
        page: Page,
        profile_url: str,
        start: MonthYear,
        end: MonthYear,
        screenshot_dir: Path,
        progress_cb: ProgressCallback,
    ) -> list[PostItem]:
        await progress_cb(f"Facebook: loading {profile_url}")
        await page.goto(profile_url, wait_until="domcontentloaded")
        try:
            await page.wait_for_selector("div[role='main']", timeout=8000)
        except PlaywrightTimeoutError:
            pass
        await page.wait_for_timeout(1500)

        candidates: dict[str, date | None] = {}
        stagnant = 0
        last_count = 0

        for _ in range(25):
            items = await page.evaluate(
                """() => {
                    const out = [];
                    const root = document.querySelector("div[role='main']") || document;
                    const links = root.querySelectorAll("a[href*='/posts/'], a[href*='/reel/'], a[href*='/videos/'], a[href*='permalink.php']");
                    for (const a of links) {
                        out.push({
                            href: a.getAttribute('href') || '',
                            label: a.getAttribute('aria-label') || a.innerText || ''
                        });
                    }
                    return out;
                }"""
            )
            for item in items:
                norm = normalize_fb_post_url(item["href"])
                if norm and norm not in candidates:
                    candidates[norm] = parse_social_date(item["label"])

            known = [d for d in candidates.values() if d is not None]
            if len(known) > 5 and sum(1 for d in known[-5:] if start.is_before_range(d)) >= 4:
                break

            if len(candidates) == last_count:
                stagnant += 1
                if stagnant >= 3:
                    break
            else:
                stagnant = 0
                last_count = len(candidates)

            await page.evaluate("window.scrollBy(0, window.innerHeight * 1.8)")
            await page.wait_for_timeout(1600)

        await progress_cb(f"Facebook: found {len(candidates)} candidate posts; checking dates...")
        results: list[PostItem] = []
        for idx, (post_url, pub_date) in enumerate(candidates.items(), start=1):
            if pub_date is not None and not start.contains(pub_date, end):
                continue

            try:
                await page.goto(post_url, wait_until="domcontentloaded")
                await page.wait_for_timeout(1800)

                if pub_date is None:
                    # Check DOM timestamps on the permalink page
                    dom_labels = await page.eval_on_selector_all(
                        "abbr, time, a[aria-label]",
                        "els => els.slice(0, 20).map(e => e.getAttribute('data-utime') || e.getAttribute('datetime') || e.getAttribute('aria-label') || e.innerText)",
                    )
                    for lbl in dom_labels:
                        parsed = parse_social_date(lbl)
                        if parsed:
                            pub_date = parsed
                            break

                if pub_date is None:
                    pub_date = extract_facebook_date_from_html(await page.content())

                if pub_date is None:
                    await progress_cb(f"Facebook: skipping {post_url} (date not detected)")
                    continue
                if not start.contains(pub_date, end):
                    continue

                shot_path = screenshot_dir / f"fb_{idx}.png"
                await take_window_screenshot(page, shot_path)
            except (PlaywrightError, PlaywrightTimeoutError) as exc:
                await progress_cb(f"Facebook: skipping {post_url} ({exc})")
                continue
            results.append(
                PostItem(
                    platform=Platform.FACEBOOK,
                    url=post_url,
                    published_date=pub_date,
                    screenshot_path=shot_path,
                )
            )
            await progress_cb(f"Facebook: captured {post_url} ({pub_date})")

        return results
