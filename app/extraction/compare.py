"""Two independent readings of the same figures, compared field by field, and the comments a person sees.

Only what the agent itself saved is compared: a figure a person or a starting workbook put there is settled. An
amount one reading put in one field and the other in another is one difference, not two, and so is a line
that both filled to the same total but split differently.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from app.extraction.outline import LINE, Outline
from app.figures.sums import fmt_amount
from app.review import comments
from app.review.leave import PERIOD_WORDS

SAME = 0.5            # amounts closer than this are the same
MOST = 10             # comments a statement run leaves; the rest are counted in one more
LISTED = 6            # fields one comment lists
PERIODS = ("CY", "PY")


@dataclass(frozen=True)
class Difference:
    field: object      # the outline field the comment is on
    text: str
    several: bool = False   # the text asks about more fields than `field`


def _settled(row: Optional[dict]) -> bool:
    return row is not None and (row["person_edited"] or row["from_workbook"] or row["locked"]
                                or (row["origin"] != "agent" and row["value"] is not None))


def _value(row: Optional[dict]) -> Optional[float]:
    return row["value"] if row is not None else None


def _blank(amounts: dict[str, Optional[float]]) -> bool:
    return all(v is None for v in amounts.values())   # a zero is an amount


def _match(a: dict[str, Optional[float]], b: dict[str, Optional[float]]) -> bool:
    return all((a[p] is None) == (b[p] is None) and abs((a[p] or 0.0) - (b[p] or 0.0)) < SAME for p in a)


def _words(amounts: dict[str, Optional[float]]) -> str:
    return " and ".join(f"{fmt_amount(v)} {PERIOD_WORDS[p]}" for p, v in amounts.items() if v is not None) or "nothing"


def differences(outline: Outline, statements: Sequence[str], first: dict, second: dict,
                kept: Iterable[tuple[str, str]] = ()) -> list[Difference]:
    """`first` and `second` are `store.current_figures` of each reading; `kept` the (concept, period) pairs a
    person chose to keep."""
    kept, open_ = set(kept), {}
    for f in outline.fields.values():
        if f.statement not in statements or f.kind != LINE:
            continue
        a, b = {}, {}
        for p in PERIODS:
            key = (f.concept_uuid, p)
            if key in kept or _settled(first.get(key)):
                continue
            x, y = _value(first.get(key)), _value(second.get(key))
            if (x is None) != (y is None) or abs((x or 0.0) - (y or 0.0)) >= SAME:   # a blank is not a zero
                a[p], b[p] = x, y
        if a:
            open_[f.id] = (f, a, b)
    out = _moved(open_, outline)
    groups: dict[str, list] = {}
    for f, a, b in open_.values():
        groups.setdefault(outline.above(f).id, []).append((f, a, b))
    return out + [_one(outline, outline.get(face), group) for face, group in groups.items()]


def _moved(open_: dict, outline: Outline) -> list[Difference]:
    """Amounts only the first reading put in one field and only the second in another field of the same
    statement. Taken out of `open_`."""
    out = []
    for fid, (f, a, b) in list(open_.items()):
        if not _blank(b) or not any(a.values()):
            continue
        others = [oid for oid, (o, oa, ob) in open_.items() if o.statement == f.statement and oid != fid
                  and _blank(oa) and set(ob) == set(a) and _match(a, ob)]
        if len(others) != 1:   # with several, which one it moved to is a guess: each is shown as it is
            continue
        other = others[0]
        g = open_[other][0]
        out.append(Difference(f, f"A second, independent reading of the report put this amount in "
                                 f"\"{outline.person_name(g)}\" instead ({_words(a)}). Check which field fits it."))
        del open_[fid], open_[other]
    return out


def _one(outline: Outline, face, group: list) -> Difference:
    f, a, b = next((g for g in group if any(g[1].values())), group[0])
    if len(group) == 1:
        opposite = any(a.values()) and _match(a, {p: None if v is None else -v for p, v in b.items()})
        return Difference(f, "A second, independent reading of the report has "
                             + (f"the opposite sign here ({_words(b)}). Check the sign." if opposite else
                                f"{_words(b)} here, where this has {_words(a)}. Check the report."))
    listed = "; ".join(f"{outline.person_name(g)}: {_words(x)} here, {_words(y)} there" for g, x, y in group[:LISTED])
    more = f"; and {len(group) - LISTED} more" if len(group) > LISTED else ""
    return Difference(f, f"A second, independent reading of the report fills "
                         f"\"{outline.person_name(face)}\" differently. {listed}{more}. Check which is right.", several=True)


def leave(conn: sqlite3.Connection, run_id: int, entity: str, actor: str, statements: Sequence[str],
          found: Sequence[Difference]) -> int:
    """The comments of this comparison, replacing the open ones of an earlier one. Returns how many are open."""
    marks = ", ".join("?" * len(statements))
    for r in conn.execute(f"SELECT id FROM comments WHERE run_id = ? AND author_kind = 'agent' AND author_name = ? "
                          f"AND status = 'open' AND COALESCE(entity_scope, ?) = ? AND statement IN ({marks})",
                          (run_id, actor, entity, entity, *statements)).fetchall():
        comments.mark_done(conn, run_id, r["id"], actor)
    for d in found[:MOST]:
        comments.add_agent_comment(conn, run_id, actor, {
            "kind": "line", "statement": d.field.statement, "concept_uuid": d.field.concept_uuid, "period": None,
            "entity_scope": entity, "dimension_key": ""}, d.text[:comments.MAX_TEXT], several=d.several)
    if len(found) > MOST:
        rest = ", ".join(dict.fromkeys(str(d.field.name) for d in found[MOST:]))
        comments.add_agent_comment(conn, run_id, actor, {
            "kind": "statement", "statement": found[MOST].field.statement, "concept_uuid": None, "period": None,
            "entity_scope": entity, "dimension_key": ""},
            f"A second, independent reading of the report also differs in: {rest}."[:comments.MAX_TEXT])
    return len(found)
