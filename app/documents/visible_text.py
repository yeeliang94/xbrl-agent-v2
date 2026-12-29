"""The words of a PDF page that a person looking at it can see.

A PDF can hold text nobody sees: fully transparent, white on white, covered by a box, or a fraction of a
point high. The page reader takes the spelling of words and figures from the page's text, so such text would
put a figure in the transcription that no reviewer can find on the page.

So each word is looked for in a small colour picture of the page: where its own box shows no print, it is left
out. So is a word that is transparent, or the colour of what lies behind it, since the print there is not its own.

A searchable scan is the exception it is built around: the words laid under the picture are transparent, and
genuine. So such a word stays when it lies over a picture that shows print there, judged word by word because a
scan may fill only part of a page. Its author can still lay other words over that print, which only reading the
picture can tell; the reader's instructions carry that (`transcribe.py`).
"""
from __future__ import annotations

from functools import cached_property
from typing import Iterator

import pymupdf

_DPI = 100
# A page larger than A0 is drawn more coarsely, to hold no more pixels than this.
_MOST_PIXELS = 16_000_000
# Levels (0..255) of red, green or blue, whichever differs most. Colours closer than this look the same, so the
# palest grey kept on white is 0.93, which takes effort to read; a box that varies less than this is flat paper.
_CONTRAST = 16
# Small or thin print is drawn paler than its colour. This much of the colour's own contrast still shows it.
_DRAWN = 0.25
# A word is the colour of what lies behind it when this much of its box is that colour: print fills under half.
_SAME_COLOUR = 0.7
# Points, from the top of a letter's box to its foot. Print this small is a line of specks at any size a page is
# read at. The box is measured because the size a font states can be a fraction of what is drawn.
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
                    if word[0]["c"].isspace() or seen.shows(word, span, line["dir"]):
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
    """The page as drawn, one plane each for red, green and blue."""

    def __init__(self, page: "pymupdf.Page") -> None:
        zoom = min(_DPI / 72, (_MOST_PIXELS / max(1.0, abs(page.rect.width * page.rect.height))) ** 0.5)
        drawn = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB)
        self.page, self.width, self.height = page, drawn.width, drawn.height
        samples = drawn.samples
        self.planes = [samples[channel::3] for channel in range(3)]
        self.to_pixels = page.rotation_matrix * pymupdf.Matrix(zoom, zoom)
        self.near: dict[int, bytes] = {}

    def shows(self, word: list[dict], span: dict, along: tuple[float, float]) -> bool:
        # The tallest letter counts: a font drawn from pictures can give a minus sign or a point a box of its own height.
        if max((bottom - top) * abs(along[0]) + (right - left) * abs(along[1])
               for left, top, right, bottom in (c["bbox"] for c in word)) < _SMALLEST:
            return False
        lefts, tops, rights, bottoms = zip(*(c["bbox"] for c in word))
        area = self._pixels(pymupdf.Rect(min(lefts), min(tops), max(rights), max(bottoms)))
        if area.is_empty:
            return False
        colour = span["color"] >> 16, span["color"] >> 8 & 255, span["color"] & 255
        box = [self._cut(plane, area) for plane in self.planes]
        ends = [(min(levels), max(levels)) for levels in box]
        varies = max(high - low for low, high in ends)
        if span["alpha"] >= _CONTRAST and not self._is_flat(box, colour):
            stands_out = max(max(high - own, own - low) for own, (low, high) in zip(colour, ends))
            return varies >= min(_CONTRAST, stands_out * _DRAWN)
        # Not seen itself, so only the words of a scan stay: those over print that is part of a picture.
        over = self._cut(self.pictures, area) if varies >= _CONTRAST else b""
        return over.count(1) > len(over) / 2

    def _pixels(self, rect: "pymupdf.Rect") -> "pymupdf.IRect":
        return (rect * self.to_pixels).irect & (0, 0, self.width, self.height)

    def _cut(self, plane: bytes, area: "pymupdf.IRect") -> bytes:
        down, across = max(1, area.height // _ROWS), max(1, area.width // _COLUMNS)
        return b"".join(plane[y * self.width + area.x0: y * self.width + area.x1: across]
                        for y in range(area.y0, area.y1, down))

    def _is_flat(self, box: list[bytes], colour: tuple[int, int, int]) -> bool:
        """Most of the box is the word's own colour, so the word cannot be told from what lies behind it."""
        same = -1
        for levels, own in zip(box, colour):
            if own not in self.near:
                self.near[own] = bytes(abs(v - own) < _CONTRAST for v in range(256))
            same &= int.from_bytes(levels.translate(self.near[own]))
        return same.bit_count() >= _SAME_COLOUR * len(box[0])

    @cached_property
    def pictures(self) -> bytes:
        """A plane marking where pictures lie. Many scanners save a page as strips, which add up here."""
        plane = bytearray(self.width * self.height)
        for x0, y0, x1, y1 in {tuple(self._pixels(pymupdf.Rect(i["bbox"]))) for i in self.page.get_image_info()}:
            for y in range(y0, y1) if x0 < x1 else ():
                plane[y * self.width + x0: y * self.width + x1] = b"\1" * (x1 - x0)
        return bytes(plane)
