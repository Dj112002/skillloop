"""Session isolation: tokens, scoped storage, scoped retrieval, Azure filters and clearing data."""
from __future__ import annotations

import json

import httpx

from app.db import Database
from app.retrieval import Retriever
from app.security import new_session_id, sign, verify

from .conftest import FIXTURES, QUESTION, feedback, make_settings, new_session, sid_of, upload


def test_tokens_are_signed_and_forgery_is_rejected(client):
    sid = new_session_id()
    token = sign(sid, "secret")
    assert verify(token, "secret") == sid
    assert verify(token, "other-secret") is None
    assert verify(f"{sid}.deadbeef", "secret") is None
    assert verify("../../etc.passwd", "secret") is None
    r = client.get("/api/sessions/current", headers={"X-Session-Token": sign(sid, "wrong")})
    assert r.status_code == 401


def test_materials_and_chunks_are_scoped_to_their_session(client):
    a, b = new_session(client), new_session(client)
    assert upload(client, a, FIXTURES / "study_notes.md").status_code == 200
    db: Database = client.app_state.db
    retr: Retriever = client.app_state.retriever
    sid_a, sid_b = sid_of(a), sid_of(b)

    a_chunks = db.session_chunks(sid_a)
    assert a_chunks and db.session_chunks(sid_b) == []
    # Session B cannot read A's chunks by id, nor find them by search.
    assert db.get_chunks(sid_b, [c["id"] for c in a_chunks]) == []
    assert retr.search(sid_b, "percentage change interest", 3).chunks == []
    assert retr.search(sid_a, "percentage change interest", 3).chunks

    # B's token cannot delete A's material.
    mid = client.get("/api/sessions/current", headers=a).json()["materials"][0]["id"]
    assert client.delete(f"/api/sessions/current/materials/{mid}", headers=b).status_code == 404
    assert len(db.list_materials(sid_a)) == 1


def test_clear_session_deletes_chunks_answers_and_feedback(client):
    h = new_session(client, goal="Quiz me on this material", path="study")
    upload(client, h, FIXTURES / "study_notes.md")
    client.fake.push(QUESTION, feedback())
    assert client.post("/api/sessions/current/start", headers=h).status_code == 200
    assert client.post("/api/sessions/current/turn", headers=h,
                       json={"kind": "answer", "text": "It compares values"}).status_code == 200
    db: Database = client.app_state.db
    sid = sid_of(h)
    assert db.list_answers(sid) and db.session_chunks(sid) and db.list_messages(sid)

    assert client.delete("/api/sessions/current", headers=h).json() == {"deleted": True}
    assert db.get_session(sid) is None
    assert db.list_answers(sid) == [] and db.session_chunks(sid) == [] and db.list_messages(sid) == []
    assert db.list_questions(sid) == [] and db.list_materials(sid) == []
    assert client.get("/api/sessions/current", headers=h).status_code == 401


def _azure_retriever(handler):
    settings = make_settings(azure_search_endpoint="https://example.search.windows.net",
                             azure_search_key="k", azure_search_index="idx")
    db = Database(":memory:")
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return Retriever(settings, db, http=http), db


def test_every_azure_query_is_filtered_by_session_id():
    seen: list[dict] = []
    sid = new_session_id()
    other = new_session_id()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        seen.append({"path": request.url.path, "body": body})
        if request.method == "GET":
            return httpx.Response(200, json={"name": "idx"})
        if request.url.path.endswith("/docs/search"):
            if body.get("select") == "id":
                return httpx.Response(200, json={"value": []})
            # Simulate a misbehaving index that returns another session's doc too.
            return httpx.Response(200, json={"value": [
                {"id": "mine", "session_id": sid}, {"id": "theirs", "session_id": other}]})
        return httpx.Response(200, json={"value": []})

    retr, db = _azure_retriever(handler)
    db.create_session(sid)
    db.create_session(other)
    db.add_material(sid, "notes.md", "material", None, [{"text": "alpha beta"}])
    db.add_material(other, "secret.md", "material", None, [{"text": "alpha beta secret"}])
    result = retr.search(sid, "alpha", 3)
    assert result.mode == "azure_keyword"
    search_calls = [c for c in seen if c["path"].endswith("/docs/search")]
    assert search_calls and all(c["body"]["filter"].startswith(f"session_id eq '{sid}'") for c in search_calls)
    assert "vectorQueries" not in search_calls[0]["body"]  # no embedding key -> keyword only, labelled as such
    assert all(c["material_id"] in {m["id"] for m in db.list_materials(sid)} for c in result.chunks)

    seen.clear()
    retr.delete_session(sid)
    assert seen and seen[0]["body"]["filter"] == f"session_id eq '{sid}'"


def test_azure_failure_falls_back_to_labelled_local_search():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    retr, db = _azure_retriever(handler)
    sid = new_session_id()
    db.create_session(sid)
    db.add_material(sid, "notes.md", "material", None, [{"text": "photosynthesis converts light"}])
    result = retr.search(sid, "photosynthesis", 3)
    assert result.mode == "local_keyword_after_error"
    assert len(result.chunks) == 1


def test_unsafe_session_ids_never_reach_an_azure_filter():
    retr, _ = _azure_retriever(lambda r: httpx.Response(200, json={"value": []}))
    try:
        retr._azure_search("x' or session_id ne 'y", "q", 3, None)
    except ValueError:
        pass
    else:
        raise AssertionError("unsafe id accepted")


def test_clearing_works_before_the_azure_index_exists():
    """Regression: clearing a session with no uploads used to fail with a 404 from Azure."""
    retr, db = _azure_retriever(lambda r: httpx.Response(404, json={"error": {"message": "index not found"}}))
    sid = new_session_id()
    db.create_session(sid)
    retr.delete_session(sid)  # must not raise
    retr.delete_material(sid, "m", ["c1"])  # must not raise
