"""What a round says, in three forms.

- summary.md: totals only. No name, amount, title or document text, so it is
  the one page that may leave the restricted folder if the firm agrees.
- detail.xlsx: every miss of the practice cases, with amounts and wording.
- `misses`: the practice misses as case numbers, field names and kinds, for
  the terminal, where Copilot may read them.

Exam cases appear in totals only. Reading their misses would turn them into
practice.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from statistics import mean, median
from typing import Iterable, Optional

from openpyxl import Workbook

from app.catalog.fields import STATEMENT_ORDER
from app.utils.atomic_io import write_text_atomic
from evaluation.cases import EXAM, PRACTICE, readable
from evaluation.notes import CHECKS
from evaluation.sheets import add_sheet, save_book

REASONS = {"It never started.": "never started", "It is not confirmed yet.": "not confirmed"}
KIND_WORDS = {"missing": "Missing", "different": "Wrong amount", "sign_only": "Wrong sign", "scale": "Wrong scale",
              "wrong_field": "Wrong field", "wrong_year": "Wrong year", "extra": "Not in the workbook",
              "wrong_layout": "Wrong layout"}
CHECK_WORDS = {"found": "Found", "placed": "In the right field", "complete": "Complete",
               "nothing_added": "Nothing added or repeated", "amounts": "Amounts right"}


def percent(value: Optional[float]) -> str:
    # Rounded down: 99.97% is not 100%.
    return "–" if value is None else f"{int(value * 1000) / 10:g}%"


def commit(filing: dict) -> str:
    return f"{filing['commit']}{' with unsaved changes' if filing['changed_code'] else ''}"


def _mean(values: Iterable[Optional[float]]) -> Optional[float]:
    known = [v for v in values if v is not None]
    return mean(known) if known else None


def _table(head: list[str], rows: Iterable[Iterable]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(str(c) for c in row) + " |" for row in rows), ""]


def _figures_row(name: str, filings: list[dict]) -> list:
    fig = [f["figures"] for f in filings]
    return [name, len(filings), percent(_mean(f["recovered"] for f in fig)),
            percent(_mean(f["correct"] for f in fig)),
            sum(f["wrong_not_flagged"] for f in fig), sum(f["not_read"] for f in fig)]


def _notes_row(name: str, filings: list[dict]) -> list:
    notes = [f["notes"] for f in filings]
    cells = [percent(_mean(n[c] for n in notes)) for c in (*CHECKS, "ready")]
    return [name, *cells, percent(_mean(n["kept"] for n in notes)), sum(n["ready_not_checked"] for n in notes),
            sum(len(n["not_in_the_list"]) for n in notes)]


def _by_statement(filings: list[dict]) -> list[list]:
    rows = []
    for name in STATEMENT_ORDER:
        mine = [s for f in filings if (s := f["figures"]["statements"].get(name))]
        if mine:
            rows.append([name, len(mine), percent(_mean(s["recovered"] for s in mine)),
                         percent(_mean(s["correct"] for s in mine)), sum(s["wrong_not_flagged"] for s in mine)])
    return rows


def _by_tag(filings: list[dict]) -> list[list]:
    groups: dict[tuple[str, str], list[dict]] = {}
    for f in filings:
        for tag in ("standard", "level", "source", "length", "years", "unit"):
            groups.setdefault((tag, f["tags"][tag]), []).append(f)
    split = {tag for tag, _ in groups if sum(t == tag for t, _ in groups) > 1}
    return [[value, len(fs), percent(_mean(f["figures"]["recovered"] for f in fs)), percent(_mean(f["notes"]["kept"] for f in fs))]
            for (tag, value), fs in sorted(groups.items()) if tag in split]


def summary(scored: dict) -> str:
    filings = scored["filings"]
    if not filings:
        return f"# Round {scored['label']}\n\nNo filing could be scored.\n"
    groups = [(name.capitalize(), [f for f in filings if f["group"] == name]) for name in (PRACTICE, EXAM)]
    groups = [(n, fs) for n, fs in groups if fs]
    finished = sum(f["finished"] for f in filings)
    costs = [f["cost_usd"] for f in filings if f["cost_usd"] is not None]
    times = [f["seconds"] for f in filings if f["finished"] and f["seconds"]]
    models = sorted({m for f in filings for m in (f["models"] or {}).values()})
    lines = [f"# Round {scored['label']}", "",
             f"{len(filings)} filings of {len({f['case'] for f in filings})} cases. {finished} finished"
             f"{f', {partly} with something left undone' if (partly := sum(f['finished'] and f['outcome'] == 'partial' for f in filings)) else ''}. "
             f"{sum(bool(f['corrections']) for f in filings)} needed their setup corrected. "
             f"{sum(f['no_editing'] for f in filings)} had every figure and note checked and nothing to edit.",
             f"Models: {', '.join(models) or 'not recorded'}. Code: {', '.join(sorted({commit(f) for f in filings}))}."]
    if costs:
        lines.append(f"Cost: ${median(costs):.2f} a filing (middle value), ${sum(costs):.2f} in all."
                     + (f" Agent time: {median(times) / 60:.0f} minutes a filing." if times else ""))
    lines += ["", "A filing that failed counts as zero.", "", "## Figures", ""]
    lines += _table(["Group", "Filings", "Recovered", "Correct as submitted", "Wrong and not flagged", "Not read"],
                    [_figures_row(n, fs) for n, fs in groups])
    lines += _table(["Statement", "Filings", "Recovered", "Correct as submitted", "Wrong and not flagged"], _by_statement(filings))
    before = _mean(f["before_settling"] for f in filings)
    lines += [f"Recovered before a person settled any disagreement: {percent(before)}.", "", "## Notes", ""]
    lines += _table(["Group", *CHECK_WORDS.values(), "Ready without editing", "Text kept", "Notes that could not be fully checked",
                     "Notes not in the list"],
                    [_notes_row(n, fs) for n, fs in groups])
    lines += ["Each share is over the notes that could be checked.", ""]
    practice = readable(filings)
    if tagged := _by_tag(practice):
        lines += ["## By kind of filing (practice)", "", *_table(["Kind", "Filings", "Figures recovered", "Note text kept"], tagged)]
    kinds = Counter(KIND_WORDS[r["kind"]] for f in practice for r in f["figures"]["rows"] if f["finished"])
    if kinds:
        lines += ["## Figure misses by kind (practice)", "", *_table(["Kind", "Cells"], kinds.most_common())]
    if scored["not_scored"]:
        lines += [f"{len(scored['not_scored'])} filing(s) were not scored: "
                  + ", ".join(f"{n} {why}" for why, n in Counter(REASONS.get(s["reason"], "changed since they were confirmed")
                                                                 for s in scored["not_scored"]).items()) + ".", ""]
    return "\n".join(lines)


def misses(scored: dict, case: Optional[str] = None) -> list[str]:
    """The practice misses with no amount, title or wording."""
    out = []
    for f in readable(scored["filings"]):
        if case and f["case"] != case:
            continue
        name = f"{f['case']} #{f['attempt']}"
        if not f["finished"]:
            out.append(f"{name}: did not finish ({f['outcome'] or 'error'})")
            continue
        for field in f["corrections"]:
            out.append(f"{name}: setup corrected: {field}")
        for field in f["questions"]:
            out.append(f"{name}: asked a person about: {field}")
        for r in f["figures"]["rows"]:
            year = "this year" if r["year"] == "CY" else "last year"
            out.append(f"{name}: {r['statement']}: {r['field']}, {year}: {KIND_WORDS[r['kind']]}"
                       + ("" if r["flagged"] else ", not flagged"))
        for n in f["notes"]["rows"]:
            failed = [CHECK_WORDS[c] for c, v in n["checks"].items() if v is False]
            why = Counter(p["why"] for p in (*n["missing"], *n["added"]))
            if failed:
                out.append(f"{name}: {_note_name(n)}: failed: {', '.join(failed)}"
                           + (f" ({', '.join(f'{k} {w}' for w, k in why.items())})" if why else ""))
        out += [f"{name}: {_note_name(n)}: {_unlisted(n)}" for n in f["notes"]["not_in_the_list"]]
    return out


def _note_name(note: dict) -> str:
    """The note by number. Words in the number's place could be a client's, so they are never printed."""
    return f"note {note['number']}" if re.fullmatch(r"\d{1,3}[a-z]?(\.\d{1,3})*[a-z]?", note["number"]) else "a note with no plain number"


def _unlisted(note: dict) -> str:
    return {True: "not in the list of notes, though the report prints it", False: "not in the list of notes or the report",
            None: "not in the list of notes"}[note["printed"]]


def detail(scored: dict, path: Path, field_names: dict[str, str]) -> None:
    """Every practice miss with its amounts and wording, for a person in the restricted folder."""
    practice = readable(scored["filings"])
    book = Workbook()
    add_sheet(book, "Filings", ("Case", "Try", "Run", "Finished", "Setup corrected", "Figures recovered", "Correct as submitted",
                                "Wrong and not flagged", "Notes ready", "Note text kept"),
              [(f["case"], f["attempt"], f["run_id"], "Yes" if f["finished"] else "No", ", ".join(f["corrections"]),
                f["figures"]["recovered"], f["figures"]["correct"], f["figures"]["wrong_not_flagged"], f["notes"]["ready"],
                f["notes"]["kept"]) for f in practice])
    add_sheet(book, "Figures", ("Case", "Try", "Statement", "Field", "Column", "Year", "Entity", "What went wrong", "App",
                                "Workbook", "Workbook cell", "In For review", "Other field"),
              [(f["case"], f["attempt"], r["statement"], r["field"], r["column"], r["year"], r["entity"], KIND_WORDS[r["kind"]],
                r["app"], r["workbook"], r["cell"], "Yes" if r["flagged"] else "No", r.get("filed_in") or r.get("belongs_in"))
               for f in practice if f["finished"] for r in f["figures"]["rows"]])

    def said(value: Optional[bool]) -> str:
        return "Not checked" if value is None else "Yes" if value else "No"
    add_sheet(book, "Notes", ("Case", "Try", "Note", "Title", "Page", *CHECK_WORDS.values(), "Ready", "Text kept",
                              "Checked against", "App's fields", "Workbook's fields"),
              [(f["case"], f["attempt"], n["number"], n["title"], n["page"], *(said(n["checks"][c]) for c in CHECK_WORDS),
                said(n["ready"]), n["kept"], {"pdf": "The PDF", "workbook": "The workbook"}.get(n["basis"], "Nothing"),
                " + ".join(field_names.get(x, x) for x in n["fields"]),
                " or ".join(" + ".join(field_names.get(x, x) for x in e) for e in n["expected"]))
               for f in practice for n in f["notes"]["rows"]])
    add_sheet(book, "Notes not in the list", ("Case", "Try", "Note", "Title", "App's fields", "What is known"),
              [(f["case"], f["attempt"], n["number"], n["title"], " + ".join(field_names.get(x, x) for x in n["fields"]), _unlisted(n))
               for f in practice for n in f["notes"]["not_in_the_list"]])
    add_sheet(book, "Words", ("Case", "Try", "Note", "Page", "What went wrong", "Words"),
              [(f["case"], f["attempt"], n["number"], p["page"], side + p["why"], p["text"]) for f in practice
               for n in f["notes"]["rows"] for side, ps in (("Missing: ", n["missing"]), ("Added: ", n["added"])) for p in ps])
    save_book(book, path)


def write(out: Path, scored: dict, field_names: dict[str, str]) -> None:
    write_text_atomic(out / "summary.md", summary(scored))
    detail(scored, out / "detail.xlsx", field_names)


def comparison(result: dict) -> str:
    """Two rounds side by side. Totals only."""
    lines = [f"# {result['new']} against {result['old']}", "",
             f"Overall: {result['overall']}." + (" Wrong figures that nobody was pointed to went up, so it cannot be called better." if result["blocked"] else ""),
             "Wrong figures nobody was pointed to, on filings that finished in both: "
             f"{result['unflagged'][0]:g} old, {result['unflagged'][1]:g} new, averaged over repeats."
             + (f" {result['unflagged_first_time']:g} more on filings that finished only in the new one." if result["unflagged_first_time"] else ""),
             f"{len(result['cases'])} cases in both rounds. {result['only_old']} only in the old one, {result['only_new']} only in the new one.",
             f"Not finished: {result['unfinished'][0]} old, {result['unfinished'][1]} new.",
             f"Old ran on {'; '.join(result['old_ran_on'])}. New ran on {'; '.join(result['new_ran_on'])}.", ""]
    rows = []
    for name, m in result["measures"].items():
        spread = f"{m['range'][0] * 100:+.1f} to {m['range'][1] * 100:+.1f}" if m["range"] else "–"
        rows.append([name, m["companies"], percent(m["old"]), percent(m["new"]),
                     "–" if m["change"] is None else f"{m['change'] * 100:+.1f}", spread, m["verdict"].capitalize()])
    lines += _table(["Measure", "Companies", "Old", "New", "Change, points", "95% range", "Verdict"], rows)
    return "\n".join(lines)
