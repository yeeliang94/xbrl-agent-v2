"""PDFs and filled workbooks become cases without guessing, and client files stay out of the repository."""
import shutil

import openpyxl
import pytest

from app.utils.paths import PROJECT_ROOT
from tests.evaluation_helpers import NOTES, TEMPLATE, chosen_cells, db, make_pdf, make_workbook, reference
from tests.mtool_fill_helpers import GENUINE, setup_of
from evaluation import build, cases
from evaluation.cases import Case, Problem
import evaluate  # noqa: E402  (scripts/ is on the path once the helpers are in)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    return {"folder": tmp_path_factory.mktemp("filing")}


@pytest.fixture
def data(tmp_path, monkeypatch, made):
    """A data folder with one made-up filing beside it: `data.pdf` and `data.book` are ready to drop in."""
    folder = cases.data_folder(tmp_path / "evaluation")
    pdf, book = made["folder"] / "source.pdf", made["folder"] / "filled.xlsx"
    if not pdf.exists():
        with db.connect() as conn:
            cells = chosen_cells(conn)
            make_workbook(conn, book, cells)
            made["ref"] = reference.read(conn, book)
        make_pdf(pdf, made["ref"].company, "31 December 2021", [v for v, _ in cells.values()])
    monkeypatch.setattr(cases, "PDF_MADE", pdf, raising=False)
    monkeypatch.setattr(cases, "BOOK_MADE", book, raising=False)
    return folder


def _drop(data, pdf_to, book_to):
    for source, to in ((cases.PDF_MADE, pdf_to), (cases.BOOK_MADE, book_to)):
        if to:
            (data / "inbox" / to).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, data / "inbox" / to)


def _add(data):
    with db.connect() as conn:
        return build.add(conn, data)


def _answer(data, answer, notes=None):
    book = openpyxl.load_workbook(data / build.SHEET)
    for row in book["Cases"].iter_rows(min_row=2):
        row[len(build.CASE_HEAD) - 1].value = answer
    if notes:
        notes(book["Notes"])
    book.save(data / build.SHEET)


@pytest.mark.parametrize("template", GENUINE, ids=lambda p: p.stem)
def test_every_genuine_workbook_says_which_variant_it_is(template):
    said = setup_of(template)
    with db.connect() as conn:
        ref = reference.read(conn, template)
    assert (ref.standard, ref.level, ref.first_statements) == (said["standard"], said["level"], said["first_statements"])
    assert ref.unit == ("RM'000" if template.stem.endswith("RM000") else "RM")
    assert ref.layouts == dict(said["statements"])


@pytest.mark.parametrize("pdf, book, how", [("one/a.pdf", "one/b.xlsx", "same folder"), ("x.pdf", "X.xlsx", "same file name"),
                                            ("a.pdf", "b.xlsx", "matched by company and amounts")])
def test_a_pair_is_found_built_and_moved_out_of_the_inbox(data, pdf, book, how):
    _drop(data, pdf, book)
    report = _add(data)
    case, = report.built
    assert case.pair.startswith(how) and case.problems == [] and report.waiting == []
    assert (case.id, case.standard, case.level, case.unit, case.year_end, case.group) == \
        ("case-001", "MFRS", "Company", "RM", "2021-12-31", "practice")
    assert case.layouts["SOCF"] == "Indirect" and case.pages == 3 and case.scanned_pages == 0
    assert [(n.number, n.title) for n in case.notes] == [(n[0], n[1]) for n in NOTES]
    assert not [p for p in (data / "inbox").rglob("*") if p.is_file()]
    assert (data / "cases/case-001/source.pdf").exists()
    assert "Test Sdn" not in (data / "cases/case-001/case.json").read_text(encoding="utf-8")


def test_files_that_do_not_belong_together_or_cannot_be_read_are_never_guessed(data, made):
    make_pdf(data / "inbox" / "other.pdf", "Another Company", "31 December 2021", [5.0, 6.0, 7.0])
    shutil.copy(cases.BOOK_MADE, data / "inbox" / "book.xlsx")
    (data / "inbox" / "bad.xlsx").write_bytes(b"not a workbook")
    report = _add(data)
    assert report.built == [] and {name for name, _ in report.waiting} == {"other.pdf", "book.xlsx", "bad.xlsx"}
    # Put together by hand, the pair is built but its problem is shown.
    (data / "inbox/pair").mkdir()
    for name in ("other.pdf", "book.xlsx"):
        (data / "inbox" / name).rename(data / "inbox/pair" / name)
    case, = _add(data).built
    assert "may not be the same filing" in case.problems[0]


def test_the_same_filing_is_not_added_twice(data):
    _drop(data, "one/a.pdf", "one/a.xlsx")
    _add(data)
    _drop(data, "two/a.pdf", "two/a.xlsx")
    report = _add(data)
    assert report.built == [] and {why for _, why in report.waiting} == {"It is already case-001."}


