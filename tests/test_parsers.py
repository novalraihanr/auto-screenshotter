"""Tests for platform HTML/JSON parsers and FastAPI endpoints."""

from datetime import date

from fastapi.testclient import TestClient

from auto_report.scrapers.facebook import extract_facebook_date_from_html, normalize_fb_post_url
from auto_report.scrapers.instagram import (
    extract_instagram_date_from_html,
    extract_instagram_dates_from_payload,
    extract_shortcode,
)
from auto_report.scrapers.youtube import extract_youtube_date_from_html, normalize_youtube_video_url
from auto_report.web.app import app


def test_instagram_reels_date_extraction() -> None:
    assert extract_shortcode("https://www.instagram.com/reel/C9xYz123/?igsh=abc") == "C9xYz123"
    assert extract_shortcode("/p/AbCdEf/") == "AbCdEf"
    assert extract_shortcode("/bpskotamalang/p/DfzQmRZI3Ex/") == "DfzQmRZI3Ex"
    assert extract_shortcode("/bpskotamalang/reel/DhXalSeBb2Q/") == "DhXalSeBb2Q"
    assert extract_shortcode("/bpskotamalang/reels/") is None

    payload = {
        "data": {
            "xdt_api__v1__clips__user__connection_v2": {
                "edges": [
                    {"node": {"media": {"code": "REEL1", "taken_at": 1767225600}}},
                    {"node": {"media": {"shortcode": "POST2", "taken_at_timestamp": 1772323200}}},
                ]
            }
        }
    }
    dates = extract_instagram_dates_from_payload(payload)
    assert dates["REEL1"] == date(2026, 1, 1)
    assert dates["POST2"] == date(2026, 3, 1)

    html_ld = '<script type="application/ld+json">{"uploadDate":"2026-04-12T08:00:00Z"}</script>'
    assert extract_instagram_date_from_html(html_ld) == date(2026, 4, 12)

    html_taken = '<script>{"media":{"taken_at":1767225600}}</script>'
    assert extract_instagram_date_from_html(html_taken) == date(2026, 1, 1)


def test_youtube_date_extraction() -> None:
    html_meta = '<html><head><meta itemprop="datePublished" content="2026-03-20"></head></html>'
    assert extract_youtube_date_from_html(html_meta) == date(2026, 3, 20)

    html_shorts = '<script>var ytInitialPlayerResponse = {"microformat":{"playerMicroformatRenderer":{"publishDate":"2026-02-18"}}};</script>'
    assert extract_youtube_date_from_html(html_shorts) == date(2026, 2, 18)

    assert normalize_youtube_video_url("/shorts/") is None
    assert (
        normalize_youtube_video_url("/shorts/nST8aOjjvx8?feature=share")
        == "https://www.youtube.com/shorts/nST8aOjjvx8"
    )
    assert (
        normalize_youtube_video_url("/watch?v=j9-xFkZIFso&t=12s")
        == "https://www.youtube.com/watch?v=j9-xFkZIFso"
    )


def test_facebook_url_and_date_extraction() -> None:
    assert (
        normalize_fb_post_url("/acme/posts/pfbid012345?__cft__=xyz")
        == "https://www.facebook.com/acme/posts/pfbid012345"
    )
    assert (
        normalize_fb_post_url("https://www.facebook.com/permalink.php?story_fbid=123&id=456&__tn__=x")
        == "https://www.facebook.com/permalink.php?story_fbid=123&id=456"
    )
    assert extract_facebook_date_from_html('{"creation_time":1767225600}') == date(2026, 1, 1)


def test_fastapi_ui_and_validation() -> None:
    client = TestClient(app)
    res = client.get("/")
    assert res.status_code == 200
    assert "Auto Report Screenshotter" in res.text

    sess = client.get("/api/sessions")
    assert sess.status_code == 200
    assert set(sess.json().keys()) == {"instagram", "facebook", "youtube"}

    bad_job = client.post(
        "/api/jobs",
        json={
            "start_month_year": "13-2026",
            "targets": [{"platform": "youtube", "profile_input": "@mkbhd"}],
        },
    )
    assert bad_job.status_code == 422
