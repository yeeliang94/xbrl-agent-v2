"""Turn the PDFs and filled workbooks in the inbox into cases, and let a person confirm them.

A pair is found by folder, then by file name, then by content. Whatever way
it was found, its content is checked: a digital report must print the
workbook's own amounts. Nothing is guessed; a file that cannot be paired or
read stays in the inbox and is listed with the reason.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from openpyxl import Workbook, load_workbook

from app.catalog.fields import run_fields
from app.documents.pdf_check import NotAPdf
from app.runs.setup import company_key
from app.starting.workbook import date_words
from app.utils.atomic_io import write_bytes_atomic
from evaluation import cases, pdf_text, reference
from evaluation.cases import CLIENT, Case, Note, Problem
from evaluation.sheets import add_sheet, choice, rows_of, save_book
from evaluation.text_match import words

SHEET = "cases.xlsx"
NAMES = "names.json"     # the files' own names and the company's, kept apart from case.json
LARGEST = 12             # the workbook's largest amounts, looked for in the PDF
SAME = 0.5               # the share of them a true pair prints
YES, NO, AS_IS = "Yes", "No", "Yes as it is"
LOCKED = "It could not be opened. Close it, then run add again."
CLUTTER = ("thumbs.db", "desktop.ini")
CASE_HEAD = ("Case", "PDF", "Workbook", "Company", "Year end", "Standard", "Level", "Unit", "First year", "Layouts",
             "Policies", "Left empty by the person", "Pages", "Scanned pages", "How it was paired", "Problem",
             "Is this the right, final pair?")
COMPANY = CASE_HEAD.index("Company")
NOTE_HEAD = ("Case", "Note number", "Title", "First page", "Last page")


@dataclass
class Candidate:
    pdf: Path
    workbook: Path
    how: str


@dataclass
class Report:
    built: list[Case]
    waiting: list[tuple[str, str]]       # (file name, reason): for the restricted folder's own sheet


def _files(inbox: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """(PDFs, workbooks, anything else)."""
    found = sorted(cases.inside(inbox, p) for p in inbox.rglob("*") if p.is_file() and not p.name.startswith((".", "~$"))
                   and p.name.lower() not in CLUTTER)
    pdfs, books = ([p for p in found if p.suffix.lower() in kinds] for kinds in ((".pdf",), (".xlsx", ".xlsm")))
    return pdfs, books, [p for p in found if p not in pdfs and p not in books]


def _amounts(conn: sqlite3.Connection, ref: reference.Reference) -> list[str]:
    fields = run_fields(conn, ref.family)
    values = {abs(c.value) for k, c in ref.figures.cells.items() if c.value and k[1] == "CY" and k[0] in fields}
    return [w for v in sorted(values, reverse=True)[:LARGEST] for w in words(f"{v:.2f}".rstrip("0").rstrip("."))]


def _share_printed(conn: sqlite3.Connection, ref: reference.Reference, pages: list[pdf_text.Page]) -> Optional[float]:
    """The share of the workbook's largest amounts the PDF prints. None for a report with too little text."""
    if sum(p.has_text for p in pages) < len(pages) / 2:
        return None
    printed = {w.strip("()") for p in pages for line in p.printed for w in words(line)}
    amounts = _amounts(conn, ref)
    return sum(a in printed for a in amounts) / len(amounts) if amounts else None


def _names_company(ref: reference.Reference, pages: list[pdf_text.Page]) -> bool:
    name = company_key(ref.company)
    return bool(name) and any(name in company_key(line) for p in pages for line in p.printed)


def _pair(pdfs: list[Path], books: list[Path], inbox: Path) -> tuple[list[Candidate], list[Path], list[Path]]:
    pairs: list[Candidate] = []
    by_folder: dict[Path, tuple[list, list]] = defaultdict(lambda: ([], []))
    for p in pdfs:
        by_folder[p.parent][0].append(p)
    for b in books:
        by_folder[b.parent][1].append(b)
    for folder, (some_pdfs, some_books) in by_folder.items():
        if folder != inbox and len(some_pdfs) == len(some_books) == 1:
            pairs.append(Candidate(some_pdfs[0], some_books[0], "same folder"))
    used = {p for c in pairs for p in (c.pdf, c.workbook)}
    for pdf in pdfs:
        same = [b for b in books if b not in used and b.stem.casefold() == pdf.stem.casefold() and b.parent == pdf.parent]
        if pdf not in used and len(same) == 1:
            pairs.append(Candidate(pdf, same[0], "same file name"))
            used |= {pdf, same[0]}
    return pairs, [p for p in pdfs if p not in used], [b for b in books if b not in used]


