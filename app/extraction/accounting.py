"""The figures agent's account of the printed lines: what its saved figures
stand for, worked out by the code, and what it explained itself.

`account` works the whole account out again from what is saved now, so it is
never out of date and the agent never repeats a line it saved.
"""
from __future__ import annotations

from pydantic_ai import RunContext

from app import db
from app.extraction import coverage
from app.extraction.coverage import CoverageLine
from app.extraction.outline import HEADING
from app.extraction.state import FiguresDeps
from app.figures import store
from app.figures.sums import fmt_amount
from app.reading.map_schema import statement_name
from app.utils.words import counted


def _current(deps: FiguresDeps) -> dict[tuple[str, str], dict]:
    with db.connect() as conn:
        return store.current_figures(conn, deps.run_id, deps.entity)


def _saved_lines(deps: FiguresDeps) -> list[coverage.SavedLine]:
    """The printed lines behind the figures saved now on this run's own fields."""
    out = []
    with db.connect() as conn:
        for r in conn.execute("SELECT f.concept_uuid, l.printed_label, l.page, l.amount FROM figure_lines l "
                              "JOIN figures f ON f.id = l.figure_id WHERE f.run_id = ? AND f.entity_scope = ? "
                              "AND (f.value IS NOT NULL OR f.stated_value IS NOT NULL) ORDER BY l.id",
                              (deps.run_id, deps.entity)):
            f = deps.outline.for_uuid(r["concept_uuid"])
            if deps.owns(f):
                out.append(coverage.SavedLine(f.id, r["printed_label"], r["page"], r["amount"]))
    return out


def _problems(deps: FiguresDeps, report: list[CoverageLine]) -> list[str]:
    out = []
    held = {uuid for (uuid, _), r in _current(deps).items()
            if r["value"] is not None or r["stated_value"] is not None}
    for line in report:
        if line.action == "skipped" and not line.reason.strip():
            out.append(f"{line.label!r} is skipped with no reason; give one.")
        if line.action == "written" and not line.fields:
            out.append(f"{line.label!r} is written, so name the field ids it went into.")
        for fid in line.fields:
            f = deps.outline.get(fid)
            if not deps.owns(f):
                out.append(f"{line.label!r} names {fid}, which is not a field id in the outline.")
            elif f.concept_uuid not in held:
                out.append(f"{line.label!r} names {f.id} {f.name}, but nothing is saved there.")
    return out


def _face_of(deps: FiguresDeps, field_id: str):
    """The face field a field ends up in: itself if on the face, else the nearest total above it on the face."""
    f = deps.outline.get(field_id)
    face = deps.outline.above(f) if f is not None else None
    return face if face is not None and face.on_face else None


def _grid_cell(field) -> bool:
    """An equity-grid cell (`CE-6-C`): its rows are movements the report prints once per year's block, so
    two printed lines landing in one cell are the same movement in two years, not two face lines."""
    return field.id.count("-") >= 2


def _amounts(face, saved: dict) -> str:
    years = [(word, (saved.get((face.concept_uuid, period)) or {}).get("value"))
             for period, word in (("CY", "this year"), ("PY", "last year"))]
    shown = [f"{fmt_amount(v)} {word}" for word, v in years if v is not None]
    return f", so the filed face shows {' and '.join(shown)} on a line the report never prints" if shown else ""


def _empty_beside(deps: FiguresDeps, face, saved: dict) -> list[str]:
    """Face fields under the same total as `face` that hold nothing yet: where a separately printed line
    could go instead."""
    held = {uuid for (uuid, _), r in saved.items() if r.get("value") is not None}
    total = face.used_by[0] if face.used_by else None   # the nearest total that adds it up
    return [f.name for f in deps.outline.fields.values()
            if total and f.on_face and f.kind != HEADING and f.used_by[:1] == [total] and f.id != face.id
            and f.concept_uuid not in held and not _grid_cell(f)]


def shared_face_fields(deps: FiguresDeps, lines: list[CoverageLine], saved: dict | None = None) -> list[str]:
    """Advice, never a refusal: separately printed lines that all end up in one face field.
    Right when the template's face is coarser than the report's; wrong when one of them has a
    face field of its own (v2 live runs, 18 and 30 November 2026: a separately printed deferred income
    was folded into payables, and no check can see it because every total stays the same). The advice
    shows what the filed face now says and the empty face fields beside it, so the agent can see the
    consequence and the alternatives. `saved`: the agent's current figures by (concept, period)."""
    saved = saved or {}
    by_face: dict[str, list[str]] = {}
    for line in lines:
        if line.action != "written" or line.page not in deps.statement_pages:
            continue
        faces = {face.id for face in (_face_of(deps, fid) for fid in line.fields)
                 if face is not None and not _grid_cell(face)}
        for face_id in faces:
            by_face.setdefault(face_id, []).append(line.label)
    out = []
    for face_id, labels in by_face.items():
        if len(set(labels)) > 1:
            face = deps.outline.get(face_id)
            beside = _empty_beside(deps, face, saved)
            more = f" ... and {len(beside) - 8} more" if len(beside) > 8 else ""
            options = (f" Face fields beside it that hold nothing: {', '.join(beside[:8])}{more}." if beside else "")
            out.append(f"{', '.join(repr(x) for x in dict.fromkeys(labels))} are printed as separate face lines but "
                       f"all end up in {face.id} {face.name}{_amounts(face, saved)}. That is right only when no face "
                       f"field covers one of them.{options} Check what the notes say each line is against those "
                       "definitions.")
    return out


