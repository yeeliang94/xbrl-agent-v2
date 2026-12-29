"""A made-up filing for the evaluation kit's tests: a typed PDF, the mTool workbook a person filled from it, and
a run that filed it. The company, amounts and notes are invented."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pymupdf

from app import db
from app.catalog import lookup
from app.catalog.note_fields import run_note_fields
from app.figures import store
from app.filing.notes import text_block_cell
from app.workbook import mtool_layout, offline_fill
from app.workbook.xlsx_cells import read_workbook
from tests.conftest import make_run
from tests.mtool_fill_helpers import AGENT, TEMPLATES

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from evaluation import reference  # noqa: E402
from evaluation.cases import Note  # noqa: E402

TEMPLATE = TEMPLATES / "mTool_MFRS_Company_SOFP-CuNonCu_SOPL-Function_SOCI-NetOfTax_SOCF-Indirect_SOCIE_RM.xlsx"
LAYOUTS = (("SOFP", "CuNonCu"), ("SOPL", "Function"), ("SOCI", "NetOfTax"), ("SOCF", "Indirect"), ("SOCIE", "Default"))

# Each note: number, title, the field it belongs in, and its body: a string is a paragraph, a list a table.
RISK = ("The Company does not expect any losses from its trade receivables, because most of them were settled within "
        "30 days of the year end.")
NOTES = [
    ("1", "General information", "General information", [
        "The Company is a private limited liability company, incorporated and domiciled in Malaysia. Its principal "
        "activity is the sale of garden furniture."]),
    ("2", "Trade receivables", "Trade and other receivables", [
        RISK, [["", "2026", "2025"], ["", "RM", "RM"], ["Trade receivables", "482,310", "455,720"],
               ["Less: Allowance for impairment losses", "(12,310)", "-"], ["Net trade receivables", "470,000", "455,720"]]]),
    ("3", "Inventories", "Inventories", [
        "Inventories are stated at the lower of cost and net realisable value.",
        [["", "2026", "2025"], ["", "RM", "RM"], ["Finished goods", "210,400", "198,250"]]]),
    ("4", "Capital commitments", "Commitments", [
        "The Company had no capital commitments at the end of the current or the previous financial year."]),
]


def listed() -> list[Note]:
    return [Note(number, title, 2 + i // 2, 2 + i // 2) for i, (number, title, _, _) in enumerate(NOTES)]


def _write(page, y: float, text: str, x: float = 60) -> float:
    left = page.insert_textbox(pymupdf.Rect(x, y, 535, 830), text, fontsize=10)
    return 830 - left + 6


def make_pdf(path: Path, company: str, year_end: str, amounts: list[float], notes=NOTES) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = _write(page, 60, f"{company}\nStatement of financial position as at {year_end}")
    for i, value in enumerate(amounts):
        page.insert_text((60, y + i * 13), f"Line {i + 1}", fontsize=9)
        page.insert_text((420, y + i * 13), f"{value:,.2f}".removesuffix(".00"), fontsize=9)
    for n, (number, title, _, body) in enumerate(notes):
        if n % 2 == 0:
            page = doc.new_page(width=595, height=842)
            y = _write(page, 60, f"{company}\nNotes to the financial statements")
        y = _write(page, y + 8, f"{number}. {title}")
        for part in body:
            if isinstance(part, str):
                y = _write(page, y, part)
                continue
            for row in part:
                for x, cell in zip((60, 380, 470), row):
                    page.insert_text((x, y + 10), cell, fontsize=10)
                y += 15
    path.write_bytes(doc.tobytes())
    doc.close()


def blank(conn) -> reference.Reference:
    return reference.read(conn, TEMPLATE)


def chosen_cells(conn, count: int = 24) -> dict:
    """{key: (amount, cell)}: some lines of each statement, both years, every amount different."""
    from app.catalog.fields import run_fields
    ref = blank(conn)
    fields = run_fields(conn, ref.family)
    by_statement: dict[str, list] = {}
    for key, cell in sorted(ref.figures.cells.items()):
        info = fields[key[0]]
        if not info.is_total and not cell.is_formula and not key[3] and lookup.concept(conn, key[0]).writable \
                and info.statement in ref.layouts and key[1] == "CY" and (key[0], "PY", *key[2:]) in ref.figures.cells:
            by_statement.setdefault(info.statement, []).append(key)
    out, amount = {}, 1000.0
    for keys in by_statement.values():
        for key in keys[:count // len(by_statement)]:
            for period in ("CY", "PY"):
                amount += 1371
                both = (key[0], period, *key[2:])
                out[both] = (amount, ref.figures.cells[both].workbook_cell)
    return out


def _html(title: str, number: str, body: list) -> str:
    out = [f"<p>{number}. {title}</p>"]
    for part in body:
        if isinstance(part, str):
            out.append(f"<p>{part}</p>")
        else:
            out.append("<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in part) + "</table>")
    return offline_fill.wrap_footnote_html("".join(out))


def field_id(conn, run_id: int, label: str) -> str:
    found = [f for f in run_note_fields(conn, run_id) if label.lower() in f.label.lower() and not f.heading
             and f.template in ("LIST_OF_NOTES", "CORP_INFO")]
    assert found, label
    return found[0].field_id


def make_workbook(conn, path: Path, cells: dict, notes=NOTES, note_fields: dict | None = None) -> None:
    """The template filled as a person would: `cells` {key: (amount, "Sheet!E5")} and each note in its field."""
    step = path.with_suffix(".step.xlsx")
    writes = [{"sheet": c.rsplit("!", 1)[0], "cell": c.rsplit("!", 1)[1], "value": v} for v, c in cells.values()]
    report = offline_fill.fill_workbook(str(TEMPLATE), {"writes": writes}, str(step))
    assert len(report["written"]) == len(writes), report["errors"][:2]
    _, sheets = read_workbook(str(TEMPLATE))
    places = mtool_layout.index_taxonomy(sheets)
    ref, items = blank(conn), []
    for number, title, label, body in notes:
        info = next(f for f in ref.note_fields.values() if label.lower() in f.label.lower() and not f.heading
                    and f.template in ("LIST_OF_NOTES", "CORP_INFO"))
        sheet, cell, problem = text_block_cell(info, sheets, places)
        assert sheet, (label, problem)
        items.append({"sheet": sheet, "cell": cell, "html": _html(title, number, body)})
    report = offline_fill.fill_footnotes(str(step), {"footnotes": items}, str(path))
    assert report["status"] == "ok", report
    step.unlink()


def _blocks(number: str, title: str, body: list) -> str:
    source = {"page": 2, "block": 0}
    out = [{"kind": "heading", "id": "h", "level": 1, "source": source, "text": f"{number}. {title}"}]
    for i, part in enumerate(body):
        if isinstance(part, str):
            out.append({"kind": "paragraph", "id": f"b{i}", "source": source, "text": part})
        else:
            out.append({"kind": "table", "id": f"b{i}", "source": source, "columns": [{}] * len(part[0]),
                        "rows": [{"cells": [{"text": c} for c in row]} for row in part]})
    return json.dumps({"blocks": out})


def make_filed_run(cells: dict, notes=NOTES) -> int:
    """A run that filed these figures and notes."""
    run_id = make_run(LAYOUTS)
    with db.connect() as conn:
        writes = [store.FigureWrite(k[0], k[1], k[2], v, [store.Line("Line", 1, v)]) for k, (v, _) in cells.items()]
        refused = [r["refused"] for r in store.save_figures(conn, run_id, writes, AGENT) if not r["ok"]]
        assert not refused, refused[:2]
        for number, title, label, body in notes:
            add_note(conn, run_id, number, title, label, body)
    return run_id


def add_note(conn, run_id: int, number: str, title: str, label: str | None, body: list) -> None:
    field = field_id(conn, run_id, label) if label else None
    conn.execute("INSERT INTO notes(run_id, note_number, title, node_uuid, blocks_json, created_at, updated_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (run_id, number, title, field, _blocks(number, title, body), db.now(), db.now()))
