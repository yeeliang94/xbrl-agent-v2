"""The read job end to end, through the worker and the routes, with fake models."""
from __future__ import annotations

import io

import pytest
from pydantic_ai.messages import BinaryContent, ToolReturnPart

from app import db
from app.jobs import worker
from app.models import factory
from app.reading import reader
from app.runs.events import list_events
from tests import reading_fakes as fakes
from tests.conftest import OWNER, login, make_run, make_user

FIRST_SAVE = fakes.good_map(notes=[{"number": "1", "title": "Plant", "first_page": 3, "last_page": 3}])
STEPS = [
    ("read_pages", {"pages": [9]}),
    ("read_pages", {"pages": [2]}),
    ("view_pages", {"pages": [2]}),
    ("search_pages", {"text": "trade payables"}),
    ("zoom_page", {"page": 2, "left": 0, "top": 0, "right": 1, "bottom": 0.5}),
    ("save_map", {"document_map": fakes.good_map(statements=fakes.statements(SOFP={"pages": [52]}))}),
    ("save_map", {"document_map": FIRST_SAVE}),
    ("save_map", {"document_map": fakes.good_map()}),
    "The map is saved.",
]


@pytest.fixture
def signed_in(client):
    make_user(OWNER)
    assert login(client, OWNER).status_code == 200
    return client