def _by_content(conn: sqlite3.Connection, pdfs: list[Path], books: list[Path], read: "_Reads") -> list[Candidate]:
    """Pairs among the rest where one PDF and one workbook fit only each other."""
    fits: dict[Path, list[Path]] = {}
    for pdf in pdfs:
        pages = read.pages(pdf)
        fits[pdf] = [b for b in books if isinstance(pages, list) and isinstance(ref := read.book(b), reference.Reference)
                     and (share := _share_printed(conn, ref, pages)) is not None and share >= SAME and _names_company(ref, pages)]
    return [Candidate(pdf, mine[0], "matched by company and amounts") for pdf, mine in fits.items()
            if len(mine) == 1 and sum(mine[0] in other for other in fits.values()) == 1]


class _Reads:
    """Each file read once. A file that cannot be read gives its reason."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn, self.seen = conn, {}

    def pages(self, pdf: Path) -> list[pdf_text.Page] | str:
        if pdf not in self.seen:
            try:
                self.seen[pdf] = pdf_text.pages(pdf)
            except NotAPdf as exc:
                self.seen[pdf] = str(exc)
            except OSError:
                self.seen[pdf] = LOCKED
        return self.seen[pdf]

    def book(self, path: Path) -> reference.Reference | str:
        if path not in self.seen:
            try:
                self.seen[path] = reference.read(self.conn, path)
            except Problem as exc:
                self.seen[path] = str(exc)
            except OSError:
                self.seen[path] = LOCKED
        return self.seen[path]


def draft_notes(ref: reference.Reference, pages: list[pdf_text.Page]) -> list[Note]:
    """The notes the PDF prints; for a scan, the headings in the workbook, with the pages left for a person."""
    if found := pdf_text.draft_notes(pages):
        return found
    seen: dict[str, Note] = {}
    # A field's first line first: a numbered list further down must not take a real note's number.
    for first in (True, False):
        for unit in (u for f in ref.notes for u in (f.units[:1] if first else f.units[1:]) if not u.row):
            if h := pdf_text.heading_of(unit.text):
                seen.setdefault(str(h[0]), Note(str(h[0]), h[1], 0, 0))
    return sorted(seen.values(), key=lambda n: int(n.number))


def _build(conn: sqlite3.Connection, data: Path, pair: Candidate, read: _Reads, source: str) -> Case | str:
    pages, ref = read.pages(pair.pdf), read.book(pair.workbook)
    for problem in (pages, ref):
        if isinstance(problem, str):
            return problem
    share, problems, how = _share_printed(conn, ref, pages), [], pair.how
    if share is None:
        how += "; a scan, so check by eye that they belong together"
    else:
        how += f"; the PDF prints {share:.0%} of the workbook's largest amounts"
        if share < SAME:
            problems.append("The PDF does not print most of the workbook's amounts, so they may not be the same filing.")
        if ref.company and not _names_company(ref, pages):
            how += "; the workbook's company name was not found in the PDF"
        if not any(date_words(ref.year_end).lower() in " ".join(p.printed).lower() for p in pages):
            how += "; the year end was not found in the PDF"
    if not ref.company:
        problems.append("The workbook gives no company name. Type it in the Company column.")
    company = cases.company_code(ref.company or pair.workbook.stem)
    case = Case(cases.next_id(data), source, cases.group_for(company, cases.load_all(data)), company, ref.standard,
                ref.level, ref.unit, ref.year_end, ref.first_statements, ref.policies, ref.layouts, ref.unfilled,
                draft_notes(ref, pages), len(pages), sum(not p.has_text for p in pages), how, problems)
    folder = cases.folder_of(data, case.id)
    folder.mkdir(parents=True)
    try:   # copied, then saved, and only then taken out of the inbox: a file held open must not strand its partner
        for path, name in ((pair.pdf, cases.PDF), (pair.workbook, cases.WORKBOOK)):
            write_bytes_atomic(folder / name, path.read_bytes())
            case.files[name] = cases.sha256(folder / name)
        cases.write_json(folder / NAMES, {"pdf": pair.pdf.name, "workbook": pair.workbook.name, "company": ref.company})
        cases.save(data, case)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        return LOCKED
    return case


def _taken(path: Path) -> bool:
    """Take a file that is now in a case out of the inbox. False when another program holds it open."""
    try:
        path.unlink()
    except OSError:
        return False
    return True


def _hashes(paths: Iterable[Path]) -> dict[Path, Optional[str]]:
    out: dict[Path, Optional[str]] = {}
    for p in paths:
        try:
            out[p] = cases.sha256(p)
        except OSError:
            out[p] = None
    return out


def add(conn: sqlite3.Connection, data: Path, source: str = CLIENT) -> Report:
    """Build a case from every pair in the inbox. The files move into the case's folder."""
    answers: dict[str, str] = {}
    if (data / SHEET).exists():   # what someone has started to type is kept, or nothing is touched
        _, wrong = read_sheet(data, confirm=False)
        if wrong:
            raise Problem(f"Put these right in {SHEET} first, so that what you typed is not lost.\n" + "\n".join(wrong))
        answers = {case_id: answer for case_id, (answer, _) in _typed(data)[0].items()}
    inbox, read = data / "inbox", _Reads(conn)
    known = {digest: c.id for c in cases.load_all(data) for digest in c.files.values()}
    pdfs, books, others = _files(inbox)
    waiting = [(p.name, "It is not a PDF or an Excel workbook (.xlsx).") for p in others]
    digests = _hashes([*pdfs, *books])
    waiting += [(p.name, LOCKED) for p, d in digests.items() if d is None]
    waiting += [(p.name, f"It is already {known[d]}.") for p, d in digests.items() if d in known]
    fresh = [p for p, d in digests.items() if d is not None and d not in known]
    pairs, pdfs, books = _pair([p for p in pdfs if p in fresh], [b for b in books if b in fresh], inbox)
    pairs += _by_content(conn, pdfs, books, read)
    paired = {p for c in pairs for p in (c.pdf, c.workbook)}
    built = []
    for pair in pairs:
        both = (pair.pdf, pair.workbook)
        if twice := next((known[digests[p]] for p in both if digests[p] in known), None):   # the same filing twice in one go
            waiting += [(p.name, f"It is already {twice}.") for p in both]
            continue
        result = _build(conn, data, pair, read, source)
        if isinstance(result, str):
            waiting += [(p.name, result) for p in both]
            continue
        built.append(result)
        known.update(dict.fromkeys(result.files.values(), result.id))
        waiting += [(p.name, f"It is now {result.id}. Close it and delete it here.") for p in both if not _taken(p)]
    for path in (*pdfs, *books):
        if path not in paired:
            said = read.pages(path) if path.suffix.lower() == ".pdf" else read.book(path)
            waiting.append((path.name, said if isinstance(said, str) else
                            "No partner found. Put it in a folder of its own with its partner."))
    write_sheet(data, waiting, answers)
    return Report(built, waiting)


