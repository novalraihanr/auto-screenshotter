"""Tests for Word (.docx) 3-column table report generation."""

import base64
from datetime import date
from pathlib import Path

from docx import Document

from auto_report.models import MonthYear, Platform, PostItem
from auto_report.report import build_docx_report

# Minimal 1x1 PNG
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_build_docx_report_structure(tmp_path: Path) -> None:
    img_path = tmp_path / "shot.png"
    img_path.write_bytes(_TINY_PNG)

    posts = [
        PostItem(
            platform=Platform.INSTAGRAM,
            url="https://www.instagram.com/reel/ABC123/",
            published_date=date(2026, 3, 10),
            screenshot_path=img_path,
        ),
        PostItem(
            platform=Platform.YOUTUBE,
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            published_date=date(2026, 2, 5),
            screenshot_path=img_path,
        ),
    ]

    out_docx = tmp_path / "report.docx"
    build_docx_report(
        posts=posts,
        output_path=out_docx,
        start=MonthYear(month=2, year=2026),
        end=MonthYear(month=3, year=2026),
    )

    assert out_docx.is_file()
    doc = Document(str(out_docx))
    assert len(doc.tables) == 1

    table = doc.tables[0]
    assert len(table.columns) == 3
    assert len(table.rows) == 3  # header + 2 posts

    headers = [cell.text.strip() for cell in table.rows[0].cells]
    assert headers == ["Date", "Image", "Link"]

    # Sorted chronologically: YouTube (2026-02-05) first, Instagram (2026-03-10) second
    assert "2026-02-05" in table.rows[1].cells[0].text
    assert "2026-03-10" in table.rows[2].cells[0].text

    # Embedded image XML present in column 2
    assert "drawing" in table.rows[1].cells[1]._tc.xml

    # Clickable hyperlink XML present in column 3
    assert "hyperlink" in table.rows[1].cells[2]._tc.xml
