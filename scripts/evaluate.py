"""Measure the app on filings people have already filed. The guide is docs/evaluation-guide.md.

    evaluate.py add                      turn the PDFs and workbooks in the inbox into cases
    evaluate.py confirm                  take the answers typed in cases.xlsx
    evaluate.py list                     the cases, by number
    evaluate.py run --label NAME         file the cases through the app, then score them (costs money)
    evaluate.py score NAME               score a round again, with the newest settled answers (free)
    evaluate.py misses NAME              what went wrong, with no amounts or wording
    evaluate.py settle NAME              write settle.xlsx: where the app and the workbook disagree
    evaluate.py settled                  take the answers typed in settle.xlsx
    evaluate.py compare OLD NEW          better, worse or cannot tell

Every command needs the data folder: --data FOLDER, or XBRL_EVAL_DIR. It holds client files, so it must be outside
the repository. What this prints is case numbers, SSM field names and counts. Never a name, an amount or wording: an
unexpected error goes to errors.log in the data folder, because its text may quote a document.
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from contextlib import closing
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from evaluation.cases import (CLIENT, EXAM, PRACTICE, TEST, Problem, data_folder, load_all,  # noqa: E402
                              own_temporary_files, usable)

from app.db import db_path  # noqa: E402


def _args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument("--data", default=os.environ.get("XBRL_EVAL_DIR"), help="the data folder, outside the repository")
    sub = p.add_subparsers(dest="command", required=True)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=text, parents=[where])
    command("add", "build cases from the inbox").add_argument(
        "--test", action="store_true", help="made-up or public reports: they may run without the company gateway")
    command("confirm", "take the answers in cases.xlsx")
    command("list", "the cases by number")
    run = command("run", "file cases through the app and score them")
    run.add_argument("--label", required=True)
    run.add_argument("--group", choices=(PRACTICE, EXAM, "all"), default=PRACTICE)
    run.add_argument("--cases", help="only these, separated by commas")
    run.add_argument("--repeat", type=int, default=1)
    run.add_argument("--parallel", type=int, default=1)
    run.add_argument("--model", help="one model for reading, extraction and review; else the app's own settings")
    run.add_argument("--timeout-minutes", type=float, default=90)
    command("score", "score a round again").add_argument("label")
    misses = command("misses", "what went wrong, without amounts")
    misses.add_argument("label")
    misses.add_argument("--case")
    command("settle", "write the sheet of disagreements").add_argument("label")
    command("settled", "take the answers in settle.xlsx")
    compare = command("compare", "compare two rounds")
    compare.add_argument("old")
    compare.add_argument("new")
    args = p.parse_args(argv)
    if not args.data:
        p.error("Say where the data folder is: --data FOLDER, or set XBRL_EVAL_DIR.")
    return args


def _catalogue():
    """The app's database of templates, kept in the data folder for reading workbooks."""
    from app import db
    from app.catalog import loader
    db.init_db()
    loader.load_catalogue()
    return db.connect()


def _add(data: Path, args) -> None:
    from evaluation import build
    with _catalogue() as conn:
        report = build.add(conn, data, TEST if args.test else CLIENT)
    print(f"{len(report.built)} case(s) built. {len(report.waiting)} file(s) left in the inbox.")
    for case in report.built:
        print(f"{case.id}: {case.standard} {case.level}, {case.unit}, {case.pages} pages, {len(case.notes)} notes listed, "
              f"{case.group}{', has a problem to look at' if case.problems else ''}"
              f"{', marked as a test report: it may run without the company gateway' if case.source == TEST else ''}")
    print(f"Open {build.SHEET} in the data folder. Check each pair and its notes, answer the last column, then run confirm.")


def _confirm(data: Path, args) -> None:
    from evaluation import build
    done, wrong = build.read_sheet(data)
    print(f"{len(done)} case(s) confirmed.")
    print("\n".join(wrong))


def _list(data: Path, args) -> None:
    for case in load_all(data):
        tags = case.tags()
        print(f"{case.id}: {case.group}, {tags['standard']} {tags['level']}, {tags['source']}, {tags['length']}, "
              f"{usable(case, data) or 'ready'}")


