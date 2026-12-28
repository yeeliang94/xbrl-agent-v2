"""Where the app and the workbook disagree, a person decides once, without knowing which answer is whose.

`write` makes a sheet of the open disagreements of one round; `read` keeps the
answers in each case's settled.json, so every later round uses them. A wrong
answer already judged is not asked again, and a newer answer replaces an older
one. The sheet also holds a few answers that agree, picked at random: a No
there means both are wrong. Exam cases are left out: to settle one is to read
its misses.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook, load_workbook

from evaluation import cases, rounds
from evaluation.cases import Problem
from evaluation.figures import where as where_of
from evaluation.sheets import add_sheet, choice, rows_of, save_book

SHEET = "settle.xlsx"
KEY = "settle-key.json"
ROUND = "settle-round.json"     # the round the sheet was written for, and the sheet's own hash once it is read
PICKS = ("A", "B", "Both", "Neither")
YES, NO = "Yes", "No"
SPOT_CHECKS = 10
YEARS = {"CY": "This year", "PY": "Last year"}
PICK_HEAD = ("Item", "Case", "Where", "Year", "Page", "Answer A", "Answer B", "Your answer", "Right amount, if neither")
PASSAGE_HEAD = ("Item", "Case", "Note", "Page", "Words", "Should the note hold these words?")
SPOT_HEAD = ("Item", "Case", "Where", "Year", "Answer", "Is it right?", "Right amount, if not")


def _id(*parts: Any) -> str:
    """An item's name, from the exact cells or fields it is about. Their labels are not enough: one label can stand in
    several columns."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def _amount(value: Optional[float]) -> str:
    return "blank" if value is None else f"{value:,.2f}".removesuffix(".00")


def _figure_items(filing: dict, settled: list[dict]) -> list[dict]:
    """One item per disagreement; an amount filed in the wrong field is one item over both fields."""
    rows = {r["key"]: r for r in filing["figures"]["rows"]}
    done = {key_text: item for item in settled for key_text in item["cells"]}
    whole = {name for name, s in filing["figures"]["statements"].items() if s["app_filled"] == 0}
    out, taken = [], set()
    for text, r in rows.items():
        # A statement the app missed whole, or filed in another layout, is no disagreement about an amount.
        if text in taken or r["statement"] in whole or r["kind"] == "wrong_layout":
            continue
        group = [r, *([rows[r["pair"]]] if r.get("pair") in rows else [])]
        taken |= {g["key"] for g in group}
        app = {g["key"]: g["app"] for g in group}
        if any(app == wrong for text in app for wrong in done.get(text, {}).get("rejected", ())):
            continue
        out.append({"cells": sorted(app), "app": app, "workbook": {g["key"]: g["workbook"] for g in group},
                    "where": " / ".join(where_of(g) for g in group), "year": r["year"], "group": group,
                    # The page is the app's. Beside a blank answer it would tell whose the blank is.
                    "page": r["page"] if len(group) == 1 and r["app"] is not None and r["workbook"] is not None else None})
    return out


def _said(group: list[dict], side: str) -> str:
    if len(group) == 1:
        return _amount(group[0][side])
    return "; ".join(f"{g['field']}: {_amount(g[side])}" for g in group)


