"""One folder per filing, outside the repository (docs/evaluation-plan.md, section 3).

    <data folder>/
      inbox/              PDFs and filled workbooks waiting to become cases
      cases/case-001/     source.pdf, filled.xlsx, case.json, settled.json
      rounds/<label>/     one round: the app's own database and files, and the scores
      cases.xlsx          what a person confirms
      settle.xlsx         disagreements a person settles

The repository is public, so a data folder inside it, or inside any other git
checkout, is refused. `case.json` holds no name: only facts, tags and the
notes list.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePath
from typing import Any, Iterator, Optional

from app.runs.setup import company_key
from app.utils.atomic_io import write_bytes_atomic
from app.utils.paths import PROJECT_ROOT, operator_path

PRACTICE, EXAM = "practice", "exam"
CLIENT, TEST = "client", "test"
PDF, WORKBOOK = "source.pdf", "filled.xlsx"
PRACTICE_FIRST = 10           # the pilot: the first filings are all for practice
EXAM_SHARE = 0.4              # after the pilot, until exam holds this share
_CASE = re.compile(r"^case-\d{3,}$")


class Problem(ValueError):
    """Something a person must put right. `str()` is one plain sentence with no client detail."""


@dataclass
class Note:
    number: str
    title: str
    first_page: int
    last_page: int


@dataclass
class Case:
    id: str
    source: str                               # client | test. Client filings run only through the gateway
    group: str                                # practice | exam
    company: str                              # a short code, the same for every year of one company
    standard: str
    level: str
    unit: str
    year_end: str
    first_statements: bool
    policies: str                             # whole | by_topic
    layouts: dict[str, str]                   # {"SOFP": "CuNonCu", ...}: the statements the workbook has
    unfilled: list[str] = field(default_factory=list)      # sheets the person left empty: not scored
    notes: list[Note] = field(default_factory=list)
    pages: int = 0
    scanned_pages: int = 0
    pair: str = ""                            # how the PDF and workbook were found to belong together
    problems: list[str] = field(default_factory=list)      # what stops it being used
    confirmed: bool = False
    files: dict[str, str] = field(default_factory=dict)    # sha256 of each file, as confirmed

    def key(self) -> dict[str, Any]:
        """The facts as the benchmark runner takes them (scripts/_benchmark.py)."""
        return {"standard": self.standard, "level": self.level, "unit": self.unit, "year_end": self.year_end,
                "first_statements": self.first_statements, "policies": self.policies, "layouts": self.layouts}

    def tags(self) -> dict[str, str]:
        size = "under 40 pages" if self.pages < 40 else "40 to 80 pages" if self.pages <= 80 else "over 80 pages"
        source = "scanned" if self.scanned_pages > self.pages / 2 else "digital"
        return {"standard": self.standard, "level": self.level, "unit": self.unit, "source": source, "length": size,
                "years": "first year" if self.first_statements else "two years",
                **{statement: layout for statement, layout in self.layouts.items()}}


def on_network(path: PurePath) -> bool:
    """Whether a Windows path is on another computer (\\\\server\\share). A mapped drive resolves to one."""
    return bool(re.match(r"\\\\(?![?.]\\)|\\\\\?\\UNC\\", path.drive, re.I))


def data_folder(path: str | Path) -> Path:
    """The data folder, made if new. Refused inside any git checkout: client files must never be committed."""
    folder = operator_path(path)
    if on_network(folder):   # SQLite cannot open the round's database there, and would fail after the money is spent
        raise Problem("The data folder is on a network drive, where the app's database does not work. Choose a "
                      "restricted folder on this computer.")
    if folder.is_relative_to(PROJECT_ROOT) or any((p / ".git").exists() for p in (folder, *folder.parents)):
        raise Problem("The data folder is inside a git repository. Choose one outside it, so client files can "
                      "never be committed.")
    for name in ("inbox", "cases", "rounds"):
        (folder / name).mkdir(parents=True, exist_ok=True)
        inside(folder, folder / name)
    return inside(folder, folder)


def inside(data: Path, path: Path) -> Path:
    """The path, refused when it or anything directly in it is a link, or a Windows junction, out of the data folder."""
    home = data.resolve()
    if any(not p.resolve().is_relative_to(home) for p in (path, *(path.iterdir() if path.is_dir() else ()))):
        raise Problem("Something inside the data folder is a link to somewhere else. Client files must stay in the data "
                      "folder, so replace the link with a real file or folder.")
    return path


@contextmanager
def own_temporary_files(data: Path) -> Iterator[None]:
    """Uploads and Excel sheets pass through temporary files. These are client files too, so they stay in the data
    folder and go when the command ends. The private server is started inside this, so it does the same."""
    names, before = ("TMPDIR", "TEMP", "TMP"), tempfile.tempdir
    kept = {n: os.environ.get(n) for n in names}
    (data / "tmp").mkdir(exist_ok=True)
    folder = tempfile.mkdtemp(dir=inside(data, data / "tmp"))
    os.environ.update(dict.fromkeys(names, folder))
    tempfile.tempdir = folder
    try:
        yield
    finally:
        tempfile.tempdir = before
        for name, value in kept.items():
            os.environ.pop(name) if value is None else os.environ.update({name: value})
        shutil.rmtree(folder, ignore_errors=True)


def folder_of(data: Path, case_id: str) -> Path:
    if not _CASE.match(case_id):
        raise Problem(f"{case_id} is not a case number like case-001.")
    return inside(data, data / "cases" / case_id)


def write_json(path: Path, value: Any) -> None:
    write_bytes_atomic(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def read_json(path: Path, default: Any = None) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(data: Path, case: Case) -> None:
    write_json(folder_of(data, case.id) / "case.json", asdict(case))


def load(data: Path, case_id: str) -> Case:
    raw = read_json(folder_of(data, case_id) / "case.json")
    if raw is None:
        raise Problem(f"There is no {case_id}.")
    return Case(**{**raw, "notes": [Note(**n) for n in raw["notes"]]})


def load_all(data: Path) -> list[Case]:
    return [load(data, p.name) for p in sorted((data / "cases").iterdir())
            if _CASE.match(p.name) and (p / "case.json").exists()]


def next_id(data: Path) -> str:
    """A number is never used again, so a dissolved case leaves its empty folder behind."""
    used = [int(p.name[5:]) for p in (data / "cases").iterdir() if _CASE.match(p.name)]
    return f"case-{max(used, default=0) + 1:03d}"


def company_code(name: str) -> str:
    """The same for every way of writing one name. A new name after a change of name is for a person to put right."""
    alike = {"sendirian": "sdn", "berhad": "bhd", "&": "and"}
    said = " ".join(alike.get(w, w) for w in company_key(name.replace("&", " & ")).split())
    return hashlib.sha256(said.encode("utf-8")).hexdigest()[:10]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def group_for(company: str, existing: list[Case]) -> str:
    """Every year of one company sits in one group, or practice would teach the exam. A new company goes to
    practice during the pilot, then to exam while exam is short of its share."""
    for case in existing:
        if case.company == company:
            return case.group
    if len(existing) < PRACTICE_FIRST:
        return PRACTICE
    exam = sum(c.group == EXAM for c in existing)
    return EXAM if exam < EXAM_SHARE * (len(existing) + 1) else PRACTICE


def readable(filings: list[dict]) -> list[dict]:
    """The scored filings whose misses a person may read. Exam cases are seen as totals only: once read, they
    would only show that the app has learned them."""
    return [f for f in filings if f["group"] == PRACTICE]


def usable(case: Case, data: Path) -> Optional[str]:
    """Why a case cannot be run or scored, or None."""
    if not case.confirmed:
        return "It is not confirmed yet."
    folder = folder_of(data, case.id)
    for name, digest in case.files.items():
        if not (folder / name).exists() or sha256(folder / name) != digest:
            return f"{name} changed since it was confirmed."
    return None