# The sheet a person confirms -------------------------------------------------

def write_sheet(data: Path, waiting: Iterable[tuple[str, str]] = (), answers: Optional[dict[str, str]] = None) -> None:
    book = Workbook()
    todo = [c for c in cases.load_all(data) if not c.confirmed]
    rows = []
    for c in todo:
        names = cases.read_json(cases.folder_of(data, c.id) / NAMES, {})
        rows.append((c.id, names.get("pdf"), names.get("workbook"), names.get("company"), c.year_end, c.standard, c.level,
                     c.unit, YES if c.first_statements else NO, ", ".join(f"{s} {v}" for s, v in c.layouts.items()),
                     "By topic" if c.policies == "by_topic" else "Whole", ", ".join(c.unfilled), c.pages, c.scanned_pages,
                     c.pair, " ".join(c.problems), (answers or {}).get(c.id)))
    sheet = add_sheet(book, "Cases", CASE_HEAD, rows)
    choice(sheet, len(CASE_HEAD), len(rows), (YES, NO, AS_IS))
    add_sheet(book, "Notes", NOTE_HEAD, [(c.id, n.number, n.title, n.first_page or None, n.last_page or None)
                                         for c in todo for n in c.notes])
    add_sheet(book, "Not used", ("File in the inbox", "Why"), list(waiting))
    save_book(book, data / SHEET)


def _page(value) -> int:
    text = str(value if value is not None else "").strip()
    if not text:
        return 0
    if not re.fullmatch(r"\d+(?:\.0)?", text):
        raise ValueError
    return int(float(text))


