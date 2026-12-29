"""The page reader gets every word a person can see on the page, and only those."""
from __future__ import annotations

import pymupdf
import pytest

from app.documents import pdf_viewer
from app.reading import transcribe

HEADER, PRINTED = "Header 2025", "Trade payables 300"
WHITE = (1, 1, 1)


def typed_page():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect((50, 40, 500, 70), fill=(0, 0, 0.4), color=None)
    page.insert_text((60, 60), HEADER, fontsize=12, color=WHITE)      # white on a dark header: genuine
    page.insert_text((60, 100), PRINTED, fontsize=12)
    return doc, page


def scanned_page(strips: int = 1):
    """The typed page as a scanner saves it: pictures only, in one piece or several."""
    source, printed = typed_page()
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for i in range(strips):
        part = pymupdf.Rect(0, 842 / strips * i, 595, 842 / strips * (i + 1))
        page.insert_image(part, pixmap=printed.get_pixmap(dpi=150, clip=part))
    return doc, page


def text_of(doc, tmp_path) -> str:
    path = tmp_path / "page.pdf"
    doc.save(path)
    blank, _, text = pdf_viewer.render_page_for_reading(str(path), 1)
    assert not blank
    return text


def covered(page):
    page.insert_text((60, 300), "HIDDEN 900", fontsize=12)
    page.draw_rect((50, 280, 400, 310), fill=WHITE, color=None)


def coloured(page, colour, paper):
    page.draw_rect((50, 280, 400, 310), fill=[v / 255 for v in paper], color=None)
    page.insert_text((60, 300), "SHOWN - 900", fontsize=6, color=[v / 255 for v in colour])


def under_a_picture(page, alpha: int):
    """Transparent words on blank paper, and a white picture over the whole page, opaque or see-through."""
    page.insert_text((60, 300), "HIDDEN 900", fontsize=12, render_mode=3)
    pixels = pymupdf.Pixmap(pymupdf.csRGB, 8, 8, bytes([255, 255, 255, alpha]) * 64, True)
    page.insert_image(page.rect, pixmap=pixels, keep_proportion=False, overlay=False)


def beside_a_scan(page):
    """Pictures fill most of the page, and the words lie over print that is not in one."""
    page.insert_image((0, 150, 595, 842), pixmap=scanned_page()[1].get_pixmap(dpi=50, clip=(0, 150, 595, 842)),
                      keep_proportion=False)
    page.insert_text((60, 100), "HIDDEN 900", fontsize=12, render_mode=3)


def own_font(page, scale: float):
    """A font of the document's own whose stated size is a fraction of the height its letters are drawn at."""
    doc = page.parent
    glyph, font, content = (doc.get_new_xref() for _ in range(3))
    for xref in (glyph, content):
        doc.update_object(xref, "<<>>")
    doc.update_stream(glyph, b"24 0 0 0 20 28 d1 0 0 4 28 re 16 0 4 28 re f")
    doc.update_object(font, "<</Type/Font/Subtype/Type3/FontMatrix[1 0 0 1 0 0]/FontBBox[0 0 40 40]"
                      f"/FirstChar 65/LastChar 65/Widths[24]/CharProcs<</A {glyph} 0 R>>"
                      "/Encoding<</Type/Encoding/Differences[65/A]>>/Resources<<>>>>")
    doc.update_stream(content, f"BT /T3 {scale} Tf 1 0 0 1 60 542 Tm (AAAA) Tj ET".encode())
    doc.xref_set_key(page.xref, "Resources", f"<</Font<</T3 {font} 0 R>>>>")
    doc.xref_set_key(page.xref, "Contents", f"{content} 0 R")


HIDING = {
    "white on white": lambda p: p.insert_text((60, 300), "HIDDEN 900", fontsize=12, color=WHITE),
    "nearly white": lambda p: p.insert_text((60, 300), "HIDDEN 900", fontsize=12, color=(0.97, 0.97, 0.97)),
    "white over print": lambda p: p.insert_text((60, 100), "HIDDEN 900", fontsize=12, color=WHITE),
    "invisible over print": lambda p: p.insert_text((60, 100), "HIDDEN 900", fontsize=12, render_mode=3),
    "transparent over print": lambda p: p.insert_text((60, 100), "HIDDEN 900", fontsize=12, fill_opacity=0),
    "under a white box": covered,
    "tiny": lambda p: p.insert_text((60, 300), "HIDDEN 900", fontsize=1),
    "over blank paper under a white picture": lambda p: under_a_picture(p, 255),
    "over blank paper under a clear picture": lambda p: under_a_picture(p, 0),
    "over print beside a scan": beside_a_scan,
}


