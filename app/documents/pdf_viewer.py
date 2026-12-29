"""Draw a PDF page, or a region of one, as a PNG picture.

Copied from v1 `tools/pdf_viewer.py` (`dominant_raster_dpi`, the DPI choice,
the clip check and `render_page_png`). v1's opt-in "cap" policy is dropped:
v2 always draws a scan at the scan's own resolution.

Why, measured in v1: a Doc 4 page's scan is 1648 x 2336 px on an 11.0 x 15.58
inch page, a 150 DPI source. Drawing it at 200 DPI invents pixels: no extra
detail, a picture about 75% bigger, and every model provider scales a full
page down to a fixed budget anyway. So a scan is drawn at min(its DPI, cap),
and any other page at the cap.

Every function that opens the PDF runs in a worker process with a deadline
(`_page_work`): a few KB of nested drawings can keep PyMuPDF busy for hours,
and it lets nothing else in its process run meanwhile.
"""
from __future__ import annotations

import functools
import os
import threading
import time
from collections import Counter
from typing import Callable, Optional, Tuple

import pymupdf

from app.documents.visible_text import visible_text
from app.utils import file_worker

DEFAULT_DPI = 200
JPEG_QUALITY = 85
# Pixels darker than this (0..255) count as page content (matches transcribe._DARK_BELOW).
_TRIM_INK_BELOW = 225
_TRIM_MARGIN_PX = 24
# No picture is drawn bigger than this many pixels (about 120 MB in memory);
# a larger page or region is drawn at a lower resolution instead.
MAX_PIXELS = 40_000_000

# A picture must cover at least this share of the page to be "the page's
# image". It guards a typed page carrying a small logo: keyed on any picture,
# the logo's DPI would set the whole page's. Several partial tiles also fail
# this test one by one, so a tiled page falls back to the cap.
MIN_DOMINANT_AREA_RATIO = 0.6

# A crop rectangle in page fractions: (x0, y0, x1, y1), each 0..1.
Clip = Tuple[float, float, float, float]


class BadClip(ValueError):
    """A region that is not four page fractions in order."""


class NoSuchPage(LookupError):
    """A page number outside the document."""


DRAW_SECONDS = 30.0        # an ordinary page takes well under a second, the busiest A0 plan seen about four
MAX_SLOW_PAGES = 5         # with this many such pages, the rest of the document is refused too
_SLOW_FOR = 600.0          # a page that ran out of time is refused at once for this long, whatever part is asked for
_slow_pages: dict[tuple, float] = {}
_slow_lock = threading.Lock()


def _page_work(function: Callable) -> Callable:
    """Run a function of (path, page number, ...) in a file worker. Raises `file_worker.NotRead` when it cannot
    answer. A page that ran out of time is remembered, so a hostile one cannot hold the workers again and again,
    and a document of nothing but such pages is given up after a few."""
    call = file_worker.in_worker(seconds=DRAW_SECONDS, refusals=(BadClip, NoSuchPage, ValueError))(function)

    @functools.wraps(function)
    def work(path: str, page_num: int, *args, **kwargs):
        if file_worker.IN_WORKER:
            return function(path, page_num, *args, **kwargs)
        path = os.path.abspath(path)
        try:
            key = (path, os.stat(path).st_mtime_ns, page_num)
        except OSError:
            key = (path, 0, page_num)
        with _slow_lock:
            for old in [k for k, until in _slow_pages.items() if until < time.monotonic()]:
                del _slow_pages[old]
            if key in _slow_pages or sum(k[:2] == key[:2] for k in _slow_pages) >= MAX_SLOW_PAGES:
                raise file_worker.TookTooLong()
        try:
            return call(path, page_num, *args, **kwargs)
        except file_worker.TookTooLong:
            with _slow_lock:
                _slow_pages[key] = time.monotonic() + _SLOW_FOR
            raise
    return work


def dominant_raster_dpi(page: "pymupdf.Page", *, min_area_ratio: float = MIN_DOMINANT_AREA_RATIO) -> Optional[float]:
    """The resolution of a picture covering most of `page`, or None when no
    single picture does (no picture, small ones, or partial tiles)."""
    page_area = abs(page.rect.width * page.rect.height)
    if page_area <= 0:
        return None
    best: Optional[float] = None
    for info in page.get_image_info():
        try:
            bbox = pymupdf.Rect(info["bbox"])
            px_w, px_h = int(info["width"]), int(info["height"])
        except (KeyError, TypeError, ValueError):
            continue
        if bbox.width <= 0 or bbox.height <= 0 or px_w <= 0 or px_h <= 0:
            continue
        if abs(bbox.width * bbox.height) / page_area < min_area_ratio:
            continue
        # Points to inches is /72. The coarser axis limits the detail.
        dpi = min(px_w / (bbox.width / 72.0), px_h / (bbox.height / 72.0))
        if best is None or dpi > best:
            best = dpi
    return best


