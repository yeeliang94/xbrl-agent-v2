"""The page reader gets only the words a person can see on the page."""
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


HIDING = {
    "white on white": lambda p: p.insert_text((60, 300), "HIDDEN 900", fontsize=12, color=WHITE),
    "nearly white": lambda p: p.insert_text((60, 300), "HIDDEN 900", fontsize=12, color=(0.97, 0.97, 0.97)),
    "white over print": lambda p: p.insert_text((60, 100), "HIDDEN 900", fontsize=12, color=WHITE),
    "invisible over print": lambda p: p.insert_text((60, 100), "HIDDEN 900", fontsize=12, render_mode=3),
    "transparent over print": lambda p: p.insert_text((60, 100), "HIDDEN 900", fontsize=12, fill_opacity=0),
    "under a white box": covered,
    "tiny": lambda p: p.insert_text((60, 300), "HIDDEN 900", fontsize=1),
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
