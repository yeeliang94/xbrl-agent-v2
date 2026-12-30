"""Files built to hang the server, fill its memory or slip something into what a person opens. Each sample is small;
the time limits are many times what the app needs, and far under what the sample took before."""
from __future__ import annotations

import io
import re
import struct
import time
import zipfile
import zlib
from types import SimpleNamespace
from xml.etree import ElementTree

import docx
import openpyxl
import pymupdf
import pytest
from docx.enum.style import WD_STYLE_TYPE

from app import db
from app.documents import intake, pdf_viewer, routes as document_routes, source_file
from app.documents.page_cache import PageCache
from app.documents.sheet_pictures import sheet_pictures
from app.documents.source_file import Refused
from app.reading import transcribe
from app.workbook.xlsx_cells import taxonomy_ids
from app.documents.word_copy import word_copy
from app.documents.workbook_copy import shown, workbook_copy
from app.filing import fill
from app.filing.identify import carried_along
from app.filing.report_fields import entry_rules
from app.jobs import worker
from app.notes.copy import table_grid
from app.reading.content import MAX_TABLE_CELLS, Block, cell_span, read_table
from app.records.traces import csv_cell
from app.scoring.workbook_notes import text_lines
from app.utils import file_worker
from app.workbook import offline_fill
from app.workbook.toolkit.book import Book
from app.workbook.xlsx_cells import WorkbookUnreadable, load_entries, read_workbook, sheet_paths
from app.workbook.xlsx_formulas import calculated_value
from tests import office_samples as samples, pdf_samples
from tests.conftest import OWNER, login, make_user
from tests.mtool_fill_helpers import GENUINE, matching_run, seed_input_figures


@pytest.fixture
def signed_in(client):
    make_user(OWNER)
    login(client, OWNER)
    return client


def _in(seconds: float, action):
    started = time.monotonic()
    result = action()
    assert time.monotonic() - started < seconds
    return result


def _nested_forms(depth: int) -> bytes:
    """A PDF of about 2 KB whose one page draws a form ten times, which draws another ten times, and so on."""
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</XObject<</F 5 0 R>>>>/Contents 4 0 R>>",
               b"<</Length 5>>stream\n/F Do\nendstream"]
    for level in range(depth):
        body = b"/F Do " * 10 if level < depth - 1 else b"0 0 9 9 re f "
        objects.append(b"<</Type/XObject/Subtype/Form/BBox[0 0 595 842]/Resources<</XObject<</F %d 0 R>>>>/Length %d>>"
                       b"stream\n%s\nendstream" % (min(6 + level, 4 + depth), len(body), body))
    out, places = b"%PDF-1.7\n", []
    for number, content in enumerate(objects, start=1):
        places.append(len(out))
        out += b"%d 0 obj%s\nendobj\n" % (number, content)
    table = b"".join(b"%010d 00000 n \n" % at for at in places)
    return out + (b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF"
                  % (len(objects) + 1, table, len(objects) + 1, len(out)))


