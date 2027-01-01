"""Turn an uploaded file into what a run starts from.

A PDF is checked and kept as it is. A Word or Excel file is opened by the
server, which lays out a reading copy (`reading_copy.py`) and keeps the
file's own words and numbers beside it. Either way the result has PDF pages,
so everything after the upload works the same. All of it runs in a worker
process with a deadline: this is where a stranger's file is first opened.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from app.documents import pdf_check
from app.documents.reading_copy import Line
from app.documents.source_file import PDF, WORD, Refused, kind_of, locked
from app.utils import file_worker

PDF_SECONDS = 30           # 500 typed pages take under two
OFFICE_SECONDS = 150       # a workbook of 190,000 cells, 400 pages of reading copy, takes about 70


@dataclass
class Prepared:
    kind: str                                  # pdf, word or excel
    filename: str
    data: bytes                                # the file as uploaded
    pdf: bytes                                 # the PDF the run reads: the upload itself, or its reading copy
    pages: list[pdf_check.PageFacts]
    lines: list[Line] = field(default_factory=list)
    sheets: Optional[list[dict]] = None        # Excel only
    pictures_not_drawn: int = 0                # Word only: Excel counts them by sheet


def prepare(filename: str, data: bytes, brought_in: Sequence[str] = ()) -> Prepared:
    """The upload ready to become a run, or `Refused` with one plain sentence."""
    try:
        kind, pdf, pages, lines, sheets, not_drawn = file_worker.run(
            _prepare, filename, data, tuple(brought_in), refusals=(Refused,), slow=True,
            seconds=PDF_SECONDS if b"%PDF-" in data[:1024] else OFFICE_SECONDS)
    except file_worker.NotRead as exc:
        raise Refused(str(exc)) from exc
    return Prepared(kind, filename, data, data if pdf is None else pdf, [pdf_check.PageFacts(**p) for p in pages],
                    [Line(**line) for line in lines], sheets, not_drawn)


def _prepare(filename: str, data: bytes, brought_in: Sequence[str]) -> tuple:
    """`Prepared` as plain values, for the way back from the worker; the PDF is None when it is the upload."""
    kind = kind_of(filename, data)
    if kind == PDF:
        try:
            return PDF, None, [vars(p) for p in pdf_check.inspect_pdf(data)], [], None, 0
        except pdf_check.PdfLocked as exc:
            raise locked(filename) from exc
        except pdf_check.NotAPdf as exc:
            raise Refused(str(exc)) from exc
    sheets = None
    if kind == WORD:
        from app.documents.word_copy import word_copy

        copy = word_copy(filename, data)
    else:
        from app.documents.workbook_copy import workbook_copy

        copy, sheets = workbook_copy(filename, data, brought_in)
    if copy.page_count > pdf_check.MAX_PAGES:
        raise Refused(f"{filename} makes more than {pdf_check.MAX_PAGES} pages, so upload the financial "
                      "statements on their own.")
    return (kind, copy.pdf, [vars(p) for p in pdf_check.inspect_pdf(copy.pdf)], [vars(line) for line in copy.lines],
            sheets, copy.pictures_not_drawn)