def test_the_same_filing_twice_in_one_go_and_other_kinds_of_file_are_listed(data):
    _drop(data, "one/a.pdf", "one/a.xlsx")
    _drop(data, "two/b.pdf", "two/b.xlsx")
    (data / "inbox/old.xls").write_bytes(b"x")
    report = _add(data)
    assert len(report.built) == 1
    assert dict(report.waiting) == {"old.xls": "It is not a PDF or an Excel workbook (.xlsx).",
                                    "b.pdf": "It is already case-001.", "b.xlsx": "It is already case-001."}


def test_a_pair_a_person_refuses_goes_back_to_the_inbox_and_can_be_paired_again(data):
    _drop(data, "one/a.pdf", "one/b.xlsx")
    _add(data)
    _answer(data, "No")
    done, said = build.read_sheet(data)
    assert done == [] and said[0].startswith("case-001 was not a pair")
    assert cases.load_all(data) == []
    assert {p.name for p in (data / "inbox").rglob("*") if p.is_file()} == {"a.pdf", "b.xlsx"}
    assert _add(data).built[0].id == "case-002"   # its number is never used again


def test_a_file_held_open_strands_nothing_and_names_nobody(data, monkeypatch, capsys):
    _drop(data, "one/Secret Client.pdf", "one/Secret Client.xlsx")
    real = build.write_bytes_atomic

    def held(path, content):
        if path.name == cases.WORKBOOK:
            raise PermissionError(13, "in use", "Secret Client.xlsx")
        real(path, content)
    monkeypatch.setattr(build, "write_bytes_atomic", held)
    assert evaluate.main(["add", "--data", str(data)]) == 0
    assert cases.load_all(data) == [] and len(list((data / "inbox/one").iterdir())) == 2
    monkeypatch.setattr(build, "add", lambda *a: held(data / cases.WORKBOOK, b""))   # and one nobody expected
    assert evaluate.main(["add", "--data", str(data)]) == 1
    said = capsys.readouterr()
    assert "Secret" not in said.out + said.err and "errors.log" in said.err
    assert "Secret" in (data / "errors.log").read_text(encoding="utf-8")
    (data / "errors.log").unlink()
    (data / "errors.log").mkdir()   # it cannot be written: still nothing is printed
    assert evaluate.main(["add", "--data", str(data)]) == 1
    said = capsys.readouterr()
    assert "Secret" not in said.out + said.err and "could not be written" in said.err


def test_a_link_out_of_the_data_folder_is_refused_and_temporary_files_stay_inside(tmp_path):
    import tempfile
    data = cases.data_folder(tmp_path / "evaluation")
    with cases.own_temporary_files(data):
        with tempfile.NamedTemporaryFile() as one:
            assert (data / "tmp") in cases.Path(one.name).parents
    assert list((data / "tmp").iterdir()) == []
    (data / "rounds").rmdir()
    (tmp_path / "elsewhere").mkdir()
    (data / "rounds").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(Problem, match="link to somewhere else"):
        cases.data_folder(data)
    (data / "rounds").unlink()
    (data / "rounds").mkdir()
    (data / "errors.log").symlink_to(tmp_path / "elsewhere" / "errors.log")   # a single file too
    with pytest.raises(Problem, match="link to somewhere else"):
        cases.data_folder(data)


def test_a_link_inside_a_pairs_folder_is_refused(data, tmp_path):
    (tmp_path / "elsewhere.pdf").write_bytes(b"%PDF")
    (data / "inbox" / "one").mkdir()
    (data / "inbox" / "one" / "a.pdf").symlink_to(tmp_path / "elsewhere.pdf")
    with pytest.raises(Problem, match="link to somewhere else"):
        build._files(data / "inbox")


def test_an_answer_with_a_comma_never_reaches_a_dropdown():
    from evaluation.sheets import choice
    with pytest.raises(ValueError, match="comma"):
        choice(openpyxl.Workbook().active, 1, 1, ["Yes, as it is"])


def test_a_network_drive_is_refused():
    from pathlib import PureWindowsPath
    paths = (r"\\server\restricted\evaluation", r"\\?\UNC\server\restricted", r"C:\restricted", r"\\?\C:\restricted")
    assert [cases.on_network(PureWindowsPath(p)) for p in paths] == [True, True, False, False]


def test_a_case_is_used_only_after_a_person_confirms_it_and_while_its_files_are_unchanged(data):
    _drop(data, "one/a.pdf", "one/a.xlsx")
    _add(data)
    assert cases.usable(cases.load(data, "case-001"), data) == "It is not confirmed yet."

    def correct(sheet):
        sheet["C2"].value = "Corporate information"
        sheet.append(["case-001", "5", "Events after the year end", 3, 3])
    _answer(data, "Yes", correct)   # the PDF has no note 5: its wording could never be checked, so that is said
    done, wrong = build.read_sheet(data)
    assert done == [] and len(wrong) == 1 and "for note 5, so" in wrong[0]
    _answer(data, build.AS_IS)
    done, wrong = build.read_sheet(data)
    assert [c.id for c in done] == ["case-001"] and wrong == []
    case = cases.load(data, "case-001")
    assert (case.notes[0].title, case.notes[-1].number, cases.usable(case, data)) == ("Corporate information", "5", None)
    with (data / "cases/case-001/source.pdf").open("ab") as fh:
        fh.write(b" ")
    assert cases.usable(case, data) == "source.pdf changed since it was confirmed."