def render_dpi(page: "pymupdf.Page", cap: int = DEFAULT_DPI) -> int:
    """The scan's own DPI, never above `cap`; the cap for any other page."""
    native = dominant_raster_dpi(page)
    if native is None:
        return cap
    return max(1, min(int(round(native)), cap))


def render_zoom(page: "pymupdf.Page", cap: int = DEFAULT_DPI, clip_rect: "Optional[pymupdf.Rect]" = None) -> float:
    """The scale to draw at: the page's DPI over 72, lowered when the picture
    would pass MAX_PIXELS. Decided before anything is drawn."""
    zoom = render_dpi(page, cap) / 72
    area = clip_rect if clip_rect is not None else page.rect
    pixels = abs(area.width * zoom) * abs(area.height * zoom)
    if pixels > MAX_PIXELS:
        zoom *= (MAX_PIXELS / pixels) ** 0.5
    return zoom


def validate_clip(clip: Optional[Clip]) -> Optional[Clip]:
    """The region as four floats, or BadClip."""
    if clip is None:
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in clip)
    except (TypeError, ValueError) as exc:
        raise BadClip(f"A region is four numbers (x0, y0, x1, y1), not {clip!r}.") from exc
    if not all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1)) or x0 >= x1 or y0 >= y1:
        raise BadClip(f"A region is four page fractions in order, not {(x0, y0, x1, y1)}.")
    return (x0, y0, x1, y1)


def upright_clip_to_page(clip: Clip, rotate: int) -> Clip:
    """A region given on the page turned `rotate` degrees clockwise, as
    fractions of the page as it is stored."""
    x0, y0, x1, y1 = clip
    if rotate == 90:     # upright (u, v) came from page (v, 1 - u)
        return (y0, 1 - x1, y1, 1 - x0)
    if rotate == 180:
        return (1 - x1, 1 - y1, 1 - x0, 1 - y0)
    if rotate == 270:    # upright (u, v) came from page (1 - v, u)
        return (1 - y1, x0, 1 - y0, x1)
    return clip


def _pixmap(path: str, page_num: int, *, cap: int = DEFAULT_DPI, clip: Optional[Clip] = None,
            rotate: int = 0) -> pymupdf.Pixmap:
    rect = validate_clip(clip)
    if rotate not in (0, 90, 180, 270):
        raise ValueError("A page turns by 0, 90, 180 or 270 degrees.")
    if rect is not None and rotate:
        rect = upright_clip_to_page(rect, rotate)
    doc = pymupdf.open(path)
    try:
        if page_num < 1 or page_num > len(doc):
            raise NoSuchPage(f"This document has no page {page_num}.")
        page = doc[page_num - 1]
        clip_rect = None
        if rect is not None:
            r = page.rect
            clip_rect = pymupdf.Rect(r.x0 + rect[0] * r.width, r.y0 + rect[1] * r.height,
                                     r.x0 + rect[2] * r.width, r.y0 + rect[3] * r.height)
        zoom = render_zoom(page, cap, clip_rect)
        matrix = pymupdf.Matrix(zoom, zoom)
        if rotate:
            matrix = matrix.prerotate(rotate)
        return page.get_pixmap(matrix=matrix, clip=clip_rect)
    finally:
        doc.close()


def trim_whitespace(pix: pymupdf.Pixmap, *, ink_below: int = _TRIM_INK_BELOW,
                    margin: int = _TRIM_MARGIN_PX) -> pymupdf.Pixmap:
    """Crop uniform white outer margins from a rendered page so printed text
    fills more of the model's vision budget. Returns `pix` unchanged if blank
    or already tight."""
    w, h = pix.width, pix.height
    if w < margin * 2 + 10 or h < margin * 2 + 10:
        return pix
    gray = pymupdf.Pixmap(pymupdf.csGRAY, pix) if pix.n != 1 else pix
    raw = memoryview(gray.samples)
    # Fast binary threshold: 1 for ink, 0 for paper.
    table = bytes(1 if v < ink_below else 0 for v in range(256))
    mask = bytes(raw).translate(table)
    if b"\x01" not in mask:
        return pix
    top = 0
    while top < h and b"\x01" not in mask[top * w:(top + 1) * w]:
        top += 1
    bottom = h - 1
    while bottom > top and b"\x01" not in mask[bottom * w:(bottom + 1) * w]:
        bottom -= 1
    # Scan columns within [top, bottom] in 2px steps for speed.
    left, right = w, -1
    for y in range(top, bottom + 1):
        row = mask[y * w:(y + 1) * w]
        first = row.find(b"\x01")
        if first != -1:
            if first < left:
                left = first
            last = row.rfind(b"\x01")
            if last > right:
                right = last
    if left > right:
        return pix
    x0 = max(0, left - margin)
    y0 = max(0, top - margin)
    x1 = min(w, right + 1 + margin)
    y1 = min(h, bottom + 1 + margin)
    if x0 == 0 and y0 == 0 and x1 == w and y1 == h:
        return pix
    # Rotated PyMuPDF pixmaps carry negative (pix.x, pix.y) origins; normalise to (0, 0) before cropping.
    pix.set_origin(0, 0)
    rect = pymupdf.IRect(x0, y0, x1, y1)
    crop = pymupdf.Pixmap(pix.colorspace, rect, pix.alpha)
    crop.copy(pix, rect)
    crop.set_origin(0, 0)
    return crop


