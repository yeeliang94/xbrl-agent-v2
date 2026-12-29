"""Is this wording there? The one comparison behind the notes scores.

Text is a list of units: a paragraph, a table row, or one printed line of a
PDF. Each becomes words. Letter case, spacing and punctuation are evened out;
amounts keep their brackets and minus signs, and a dash keeps its place in a
row, because moving "-" and "1,000" swaps the years. A blank cell in a column
of amounts reads as a dash, for the same reason.

A word is *covered* when it sits in a run of four words that the other text
also has, in the same order. So a paragraph broken in another place still
matches, while two swapped amounts do not. A number or a "not" that is not
covered always counts, however well the words around it match.

A line of a table is held to more: its label and its amounts must stand
together, all of them and in order, or two rows could trade their amounts and
each half would still be found. It may be wrapped differently.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Sequence

from bs4 import BeautifulSoup, NavigableString, Tag

GRAM = 4
LINES = 6                # printed lines one table row may be wrapped over
NEARBY = 3               # words that may stand between a row and its neighbour, such as a year wrapped onto a second line
ENOUGH = 0.85            # the share of a unit's words that must be covered
_ESCAPE = re.compile(r"_x([0-9a-fA-F]{4})_")
_BLOCKS = ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li")
_DASHES = str.maketrans({"–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-", "’": "'", "‘": "'", "`": "'",
                         "“": '"', "”": '"', "\xad": ""})
_AMOUNT = re.compile(r"\(?-?\d[\d,]*(?:\.\d+)?(?:%\)|\)?%?)")
_CRITICAL = {"not", "no", "nor", "never", "without", "none"}


@dataclass(frozen=True)
class Unit:
    text: str
    row: bool = False
    page: int = 0
    optional: bool = False      # may be a page header: neither missed when it is absent nor odd when it is there


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).translate(_DASHES).lower().replace("/", " ")   # joined letters (ﬁ) come apart
    text = re.sub(r"\(\s+(?=[\d-])", "(", text)
    text = re.sub(r"(?<=\d)\s+\)", ")", text)
    text = re.sub(r"\b(rm|usd|sgd)(?=\(?-?\d)", r"\1 ", text)
    out = []
    for raw in text.split():
        if set(raw) == {"-"}:
            out.append("-")
            continue
        found = _AMOUNT.fullmatch(raw.strip(".,;:\"'*"))
        if found:
            number = found.group(0).replace(",", "")
            negative = number.startswith("(") and ")" in number or number.startswith("-")
            number = number.strip("()-") if "%" not in number else re.sub(r"[()-]", "", number)
            out.append(f"({number})" if negative else number)
            continue
        plain = re.sub(r"[^\w%&'.]+", " ", raw).replace("'", "")
        out.extend(word for part in plain.split() if (word := part.strip("._")))
    return out


def is_number(word: str) -> bool:
    return any(c.isdigit() for c in word)


def is_figure(word: str) -> bool:
    return word == "-" or bool(re.fullmatch(r"\(?\d+(?:\.\d+)?%?\)?", word))


def is_figure_cell(text: str) -> bool:
    return bool(said := words(text)) and all(map(is_figure, said))


def table_units(rows: Iterable[Sequence[str]]) -> list[Unit]:
    """A table's rows. A blank cell in a column of amounts becomes a dash, or an amount in the wrong year's column
    would read the same as one in the right column."""
    rows = [[" ".join(c.split()) for c in row] for row in rows]
    amounts = {i for row in rows for i, c in enumerate(row) if i and is_figure_cell(c)}
    out = []
    for row in rows:
        if any(is_figure_cell(c) for c in row[1:]):
            row = [c or ("-" if i in amounts else "") for i, c in enumerate(row)]
        if any(row):
            out.append(Unit(" ".join(c for c in row if c), row=True))
    return out


def tokens(unit: Unit) -> tuple[str, ...]:
    """A unit's words. A dash is kept only beside amounts in a row; elsewhere it is punctuation."""
    return _tokens(unit.text, unit.row)


@lru_cache(maxsize=100_000)     # each line is asked for many times over while a filing is scored
def _tokens(text: str, row: bool) -> tuple[str, ...]:
    found = words(text)
    if any(is_number(w) for w in found) and (row or found[-1] == "-" or is_figure(found[-1])):
        return tuple(found[1:] if found[0] == "-" and len(found) > 1 and not is_figure(found[1]) else found)
    return tuple(w for w in found if w != "-")


def is_table_line(unit: Unit) -> bool:
    """A label with its amounts: a table's row, or a printed line that ends in two amounts or more."""
    said = tokens(unit)
    figures = [is_figure(w) for w in said]
    return not all(figures) and (unit.row and any(figures) or figures[-2:] == [True, True])


