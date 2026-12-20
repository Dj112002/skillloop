"""Citations: only real, retrieved, same-session chunks can be cited; pages/headings are preserved."""
from __future__ import annotations

from app.ingest import IngestError, extract_chunks

from .conftest import FIXTURES, make_pdf, new_session, sid_of, upload


def _question_citing(ids: list[str], grounding: str = "source_supported") -> callable:
    def make(_kwargs):
        return {
            "action": "ask_next", "message": "From your notes:", "grounding": grounding, "citations": ids,
            "next_item": {"kind": "question", "prompt": "What is the formula for percentage change?",
                          "topic": "percentages", "citations": ids, "reference_answer": "(new-original)/original*100"},
        }
    return make


def test_pdf_chunks_keep_page_numbers_and_markdown_keeps_headings():
    pdf = make_pdf(["Mitochondria produce ATP.", "Ribosomes build proteins."])
    chunks, pages = extract_chunks("bio.pdf", pdf, 5_000_000)
    assert pages == 2
    assert [c["page"] for c in chunks] == [1, 2]
    md_chunks, _ = extract_chunks("notes.md", (FIXTURES / "study_notes.md").read_bytes(), 5_000_000)
    assert any(c["heading"] == "Unit 3: Rates and Percentages › Simple interest" for c in md_chunks)


def test_pdf_without_text_gives_a_useful_error(client):
    h = new_session(client)
    r = upload(client, h, "scan.pdf", content=make_pdf([""]))
    assert r.status_code == 422
    assert "no extractable text" in r.json()["detail"]
    try:
        extract_chunks("x.exe", b"MZ", 100)
    except IngestError as exc:
        assert "Unsupported file type" in str(exc)


def test_upload_limits(client):
    h = new_session(client)
    r = upload(client, h, "big.txt", content=b"a" * (5 * 1024 * 1024 + 10))
    assert r.status_code == 422 and "larger than" in r.json()["detail"]


def test_fabricated_citations_are_dropped(client):
    h = new_session(client, goal="Quiz me on this material", path="study")
    upload(client, h, FIXTURES / "study_notes.md")
    sid = sid_of(h)
    real = [c["id"] for c in client.app_state.db.session_chunks(sid)
            if "Percentage change" in (c["heading"] or "")]
    assert real

    def make(kwargs):
        prompt = kwargs["messages"][0]["content"]
        retrieved = [cid for cid in real if cid in prompt]
        assert retrieved, "the relevant chunk should have been retrieved into <sources>"
        return _question_citing([retrieved[0], "made-up-chunk-id"])(kwargs)

    client.fake.push(make)
    body = client.post("/api/sessions/current/start", headers=h).json()
    cites = body["question"]["citations"]
    assert [c["chunk_id"] for c in cites] == [real[0]]
    assert cites[0]["filename"] == "study_notes.md"
    assert cites[0]["location"].endswith("Percentage change")
    assert body["question"]["grounding"] == "source_supported"


def test_supported_claim_without_valid_citation_is_downgraded(client):
    h = new_session(client, goal="Quiz me", path="study")
    upload(client, h, FIXTURES / "study_notes.md")
    client.fake.push(_question_citing(["not-a-real-id"]))
    body = client.post("/api/sessions/current/start", headers=h).json()
    assert body["question"]["citations"] == []
    assert body["question"]["grounding"] == "ai_general"  # labelled AI-generated in the UI


def test_other_sessions_chunks_cannot_be_cited(client):
    a = new_session(client, goal="Quiz me", path="study")
    upload(client, a, FIXTURES / "study_notes.md")
    a_ids = [c["id"] for c in client.app_state.db.session_chunks(sid_of(a))]
    b = new_session(client, goal="Quiz me", path="study")
    upload(client, b, FIXTURES / "project_notes.md")
    client.fake.push(_question_citing(a_ids[:2]))
    body = client.post("/api/sessions/current/start", headers=b).json()
    assert body["question"]["citations"] == []


def test_no_more_than_three_chunks_per_turn(client):
    h = new_session(client, goal="percentage interest unit rate", path="study")
    for name in ("study_notes.md", "answer_key.md"):
        upload(client, h, FIXTURES / name)

    def greedy_search(_kwargs):
        from .conftest import response, tool_use
        return response(tool_use("search_materials", {"query": "interest"}, 1),
                        tool_use("get_rubric_and_key", {"query": "answer"}, 2))

    client.fake.push(greedy_search, _question_citing([]))
    client.post("/api/sessions/current/start", headers=h)
    first_prompt = client.fake.prompt(0)
    assert first_prompt.count("<chunk id=") <= 3
    tool_results = client.fake.calls[1]["messages"][2]["content"]
    shown_later = sum(r["content"].count("<chunk id=") for r in tool_results)
    assert first_prompt.count("<chunk id=") + shown_later <= 3


def test_general_practice_without_documents_is_labelled_ai_generated(client):
    h = new_session(client, goal="Create exercises for [topic] at [level]", path="general")
    client.fake.push(_question_citing([], grounding="source_supported"))
    body = client.post("/api/sessions/current/start", headers=h).json()
    assert body["question"]["grounding"] == "ai_general"
    assert "<sources>none</sources>" in client.fake.prompt(0)