def skipped_with_amounts(deps: FiguresDeps, lines: list[CoverageLine], printed: list) -> list[str]:
    """Advice: a statement line printed with amounts that the agent skipped. A printed total skipped
    because "the template works it out" never reaches the checks, so a report total that disagrees
    with the template's sum showed as passed (v2 live run, 30 November 2026: Total liabilities)."""
    out = []
    for line in lines:
        if line.action != "skipped" or line.page not in deps.statement_pages:
            continue
        if any(p.page == line.page and coverage.same_line(p.label, line.label) for p in printed):
            out.append(f"{line.label!r} (page {line.page}) is printed with amounts but skipped. If it is a total, "
                       "save its printed amount on the field it totals with total \"printed\", so the checks "
                       "compare it with the template's sum and a person sees any difference; skipping is right "
                       "only for a line of a statement you do not fill.")
    return out


def statements_of(deps: FiguresDeps, line: CoverageLine) -> set[str]:
    """The statements a coverage line is for: those of the fields it names (a line on a page that holds two
    statements may name fields of both), else those printed on its page."""
    named = {f.statement for f in (deps.outline.get(fid) for fid in line.fields) if deps.owns(f)}
    return named or {s for s in deps.statements if line.page in deps.pages_of.get(s, [])}


def _on_pages(deps: FiguresDeps, statement: str, lines: list) -> list:
    pages = set(deps.pages_of.get(statement, []))
    return [p for p in lines if p.page in pages]


def _per_statement(deps: FiguresDeps, printed: list, missing: list) -> list[str]:
    """One line per statement filled: how many of its printed lines are accounted for."""
    out = []
    for statement in deps.statements:
        mine, open_here = _on_pages(deps, statement, printed), _on_pages(deps, statement, missing)
        out.append(f"- {statement}: {len(mine) - len(open_here)} of {len(mine)} printed lines accounted for."
                   if mine else f"- {statement}: the code found no table lines on its pages.")
    return out


def account(deps: FiguresDeps, told: bool = True) -> list[str]:
    """Work out the account from what is saved now and what the agent explained, keep it on `deps`, and return
    it in words: what is still open, then advice not given before. `told` is False when the agent is not shown
    the words, so the advice is still to come."""
    printed = coverage.printed_lines(deps.contents, deps.statement_pages)
    saved, left = coverage.from_figures(printed, _saved_lines(deps))
    explained = deps.explained
    missing = coverage.unaccounted(left, explained)
    problems = _problems(deps, explained)
    lines = saved + explained
    touched = {s for line in lines for s in statements_of(deps, line)}
    # Covered: something is saved or explained, and that is most of what its pages print. A few lines left open
    # and named in the finish still end the work; a statement hardly begun does not.
    deps.covered = {s for s in touched if not (on := _on_pages(deps, s, printed))
                    or 2 * len(_on_pages(deps, s, missing)) < len(on)}
    problems += [f"Nothing is saved or explained yet from the pages of the {statement_name(s)}."
                 for s in deps.statements if s not in touched]
    deps.coverage = [line.model_dump() for line in lines]
    deps.coverage_open = [coverage.describe(m, printed) for m in missing] + problems
    if not printed:
        out = ["The code found no table lines on the statement pages to compare with what you saved."]
    elif not deps.coverage_open:
        out = [f"Every printed line is accounted for: {len(printed)} on the statement pages."]
    else:
        out = [f"{len(printed) - len(missing)} of {len(printed)} printed lines are accounted for."]
    if len(deps.statements) > 1 and printed:
        out += _per_statement(deps, printed, missing)
    if missing:
        out += ["Printed lines no saved figure stands for (save each, or explain it with report_coverage):",
                *[f"- {coverage.describe(m, printed)}" for m in missing]]
    if problems:
        out += ["To correct:", *[f"- {p}" for p in problems]]
    advice = [a for a in shared_face_fields(deps, lines, _current(deps)) + skipped_with_amounts(deps, explained, printed)
              if a not in deps.coverage_advice]
    if told:
        deps.coverage_advice.update(advice)
    if advice:
        out += ["To look at once (advice):", *[f"- {a}" for a in advice]]
    return out


def report_coverage(ctx: RunContext[FiguresDeps], lines: list[CoverageLine]) -> str:
    """Explain the printed lines run_checks lists as left: each one skipped (with the reason) or written (with
    the field ids that hold it, when it was saved under other words). Lines you saved need no entry, and what
    you explained before is kept; naming a line again replaces its explanation."""
    deps = ctx.deps
    again = {(line.page, coverage.normalise(line.label)) for line in lines}
    deps.explained = [e for e in deps.explained if (e.page, coverage.normalise(e.label)) not in again] + lines
    out = account(deps)
    written = sum(1 for line in deps.coverage if line["action"] == "written")
    deps.event("coverage", f"Coverage: {counted(written, 'printed line')} written, "
                           f"{len(deps.coverage) - written} skipped, {len(deps.coverage_open)} still open.",
               {"written": written, "skipped": len(deps.coverage) - written, "open": len(deps.coverage_open)})
    return "\n".join(out)