def test_a_wrong_page_is_refused_and_adding_more_keeps_corrections_already_typed(data):
    _drop(data, "one/a.pdf", "one/a.xlsx")
    _add(data)
    _answer(data, "Yes", lambda sheet: setattr(sheet["D2"], "value", 99))
    assert build.read_sheet(data)[1] == ["case-001: note 1 has pages that are not in the PDF."]
    _answer(data, None, lambda sheet: (setattr(sheet["D2"], "value", 2), setattr(sheet["C2"], "value", "My title")))
    _add(data)
    assert cases.load(data, "case-001").notes[0].title == "My title"
    # A mistake in the sheet stops the next add, so nothing typed is lost. Then the answer is still there.
    _answer(data, "Yes", lambda sheet: setattr(sheet["D2"], "value", 99))
    with pytest.raises(Problem, match="note 1 has pages"):
        _add(data)
    _answer(data, "Yes", lambda sheet: setattr(sheet["D2"], "value", 2))
    _add(data)
    assert openpyxl.load_workbook(data / build.SHEET)["Cases"].cell(2, len(build.CASE_HEAD)).value == "Yes"


def test_an_answer_the_sheet_does_not_know_is_said_and_capitals_do_not_matter(data):
    _drop(data, "one/a.pdf", "one/a.xlsx")
    _add(data)
    _answer(data, "ok")
    assert build.read_sheet(data)[1] == ["case-001: the last column takes Yes, No or Yes as it is."]
    _answer(data, "yes")
    assert [c.id for c in build.read_sheet(data)[0]] == ["case-001"]


def test_the_company_name_a_person_types_decides_which_filings_belong_together(data):
    assert cases.company_code("ABC & Co Sdn. Bhd.") == cases.company_code("ABC and Co Sendirian Berhad")
    other = Case("case-900", "client", "exam", cases.company_code("New Name Sdn Bhd"), "MFRS", "Company", "RM", "2024-12-31", False,
                 "whole", {})
    cases.folder_of(data, other.id).mkdir()
    cases.save(data, other)
    _drop(data, "one/a.pdf", "one/a.xlsx")
    _add(data)
    made = next(c for c in cases.load_all(data) if c.id != other.id)

    def name(value):
        _answer(data, "Yes")
        book = openpyxl.load_workbook(data / build.SHEET)
        row = next(r for r in book["Cases"].iter_rows(min_row=2) if r[0].value == made.id)
        row[build.COMPANY].value = value
        book.save(data / build.SHEET)
    name(None)
    assert any("type its company name" in w for w in build.read_sheet(data)[1])
    name("NEW NAME SENDIRIAN BERHAD")
    build.read_sheet(data)
    case = cases.load(data, made.id)
    assert (case.company, case.group, case.confirmed) == (other.company, "exam", True)


def test_every_year_of_a_company_stays_in_one_group_and_exam_fills_after_the_pilot():
    def case(company, group):
        return cases.Case("case-001", "client", group, company, "MFRS", "Company", "RM", "2025-12-31", False, "whole", {})
    pilot = [case(str(i), "practice") for i in range(cases.PRACTICE_FIRST)]
    assert cases.group_for("new", pilot[:5]) == "practice"
    assert cases.group_for("new", pilot) == "exam"
    assert cases.group_for("3", pilot) == "practice"
    assert cases.group_for("e", [*pilot, case("e", "exam")]) == "exam"


def test_a_data_folder_inside_a_repository_is_refused(tmp_path):
    with pytest.raises(Problem, match="inside a git repository"):
        cases.data_folder(PROJECT_ROOT / "output" / "evaluation")
    (tmp_path / "other/.git").mkdir(parents=True)
    with pytest.raises(Problem, match="inside a git repository"):
        cases.data_folder(tmp_path / "other/data")


def test_what_the_commands_print_names_no_company_file_or_amount(data, capsys):
    _drop(data, "one/Secret Client.pdf", "one/Secret Client.xlsx")
    assert evaluate.main(["add", "--data", str(data)]) == 0
    assert evaluate.main(["confirm", "--data", str(data)]) == 0
    assert evaluate.main(["list", "--data", str(data)]) == 0
    said = capsys.readouterr().out
    assert "case-001" in said and "Secret" not in said and "Test Sdn" not in said


def test_a_plain_workbook_is_refused_as_a_reference(tmp_path):
    openpyxl.Workbook().save(tmp_path / "plain.xlsx")
    with db.connect() as conn, pytest.raises(Problem, match="not an mTool workbook"):
        reference.read(conn, tmp_path / "plain.xlsx")
    assert TEMPLATE.exists()