@pytest.mark.parametrize("hide", HIDING.values(), ids=HIDING.keys())
@pytest.mark.parametrize("turned", (0, 90))
def test_words_nobody_can_see_are_left_out(tmp_path, hide, turned):
    doc, page = typed_page()
    hide(page)
    page.set_rotation(turned)
    assert text_of(doc, tmp_path).split("\n") == [HEADER, PRINTED]


@pytest.mark.parametrize("strips", (1, 4))
def test_a_searchable_scan_keeps_its_words_but_not_words_over_blank_paper(tmp_path, strips):
    doc, page = scanned_page(strips)
    for at, words in ((60, HEADER), (100, PRINTED), (400, "HIDDEN 900")):
        page.insert_text((60, at), words, fontsize=12, render_mode=3)
    assert text_of(doc, tmp_path).split("\n") == [HEADER, PRINTED]


@pytest.mark.parametrize("turned", (0, 90))
def test_a_scan_filling_part_of_a_page_keeps_its_words(tmp_path, turned):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    top = pymupdf.Rect(0, 0, 595, 300)
    page.insert_image(top, pixmap=scanned_page()[1].get_pixmap(dpi=150, clip=top))
    for at, words in ((60, HEADER), (100, PRINTED), (200, "HIDDEN 900"), (400, "HIDDEN 900")):
        page.insert_text((60, at), words, fontsize=12, render_mode=3)
    page.insert_text((60, 500), "Typed below", fontsize=12)
    page.set_rotation(turned)
    assert text_of(doc, tmp_path).split("\n") == [HEADER, PRINTED, "Typed below"]


@pytest.mark.parametrize("colour, paper", [
    ((255, 192, 0), (191, 191, 191)), ((237, 125, 49), (112, 173, 71)), ((255, 0, 0), (128, 128, 128)),
    ((235, 235, 235), (255, 255, 255)),
], ids=("gold on grey", "orange on green", "red on grey", "pale grey on white"))
def test_a_coloured_word_is_kept_when_a_person_can_tell_it_from_its_paper(tmp_path, colour, paper):
    doc, page = typed_page()
    coloured(page, colour, paper)
    assert text_of(doc, tmp_path).split("\n") == [HEADER, PRINTED, "SHOWN - 900"]


@pytest.mark.parametrize("turned", (0, 90))
@pytest.mark.parametrize("scale, text", ((0.24, "AAAA"), (0.024, "")))
def test_a_word_is_measured_as_it_is_drawn_not_by_the_size_its_font_states(tmp_path, scale, text, turned):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    own_font(page, scale)
    page.set_rotation(turned)
    assert text_of(doc, tmp_path) == text


def test_a_page_with_nothing_hidden_keeps_its_text_exactly(tmp_path):
    doc, page = typed_page()
    page.insert_text((60, 200), "(1,234)  -   3.5%  .", fontsize=8)
    page.insert_text((60, 230), "Restated", fontsize=5, color=(0.5, 0.5, 0.5))
    expected = page.get_text("text").strip()
    assert text_of(doc, tmp_path) == expected


def test_a_page_padded_with_more_letters_than_fit_is_read_from_its_picture_alone(tmp_path):
    doc, page = typed_page()
    for row in range(200):
        page.insert_text((0, 200 + row), "pad " * 60, fontsize=3)
    assert text_of(doc, tmp_path) == ""


def test_only_a_page_with_text_is_read_again_when_the_use_of_its_text_changes(monkeypatch):
    scan, typed = (transcribe.reading_key("m", b"jpg", text) for text in ("", "words"))
    monkeypatch.setattr(transcribe, "_WITH_TEXT_LAYER", "Used another way: {text}")
    assert transcribe.reading_key("m", b"jpg", "") == scan
    assert transcribe.reading_key("m", b"jpg", "words") != typed
