"""Platform scrapers."""

from auto_report.scrapers.base import BaseScraper, ProgressCallback
from auto_report.scrapers.facebook import FacebookScraper
from auto_report.scrapers.instagram import InstagramScraper
from auto_report.scrapers.youtube import YouTubeScraper

__all__ = [
    "BaseScraper",
    "FacebookScraper",
    "InstagramScraper",
    "ProgressCallback",
    "YouTubeScraper",
]