class Text:
    """Text to look in: every run of four words, and its rows."""

    def __init__(self, units: Iterable[Unit], *, printed_lines: bool = False):
        self.units = list(units)
        self.each = [tokens(u) for u in self.units]
        stream = [w for t in self.each for w in t]
        self.grams = _grams(stream)
        self.running = f" {' '.join(stream)} "
        self.is_row = [u.row or printed_lines for u in self.units]
        self.places: dict[str, list[int]] = {}      # the units each word is in, so few rows need a closer look
        for i, t in enumerate(self.each):
            for w in set(t):
                self.places.setdefault(w, []).append(i)

    def count(self, wanted: Sequence[str]) -> int:
        """How often these words stand together, in this order."""
        return self.running.count(f" {' '.join(wanted)} ")

    def has_rivals(self, line: Sequence[str]) -> bool:
        """Whether several rows end in this line's label but hold different amounts, so the line alone does not say
        which one it is: "companies" under both "Amounts due from related" and "Amounts due to related"."""
        label = [w for w in line if not is_figure(w)]
        found = {tuple(_amounts(self.each[i])) for i in self.near(label) if _is_whole(self.each[i])
                 and [w for w in self.each[i] if not is_figure(w)][-len(label):] == label}
        return len(found) > 1

    def holds_beside(self, line: Sequence[str], before: Sequence[str], after: Sequence[str]) -> bool:
        """Whether a row holding this line has one of the line's own neighbours right beside it. A neighbour of
        numbers only, such as the year of a wrapped date, tells nothing."""
        near = [i for i in self.near(line) if _row_holds(self.each[i], line)]
        before, after = ([] if all(map(is_figure, words)) else _without_dashes(words) for words in (before, after))
        if not near or not (before or after):
            return True
        for i in near:
            own = self.each[i][:max(0, len(self.each[i]) - len(line))]      # a label's first half may be in this row
            above = _without_dashes([w for t in (*self.each[max(0, i - LINES):i], own) for w in t])
            below = _without_dashes([w for t in self.each[i + 1:i + 1 + LINES] for w in t])
            if before and _in_order(before, above[-len(before) - NEARBY:]) or after and _in_order(after, below[:len(after) + NEARBY]):
                return True
        return False

    def near(self, wanted: Sequence[str]) -> list[int]:
        """The units holding the rarest of these words: only they, or a neighbour, can hold them all."""
        plain = _without_dashes(wanted)
        return min((self.places.get(w, []) for w in plain), key=len) if plain else list(range(len(self.each)))

    def row_holds(self, wanted: Sequence[str]) -> bool:
        """Whether one row holds these words, or two neighbours read as one: a long label wraps onto a second line."""
        near = self.near(wanted)
        if any(self.is_row[i] and _row_holds(self.each[i], wanted) for i in near):
            return True
        pairs = [self.each[i:i + 2] for i in sorted({j for i in near for j in (i - 1, i)}) if 0 <= i < len(self.each) - 1]
        # Two whole rows are never read as one, or the first could borrow the second's amounts.
        return any(_row_holds(a + b, wanted) for a, b in pairs if not (_is_whole(a) and _is_whole(b)))

    def weaves(self, row: Sequence[str]) -> bool:
        starts = {j for i in self.near(row) for j in range(max(0, i - LINES + 1), i + 1)}
        return _woven(row, self.each, sorted(starts))

    def has_label(self, label: Sequence[str]) -> bool:
        return any(self.is_row[i] and _in_order(label, [w for w in self.each[i] if not is_figure(w)])
                   for i in self.near(label))


def _is_whole(line: Sequence[str]) -> bool:
    return len({is_figure(w) for w in line}) == 2


def _grams(stream: Sequence[str]) -> set[tuple[str, ...]]:
    return {tuple(stream[i:i + GRAM]) for i in range(len(stream) - GRAM + 1)}


def _in_order(wanted: Sequence[str], row: Sequence[str]) -> bool:
    rest = iter(row)
    return all(any(w == r for r in rest) for w in wanted)


def _without_dashes(row: Sequence[str]) -> list[str]:
    return [w for w in row if w != "-"]


def _amounts(row: Sequence[str]) -> list[str]:
    """What stands after a row's label, so the dates inside the label are no amounts. All its figures when the
    label comes last."""
    figures = [is_figure(w) for w in row]
    after = len(row) - figures[::-1].index(False) if False in figures else 0
    return list(row[after:]) or [w for w in row if is_figure(w)]


