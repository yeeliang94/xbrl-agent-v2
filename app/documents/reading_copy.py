"""The reading copy: pages the server lays out itself from a Word or Excel file.

Nothing is converted with Word or LibreOffice (owner, 25 November 2026). The
file's content is written as plain HTML and laid out as A4 pages by PyMuPDF.
The reading copy gives a reviewer something to look at and gives every
figure a source page, so page-based reading, the page tools, the source rule
and the review screen work as they do for a PDF. Its page numbers are its
own, not the printed report's.

Beside the pages, the file's own words and numbers are kept as `Line`s, each
with the reading-copy page it landed on (`app/documents/file_lines.py`
stores them), so an agent takes a number from the file, not from a picture.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from html import escape
from typing import Optional

import pymupdf
from pymupdf import Story

from app.documents.pdf_check import MAX_PAGES
from app.reading.amounts import amount_key

HEADING, TEXT, ROW = "heading", "text", "row"

A4 = pymupdf.paper_rect("a4")
A4_WIDE = pymupdf.paper_rect("a4-l")
MARGIN = 40
# A table with more columns than this is laid out on a wide (landscape) page.
WIDE_FROM_COLUMNS = 8
# A table whose rows all hold less text than this is not measured (`table_html`): such a row fills a
# page only among very many narrow columns.
MEASURE_FROM = 300
_COLUMN = 10_000_000             # points: the height a table is measured in

CSS = """
body { font-family: sans-serif; font-size: 9pt; line-height: 1.3; }
h1 { font-size: 13pt; } h2 { font-size: 11pt; } h3, h4, h5, h6 { font-size: 10pt; }
p { margin: 3pt 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0; }
td, th { padding: 1pt 3pt; vertical-align: top; text-align: left; font-weight: normal; }
td.n, th.n { text-align: right; }
td.ref, th.ref { color: #6B7280; text-align: right; }
th.col { color: #6B7280; text-align: center; }
"""

_NIL = ("-", "–", "—")


def parse_amount(text: str) -> Optional[float]:
    """The number a shown amount stands for: (1,234) is -1234, 12.5% is 0.125. Read as page search reads
    amounts (`app/reading/amounts.py`), so the file and the pages agree on what an amount is."""
    body = text.strip()
    percent = body.rstrip(")").endswith("%")
    key = amount_key(body.replace("%", "", 1) if percent else body, signed=True)
    if key is None:
        return None
    return float(key) / (100 if percent else 1)


def looks_numeric(text: str) -> bool:
    """An amount, a percentage or a dash for nil: a cell set to the right."""
    return text.strip() in _NIL or parse_amount(text) is not None


@dataclass
class Line:
    """One heading, paragraph or table row of the file, as the file holds it."""
    kind: str                                  # heading, text or row
    cells: list                                # Word: the texts in order. Excel: [column letter, shown, saved value]
    block: int = 0                             # Word: the table's number, from 1; 0 outside a table
    sheet: Optional[str] = None                # Excel: the sheet's name
    row: Optional[int] = None                  # the row in its table (Word) or on its sheet (Excel), from 1
    page: int = 0                              # the reading-copy page it is laid out on


@dataclass
class Part:
    """A stretch of the file laid out from the top of a new page: the whole Word file, or one sheet."""
    html: str
    lines: dict[str, Line]                     # by the id of its HTML element
    wide: bool = False
    pictures: dict[str, bytes] = field(default_factory=dict)   # by the name the HTML's <img> uses


@dataclass
class ReadingCopy:
    pdf: bytes
    page_count: int
    lines: list[Line]
    part_pages: list[tuple[int, int]]          # each part's first and last page
    pictures_not_drawn: int = 0                # Word: pictures in a format the reading copy cannot draw


def picture_format(content_type_or_name: str) -> str:
    """A picture's format as a person names it: "image/x-emf" or "image1.emf" is EMF."""
    return content_type_or_name.rsplit("/", 1)[-1].rsplit(".", 1)[-1].removeprefix("x-").upper() or "unknown"


# A picture is drawn from its pixels unpacked, so a file of 200 KB can ask for gigabytes. A4 scanned at 600 DPI
# is 35 million.
MAX_PIXELS = 40_000_000
TOO_LARGE = "too large"                        # in place of the format of a picture over that


def too_large(picture: bytes) -> bool:
    """Whether a picture has more pixels than the reading copy draws, from its header alone."""
    try:
        image = pymupdf.mupdf.fz_new_image_from_buffer(pymupdf.mupdf.fz_new_buffer_from_copied_data(picture))
        return image.w() * image.h() > MAX_PIXELS
    except Exception:  # noqa: BLE001 - a picture that cannot be read is left for the layout, which leaves it out
        return False


# What a person is asked to do about pictures the reading copy cannot draw.
REDRAW = "Paste the pictures in again as PNG or JPEG and"


def not_drawn(format_name: str, cell: str = "") -> str:
    """The words drawn where a picture the reading copy cannot draw sits in the file."""
    where = f" at {cell}" if cell else ""
    if format_name == TOO_LARGE:
        return (f"A picture{where} is not shown: it has more pixels than the reading copy can draw. "
                "Open the file itself to see it.")
    return (f"A picture{where} is not shown: it is saved as {format_name}, which the reading copy cannot draw. "
            "Open the file itself to see it.")


@dataclass
class Row:
    """A table row as it is drawn: its HTML element and, for a row too tall for a page, the paragraphs drawn
    in its place. Both carry the row's line id. `length` is the row's text, which says whether it is measured."""
    key: str
    html: str
    paragraphs: str
    length: int


def table_html(table: str, rows: list[Row], wide: bool = False) -> str:
    """The rows as a table opened by `table` (its tag, and any heading row). A table row cannot break across
    pages, so a row taller than a page would be cut off at the page's foot: such a row is drawn as its
    paragraphs, which can, between the table's other rows. Rows are measured in the table they are drawn in,
    since the other rows set the column widths; taking a row out changes them, so each table left is
    measured again."""
    tall = _too_tall(table, rows, wide)
    if not tall:
        return f"{table}{''.join(row.html for row in rows)}</table>" if rows else ""
    out, piece = [], []
    for row in rows:
        if row.key in tall:
            out += [table_html(table, piece, wide), row.paragraphs]
            piece = []
        else:
            piece.append(row)
    out.append(table_html(table, piece, wide))
    return "".join(out)


def _too_tall(table: str, rows: list[Row], wide: bool) -> set[str]:
    """The keys of the rows taller than most of a page, laid out together in one column as tall as needed.
    A table whose rows are all short is not laid out."""
    if not any(row.length >= MEASURE_FROM for row in rows):
        return set()
    box = A4_WIDE if wide else A4
    page = box.height - 2 * MARGIN
    story = Story(html=f"{table}{''.join(row.html for row in rows)}</table>", user_css=CSS)
    keys, tall, more = {row.key for row in rows}, set(), 1
    # A row taller than the space it is placed in is not placed at all, so the column is very tall.
    while more:
        more, _ = story.place(pymupdf.Rect(MARGIN, MARGIN, box.width - MARGIN, MARGIN + _COLUMN))
        story.element_positions(lambda position: tall.add(position.id) if position.id in keys
                                and position.rect[3] - position.rect[1] > page * 0.9 else None)
    return tall


def cell_html(text: str, tag: str = "td", css: str = "") -> str:
    classes = " ".join(c for c in (css, "n" if looks_numeric(text) else "") if c)
    return f"<{tag}{f' class=\"{classes}\"' if classes else ''}>{escape(text)}</{tag}>"


def lay_out(parts: list[Part]) -> ReadingCopy:
    """Lay the parts out as PDF pages, each part from a new page, and say which page every line is on."""
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    page, lines, part_pages = 0, [], []
    for part in parts:
        archive = pymupdf.Archive()
        for name, data in part.pictures.items():
            archive.add(data, name)
        story = pymupdf.Story(html=part.html, user_css=CSS, archive=archive)
        box = A4_WIDE if part.wide else A4
        where = box + (MARGIN, MARGIN, -MARGIN, -MARGIN)
        first, placed, more = page + 1, {}, 1
        # Stopped one page past the limit, which the caller refuses: a page that never fills cannot loop.
        while more and page <= MAX_PAGES:
            page += 1
            device = writer.begin_page(box)
            more, _ = story.place(where)
            # Every element is reported on every page, those not yet placed with a place below the
            # page's foot. An element belongs to the first page it sits on.
            story.element_positions(
                lambda position: placed.setdefault(position.id, position.page)
                if position.id in part.lines and position.open_close & 1 and position.rect[1] < where.y1 - 1
                else None, {"page": page})
            story.draw(device)
            writer.end_page()
        for key, line in part.lines.items():
            line.page = placed.get(key, page)
            lines.append(line)
        part_pages.append((first, page))
    writer.close()
    return ReadingCopy(pdf=buffer.getvalue(), page_count=page, lines=lines, part_pages=part_pages)