def _names(data: Path, label: str) -> dict[str, str]:
    """Note field labels, for the person's sheets."""
    from evaluation import rounds
    with closing(rounds.read_only(rounds.folder_of(data, label) / "xbrl.db")) as conn:
        names = {r[0]: r[1] for r in conn.execute("SELECT node_uuid, label FROM notes_nodes")}
        names.update((r[0], r[1]) for r in conn.execute("SELECT concept_uuid, canonical_label FROM concept_nodes"))
    return names


def _scored(data: Path, label: str) -> dict:
    """The round scored again, with all three of its outputs written together."""
    from evaluation import report, rounds
    scored = rounds.score(data, label)
    report.write(rounds.folder_of(data, label), scored, _names(data, label))
    return scored


def _write_up(data: Path, label: str) -> None:
    from evaluation import report
    print(report.summary(_scored(data, label)))
    print("summary.md and detail.xlsx are in the round's folder.")


def _run(data: Path, args) -> None:
    from evaluation import rounds
    ready = {c.id: c for c in load_all(data) if usable(c, data) is None}
    if args.cases:
        wanted = [c.strip() for c in args.cases.split(",") if c.strip()]
        if unknown := [c for c in wanted if c not in ready]:
            raise Problem(f"Not ready to run: {', '.join(unknown)}.")
        chosen = [ready[c] for c in wanted]
    else:
        chosen = [c for c in ready.values() if args.group in ("all", c.group)]
    rounds.run(data, args.label, chosen, models=dict.fromkeys(("reading", "extraction", "review"), args.model),
               repeat=args.repeat, parallel=args.parallel, timeout_minutes=args.timeout_minutes, app_db=args.app_db)
    _write_up(data, args.label)


def _score(data: Path, args) -> None:
    _write_up(data, args.label)


def _misses(data: Path, args) -> None:
    from evaluation import cases, report, rounds
    scored = cases.read_json(rounds.folder_of(data, args.label) / "scores.json")
    if scored is None:
        raise Problem("Score the round first.")
    print("\n".join(report.misses(scored, args.case)) or "Nothing went wrong in the practice cases.")


def _settle(data: Path, args) -> None:
    from evaluation import settle
    _scored(data, args.label)
    path, count = settle.write(data, args.label, _names(data, args.label))
    print(f"{count} disagreement(s) to settle. Open {path.name} in the data folder, answer it, then run settled.")


def _settled(data: Path, args) -> None:
    from evaluation import settle
    kept, bad, wrong = settle.read(data)
    print(f"{kept} answer(s) kept. Score the round again to use them.")
    if bad:
        print(f"{bad} spot check(s) were answered No: the app and the workbook were wrong together. Where you gave the right "
              "amount it is used; the rest are left out of the score.")
    print("\n".join(wrong))


def _compare(data: Path, args) -> None:
    from evaluation import compare, report, rounds
    result = compare.compare(_scored(data, args.old), _scored(data, args.new))
    text = report.comparison(result)
    report.write_text_atomic(rounds.folder_of(data, args.new) / f"against-{args.old}.md", text)
    print(text)


def _log_error(data: Path, command: str) -> bool:
    try:
        with (data / "errors.log").open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {command}\n{traceback.format_exc()}\n")
    except OSError:   # held open: the error must still not reach the terminal
        return False
    return True


def main(argv=None) -> int:
    args = _args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):   # a Windows terminal may not hold every character
            stream.reconfigure(encoding="utf-8", errors="replace")
    data = None
    try:
        data = data_folder(args.data)
        if elsewhere := dotenv_values(ROOT / ".env").get("XBRL_OUTPUT_DIR"):   # the app may keep its database there
            os.environ.setdefault("XBRL_OUTPUT_DIR", elsewhere)
        args.app_db = db_path()
        os.environ["XBRL_OUTPUT_DIR"] = str(data)   # the app's safe-path helpers then allow the data folder
        with own_temporary_files(data):
            {"add": _add, "confirm": _confirm, "list": _list, "run": _run, "score": _score, "misses": _misses,
             "settle": _settle, "settled": _settled, "compare": _compare}[args.command](data, args)
    except Problem as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - its text may hold a client's file name or a report's words
        kept = _log_error(data, args.command) if data else False
        print(f"Something went wrong ({type(exc).__name__}). " + ("The details are in errors.log in the data folder." if kept else
              "The details could not be written to errors.log. Close it if it is open, then run this again."), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