def _notes_of(rows: list[tuple], case: Case) -> list[Note]:
    notes = []
    for _, number, title, first, last in rows:
        number = str(number if number is not None else "").strip().removesuffix(".0")
        try:
            first_page, last_page = _page(first), _page(last)
        except ValueError:
            raise Problem(f"{case.id}: note {number} has a page that is not a number.") from None
        if not number or not str(title or "").strip():
            raise Problem(f"{case.id}: every note needs a number and a title.")
        if not first_page and case.scanned_pages < case.pages:
            raise Problem(f"{case.id}: note {number} needs its first page.")
        if first_page > case.pages or last_page > case.pages or last_page and last_page < first_page:
            raise Problem(f"{case.id}: note {number} has pages that are not in the PDF.")
        notes.append(Note(number, str(title).strip(), first_page, last_page or first_page))
    if len({n.number for n in notes}) < len(notes):
        raise Problem(f"{case.id}: two notes have the same number.")
    return notes


def _typed(data: Path) -> tuple[dict[str, tuple[str, str]], dict[str, list[tuple]]]:
    """What the sheet holds: (each case's answer and company name, each case's rows of notes)."""
    path = data / SHEET
    if not path.exists():
        raise Problem(f"There is no {SHEET} yet. Add filings first.")
    book = load_workbook(path, read_only=True, data_only=True)
    answers = {str(row[0]): (str(row[len(CASE_HEAD) - 1] or "").strip(), str(row[COMPANY] or "").strip())
               for row in rows_of(book, "Cases", len(CASE_HEAD))}
    listed = defaultdict(list)
    for row in rows_of(book, "Notes", len(NOTE_HEAD)):
        listed[str(row[0])].append(row)
    book.close()
    return answers, listed


def _dissolve(data: Path, case: Case) -> None:
    """A wrong pair goes back to the inbox, each file in a folder of its own so they are not paired again."""
    folder = cases.folder_of(data, case.id)
    names = cases.read_json(folder / NAMES, {})
    for name, was, side in ((cases.PDF, names.get("pdf"), "pdf"), (cases.WORKBOOK, names.get("workbook"), "workbook")):
        write_bytes_atomic(data / "inbox" / f"from {case.id}" / side / (was or name), (folder / name).read_bytes())
    (folder / "case.json").unlink()   # from here on it is no case
    for name in (cases.PDF, cases.WORKBOOK, NAMES):
        (folder / name).unlink(missing_ok=True)


def _take_company(data: Path, case: Case, name: str) -> None:
    """The company's name as the person has it. It decides which filings are one company's, and so the group."""
    path = cases.folder_of(data, case.id) / NAMES
    names = cases.read_json(path, {})
    if name == (names.get("company") or ""):
        return
    cases.write_json(path, {**names, "company": name})
    code = cases.company_code(name)
    if name and code != case.company:
        case.company, case.group = code, cases.group_for(code, [c for c in cases.load_all(data) if c.id != case.id])


def _open_questions(data: Path, case: Case, name: str, answer: str) -> Optional[str]:
    """What still stops this case being confirmed."""
    if not case.notes:
        return f"{case.id}: list its notes first."
    if not name:
        return f"{case.id}: type its company name, written the same way for every year of that company."
    lost = [] if answer == AS_IS else pdf_text.without_heading(pdf_text.pages(cases.folder_of(data, case.id) / cases.PDF), case.notes)
    if lost:
        return (f"{case.id}: no heading was found on the page given for note {', '.join(lost)}, so the wording cannot be checked. "
                f"Correct the title or the page, or answer \"{AS_IS}\".")
    return None


def read_sheet(data: Path, *, confirm: bool = True) -> tuple[list[Case], list[str]]:
    """Take the person's answers: (cases confirmed, what is still wrong)."""
    answers, listed = _typed(data)
    waiting_for = {c.id: c for c in cases.load_all(data) if not c.confirmed}
    done, wrong = [], []
    for case_id, (typed, name) in answers.items():
        answer = next((a for a in (YES, NO, AS_IS) if a.casefold() == typed.casefold()), typed)
        case = waiting_for.get(case_id)
        if case is None:
            continue
        if confirm and answer == NO:
            _dissolve(data, case)
            wrong.append(f"{case.id} was not a pair. Its files are back in the inbox; put each with its right partner.")
            continue
        if answer not in ("", YES, NO, AS_IS):
            wrong.append(f"{case.id}: the last column takes {YES}, {NO} or {AS_IS}.")
            continue
        try:
            case.notes = _notes_of(listed[case_id], case)
        except Problem as exc:
            wrong.append(str(exc))
            continue
        _take_company(data, case, name)
        if confirm and answer in (YES, AS_IS):
            if problem := _open_questions(data, case, name, answer):
                wrong.append(problem)
            else:
                case.confirmed, case.problems = True, []   # the person has seen the problem and says the pair is right
                done.append(case)
        cases.save(data, case)
    return done, wrong
