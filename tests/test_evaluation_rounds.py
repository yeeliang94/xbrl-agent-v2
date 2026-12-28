"""A round is run, scored, settled and compared. The app itself is not started here: a finished run stands in."""
import json
import shutil

import openpyxl
import pytest

from app import db as app_db
from tests.evaluation_helpers import NOTES, RISK, db, make_filed_run, make_pdf, make_workbook, chosen_cells, reference
from evaluation import build, cases, compare, report, rounds, settle
from evaluation.cases import Problem
import evaluate  # noqa: E402

MODELS = {"reading": "m", "extraction": "m", "review": "m"}
_FILES: dict = {}


@pytest.fixture
def world(tmp_path, tmp_path_factory):
    """(data folder with one confirmed case, the person's amounts)."""
    if not _FILES:
        folder = tmp_path_factory.mktemp("filing")
        with db.connect() as conn:
            cells = chosen_cells(conn)
            make_workbook(conn, folder / "a.xlsx", cells)
            ref = reference.read(conn, folder / "a.xlsx")
        cells |= {k: (c.value, c.workbook_cell) for k, c in ref.figures.cells.items()
                  if c.value and k not in cells and not c.is_formula}
        make_pdf(folder / "a.pdf", ref.company, "31 December 2021", [v for v, _ in cells.values()])
        _FILES.update(folder=folder, cells=cells)
    data = cases.data_folder(tmp_path / "evaluation")
    shutil.copytree(_FILES["folder"], data / "inbox/one")
    with db.connect() as conn:
        build.add(conn, data)
    case = cases.load(data, "case-001")
    case.confirmed = True
    cases.save(data, case)
    return data, dict(_FILES["cells"])


