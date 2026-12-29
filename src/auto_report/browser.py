"""Playwright browser, session storage, and whole-window screenshot helpers."""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from auto_report.models import Platform

SESSIONS_DIR = Path(".sessions")
VIEWPORT = {"width": 1280, "height": 800}
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

LOGIN_URLS: dict[Platform, str] = {
    Platform.INSTAGRAM: "https://www.instagram.com/accounts/login/",
    Platform.FACEBOOK: "https://www.facebook.com/login/",
    Platform.YOUTUBE: "https://accounts.google.com/ServiceLogin?service=youtube",
}


def get_session_path(platform: Platform) -> Path:
    """Return the path where a platform's Playwright storage_state JSON is stored."""
    return SESSIONS_DIR / f"{platform.value}.json"


def has_session(platform: Platform) -> bool:
    """Return True if a saved session file exists for the platform."""
    return get_session_path(platform).is_file()


def get_chromium_executable() -> str | None:
    """Return Nix/system Chromium executable path if configured and executable."""
    exe = os.environ.get("CHROMIUM_EXECUTABLE_PATH")
    if exe and Path(exe).is_file():
        return exe
    return None


async def launch_browser(playwright: Playwright, headless: bool = True) -> Browser:
    """Launch Chromium with Nix-aware executable path."""
    kwargs: dict = {
        "headless": headless,
        "args": [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
        ],
    }
    exe = get_chromium_executable()
    if exe:
        kwargs["executable_path"] = exe
    return await playwright.chromium.launch(**kwargs)


async def new_context(browser: Browser, platform: Platform) -> BrowserContext:
    """Create a BrowserContext with consistent viewport and saved session if present."""
    kwargs: dict = {
        "viewport": VIEWPORT,
        "user_agent": USER_AGENT,
        "locale": "en-US",
    }
    session_path = get_session_path(platform)
    if session_path.is_file():
        kwargs["storage_state"] = str(session_path)
    return await browser.new_context(**kwargs)


async def take_window_screenshot(page: Page, dest_path: Path) -> Path:
    """Capture a whole-window screenshot (full_page=False) of the current page."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        await page.wait_for_load_state("networkidle", timeout=3000)
    except PlaywrightTimeoutError:
        pass
    await page.wait_for_timeout(800)
    await page.screenshot(path=str(dest_path), full_page=False)
    return dest_path


@dataclass
class ActiveLoginSession:
    """Holds a live headed Playwright browser for interactive user login."""

    platform: Platform
    playwright: Playwright
    browser: Browser
    context: BrowserContext
    page: Page


class LoginSessionManager:
    """Manages interactive headed login windows from the Web UI."""

    def __init__(self) -> None:
        self._active: dict[Platform, ActiveLoginSession] = {}
        self._lock = asyncio.Lock()

    def is_login_open(self, platform: Platform) -> bool:
        return platform in self._active

    async def start_login(self, platform: Platform) -> None:
        """Open a headed browser window to the platform's login page."""
        async with self._lock:
            if platform in self._active:
                return
            pw = await async_playwright().start()
            browser = await launch_browser(pw, headless=False)
            context = await new_context(browser, platform)
            page = await context.new_page()
            await page.goto(LOGIN_URLS[platform], wait_until="domcontentloaded")
            self._active[platform] = ActiveLoginSession(
                platform=platform,
                playwright=pw,
                browser=browser,
                context=context,
                page=page,
            )

    async def save_and_close(self, platform: Platform) -> Path:
        """Persist storage_state to .sessions/<platform>.json and close the browser."""
        async with self._lock:
            session = self._active.pop(platform, None)
            if session is None:
                raise RuntimeError(f"No active login window for {platform.value}")
            SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
            dest = get_session_path(platform)
            await session.context.storage_state(path=str(dest))
            await session.browser.close()
            await session.playwright.stop()
            return dest

    async def close_all(self) -> None:
        """Clean up any open login windows on server shutdown."""
        for platform in list(self._active.keys()):
            session = self._active.pop(platform, None)
            if session:
                await session.browser.close()
                await session.playwright.stop()