def _row_holds(row: Sequence[str], wanted: Sequence[str]) -> bool:
    """The words of `wanted`, in order, inside one row. Its amounts must be next to one another there: a row
    of five columns must not lend two of its amounts to another row. A dash only one side has is forgiven: blank
    cells already read as dashes, so it is a column with nothing in it, or one that could not be made out. An amount
    where the other has the dash is not: both must hold as many amounts, a note's number aside. When both have
    dashes, one may have one more empty column first, for note numbers, and nothing else."""
    def holds(row: Sequence[str], wanted: Sequence[str]) -> bool:
        figures, held = _amounts(wanted), [w for w in row if is_figure(w)]
        return _in_order(wanted, row) and (not any(map(is_figure, wanted)) or any(
            held[i:i + len(figures)] == figures for i in range(len(held) - len(figures) + 1)))
    if holds(row, wanted):
        return True
    plain, other = _without_dashes(wanted), _without_dashes(row)
    if "-" in wanted and "-" in row:
        short, long = sorted((_held(wanted), _held(row)), key=len)
        if long not in (short, ["-", *short]):
            return False
    elif len(_past_note_number(_amounts(plain))) != len(_past_note_number(_amounts(other))):
        return False
    return holds(other, plain)


def _held(row: Sequence[str]) -> list[str]:
    """A row's amounts and dashes."""
    return [w for w in _amounts(row) if is_figure(w)]


def _past_note_number(amounts: list[str]) -> list[str]:
    """The amounts without the note's number that may stand before them."""
    return amounts[1:] if len(amounts) > 1 and re.fullmatch(r"\d{1,2}", amounts[0]) else amounts


def _woven(row: Sequence[str], lines: Sequence[Sequence[str]], starts: Iterable[int]) -> bool:
    """Whether a table row is a few neighbouring printed lines read across: "2025 RM 2024 RM" is "2025 2024" above
    "RM RM". The words must be exactly theirs, and each line's must keep their order, so swapped years fail."""
    counts = Counter(row)
    for start in starts:
        together: Counter = Counter()
        for line in lines[start:start + LINES]:
            if not _in_order(line, row):
                break
            together.update(line)
            if together == counts:
                return True
    return False


@dataclass(frozen=True)
class Look:
    """What was found of one unit. `changed`: its label is there, but with other amounts."""
    held: bool
    changed: bool
    missing: tuple[str, ...]


def look_up(units: Sequence[Unit], other: Text) -> list[Look]:
    """For each unit, whether `other` holds it."""
    each = [tokens(u) for u in units]
    stream, owner = [w for t in each for w in t], [i for i, t in enumerate(each) for _ in t]
    covered = [False] * len(stream)
    for i in range(len(stream) - GRAM + 1):
        if tuple(stream[i:i + GRAM]) in other.grams:
            covered[i:i + GRAM] = [True] * GRAM
    missing: list[list[str]] = [[] for _ in units]
    for i, word in enumerate(stream):
        if not covered[i]:
            missing[owner[i]].append(word)
    out = []
    solid = [i for i, u in enumerate(units) if each[i] and not u.optional]
    beside = {i: (each[a] if a is not None else (), each[b] if b is not None else ())
              for a, i, b in zip([None, *solid], solid, [*solid[1:], None])}
    for i, (unit, mine, lost) in enumerate(zip(units, each, missing)):
        if not mine:
            out.append(Look(True, False, ()))
            continue
        if is_table_line(unit):
            held = other.count(mine) > 0
        else:
            held = len(lost) <= (1 - ENOUGH) * len(mine) and not any(is_number(w) or w in _CRITICAL for w in lost)
        held = held or other.row_holds(mine) or unit.row and other.weaves(mine)
        if held and is_table_line(unit) and i in beside and other.has_rivals(mine):
            held = other.holds_beside(mine, *beside[i])
        changed = False
        if not held:
            label = [w for w in mine if not is_figure(w)]
            changed = len(mine) > len(label) and len(label) >= 2 and other.has_label(label)
        out.append(Look(held, changed, () if held else tuple(lost or mine)))
    return out


# Reading a stored note --------------------------------------------------------

def html_units(text: str) -> list[Unit]:
    """The paragraphs and table rows of a note as mTool stores it (XHTML), or of plain typed text."""
    text = _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), text or "")
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["head", "style", "script", "title"]):
        tag.decompose()
    units: list[Unit] = []
    loose: list[str] = []

    def flush() -> None:
        for line in "".join(loose).splitlines():
            if line.strip():
                units.append(Unit(" ".join(line.split())))
        loose.clear()

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:   # not a comment or the XML declaration
                    # A line end inside HTML is a space; in plain typed text it ends the line.
                    loose.append(re.sub(r"\s+", " ", child) if soup.find(True) else str(child))
            elif child.name == "br":
                loose.append("\n")
            elif child.name == "table":
                flush()
                if child.caption:
                    units.append(Unit(" ".join(child.caption.get_text(" ").split())))
                units.extend(table_units([c.get_text(" ") for c in row.find_all(["td", "th"], recursive=False)]
                                         for row in child.find_all("tr") if row.find_parent("table") is child))
            elif child.name in _BLOCKS or child.name in ("ul", "ol", "body", "html"):
                flush()
                walk(child)
                flush()
            else:
                walk(child)
    walk(soup)
    flush()
    return units
