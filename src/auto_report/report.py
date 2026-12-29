"""Word (.docx) report generator with a 3-column table: Date | Image | Link."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from auto_report.models import MonthYear, PostItem


def _add_hyperlink(paragraph, url: str, text: str | None = None) -> None:
    """Append a clickable external hyperlink to a python-docx paragraph."""
    part = paragraph.part
    r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)

    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    new_run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")

    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    r_pr.append(color)

    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    r_pr.append(underline)

    new_run.append(r_pr)
    text_elem = OxmlElement("w:t")
    text_elem.text = text or url
    new_run.append(text_elem)
    hyperlink.append(new_run)

    paragraph._p.append(hyperlink)


def _set_cell_margins(cell, top: int = 80, bottom: int = 80, left: int = 100, right: int = 100) -> None:
    """Set padding (in dxa) on a table cell."""
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _style_header_cell(cell, title: str) -> None:
    """Style a table header cell with dark background and bold white text."""
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "1F2937")
    tc_pr.append(shd)
    _set_cell_margins(cell)

    p = cell.paragraphs[0]
    run = p.add_run(title)
    run.bold = True
    run.font.size = Pt(10.5)
    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)


def build_docx_report(
    posts: list[PostItem],
    output_path: Path,
    start: MonthYear,
    end: MonthYear,
) -> Path:
    """Build a .docx report containing a 3-column table (Date, Image, Link)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    # Use slightly narrower margins so the 3-column table has plenty of room for screenshots
    for section in doc.sections:
        section.left_margin = Inches(0.6)
        section.right_margin = Inches(0.6)
        section.top_margin = Inches(0.6)
        section.bottom_margin = Inches(0.6)

    heading = doc.add_heading("Social Media Screenshot Report", level=1)
    heading.runs[0].font.size = Pt(16)

    meta = doc.add_paragraph()
    meta.add_run(f"Date Range: {start} to {end}  |  ")
    meta.add_run(f"Total Posts: {len(posts)}  |  ")
    meta.add_run(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    table.autofit = False

    col_widths = (Inches(1.2), Inches(3.8), Inches(2.3))
    headers = ("Date", "Image", "Link")
    for idx, title in enumerate(headers):
        cell = table.rows[0].cells[idx]
        cell.width = col_widths[idx]
        _style_header_cell(cell, title)

    sorted_posts = sorted(posts, key=lambda p: (p.published_date, p.platform.value))
    for post in sorted_posts:
        row_cells = table.add_row().cells
        for idx, width in enumerate(col_widths):
            row_cells[idx].width = width
            _set_cell_margins(row_cells[idx])

        # Column 1: Date
        date_p = row_cells[0].paragraphs[0]
        date_run = date_p.add_run(post.published_date.strftime("%Y-%m-%d"))
        date_run.font.size = Pt(9.5)
        plat_p = row_cells[0].add_paragraph()
        plat_run = plat_p.add_run(post.platform.value.capitalize())
        plat_run.font.size = Pt(8.5)
        plat_run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)

        # Column 2: Image (whole-window screenshot)
        img_p = row_cells[1].paragraphs[0]
        if post.screenshot_path and post.screenshot_path.exists():
            img_p.add_run().add_picture(str(post.screenshot_path), width=Inches(3.5))
        else:
            img_p.add_run("(Screenshot unavailable)")

        # Column 3: Link (clickable hyperlink)
        link_p = row_cells[2].paragraphs[0]
        _add_hyperlink(link_p, post.url, post.url)

    doc.save(str(output_path))
    return output_path