def _round(data, label, run_ids, **row):
    """A round whose filings are runs already saved in this test's database."""
    out = data / "rounds" / label
    out.mkdir(parents=True)
    with db.connect() as conn:
        conn.execute("COMMIT")
        conn.execute("VACUUM INTO ?", (str(out / "xbrl.db"),))
        conn.execute("BEGIN")
    rows = [{"doc": "case-001", "attempt": i, "run_id": r, "outcome": "review_needed", "settings_models": MODELS,
             "code": {"commit": "abc"}, "setup_corrections": [], "questions": [], **row} for i, r in enumerate(run_ids, 1)]
    (out / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return out


def _wrong(cells, by=9.0):
    key = next(k for k in cells if k[1] == "CY")
    return {**cells, key: (cells[key][0] + by, "")}, key


def _answers(data, sheet, column, value):
    book = openpyxl.load_workbook(data / settle.SHEET)
    for row in book[sheet].iter_rows(min_row=2):
        row[column - 1].value = value(row) if callable(value) else value
    book.save(data / settle.SHEET)


def test_a_round_is_scored_and_a_failed_filing_counts_as_zero(world):
    data, cells = world
    good = make_filed_run(cells)
    _round(data, "one", [good])
    scored = rounds.score(data, "one")["filings"][0]
    assert scored["figures"]["recovered"] == scored["figures"]["correct"] == scored["notes"]["ready"] == 1.0
    _round(data, "two", [good], outcome="failed")
    failed = rounds.score(data, "two")["filings"][0]
    assert (failed["finished"], failed["figures"]["recovered"], failed["notes"]["kept"]) == (False, 0, 0)


def test_a_filing_that_never_started_is_listed_and_not_scored(world):
    data, cells = world
    out = _round(data, "one", [make_filed_run(cells)])
    late = {"doc": "case-001", "attempt": 2, "error": "Not started", "not_started": True}
    with (out / "results.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(late) + "\n")
    scored = rounds.score(data, "one")
    assert len(scored["filings"]) == 1 and "1 never started" in report.summary(scored)
    # Filed since, under the same label: the newer row counts.
    with (out / "results.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({**late, "error": "TimeoutError", "not_started": False}) + "\n")
    assert [f["finished"] for f in rounds.score(data, "one")["filings"]] == [True, False]


def test_the_same_label_files_only_what_never_started(world, monkeypatch, tmp_path):
    data, cells = world
    _round(data, "one", [make_filed_run(cells)])
    asked = []
    monkeypatch.setattr(rounds.benchmark, "file_batch", lambda *a, already, **k: asked.append(already))
    case = cases.load(data, "case-001")
    with pytest.raises(Problem, match="already has all of these"):
        rounds.run(data, "one", [case], models=MODELS, app_db=tmp_path / "none.db")
    rounds.run(data, "one", [case], models=MODELS, repeat=2, app_db=tmp_path / "none.db")
    assert asked == [{("case-001", 1)}]


def test_a_failed_filing_is_zero_in_every_table_and_a_corrected_one_needed_editing(world):
    data, cells = world
    run = make_filed_run(cells)
    _round(data, "one", [run], outcome="failed")
    statements = rounds.score(data, "one")["filings"][0]["figures"]["statements"].values()
    assert {s["correct"] for s in statements} == {0.0}
    _round(data, "two", [run])
    _round(data, "three", [run], setup_corrections=[{"field": "level"}])
    _round(data, "four", [run], outcome="partial")
    _round(data, "five", [run], questions=[{"field": "level", "value": "Company"}])
    scored = [rounds.score(data, label)["filings"][0] for label in ("two", "three", "four", "five")]
    assert [f["no_editing"] for f in scored] == [True, False, False, False]
    assert report.misses(rounds.score(data, "five")) == ["case-001 #1: asked a person about: level"]
    assert scored[0]["figures"]["not_read"] == 0   # mTool's own marker rows and repeated totals are nobody's entries


def test_an_invented_note_needs_editing_and_its_number_is_printed_only_when_it_is_one(world):
    data, cells = world
    extra = ("ABC Holdings Sdn Bhd", "Crypto", "Commitments", ["The Company holds 12,345 tokens in cold storage."])
    _round(data, "one", [make_filed_run(cells, [*NOTES, extra])])
    scored = rounds.score(data, "one")
    assert scored["filings"][0]["no_editing"] is False
    said, = report.misses(scored)
    assert said == "case-001 #1: a note with no plain number: not in the list of notes or the report"


def test_the_summary_and_the_misses_hold_no_name_amount_or_wording(world):
    data, cells = world
    changed, key = _wrong(cells)
    out = _round(data, "one", [make_filed_run(changed, [NOTES[0], ("2", "Trade receivables", "Trade and other receivables", [RISK])])])
    scored = rounds.score(data, "one")
    report.write(out, scored, {})
    said = (out / "summary.md").read_text(encoding="utf-8") + "\n".join(report.misses(scored))
    assert "Wrong amount" in said and "note 2: failed: Complete, Amounts right" in said
    for private in ("Test Sdn", "garden", "482,310", "482310", f"{changed[key][0]:.0f}", "Trade receivables, ", "furniture"):
        assert private not in said
    detail = openpyxl.load_workbook(out / "detail.xlsx")
    assert any("482,310" in str(r[5]) for r in detail["Words"].iter_rows(values_only=True))


def test_exam_misses_are_never_listed(world):
    data, cells = world
    case = cases.load(data, "case-001")
    case.group = cases.EXAM
    cases.save(data, case)
    out = _round(data, "one", [make_filed_run(_wrong(cells)[0])])
    scored = rounds.score(data, "one")
    report.write(out, scored, {})
    assert report.misses(scored) == [] and "case-001" not in report.summary(scored)
    assert openpyxl.load_workbook(out / "detail.xlsx")["Figures"].max_row == 1
    path, count = settle.write(data, "one", {})
    assert count == 0 and all(sheet.max_row == 1 for sheet in openpyxl.load_workbook(path))


def test_a_settled_disagreement_is_blind_kept_and_never_asked_twice(world):
    data, cells = world
    changed, key = _wrong(cells)
    _round(data, "one", [make_filed_run(changed)])
    rounds.score(data, "one")
    path, count = settle.write(data, "one", {})
    assert count == 1
    row = [c.value for c in openpyxl.load_workbook(path)["Pick"][2]]
    assert "app" not in " ".join(map(str, row)).lower() and "workbook" not in " ".join(map(str, row)).lower()
    app_says = f"{changed[key][0]:,.0f}"
    _answers(data, "Pick", 8, lambda r: "A" if r[5].value == app_says else "B")   # the app was right
    assert settle.read(data)[0] == 1
    scored = rounds.score(data, "one")["filings"][0]
    assert scored["figures"]["recovered"] == 1.0 and scored["before_settling"] < 1.0
    assert settle.write(data, "one", {})[1] == 0
    # A different wrong amount is a new question.
    _round(data, "two", [make_filed_run(_wrong(cells, 50.0)[0])])
    rounds.score(data, "two")
    assert settle.write(data, "two", {})[1] == 1


def test_a_changed_answer_replaces_the_old_one(world):
    data, cells = world
    changed, key = _wrong(cells)
    odd = [(*n[:3], [*n[3], "This line was typed by the reviewer of the report and nobody else at all."]) if n[0] == "1"
           else (*n[:2], "Commitments", n[3]) if n[0] == "3" else n for n in NOTES]
    _round(data, "one", [make_filed_run(changed, odd)])
    rounds.score(data, "one")
    settle.write(data, "one", {})
    app_says = f"{changed[key][0]:,.0f}"
    names = json.loads((data / "rounds/one" / settle.KEY).read_text(encoding="utf-8"))

    def whose(side):
        return lambda r: names[r[0].value]["app_is"] if side == "app" else {"A": "B", "B": "A"}[names[r[0].value]["app_is"]]

    def answer(side, words):
        _answers(data, "Pick", 8, whose(side))
        _answers(data, "Words", 6, words)
        assert settle.read(data)[2] == []
        scored = rounds.score(data, "one")["filings"][0]
        placed = next(n for n in scored["notes"]["rows"] if n["number"] == "3")["checks"]["placed"]
        added = next(n for n in scored["notes"]["rows"] if n["number"] == "1")["checks"]["nothing_added"]
        return [r["app"] for r in scored["figures"]["rows"]], placed, added
    assert answer("app", "Yes") == ([], True, True)
    assert answer("workbook", "No") == ([float(app_says.replace(",", ""))], False, False)
    assert answer("app", "Yes") == ([], True, True)
    # Neither field was right: both are remembered as wrong, and a third is not known to be.
    _answers(data, "Pick", 8, "Neither")
    settle.read(data)
    field = {n["number"]: n for n in rounds.score(data, "one")["filings"][0]["notes"]["rows"]}["3"]
    assert field["checks"]["placed"] is False and len(json.loads((data / "cases/case-001/settled.json").read_text())["notes"]["3"]["wrong_fields"]) == 2


def test_an_answer_about_two_fields_survives_a_later_one_about_either():
    pair = {"cells": ["a", "b"], "app": {"a": 5.0, "b": None}, "workbook": {"a": None, "b": 5.0}}
    settled = settle._settle_figure([], pair, [pair["app"]], [pair["workbook"]], None)
    one = {"cells": ["a"], "app": {"a": 6.0}, "workbook": {"a": 5.0}}
    settled = settle._settle_figure(settled, one, [one["workbook"]], [one["app"]], None)
    assert settled[0]["cells"] == ["b"] and settled[0]["accepted"] == [{"b": None}] and settled[1]["accepted"] == [{"a": 5.0}]


def test_answers_not_taken_yet_are_never_overwritten(world):
    data, cells = world
    _round(data, "one", [make_filed_run(_wrong(cells)[0])])
    rounds.score(data, "one")
    settle.write(data, "one", {})
    settle.write(data, "one", {})   # nothing typed: free to write again
    _answers(data, "Pick", 8, "Both")
    with pytest.raises(Problem, match="not taken yet"):
        settle.write(data, "one", {})
    settle.read(data)
    settle.write(data, "one", {})


def test_a_spot_check_answered_no_changes_the_score(world):
    data, cells = world
    _round(data, "one", [make_filed_run(cells)])
    before = rounds.score(data, "one")["filings"][0]["figures"]
    settle.write(data, "one", {})
    _answers(data, "Spot checks", 6, lambda r: "No" if r[0].row <= 3 else "Yes")
    _answers(data, "Spot checks", 7, lambda r: 5.0 if r[0].row == 2 else None)
    assert settle.read(data)[:2] == (2, 2)
    after = rounds.score(data, "one")["filings"][0]["figures"]
    assert [r["workbook"] for r in after["rows"]] == [5.0]                    # the amount given is now the right one
    assert after["should_be_filled"] == before["should_be_filled"] - 1        # the other is known by nobody, so left out
    _answers(data, "Spot checks", 6, "Yes")   # looked at again: both were right after all
    settle.read(data)
    assert rounds.score(data, "one")["filings"][0]["figures"]["rows"] == []


def test_two_cells_with_one_label_are_two_items_that_say_which_is_which(world):
    data, cells = world
    out = _round(data, "one", [make_filed_run(cells)])
    scored = rounds.score(data, "one")
    figures_ = scored["filings"][0]["figures"]
    same = {"statement": "SOCIE", "field": "Balance at beginning of period", "entity": "Company", "year": "PY"}
    figures_["agreeing"] = [{**same, "key": f"u{i}|PY|Company|", "column": c, "value": v}
                            for i, (c, v) in enumerate((("Issued capital", 100.0), ("Retained earnings", 200.0)))]
    row = {**same, "kind": "different", "app": 1.0, "workbook": 2.0, "page": 3, "flagged": False}
    figures_["rows"] = [{**row, "key": f"w{i}|PY|Company|", "column": c} for i, c in enumerate(("Issued capital", "Retained earnings"))]
    figures_["statements"]["SOCIE"] = {"app_filled": 2}
    cases.write_json(out / "scores.json", scored)
    settle.write(data, "one", {})
    book = openpyxl.load_workbook(data / settle.SHEET)
    for sheet in ("Pick", "Spot checks"):
        rows = list(book[sheet].iter_rows(min_row=2, values_only=True))
        assert len({r[0] for r in rows}) == 2 and {r[2].split(", ")[1] for r in rows} == {
            "Issued capital (Company)", "Retained earnings (Company)"}
    key = cases.read_json(out / settle.KEY)
    assert sorted(i["cells"][0] for i in key.values() if i["kind"] == "spot") == ["u0|PY|Company|", "u1|PY|Company|"]
    _answers(data, "Spot checks", 6, "No")
    _answers(data, "Spot checks", 7, "nan")
    assert len(settle.read(data)[2]) == 2   # not a number, so not taken


def test_the_workbook_being_right_is_remembered_as_judged(world):
    data, cells = world
    changed, key = _wrong(cells)
    _round(data, "one", [make_filed_run(changed)])
    rounds.score(data, "one")
    settle.write(data, "one", {})
    _answers(data, "Pick", 8, lambda r: "B" if r[5].value == f"{changed[key][0]:,.0f}" else "A")
    settle.read(data)
    assert rounds.score(data, "one")["filings"][0]["figures"]["recovered"] < 1.0
    assert settle.write(data, "one", {})[1] == 0


def test_neither_with_the_right_amount_makes_both_wrong(world):
    data, cells = world
    changed, key = _wrong(cells)
    _round(data, "one", [make_filed_run(changed)])
    rounds.score(data, "one")
    settle.write(data, "one", {})
    _answers(data, "Pick", 8, "Neither")
    _answers(data, "Pick", 9, 123.0)
    assert settle.read(data)[0] == 1
    row, = rounds.score(data, "one")["filings"][0]["figures"]["rows"]
    assert row["workbook"] == 123.0
    _answers(data, "Pick", 9, 456.0)          # typed wrong the first time
    settle.read(data)
    settled, = json.loads((data / "cases/case-001/settled.json").read_text(encoding="utf-8"))["figures"]
    assert [list(a.values()) for a in settled["accepted"]] == [[456.0]]


def test_settled_words_stop_counting(world):
    data, cells = world
    odd = [(*n[:3], [*n[3], "This line was typed by the reviewer of the report and nobody else at all."]) if n[0] == "1"
           else n for n in NOTES]
    _round(data, "one", [make_filed_run(cells, odd)])
    assert rounds.score(data, "one")["filings"][0]["notes"]["ready"] == 0.75
    settle.write(data, "one", {})
    _answers(data, "Words", 6, "Yes")
    settle.read(data)
    assert rounds.score(data, "one")["filings"][0]["notes"]["ready"] == 1.0


def test_a_case_that_changed_is_not_scored(world):
    data, cells = world
    _round(data, "one", [make_filed_run(cells)])
    (data / "cases/case-001/filled.xlsx").write_bytes(b"other")
    scored = rounds.score(data, "one")
    assert scored["filings"] == [] and "changed" in scored["not_scored"][0]["reason"]


# Before anything is uploaded ----------------------------------------------------

def test_client_filings_are_refused_without_the_gateway(world):
    data, _ = world
    case = cases.load(data, "case-001")
    check = rounds.gateway_only([case])
    with pytest.raises(Problem, match="nothing was uploaded"):
        check({"route": "direct"})
    check({"route": "gateway"})
    case.source = cases.TEST
    rounds.gateway_only([case])({"route": "direct"})


def test_a_round_starts_with_the_apps_own_settings_and_firm_guidance(tmp_path):
    with db.connect() as conn:
        conn.execute("INSERT INTO settings(key, value_json, updated_at) VALUES ('models', '{\"reading\": \"x\"}', 'now')")
        conn.execute("INSERT INTO companies(name, created_at) VALUES ('Client', 'now')")
        conn.execute("UPDATE guidance_versions SET lines_json = '[\"ours\"]'")
        conn.execute("INSERT INTO guidance_versions(company_id, version, lines_json, saved_by, saved_at, source) "
                     "SELECT id, 1, '[]', 'a', 'now', 'typed' FROM companies")
    real = app_db.db_path()
    with rounds.output_folder(tmp_path / "round"):
        assert rounds._like_the_app(real) == {"settings": 1, "guidance_versions": 1}
        with db.connect() as conn:
            assert conn.execute("SELECT value_json FROM settings").fetchone()[0] == '{"reading": "x"}'
            assert conn.execute("SELECT lines_json FROM guidance_versions").fetchall()[0][0] == '["ours"]'
            assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0   # no client's name is copied
    assert app_db.db_path() == real


def test_a_report_never_goes_through_a_proxy(monkeypatch, tmp_path):
    """The private server is on this machine; a company's proxy must not see what is sent to it."""
    import httpx
    import benchmark
    asked = []
    monkeypatch.setattr(benchmark, "_start_server", lambda out: (None, "http://127.0.0.1:1"))
    monkeypatch.setattr(benchmark, "_stop_server", lambda proc: None)
    monkeypatch.setattr(httpx.Client, "__init__", lambda self, **k: asked.append(k) or (_ for _ in ()).throw(RuntimeError))
    with pytest.raises(RuntimeError):
        benchmark.file_batch(tmp_path, {}, models={})
    assert asked[0]["trust_env"] is False


def test_the_setup_follows_the_workbook_and_records_each_correction():
    import _benchmark
    from tests.test_benchmark import MAP, SUGGESTED
    key = {"standard": "MFRS", "level": "Company", "unit": "RM", "year_end": "2025-03-31", "first_statements": True,
           "policies": "by_topic", "layouts": {"SOFP": "CuNonCu", "SOCI": "NetOfTax"}}
    body, corrections = _benchmark.confirmed_setup(SUGGESTED, MAP, key)
    sofp, soci = body["statements"]
    assert (sofp["layout"], sofp["included"]) == ("CuNonCu", True)
    assert soci["included"] is False   # the Reader found no page for it, so it is scored as missed
    assert (body["first_statements"], body["policies"]) == (True, "by_topic")
    assert [c["field"] for c in corrections] == ["first_statements", "SOFP", "SOCI"]


# Comparing -----------------------------------------------------------------------

def _scored(label, values, wrong=()):
    return {"label": label, "filings": [
        {"case": f"case-{i:03d}", "company": f"company {i}", "finished": True, "commit": "a", "changed_code": False, "models": MODELS,
         "figures": {"recovered": v, "correct": v, "safe": v, "wrong_not_flagged": sum(c == i for c in wrong)},
         "notes": {"kept": v, "placed": v, "nothing_added": v}} for i, v in enumerate(values, 1)]}


def test_a_steady_gain_is_better_noise_is_cannot_tell_and_a_loss_is_worse():
    old = [0.90, 0.80, 0.95, 0.70, 0.85, 0.60]
    assert compare.compare(_scored("a", old), _scored("b", [v + 0.04 + i / 500 for i, v in enumerate(old)]))["overall"] == "better"
    assert compare.compare(_scored("a", old), _scored("b", [0.94, 0.77, 0.93, 0.74, 0.86, 0.58]))["overall"] == "cannot tell"
    assert compare.compare(_scored("a", old), _scored("b", [v - 0.05 for v in old]))["overall"] == "worse"
    assert compare.compare(_scored("a", old[:3]), _scored("b", [1.0] * 3))["overall"] == "cannot tell"   # too few


def test_more_wrong_figures_nobody_was_pointed_to_block_a_gain_and_fewer_do_not():
    old, new = [0.5] * 6, [0.6, 0.61, 0.62, 0.6, 0.6, 0.6]
    result = compare.compare(_scored("a", old, [1]), _scored("b", new, [1, 2]))
    assert (result["unflagged"], result["blocked"], result["overall"]) == ([1, 2], True, "cannot tell")
    assert "went up" in report.comparison(result)
    # Fifteen before and one after is a gain, though that one is in a filing that had none.
    assert compare.compare(_scored("a", old, [1, 2, 3] * 5), _scored("b", new, [4]))["overall"] == "better"
    # Wrong in one try before and in both now: the same cell, twice as often.
    twice = [{**_scored("x", v, w)["filings"][0], "attempt": i} for v, w, i in ((new, [1], 1), (new, [], 2))]
    before, after = _scored("a", old), _scored("b", new, [1])
    before["filings"][0:1] = twice
    after["filings"].append(after["filings"][0])
    assert compare.compare(before, after)["blocked"] is True
    # One in 15 tries before, one in 14 now: a small rise is still a rise.
    many = [_scored(x, v, w) for x, v, w in (("a", old, [1]), ("b", new, [1]))]
    for scored, tries in zip(many, (15, 14)):
        clean = {**scored["filings"][0], "figures": {**scored["filings"][0]["figures"], "wrong_not_flagged": 0}}
        scored["filings"] += [clean] * (tries - 1)
    assert compare.compare(*many)["overall"] == "cannot tell"
    # A filing that failed has no wrong figure. That is no improvement.
    broken = _scored("b", new, [2])
    broken["filings"][0]["finished"] = False
    assert compare.compare(_scored("a", old, [1]), broken)["blocked"] is True
    # One that finishes for the first time is a gain even with a wrong figure, which is said beside the verdict.
    failed = _scored("a", old)
    failed["filings"][0]["finished"] = False
    result = compare.compare(failed, _scored("b", new, [1]))
    assert (result["overall"], result["unflagged"], result["unflagged_first_time"]) == ("better", [0, 0], 1)
    assert "1 more on filings that finished only in the new one" in report.comparison(result)


def test_one_companys_filings_count_once_and_a_side_measure_alone_is_no_gain():
    old, new = _scored("a", [0.5] * 6), _scored("b", [0.6] * 6)
    assert compare.compare(old, new)["overall"] == "better"
    for scored in (old, new):
        for f in scored["filings"]:
            f["company"] = "same"
    assert compare.compare(old, new)["measures"]["Figures recovered"]["companies"] == 1
    assert compare.compare(old, new)["overall"] == "cannot tell"
    old, new = _scored("a", [0.5] * 6), _scored("b", [0.5] * 6)
    for f in new["filings"]:
        f["notes"]["placed"] = 0.7
    result = compare.compare(old, new)
    assert (result["measures"]["Notes in the right field"]["verdict"], result["overall"]) == ("better", "cannot tell")
    for f in new["filings"]:
        f["notes"]["placed"] = 0.3
    assert compare.compare(old, new)["overall"] == "worse"


def test_the_commands_score_settle_and_compare(world, capsys):
    data, cells = world
    run = make_filed_run(cells)
    _round(data, "one", [run])
    _round(data, "two", [run])
    for command in (["score", "one"], ["misses", "one"], ["settle", "one"], ["settled"], ["compare", "one", "two"]):
        assert evaluate.main([*command, "--data", str(data)]) == 0, capsys.readouterr().err
    assert "cannot tell" in capsys.readouterr().out
    assert evaluate.main(["score", "none", "--data", str(data)]) == 1