def upload(client) -> int:
    response = client.post("/api/runs", files={"file": ("t.pdf", io.BytesIO(fakes.build_pdf()), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()["run"]["id"]


def use_world(monkeypatch, steps, seen: list | None = None):
    world = fakes.world(steps)
    if seen is not None:
        reader = fakes.reader_script(steps, seen)

        async def answer(messages, info):
            names = {t.name for t in info.function_tools}
            model = reader if "save_map" in names else fakes.transcriber()
            return model.function(messages, info)
        world = fakes.FunctionModel(answer)
    monkeypatch.setattr(factory, "build_model", lambda model_id: world)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-used")


def tool_results(messages, name):
    return [p for m in messages for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart)
            and p.tool_name == name]


async def test_an_upload_is_read_and_mapped_and_the_run_waits_at_setup(signed_in, monkeypatch):
    seen: list = []
    use_world(monkeypatch, STEPS, seen)
    run_id = upload(signed_in)

    assert await worker.run_once()

    with db.connect() as conn:
        assert conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()[0] == "setup"
        job = conn.execute("SELECT * FROM jobs WHERE run_id = ?", (run_id,)).fetchone()
        assert job["kind"] == "read" and job["status"] == "done" and job["stage_id"] is not None
        sources = {r[0] for r in conn.execute("SELECT DISTINCT source FROM model_calls WHERE run_id = ?", (run_id,))}
    assert sources == {"transcription", "closer_look", "reader"}

    # What the Reader saw: the page index with each notes page's headings, then transcriptions, a page
    # picture, search hits, refusals and points.
    opening = " ".join(str(p.content) for p in seen[0][0].parts if p.part_kind == "user-prompt")
    assert "headings: 1. PLANT AND EQUIPMENT | 2. TRADE PAYABLES" in opening
    last = seen[-1]
    outside, read = (p.content for p in tool_results(last, "read_pages"))
    assert outside == "Page 9 is outside the document, which has 4 pages."
    assert "=== PDF page 2 (printed folio 4, statement)" in read and "<td>Trade payables</td>" in read
    def hoisted_pictures(messages, tool_name):
        """Pictures from `tool_name`, hoisted into the trailing user-prompt part to keep the prompt cache."""
        pics = []
        for m in messages:
            if any(getattr(p, "tool_name", None) == tool_name for p in getattr(m, "parts", [])):
                for p in m.parts:
                    if getattr(p, "part_kind", None) == "user-prompt" and isinstance(p.content, list):
                        pics += [item for item in p.content if isinstance(item, BinaryContent)]
        return pics

    before_save = tool_results(seen[6], "view_pages")[0].content   # the request that carries the first save
    assert hoisted_pictures(seen[6], "view_pages")
    assert "PDF page 2 (printed folio 4)" in before_save[0]
    # Once saved, older pictures make way; the latest (the zoom) stays.
    assert not hoisted_pictures(last, "view_pages")
    assert hoisted_pictures(last, "zoom_page")
    assert "2 page(s) hold 'trade payables'" in tool_results(last, "search_pages")[0].content
    saves = tool_results(last, "save_map")
    assert "Page 52 for SOFP is outside the document" in str(saves[0].content)
    assert "Note 2 is cited on page 2 but is not in the notes list" in saves[1].content
    assert saves[2].content.startswith("Saved. The code sees no gaps")

    messages = [e["message"] for e in list_events(run_id=run_id)]
    for expected in ("Reading 4 pages.", "Read page 3 of 4.", "Page 4 is blank.", "Reading done.",
                     "Financial position on page 2.", "Profit or loss on page 2, unsure of the layout.",
                     "Comprehensive income is not printed.", "2 notes, pages 3 to 3.",
                     "The document map is saved. Setup is ready."):
        assert expected in messages, expected

    progress = signed_in.get(f"/api/runs/{run_id}/read").json()["read"]
    assert progress["status"] == "done" and progress["map_saved"] is True
    assert progress["pages"] == {"total": 4, "read": 3, "blank": 1, "failed": 0, "waiting": 0}

    doc_map = signed_in.get(f"/api/runs/{run_id}/map").json()["map"]
    assert [s["statement"] for s in doc_map["statements"]] == ["SOFP", "SOPL", "SOCI", "SOCF", "SOCIE"]
    assert doc_map["notes"][0] == {"number": "1", "title": "Plant and equipment", "first_page": 3,
                                   "last_page": 3, "sub_notes": []}
    assert doc_map["open_points"] == [] and doc_map["unit"]["value"] == "RM"
    assert doc_map["pages"][1] == {"page": 2, "folio": "4", "rotation": 0, "kind": "statement",
                                   "title": "Statement of financial position", "status": "read", "reason": None}
    assert doc_map["pages"][3]["status"] == "blank"

    setup = signed_in.get(f"/api/runs/{run_id}/setup").json()["setup"]
    assert setup["year"] == 2021 and setup["standard"]["value"] == "MFRS"
    soci = next(s for s in setup["statements"] if s["statement"] == "SOCI")
    assert soci["layout"] == "NotPrepared"
    assert soci["layouts"]["MFRS"] == [{"value": "BeforeTax", "label": "Before tax"},
                                       {"value": "NetOfTax", "label": "Net of tax"},
                                       {"value": "NotPrepared", "label": "Not printed"}]
    socie = next(s for s in setup["statements"] if s["statement"] == "SOCIE")
    # Retained earnings is offered only under MPERS.
    assert [c["value"] for c in socie["layouts"]["MFRS"]] == ["Default"]
    assert socie["layouts"]["MPERS"] == [{"value": "Default", "label": "Changes in equity"},
                                         {"value": "SoRE", "label": "Retained earnings"}]


async def test_a_reader_that_never_saves_fails_the_stage_and_a_retry_reuses_its_row(signed_in, monkeypatch):
    use_world(monkeypatch, [("read_pages", {"pages": [1]}), "I could not decide."])
    run_id = upload(signed_in)
    assert await worker.run_once()

    progress = signed_in.get(f"/api/runs/{run_id}/read").json()["read"]
    assert progress["status"] == "failed" and progress["error"].startswith("The Reader did not save the document map.")
    assert signed_in.get(f"/api/runs/{run_id}/map").json() == {"detail": "The document has not been mapped yet."}
    with db.connect() as conn:
        assert conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()[0] == "failed"
        transcribed = conn.execute("SELECT COUNT(*) FROM model_calls WHERE run_id = ? AND source = 'transcription'",
                                   (run_id,)).fetchone()[0]

    use_world(monkeypatch, [("save_map", {"document_map": fakes.good_map()}), "Saved."])
    response = signed_in.post(f"/api/runs/{run_id}/read/retry")
    assert response.status_code == 202 and response.json()["read"]["status"] == "waiting"
    assert await worker.run_once()

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM stages WHERE run_id = ? AND name = 'read'",
                            (run_id,)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE run_id = ?", (run_id,)).fetchone()[0] == 2
        assert conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()[0] == "setup"
        # The pages were not transcribed again.
        assert conn.execute("SELECT COUNT(*) FROM model_calls WHERE run_id = ? AND source = 'transcription'",
                            (run_id,)).fetchone()[0] == transcribed
    assert signed_in.get(f"/api/runs/{run_id}/read").json()["read"]["status"] == "done"
    again = signed_in.post(f"/api/runs/{run_id}/read/retry")
    assert again.status_code == 409
    assert again.json() == {"detail": "Reading has not failed, so there is nothing to try again."}


async def test_a_reader_is_sent_back_until_it_saves_and_refused_saves_cost_no_retries(signed_in, monkeypatch):
    bad = {"document_map": fakes.good_map(statements=fakes.statements(SOFP={"pages": [52]}), unit=fakes.finding("$"))}
    # More refused saves than the tool's four retries, and an answer in words before any save.
    steps = ["I think the map is clear.", *[("save_map", bad)] * 6, ("save_map", {"document_map": fakes.good_map()}),
             "Saved."]
    seen: list = []
    use_world(monkeypatch, steps, seen)
    run_id = upload(signed_in)
    assert await worker.run_once()

    with db.connect() as conn:
        assert conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()[0] == "setup"
    sent_back = " ".join(str(p.content) for p in seen[1][-1].parts)   # the request after the words
    assert reader.SAVE_FIRST in sent_back
    saves = [p.content for p in tool_results(seen[-1], "save_map")]
    assert len(saves) == 7 and saves[-1].startswith("Saved")
    for refused in saves[:-1]:   # every problem in one answer
        assert refused.startswith(reader.NOT_SAVED)
        assert "Page 52 for SOFP" in refused and "The unit must be RM, RM'000 or RM'000,000" in refused


def test_reading_routes_need_a_document(signed_in):
    run_id = make_run()
    for path in ("read", "map", "setup"):
        assert signed_in.get(f"/api/runs/{run_id}/{path}").json() == {"detail": "This run has no document."}
    assert signed_in.get("/api/runs/999/map").status_code == 404


def test_reading_routes_need_a_session(client):
    assert client.get("/api/runs/1/map").status_code == 401


def test_in_dev_sign_in_mode_an_upload_works(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("AUTH_MODE", "dev")
    with TestClient(create_app(start_worker=False), base_url="http://localhost:8100") as dev_client:
        response = dev_client.post("/api/runs", files={"file": ("t.pdf", io.BytesIO(fakes.build_pdf()),
                                                                 "application/pdf")})
    assert response.status_code == 200, response.text
    assert response.json()["run"]["owner_email"] == "dev@localhost"
    with db.connect() as conn:
        assert conn.execute("SELECT password_hash FROM users WHERE email = 'dev@localhost'").fetchone()[0] is None


def test_outside_dev_mode_no_dev_user_is_made(client):
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users WHERE email = 'dev@localhost'").fetchone()[0] == 0


async def test_a_second_upload_of_the_same_pdf_reuses_every_reading(signed_in, monkeypatch):
    use_world(monkeypatch, STEPS)
    first = upload(signed_in)
    assert await worker.run_once()
    use_world(monkeypatch, STEPS)
    second = upload(signed_in)
    assert await worker.run_once()

    with db.connect() as conn:
        calls = {run: conn.execute("SELECT COUNT(*) FROM model_calls WHERE run_id = ? AND source = 'transcription'",
                                   (run,)).fetchone()[0] for run in (first, second)}
        texts = [{r[0] for r in conn.execute("SELECT content_json FROM pages p JOIN documents d ON d.id = p.document_id "
                                             "WHERE d.run_id = ?", (run,))} for run in (first, second)]
    assert calls[first] > 0 and calls[second] == 0
    assert texts[1] == texts[0]
    messages = [e["message"] for e in list_events(run_id=second)]
    assert "Read page 2 of 4 from an earlier reading of the same page." in messages


async def test_a_deleted_run_takes_its_readings_with_it(signed_in, monkeypatch):
    use_world(monkeypatch, STEPS)
    first = upload(signed_in)
    assert await worker.run_once()
    assert signed_in.delete(f"/api/runs/{first}").status_code in (200, 204)
    use_world(monkeypatch, STEPS)
    second = upload(signed_in)
    assert await worker.run_once()
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM model_calls WHERE run_id = ? AND source = 'transcription'",
                            (second,)).fetchone()[0] > 0


def test_a_reading_key_changes_with_the_picture_the_text_layer_or_the_model():
    from app.reading import transcribe
    key = transcribe.reading_key("gpt-6-luna", b"jpg", "text")
    assert key == transcribe.reading_key("gpt-6-luna", b"jpg", "text")
    assert len({key, transcribe.reading_key("gpt-6-luna", b"jpg2", "text"),
                transcribe.reading_key("gpt-6-luna", b"jpg", "text2"),
                transcribe.reading_key("claude-haiku-5-5", b"jpg", "text")}) == 4


def test_an_added_note_takes_its_place_by_page_and_number():
    from app.reading.map_schema import DocumentMap, MapCorrection, Note
    doc_map = DocumentMap.model_construct(notes=[Note(number=n, title=n, first_page=9, last_page=9) for n in ("4", "10")],
                                          statements=[], note_gaps=[], other_sections=[])
    out = MapCorrection(notes=[Note(number="5", title="5", first_page=9, last_page=9)]).applied_to(doc_map)
    assert [n.number for n in out.notes] == ["4", "5", "10"]
