"""The words of a PDF page that a person looking at it can see.

A PDF can hold text nobody sees: fully transparent, white on white, covered by a box, or a fraction of a
point high. The page reader takes the spelling of words and figures from the page's text, so such text would
put a figure in the transcription that no reviewer can find on the page.

So each word is looked for in a small picture of the page: where its own box shows no print, it is left out.
That one test covers every way of hiding a word on empty paper, and it keeps white words on a dark header.

A searchable scan is the exception it is built around: the words laid under the picture are transparent, and
genuine. They stay where the picture shows print. Their author can still lay other words over that print,
which only reading the picture can tell; the reader's instructions carry that (`transcribe.py`).
"""
from __future__ import annotations

from typing import Iterator

import pymupdf

from app.documents.pdf_viewer import MIN_DOMINANT_AREA_RATIO

_DPI = 100
# Grey levels (0..255) between the lightest and darkest point of a word's box. Less than this is flat paper.
_CONTRAST = 16
# A word is the colour of what lies behind it when this much of its box is that colour: print fills under half.
_SAME_COLOUR = 0.7
# Points. Print this small is a line of specks at any size a page is read at.
_SMALLEST = 2.0
# Pixel rows and columns looked at per word at most, so a page of huge letters costs little more than any other.
_ROWS, _COLUMNS = 32, 128
# No page a person can read holds more letters than this; its text is padding, so the picture is read alone.
_MOST_LETTERS = 30_000


def visible_text(page: "pymupdf.Page") -> str:
    """The page's text as PyMuPDF gives it, without the words that cannot be seen."""
    held = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
    whole = page.get_text("text", textpage=held)
    if not whole.strip() or len(whole) > _MOST_LETTERS:
        return ""
    seen, lines, dropped = _Picture(page), [], False
    for block in page.get_text("rawdict", textpage=held)["blocks"]:
        for line in block["lines"]:
            kept = []
            for span in line["spans"]:
                for word in _words(span["chars"]):
                    if word[0]["c"].isspace() or seen.shows(word, span):
                        kept += [c["c"] for c in word]
                    else:
                        dropped = True
            lines.append("".join(kept).rstrip())
    return "\n".join(line for line in lines if line) if dropped else whole


def _words(chars: list[dict]) -> Iterator[list[dict]]:
    """The span's letters, cut into words and the spaces between them."""
    word: list[dict] = []
    for c in chars:
        if word and (c["c"].isspace() or word[-1]["c"].isspace()):
            yield word
            word = []
        word.append(c)
    if word:
        yield word


class _Picture:
    """The page as drawn, in grey."""

    def __init__(self, page: "pymupdf.Page") -> None:
        zoom = _DPI / 72
        grey = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
        self.width, self.height, self.stride = grey.width, grey.height, grey.stride
        self.pixels = bytes(grey.samples)
        self.to_pixels = page.rotation_matrix * pymupdf.Matrix(zoom, zoom)
        self.is_scan = _covered_by_pictures(page)
        self.near: dict[int, bytes] = {}

    def shows(self, word: list[dict], span: dict) -> bool:
        if span["size"] < _SMALLEST:
            return False
        if not self.is_scan and span["alpha"] < _CONTRAST:
            return False
        box = self._box(word)
        if not box or max(box) - min(box) < _CONTRAST:
            return False
        return self.is_scan or box.translate(self._near(span["color"])).count(1) < _SAME_COLOUR * len(box)

    def _box(self, word: list[dict]) -> bytes:
        rect = pymupdf.Rect(word[0]["bbox"])
        for c in word[1:]:
            rect |= c["bbox"]
        area = (rect * self.to_pixels).irect & (0, 0, self.width, self.height)
        if area.is_empty:
            return b""
        down, across = max(1, area.height // _ROWS), max(1, area.width // _COLUMNS)
        return b"".join(self.pixels[y * self.stride + area.x0: y * self.stride + area.x1: across]
                        for y in range(area.y0, area.y1, down))

    def _near(self, colour: int) -> bytes:
        """A table marking the greys that look the same as `colour`."""
        if colour not in self.near:
            red, green, blue = colour >> 16, colour >> 8 & 255, colour & 255
            grey = (red * 77 + green * 151 + blue * 28) >> 8
            self.near[colour] = bytes(1 if abs(v - grey) < _CONTRAST else 0 for v in range(256))
        return self.near[colour]


def _covered_by_pictures(page: "pymupdf.Page") -> bool:
    """Pictures cover most of the page, so it is a scan and transparent words are its own searchable text.
    Unlike `dominant_raster_dpi` this adds strips up, since many scanners save a page as several."""
    whole = abs(page.rect.width * page.rect.height) or 1.0
    # The boxes are in the page's own space before it is turned.
    paper = page.rect * page.derotation_matrix
    covered = sum(abs((pymupdf.Rect(i["bbox"]) & paper).get_area()) for i in page.get_image_info())
    return covered / whole >= MIN_DOMINANT_AREA_RATIO