@_page_work
def render_page_png(path: str, page_num: int, *, cap: int = DEFAULT_DPI, clip: Optional[Clip] = None,
                    rotate: int = 0) -> bytes:
    """One 1-based page as PNG bytes, optionally cropped to `clip` (page
    fractions) and turned `rotate` degrees clockwise (0, 90, 180, 270; the
    clip is then given on the turned page). A crop keeps the page's pixel
    density; it covers less of it. The picture never passes MAX_PIXELS.
    Pure: caching is `page_cache`'s job."""
    return _pixmap(path, page_num, cap=cap, clip=clip, rotate=rotate).tobytes("png")


@_page_work
def render_page_jpeg(path: str, page_num: int, *, cap: int = DEFAULT_DPI, clip: Optional[Clip] = None,
                     rotate: int = 0, trim: bool = False, quality: int = JPEG_QUALITY) -> bytes:
    """One 1-based page as JPEG bytes (~35% smaller than PNG over proxies,
    same vision token count). When `trim=True`, blank outer margins are cut off
    so small financial figures appear larger."""
    pix = _pixmap(path, page_num, cap=cap, clip=clip, rotate=rotate)
    if trim:
        pix = trim_whitespace(pix)
    if pix.alpha:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return pix.tobytes("jpeg", jpg_quality=quality)


_PRINT_DPI = 100
# The darkest pixels that make up this share of a page are taken as its ink; a few black specks are fewer.
_INK_SHARE = 0.005


@_page_work
def print_marks(path: str, page_num: int) -> int:
    """How much is printed on a page: the strokes met going along every line of pixels, at 100 DPI. It grows
    with the letters on the page (about 13 a letter in ordinary type), and rules and solid areas add little. What
    counts as print is judged against the page's own paper and ink, so a pale photocopy measures as a dark one."""
    doc = pymupdf.open(path)
    try:
        if not 1 <= page_num <= len(doc):
            raise NoSuchPage(f"This document has no page {page_num}.")
        page = doc[page_num - 1]
        zoom = min(_PRINT_DPI / 72, (MAX_PIXELS / max(1.0, abs(page.rect.width * page.rect.height))) ** 0.5)
        gray = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
        pixels = bytes(gray.samples)
        levels = Counter(pixels[::7])
        paper, left, ink = max(levels, key=levels.get), levels.total() * _INK_SHARE, 0
        for ink in sorted(levels):
            left -= levels[ink]
            if left <= 0:
                break
        cut = (paper + ink) / 2
        return pixels.translate(bytes(1 if v < cut else 0 for v in range(256))).count(b"\x00\x01")
    finally:
        doc.close()


@_page_work
def page_text_layer(path: str, page_num: int, *, max_chars: int = 8000) -> str:
    """The PDF page's native embedded text layer, if any (empty for pure scans)."""
    doc = pymupdf.open(path)
    try:
        if page_num < 1 or page_num > len(doc):
            raise NoSuchPage(f"This document has no page {page_num}.")
        return _extract_text(doc[page_num - 1], max_chars=max_chars)
    finally:
        doc.close()


def _extract_text(page: "pymupdf.Page", *, max_chars: int = 8000) -> str:
    text = visible_text(page).strip()
    if len(text) > max_chars:
        return text[:max_chars] + "\n[text layer truncated]"
    return text


@_page_work
def render_page_for_reading(
    path: str, page_num: int, *, cap: int = DEFAULT_DPI, quality: int = JPEG_QUALITY, max_chars: int = 8000
) -> tuple[bool, bytes, str]:
    """Open the PDF once to detect blank pages, trim margins, encode JPEG, and extract text.
    Returns `(is_blank, jpeg_bytes, text_layer)`."""
    doc = pymupdf.open(path)
    try:
        if page_num < 1 or page_num > len(doc):
            raise NoSuchPage(f"This document has no page {page_num}.")
        page = doc[page_num - 1]
        zoom = render_zoom(page, cap, None)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        gray = pymupdf.Pixmap(pymupdf.csGRAY, pix) if pix.n != 1 else pix
        table = bytes(1 if v < _TRIM_INK_BELOW else 0 for v in range(256))
        if b"\x01" not in bytes(memoryview(gray.samples)).translate(table):
            return True, b"", ""
        trimmed = trim_whitespace(pix)
        if trimmed.alpha:
            trimmed = pymupdf.Pixmap(pymupdf.csRGB, trimmed)
        jpg = trimmed.tobytes("jpeg", jpg_quality=quality)
        return False, jpg, _extract_text(page, max_chars=max_chars)
    finally:
        doc.close()