def _note_items(filing: dict, settled: dict, names: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """(fields to pick between, passages to judge)."""
    picks, passages = [], []
    for n in filing["notes"]["rows"]:
        if not n["checks"]["found"]:
            continue
        said = settled.get(n["number"], {})
        if n["fields"] and n["expected"] and n["checks"]["placed"] is False \
                and n["fields"] not in said.get("wrong_fields", []):
            words = [" + ".join(names.get(f, f) for f in fields) for fields in (n["fields"], n["expected"][0])]
            picks.append({"note": n["number"], "app": n["fields"], "workbook": n["expected"][0], "words": words, "page": n["page"]})
        for p in (*n["missing"], *n["added"]):
            if p["why"] != "repeated" and p["id"] not in (*said.get("belongs", ()), *said.get("does_not_belong", ())):
                passages.append({"note": n["number"], **p})
    return picks, passages


def write(data: Path, label: str, field_names: dict[str, str]) -> tuple[Path, int]:
    """The sheet of one round's open disagreements. (path, how many)."""
    out = rounds.folder_of(data, label)
    _nothing_unread(data)
    scored = cases.read_json(out / "scores.json")
    if scored is None:
        raise Problem(f"Score the round {label} first.")
    key: dict[str, dict] = {}
    pick_rows, passage_rows, spots = [], [], {}
    for filing in cases.readable(scored["filings"]):
        if not filing["finished"]:
            continue
        case_id = filing["case"]
        settled = rounds.settled_of(data, cases.load(data, case_id))
        found = [("figure", i, (i["where"], YEARS[i["year"]], i["page"]), [_said(i["group"], s) for s in ("app", "workbook")])
                 for i in _figure_items(filing, settled["figures"])]
        picks, passages = _note_items(filing, settled["notes"], field_names)
        found += [("field", p, (f"Note {p['note']}: which field holds it?", None, p["page"]), p["words"]) for p in picks]
        for kind, item, (where, year, page), said in found:
            name = _id(kind, case_id, item.get("note"), item["app"], item["workbook"])
            if name in key:
                continue
            app_first = random.Random(name).random() < 0.5
            key[name] = {"kind": kind, "case": case_id, "app_is": "A" if app_first else "B",
                         **{k: item[k] for k in ("app", "workbook", "note", "cells") if k in item}}
            pick_rows.append((name, case_id, where, year, page, *(said if app_first else said[::-1]), None, None))
        for p in passages:
            name = _id("passage", case_id, p["note"], p["id"])
            if name not in key:
                key[name] = {"kind": "passage", "case": case_id, "note": p["note"], "passage": p["id"]}
                passage_rows.append((name, case_id, p["note"], p["page"], p["text"], None))
        spots.update({_id("spot", case_id, s["key"]): (case_id, s) for s in filing["figures"]["agreeing"]})
    picker = random.Random(label)
    spot_rows = []
    for name, (case_id, s) in picker.sample(sorted(spots.items(), key=lambda one: one[0]), min(SPOT_CHECKS, len(spots))):
        key[name] = {"kind": "spot", "case": case_id, "cells": [s["key"]], "app": {s["key"]: s["value"]}}
        spot_rows.append((name, case_id, where_of(s), YEARS[s["year"]], _amount(s["value"]), None, None))
    book = Workbook()
    choice(add_sheet(book, "Pick", PICK_HEAD, pick_rows), 8, len(pick_rows), PICKS)
    choice(add_sheet(book, "Words", PASSAGE_HEAD, passage_rows), 6, len(passage_rows), (YES, NO))
    choice(add_sheet(book, "Spot checks", SPOT_HEAD, spot_rows), 6, len(spot_rows), (YES, NO))
    save_book(book, data / SHEET)
    cases.write_json(out / KEY, key)
    cases.write_json(data / ROUND, {"label": label})
    return data / SHEET, len(pick_rows) + len(passage_rows)


def _nothing_unread(data: Path) -> None:
    """A new sheet must not wipe answers someone typed and has not run `settled` for."""
    path, made_for = data / SHEET, cases.read_json(data / ROUND)
    if made_for is None or not path.exists() or made_for.get("read") == cases.sha256(path):
        return
    if any(answer for _, answer, _ in _answers(path)):
        raise Problem(f"{SHEET} has answers that were not taken yet. Run settled first, or empty them.")


def _answers(path: Path) -> list[tuple[str, str, Any]]:
    """(item, answer, the amount typed beside it) of every row."""
    book = load_workbook(path, read_only=True, data_only=True)
    rows = [(r[0], r[7], r[8]) for r in rows_of(book, "Pick", len(PICK_HEAD))]
    rows += [(r[0], r[5], None) for r in rows_of(book, "Words", len(PASSAGE_HEAD))]
    rows += [(r[0], r[5], r[6]) for r in rows_of(book, "Spot checks", len(SPOT_HEAD))]
    book.close()
    return [(str(item), str(answer or "").strip(), typed) for item, answer, typed in rows]


def _judge(good: list, bad: list, yes: list, no: list) -> tuple[list, list]:
    """What is known to be right and wrong once this answer is in. The newest answer wins over an older one."""
    return [*yes, *(g for g in good if g not in yes and g not in no)], [*(b for b in bad if b not in yes and b not in no), *no]


def _sides(item: dict, answer: str) -> tuple[list, list]:
    """(right, wrong) among the item's two answers."""
    app, workbook = item["app"], item["workbook"]
    return {"app": ([app], [workbook]), "workbook": ([workbook], [app]), "Both": ([workbook, app], []),
            "Neither": ([], [app, workbook])}[answer]


def _settle_figure(settled: list[dict], item: dict, yes: list, no: list, typed: Any) -> list[dict]:
    """The case's settled figures with this answer in place. With no right amount known, the cells are left out of
    the score."""
    cells, typed_in = item["cells"], []
    if not yes and typed is not None and str(typed).strip():
        try:
            value = float(str(typed).replace(",", ""))
        except ValueError:
            value = math.nan
        if not math.isfinite(value):
            raise Problem("The right amount must be a number.")
        if len(cells) > 1:
            raise Problem("Leave the right amount empty when an item covers two fields.")
        yes = typed_in = [{cells[0]: value}]
    before = next((s for s in settled if s["cells"] == cells), {"accepted": [], "rejected": []})
    # An amount typed for an earlier "Neither" stood in for both answers, so it goes when a newer answer comes.
    good = [g for g in before["accepted"] if g not in before.get("typed", ())]
    accepted, rejected = _judge(good, before["rejected"], yes, no)
    return [*(kept for s in settled if (kept := _without(s, cells))),
            {"cells": cells, "accepted": accepted, "rejected": rejected, "typed": typed_in}]


def _without(settled: dict, cells: list[str]) -> Optional[dict]:
    """An earlier answer about other cells too, less the cells now answered again."""
    left = [c for c in settled["cells"] if c not in cells]
    if not left:
        return None
    if left == settled["cells"]:
        return settled
    return {"cells": left, **{side: [{c: v for c, v in one.items() if c in left} for one in settled[side]]
                              for side in ("accepted", "rejected")}, "typed": []}


def read(data: Path) -> tuple[int, int, list[str]]:
    """Keep the answers typed in the sheet: (answers kept, spot checks answered No, what is wrong)."""
    path, made_for = data / SHEET, cases.read_json(data / ROUND)
    if made_for is None or not path.exists():
        raise Problem("There is no sheet to read yet. Write one with settle first.")
    key = cases.read_json(rounds.folder_of(data, made_for["label"]) / KEY)
    kept, bad_spots, wrong = 0, 0, []
    for name, answer, typed in _answers(path):
        item = key.get(name)
        if not answer:
            continue
        allowed = PICKS if item and item["kind"] in ("figure", "field") else (YES, NO)
        if item is None or answer not in allowed:
            wrong.append(f"{name}: the answer is not one of the choices.")
            continue
        case = cases.load(data, item["case"])
        settled = rounds.settled_of(data, case)
        if item["kind"] == "spot" and answer == YES and not any(s["cells"] == item["cells"] for s in settled["figures"]):
            continue   # both were right, and nobody said otherwise before
        said = settled["notes"].setdefault(item["note"], {}) if "note" in item else {}
        try:
            if item["kind"] == "spot":
                yes, no = ([item["app"]], []) if answer == YES else ([], [item["app"]])
                settled["figures"] = _settle_figure(settled["figures"], item, yes, no, typed)
                bad_spots += answer == NO
            elif item["kind"] == "passage":
                yes, no = ([item["passage"]], []) if answer == YES else ([], [item["passage"]])
                said["belongs"], said["does_not_belong"] = _judge(said.get("belongs", []), said.get("does_not_belong", []), yes, no)
            else:
                yes, no = _sides(item, answer if answer in ("Both", "Neither") else "app" if answer == item["app_is"] else "workbook")
                if item["kind"] == "figure":
                    settled["figures"] = _settle_figure(settled["figures"], item, yes, no, typed)
                else:
                    said["fields"], said["wrong_fields"] = _judge(said.get("fields", []), said.get("wrong_fields", []), yes, no)
        except Problem as exc:
            wrong.append(f"{name}: {exc}")
            continue
        cases.write_json(cases.folder_of(data, case.id) / "settled.json", settled)
        kept += 1
    if not wrong:
        cases.write_json(data / ROUND, {**made_for, "read": cases.sha256(path)})
    return kept, bad_spots, wrong
