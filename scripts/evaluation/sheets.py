"""The Excel sheets a person reads and answers. One plain look for all of them."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Iterable, Sequence

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from app.utils.atomic_io import write_bytes_atomic
from evaluation.cases import Problem

WIDEST = 70


def add_sheet(book: Workbook, name: str, head: Sequence[str], rows: Iterable[Sequence[Any]]) -> Worksheet:
    sheet = book.create_sheet(name)
    sheet.append(list(head))
    widths = [len(h) for h in head]
    for row in rows:
        sheet.append([ILLEGAL_CHARACTERS_RE.sub(" ", v) if isinstance(v, str) else v for v in row])
        widths = [max(w, len(str(v)) if v is not None else 0) for w, v in zip(widths, row)]
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for i, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = min(width + 2, WIDEST)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if cell.data_type == "f":   # text from a report that starts with "=" stays text
                cell.data_type = "s"
    sheet.freeze_panes = "A2"
    return sheet


def choice(sheet: Worksheet, column: int, rows: int, answers: Sequence[str]) -> None:
    """A dropdown in one column. Excel splits its answers at every comma, so none may hold one."""
    if any("," in a for a in answers):
        raise ValueError("An answer in a dropdown cannot hold a comma.")
    if rows:
        rule = DataValidation(type="list", formula1='"' + ",".join(answers) + '"', allow_blank=True)
        sheet.add_data_validation(rule)
        letter = get_column_letter(column)
        rule.add(f"{letter}2:{letter}{rows + 1}")


def save_book(book: Workbook, path: Path) -> None:
    if "Sheet" in book.sheetnames and len(book.sheetnames) > 1:
        del book["Sheet"]
    out = io.BytesIO()
    book.save(out)
    try:
        write_bytes_atomic(path, out.getvalue())
    except PermissionError as exc:
        raise Problem(f"Close {path.name} in Excel, then run this again.") from exc


def rows_of(book: Workbook, name: str, width: int) -> list[tuple]:
    """A sheet's filled rows below its heading, each `width` long."""
    if name not in book.sheetnames:
        raise Problem(f"The sheet {name} is missing.")
    out = []
    for row in book[name].iter_rows(min_row=2, max_col=width, values_only=True):
        row = (*row, *([None] * (width - len(row))))
        if any(v is not None and str(v).strip() for v in row):
            out.append(row)
    return out