def _zip(parts: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return out.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _saved(book) -> bytes:
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _claiming(data: bytes, name: str, size: int) -> bytes:
    """The zip with `name` said, in its directory, to unpack to `size` bytes."""
    at = data.index(b"PK\x01\x02")
    while data[at + 46:at + 46 + len(name)] != name.encode():
        at = data.index(b"PK\x01\x02", at + 4)
    return data[:at + 24] + struct.pack("<I", size) + data[at + 28:]


# A file that never ends ---------------------------------------------------------------

def test_a_pdf_that_never_finishes_is_refused_while_the_server_goes_on(signed_in, monkeypatch):
    monkeypatch.setattr(intake, "PDF_SECONDS", 1)
    response = _in(20, lambda: signed_in.post("/api/runs", files={
        "file": ("deep.pdf", io.BytesIO(_nested_forms(12)), "application/pdf")}))
    assert response.status_code == 422
    assert response.json() == {"detail": str(file_worker.TookTooLong())}
    assert intake.prepare("good.pdf", pdf_samples.build("text")).kind == "pdf"


def test_a_page_that_never_finishes_is_refused_at_once_the_second_time(tmp_path, monkeypatch):
    path = tmp_path / "deep.pdf"
    path.write_bytes(_nested_forms(12))
    real, limits = file_worker.run, []

    def quickly(*args, seconds, **kwargs):
        limits.append(seconds)
        return real(*args, seconds=1, **kwargs)

    monkeypatch.setattr(file_worker, "run", quickly)
    with pytest.raises(file_worker.TookTooLong):
        _in(20, lambda: pdf_viewer.render_page_png(str(path), 1))
    with pytest.raises(file_worker.TookTooLong):       # whatever is asked of the page
        pdf_viewer.page_text_layer(str(path), 1)
    assert limits == [pdf_viewer.DRAW_SECONDS]


def test_the_page_route_says_plainly_that_a_page_cannot_be_drawn(signed_in, monkeypatch):
    run = signed_in.post("/api/runs", files={"file": ("t.pdf", io.BytesIO(pdf_samples.build("text")),
                                                      "application/pdf")}).json()["run"]["id"]
    for failure, status in ((file_worker.TookTooLong(), 422), (file_worker.Busy(), 503)):
        def fail(*args, failure=failure, **kwargs):
            raise failure
        monkeypatch.setattr(pdf_viewer, "render_page_png", fail)
        response = signed_in.get(f"/api/runs/{run}/pages/1/image")
        assert response.status_code == status and response.json()["detail"].endswith(".")


async def test_a_fill_over_its_time_fails_plainly_and_frees_its_place(client, monkeypatch):
    run = matching_run(GENUINE[0])
    with db.connect() as conn:
        conn.execute("UPDATE runs SET status = 'in_review' WHERE id = ?", (run,))
    login(client, OWNER)
    seed_input_figures(run, every=40)
    monkeypatch.setattr(fill, "FILL_SECONDS", 0.001)

    def upload():
        return client.post(f"/api/runs/{run}/fills", files={"file": (GENUINE[0].name, GENUINE[0].read_bytes())})

    fill_id = upload().json()["fill"]["id"]
    assert await worker.run_once()
    got = client.get(f"/api/runs/{run}/fills/{fill_id}").json()["fill"]
    assert (got["job_status"], got["error"]) == ("failed", str(file_worker.TookTooLong()))
    assert upload().status_code == 202


# Zips -----------------------------------------------------------------------------------

def test_a_zip_is_measured_by_what_it_unpacks_to_not_by_what_it_says(tmp_path, monkeypatch):
    parts = {**_parts(samples.excel()), "xl/media/image1.png": b"\0" * 5_000_000}
    lying = _claiming(_zip(parts), "xl/media/image1.png", 100)
    path = tmp_path / "lying.xlsx"
    path.write_bytes(lying)
    with pytest.raises(WorkbookUnreadable):
        read_workbook(str(path))
    with pytest.raises(zipfile.BadZipFile, match="not the size it says"):
        offline_fill.load_workbook_entries(str(path))
    with pytest.raises(Refused, match="could not be read as an Excel workbook"):
        workbook_copy("lying.xlsx", lying)
    with zipfile.ZipFile(path) as archive, pytest.raises(offline_fill.UnpacksTooLarge):
        list(offline_fill.unpack(archive, 1_000_000))


def test_a_workbook_of_millions_of_tiny_elements_is_refused_before_it_is_parsed(tmp_path):
    parts = _parts(samples.excel())
    parts["xl/sharedStrings.xml"] = b"<sst>" + b"<si/>" * 1_100_000 + b"</sst>"
    path = tmp_path / "tiny.xlsx"
    path.write_bytes(_zip(parts))
    with pytest.raises(WorkbookUnreadable, match="too large to read once unpacked"):
        load_entries(str(path))


def test_a_sheet_shared_by_many_names_is_refused(tmp_path):
    book = openpyxl.Workbook()
    for _ in range(4):
        book.create_sheet()
    parts = _parts(_saved(book))
    links = parts["xl/_rels/workbook.xml.rels"]
    for number in range(2, 6):
        links = links.replace(b"worksheets/sheet%d.xml" % number, b"worksheets/sheet1.xml")
    parts["xl/_rels/workbook.xml.rels"] = links
    data = _zip(parts)
    path = tmp_path / "shared.xlsx"
    path.write_bytes(data)
    with pytest.raises(WorkbookUnreadable):
        read_workbook(str(path))
    with pytest.raises(Refused, match="could not be read as an Excel workbook"):
        workbook_copy("shared.xlsx", data)


def test_a_link_over_a_huge_range_is_refused_like_a_merged_range():
    book = openpyxl.Workbook()
    book.active["A1"] = "Statement"
    book.active["A1"].hyperlink = "https://example.com"
    parts = _parts(_saved(book))
    sheet = parts["xl/worksheets/sheet1.xml"]
    start = sheet.index(b"<hyperlink ")
    parts["xl/worksheets/sheet1.xml"] = sheet[:start] + sheet[start:].replace(b'ref="A1"', b'ref="A1:J200000"')
    with pytest.raises(Refused, match="merged cells or links covering more than"):
        _in(10, lambda: workbook_copy("links.xlsx", _zip(parts)))


# Pictures ---------------------------------------------------------------------------------

def _png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    pixels = zlib.compress(b"\0" * ((width // 8 + 1) * height), 9)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0))
            + chunk(b"IDAT", pixels) + chunk(b"IEND", b""))


def test_a_picture_of_too_many_pixels_is_named_not_drawn():
    book = openpyxl.Workbook()
    book.active["A1"] = "Statement"
    parts = _parts(samples.with_pictures(_saved(book), {"sheet1.xml": "1,2"}))
    name, = [n for n in parts if n.startswith("xl/media/")]
    parts[name] = _png(9000, 9000)
    copy, sheets = workbook_copy("wide.xlsx", _zip(parts))
    assert sheets[0]["pictures_not_drawn"] == 1
    assert "has more pixels than the reading copy can draw" in " ".join(
        pymupdf.open(stream=copy.pdf, filetype="pdf")[0].get_text().split())

    document = docx.Document()
    document.add_paragraph("Statement")
    document.add_picture(io.BytesIO(_png(9000, 9000)))
    assert word_copy("wide.docx", _saved(document)).pictures_not_drawn == 1


def test_a_picture_placed_many_times_is_read_once():
    book = openpyxl.Workbook()
    book.active["A1"] = "Statement"
    parts = _parts(samples.with_pictures(_saved(book), {"sheet1.xml": "1,2"}))
    drawing = parts["xl/drawings/drawing1.xml"]
    start, end = drawing.index(b"<xdr:oneCellAnchor>"), drawing.index(b"</xdr:wsDr>")
    parts["xl/drawings/drawing1.xml"] = drawing[:end] + drawing[start:end] * 9 + drawing[end:]
    placed = sheet_pictures(_zip(parts))["Sheet"]
    assert len(placed) == 10 and {picture.cell for picture in placed} == {"B3"}
    assert len({id(picture.data) for picture in placed}) == 1


# Text built to be slow ----------------------------------------------------------------------

def test_a_long_number_format_is_read_as_general():
    assert _in(2, lambda: shown(1234.5, "0" + "," * 40_000 + "x")) == "1234.5"
    assert _in(2, lambda: shown(1.5, "0." + "0" * 250)) == "1.5" + "0" * 29
    assert shown(1234.5, "#,##0.00") == "1,234.50"


def test_no_text_makes_the_patcher_slow():
    rows = '<row r="1">' * 20_000
    assert _in(3, lambda: offline_fill._find_row(rows, 99)) is None
    assert _in(3, lambda: offline_fill._find_cell('<c r="A1" ' * 20_000, "B2")) is None
    assert _in(3, lambda: offline_fill._find_cell('<c x r="B2"' * 20_000, "B2")) is None
    with pytest.raises(ValueError, match="out of range"):
        _in(3, lambda: offline_fill.replace_shared_string("<si>" * 40_000, 5, "x"))
    assert _in(3, lambda: text_lines("<body" * 40_000 + "<p" * 40_000)) is not None


def test_the_patcher_finds_the_cell_and_row_asked_for():
    xml = ('<row r="1"/><row r="11"><c r="A11"/><c r="B11" s="2"><v>1</v></c></row>'
           '<row spans="1:2" r="2"><c s="1" r="A2" t="n"><v>5</v></c></row>')
    assert offline_fill._find_cell(xml, "B11").group(0) == '<c r="B11" s="2"><v>1</v></c>'
    assert offline_fill._find_cell(xml, "A11").group(0) == '<c r="A11"/>'
    assert offline_fill._find_row(xml, 1).group(0) == '<row r="1"/>'
    assert offline_fill._find_row(xml, 2).group(0).startswith('<row spans="1:2" r="2">')
    assert offline_fill._find_cell(xml, "C2") is None


def test_a_formula_that_uses_up_the_memory_is_not_worked_out(monkeypatch):
    from app.workbook import xlsx_formulas

    def no_memory(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr(xlsx_formulas, "ast", SimpleNamespace(parse=no_memory))
    with pytest.raises(xlsx_formulas.FormulaNotWorkedOut):
        calculated_value({"S": {1: {"A": ("F", "1+1")}}}, "S", "A1")


# Tables ----------------------------------------------------------------------------------------

def test_a_wild_span_is_capped_in_the_page_and_in_a_note():
    html = '<table><tr><td rowspan="4000" colspan="99999999999">A</td><td>B</td></tr></table>'
    assert read_table(html)[0] == '<table><tr><td rowspan="100" colspan="100">A</td><td>B</td></tr></table>'
    grid = _in(3, lambda: table_grid(html))                 # as stored before the cap
    assert [cell for cell in grid.rows[0] if cell] == ["A", "B"] and len(grid.rows[0]) == 101
    assert (cell_span("²"), cell_span("0"), cell_span(None), cell_span("9" * 5000)) == (1, 1, 1, 100)
    assert cell_span("0" * 5000 + "2") == 2
    assert cell_span("\u0660\u0660\u0660") == 1             # zeros of another script
    problems = read_table('<table><tr><td colspan="\u0660">A</td></tr></table>')[2]
    assert "must be a whole number of 1 or more" in problems[0]


def test_a_table_covering_too_many_cells_is_sent_back_and_an_old_one_loses_its_merges():
    html = "<table>" + '<tr><td rowspan="100" colspan="100">x</td></tr>' * 200 + "</table>"
    with pytest.raises(ValueError, match=f"covers more than {MAX_TABLE_CELLS:,} cells"):
        Block(type="table", html=html)
    assert _in(3, lambda: table_grid(html)).rows == [["x"]] * 200


# Pages and disk -----------------------------------------------------------------------------------

def test_the_page_cache_is_limited_by_bytes_too():
    cache = PageCache(max_entries=10, max_bytes=100)
    for page in range(1, 4):
        cache.get_or_render("a.pdf", page, 200, None, lambda: b"x" * 40)
    assert len(cache) == 2
    assert cache.get_or_render("a.pdf", 9, 200, None, lambda: b"y" * 500) == b"y" * 500
    assert len(cache) == 0


def test_a_page_picture_is_asked_for_again_but_sent_once(signed_in, client):
    run = signed_in.post("/api/runs", files={"file": ("t.pdf", io.BytesIO(pdf_samples.build("text")),
                                                      "application/pdf")}).json()["run"]["id"]
    url = f"/api/runs/{run}/pages/1/image"
    first = signed_in.get(url)
    assert first.headers["cache-control"] == "private, no-cache"
    again = signed_in.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")
    tops = [signed_in.get(url, params={"clip": f"0,0,1,{bottom}"}) for bottom in ("0.4991", "0.4999", "0.6")]
    assert tops[0].headers["etag"] == tops[1].headers["etag"] != tops[2].headers["etag"]
    client.cookies.clear()
    assert client.get(url, headers={"If-None-Match": first.headers["etag"]}).status_code == 401


def test_an_upload_is_refused_when_the_disk_is_nearly_full(signed_in, monkeypatch):
    class Nearly:
        free = 500 * 1024 * 1024

    monkeypatch.setattr(source_file.shutil, "disk_usage", lambda path: Nearly)
    response = signed_in.post("/api/runs", files={"file": ("t.pdf", io.BytesIO(pdf_samples.build("text")),
                                                           "application/pdf")})
    assert response.status_code == 507 and "nearly out of space" in response.json()["detail"]
    Nearly.free = 3 * 1024 ** 3
    assert source_file.no_room(1024) is None
    assert source_file.no_room(1024 ** 3) is not None          # room for five times the file


# What a person opens ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["=1+1", " =1+1", "\n@SUM(A1)", "\u00a0+1", "\t1", "-1"])
def test_a_csv_cell_is_never_a_formula(text):
    assert csv_cell(text) == "'" + text


def test_macros_and_foreign_links_are_named_and_a_genuine_template_has_none():
    genuine = load_entries(str(GENUINE[0]))
    assert carried_along(genuine) == []
    assert "macros" in carried_along({**genuine, "xl/vbaProject.bin": b""})[0]
    link = (b'<Relationships><Relationship Id="r1" TargetMode="External" Target="%s" Type="http://schemas.'
            b'openxmlformats.org/officeDocument/2006/relationships/externalLinkPath"/></Relationships>')
    for target in (b"Other.xlsx", b"https://example.com/CMA%20_FVTPL%20I-file.xlsx",
                   b"file://server/share/CMA%20_FVTPL%20I-file.xlsx",
                   # Windows drops these spaces and control characters, and then reads a server's name.
                   b" //server/share/CMA%20_FVTPL%20I-file.xlsx", b"%09%5C%5Cserver/share/CMA%20_FVTPL%20I-file.xlsx",
                   b"/&#9;/server/share/CMA%20_FVTPL%20I-file.xlsx",
                   b"file:///%20//server/share/CMA%20_FVTPL%20I-file.xlsx"):
        said = carried_along({**genuine, "xl/externalLinks/_rels/externalLink9.xml.rels": link % target})
        assert len(said) == 1 and "links to other files" in said[0]


def test_only_a_worker_goes_through_the_uploaded_workbooks_own_xml(tmp_path, monkeypatch):
    """A worker is a process of its own, so this fails whatever parses the file in the server, which serves everyone."""
    def here(*_args, **_kwargs):
        raise AssertionError("parsed in the server's process")

    run_id = matching_run(GENUINE[0])
    seed_input_figures(run_id, every=40)
    monkeypatch.setattr(ElementTree, "fromstring", here)
    report = fill.fill_workbook(run_id, GENUINE[0], tmp_path / "filled.xlsx")
    assert report["written"] and not report["mismatched"]
    book = Book(GENUINE[0])
    sheet, address = report["written"][0]["cell"].split("!")
    assert not book.locked(sheet, address)


def test_entry_rules_are_read_and_a_sheet_of_endless_ones_is_refused():
    data = load_entries(str(GENUINE[0]))
    path = sheet_paths(data)
    rules = {sheet: found for sheet, found in entry_rules(data, path).of_sheet.items() if found}
    assert rules and not entry_rules(data, []).from_1904
    dated = re.sub(rb"<workbookPr\b", b'<workbookPr date1904="1"', data["xl/workbook.xml"], count=1)
    assert entry_rules({**data, "xl/workbook.xml": dated}, []).from_1904
    sheet = next(iter(rules))
    rule = b'<dataValidation type="list" sqref="B2"><formula1>"Yes,No"</formula1></dataValidation>'
    xml = re.sub(rb"(<dataValidations[^>]*>)", lambda m: m[0] + rule * 20_000, data[path[sheet]], count=1)
    with pytest.raises(WorkbookUnreadable, match="too many entry rules"):
        entry_rules({**data, path[sheet]: xml}, [sheet])


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("defines", ['<!ENTITY a "%s">]><r>&a;</r>', '<!ATTLIST e z CDATA "%s">]><r><e/><e/></r>'])
def test_a_file_whose_xml_multiplies_text_is_refused_before_it_is_parsed(tmp_path, defines, encoding):
    """A few MB of either can become gigabytes: an entity stands for its text, an attribute's default is on every element."""
    bomb = ("<!DOCTYPE r [" + defines % ("A" * 1000)).encode(encoding)
    path = tmp_path / "template.xlsx"
    path.write_bytes(_zip({**load_entries(str(GENUINE[0])), "xl/_rels/more.rels": bomb}))
    with pytest.raises(WorkbookUnreadable, match="could not be read as an Excel workbook"):
        read_workbook(str(path))
    with pytest.raises(Refused, match="could not be read as a Word file"):
        source_file.check_unpacked("report.docx", _zip({"word/document.xml": bomb}), source_file.WORD)


def _drawing(defines: str, body: str = "<svg/>", encoding: str = "utf-8") -> bytes:
    return f"<!DOCTYPE svg [{defines}]>{body}".encode(encoding)


def test_a_drawing_may_name_plain_text_as_drawing_programs_do():
    logo = _drawing("""<!ENTITY ns_svg "http://www.w3.org/2000/svg">\n<!ENTITY ns_xlink 'http://www.w3.org/1999/xlink'>""",
                    '<svg xmlns="&ns_svg;" xmlns:xlink="&ns_xlink;"/>')
    source_file.check_unpacked("report.docx", _zip({"word/media/logo.svg": logo}), source_file.WORD)


@pytest.mark.parametrize("bomb", [
    _drawing('<!ENTITY a "AAAA"><!ENTITY b "&a;&a;">'), _drawing('<!ENTITY a "AAAA"><!ENTITY b "&#38;a;">'),
    _drawing("""<!ENTITY % a "<!ENTITY b 'AAAA'>">%a;"""), _drawing('<!ENTITY a SYSTEM "more.txt">'),
    _drawing('<!ENTITY a "<e/><e/>">'),
    _drawing('<!ATTLIST e z CDATA "AAAA">'), _drawing('<!ENTITY a "AAAA">', encoding="utf-16")])
def test_a_drawing_whose_names_stand_for_more_than_plain_text_is_refused(bomb):
    with pytest.raises(Refused, match="could not be read as a Word file"):
        source_file.check_unpacked("report.docx", _zip({"word/media/logo.svg": bomb}), source_file.WORD)


def test_a_sheet_that_calls_itself_a_drawing_still_counts_what_its_names_become(tmp_path):
    data = load_entries(str(GENUINE[0]))
    sheet = next(iter(sheet_paths(data).values())).rsplit("/", 1)[1].encode()
    rels = data["xl/_rels/workbook.xml.rels"]
    assert sheet in rels
    path = tmp_path / "template.xlsx"
    path.write_bytes(_zip({**data, "xl/_rels/workbook.xml.rels": rels.replace(sheet, b"x.svg"), "xl/worksheets/x.svg":
                           _drawing(f'<!ENTITY a "{"A" * 2_000_000}">', f"<worksheet>{'&a;' * 90}</worksheet>")}))
    with pytest.raises(WorkbookUnreadable, match="too large to read once unpacked"):
        read_workbook(str(path))
    with pytest.raises(offline_fill.UnpacksTooLarge):
        offline_fill.load_workbook_entries(str(path))


def test_the_receipt_says_a_template_held_macros(tmp_path):
    template = tmp_path / "template.xlsm"
    template.write_bytes(_zip({**load_entries(str(GENUINE[0])), "xl/vbaProject.bin": b"macros"}))
    report = fill.fill_workbook(matching_run(GENUINE[0]), template, tmp_path / "filled.xlsm")
    assert report["template"]["compatibility"] == "known" and report["status"] == "needs review"
    assert [r for r in report["template"]["reasons"] if "holds macros" in r]


def test_text_word_does_not_show_is_left_out_and_white_text_stays():
    document = docx.Document()
    hidden_words = document.styles.add_style("Unseen", WD_STYLE_TYPE.CHARACTER)
    hidden_words.font.hidden = True
    hidden_paragraph = document.styles.add_style("Unseen paragraph", WD_STYLE_TYPE.PARAGRAPH)
    hidden_paragraph.font.hidden = True
    child = document.styles.add_style("Child", WD_STYLE_TYPE.PARAGRAPH)
    child.base_style = hidden_paragraph
    paragraph = document.add_paragraph("Revenue was 100")
    paragraph.add_run(" DIRECT").font.hidden = True
    paragraph.add_run(" BYSTYLE", style=hidden_words)
    paragraph.add_run(" shown").font.hidden = False
    white = paragraph.add_run(" white")
    white.font.color.rgb = docx.shared.RGBColor(255, 255, 255)
    document.add_paragraph("BYPARAGRAPH", style=hidden_paragraph)
    document.add_paragraph("BYPARENT", style=child).add_run(" unhidden").font.hidden = False
    table = document.add_table(rows=2, cols=1)
    table.cell(0, 0).text, table.cell(1, 0).text = "Inventories", "HIDDENROW"
    table.rows[1]._tr.get_or_add_trPr().append(docx.oxml.OxmlElement("w:hidden"))

    copy = word_copy("hidden.docx", _saved(document))

    assert [line.cells for line in copy.lines] == [["Revenue was 100 shown white"], ["unhidden"], ["Inventories"]]
    printed = pymupdf.open(stream=copy.pdf, filetype="pdf")[0].get_text()
    assert not any(word in printed for word in ("DIRECT", "BYSTYLE", "BYPARA", "BYPARENT", "HIDDENROW"))


@pytest.mark.parametrize("kind", [WD_STYLE_TYPE.PARAGRAPH, WD_STYLE_TYPE.CHARACTER])
def test_hidden_styles_based_on_each_other_show_what_word_shows(kind):
    """The answers are Word's own (16.115 for Mac), asked for each of these styles."""
    document = docx.Document()
    shown = {(True,): False, (True, False): True, (True, True): False, (True, None): False,
             (True, True, None): False, (True, False, True): False, (False,): True}
    for chain in shown:
        style = None
        for depth, hidden in enumerate(chain):
            name, base = f"{chain} {depth}", style
            style = document.styles.add_style(name, kind)
            style.base_style, style.font.hidden = base, hidden
        if kind == WD_STYLE_TYPE.PARAGRAPH:
            document.add_paragraph(str(chain), style=style)
        else:
            document.add_paragraph().add_run(str(chain), style=style)
    lines = [line.cells[0] for line in word_copy("styles.docx", _saved(document)).lines]
    assert lines == [str(chain) for chain, is_shown in shown.items() if is_shown]


def test_a_paragraph_and_a_character_style_that_both_hide_show_the_text():
    document = docx.Document()
    for name, kind in (("P", WD_STYLE_TYPE.PARAGRAPH), ("C", WD_STYLE_TYPE.CHARACTER)):
        document.styles.add_style(name, kind).font.hidden = True
    document.add_paragraph(style="P").add_run("Shown by Word", style="C")
    assert [line.cells for line in word_copy("both.docx", _saved(document)).lines] == [["Shown by Word"]]


def test_a_document_of_nothing_but_endless_pages_is_given_up_after_a_few(tmp_path, monkeypatch):
    path = tmp_path / "deep.pdf"
    path.write_bytes(b"not opened")
    asked = []

    def never(*args, **kwargs):
        asked.append(args[2])
        raise file_worker.TookTooLong()

    monkeypatch.setattr(file_worker, "run", never)
    for page in range(1, 40):
        with pytest.raises(file_worker.TookTooLong):
            pdf_viewer.render_page_png(str(path), page)
    assert asked == list(range(1, pdf_viewer.MAX_SLOW_PAGES + 1))


async def test_a_page_that_cannot_be_drawn_says_so(tmp_path, monkeypatch):
    def never(*args, **kwargs):
        raise file_worker.TookTooLong()

    monkeypatch.setattr(pdf_viewer, "render_page_for_reading", never)
    result = await transcribe.transcribe_page(None, "gpt-test", str(tmp_path / "a.pdf"), 1, 1)
    assert result.error == "This page took too long to draw, so it was not read."


def test_a_long_name_in_a_cell_is_searched_in_one_pass():
    started = time.monotonic()
    assert taxonomy_ids("a" * 1_000_000) == ()
    assert time.monotonic() - started < 1
    assert taxonomy_ids("x a.xsd#ssmt_A, b-c.xsd#ifrs_B2 .xsd#no") == ("ssmt_A", "ifrs_B2")


def test_an_upload_met_by_busy_workers_is_not_called_a_bad_file(signed_in, monkeypatch):
    def busy(*args, **kwargs):
        raise file_worker.Busy()

    monkeypatch.setattr(file_worker, "run", busy)
    response = signed_in.post("/api/runs", files={"file": ("t.pdf", pdf_samples.build("text"), "application/pdf")})
    assert response.status_code == 503 and response.json() == {"detail": file_worker.Busy.sentence}
