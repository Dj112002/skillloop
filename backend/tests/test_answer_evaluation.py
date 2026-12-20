"""Answer evaluation: numeric verification, action validation, follow-up and question limits."""
from __future__ import annotations

import pytest

from app.evaluation import CalcError, check_numeric, extract_number, safe_eval

from .conftest import FIXTURES, QUESTION, feedback, new_session, response, sid_of, tool_use, upload


def test_safe_eval_only_allows_arithmetic():
    assert safe_eval("(150-120)/120*100") == pytest.approx(25)
    assert safe_eval("2^3 + sqrt(16)") == 12
    for bad in ("__import__('os').system('ls')", "().__class__", "x + 1", "9**9**9", "1/0"):
        with pytest.raises(CalcError):
            safe_eval(bad)


def test_extract_number():
    assert extract_number("I think it's 1,200 dollars") == 1200
    assert extract_number("x = 12.5") == 12.5
    assert extract_number("about 3/4") == 0.75
    assert extract_number("no idea") is None


def test_numeric_needs_a_key_or_verified_calculation():
    calc_q = {"data": {"numeric": {"source": "calculation", "calculation": "(150-120)/120*100"}}, "citations": []}
    assert check_numeric(calc_q, "25%")["verdict"] == "correct"
    assert check_numeric(calc_q, "30%")["verdict"] == "incorrect"
    unsupported = {"data": {"numeric": {"source": "none", "expected": 25}}, "citations": []}
    assert check_numeric(unsupported, "25")["verdict"] == "not_verifiable"
    key_without_citation = {"data": {"numeric": {"source": "answer_key", "expected": 25}}, "citations": []}
    assert check_numeric(key_without_citation, "25")["verdict"] == "not_verifiable"
    key_q = {"data": {"numeric": {"source": "answer_key", "expected": 25}}, "citations": [{"chunk_id": "c"}]}
    assert check_numeric(key_q, "25 percent")["verdict"] == "correct"


def _numeric_question(source: str, citations=None, expected=None, calculation=None):
    def make(_kwargs):
        return {"action": "ask_next", "message": "Try this one.", "grounding": "ai_general",
                "next_item": {"kind": "question", "prompt": "A price rises from 120 to 150. Percentage increase?",
                              "topic": "percentages", "citations": citations or [],
                              "numeric": {"source": source, "expected": expected, "calculation": calculation}}}
    return make


def test_model_cannot_mark_unverifiable_numeric_answers_correct(client):
    h = new_session(client, goal="Help me prepare for this test", path="general")
    client.fake.push(_numeric_question("none", expected=25), feedback("correct"))
    client.post("/api/sessions/current/start", headers=h)
    body = client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "25%"}).json()
    fb = [m for m in body["new_messages"] if m["kind"] == "feedback"][0]
    assert fb["meta"]["verdict"] == "not_verifiable"
    assert "cannot be confirmed" in fb["content"]


def test_verified_calculation_overrides_a_wrong_model_verdict(client):
    h = new_session(client, goal="Help me prepare for this test", path="general")
    client.fake.push(_numeric_question("calculation", calculation="(150-120)/120*100"), feedback("correct"))
    client.post("/api/sessions/current/start", headers=h)
    body = client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "20%"}).json()
    fb = [m for m in body["new_messages"] if m["kind"] == "feedback"][0]
    assert fb["meta"]["verdict"] == "incorrect"
    assert fb["meta"]["numeric_check"]["expected"] == pytest.approx(25)


def test_answer_key_claim_needs_the_number_in_a_cited_chunk(client):
    h = new_session(client, goal="Quiz me on this material", path="study")
    upload(client, h, FIXTURES / "answer_key.md", role="answer_key")
    sid = sid_of(h)
    key_chunk = next(c["id"] for c in client.app_state.db.session_chunks(sid) if "Q1" in (c["heading"] or ""))

    # Claims answer_key with a number that is NOT in the cited chunk -> downgraded.
    client.fake.push(_numeric_question("answer_key", citations=[key_chunk], expected=99))
    client.post("/api/sessions/current/start", headers=h)
    q = client.app_state.db.current_question(sid)
    assert q["data"]["numeric"]["source"] == "none"

    # Supported claim is kept and grades deterministically.
    h2 = new_session(client, goal="Quiz me on this material", path="study")
    upload(client, h2, FIXTURES / "answer_key.md", role="answer_key")
    sid2 = sid_of(h2)
    key2 = next(c["id"] for c in client.app_state.db.session_chunks(sid2) if "Q1" in (c["heading"] or ""))
    client.fake.push(_numeric_question("answer_key", citations=[key2], expected=25), feedback("incorrect"))
    client.post("/api/sessions/current/start", headers=h2)
    body = client.post("/api/sessions/current/turn", headers=h2, json={"kind": "answer", "text": "25"}).json()
    fb = [m for m in body["new_messages"] if m["kind"] == "feedback"][0]
    assert fb["meta"]["verdict"] == "correct"


def test_one_claude_call_per_submitted_answer(client):
    h = new_session(client, goal="Quiz me on [topic]", path="general")
    client.fake.push(QUESTION, feedback())
    client.post("/api/sessions/current/start", headers=h)
    before = len(client.fake.calls)
    client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "my answer"})
    assert len(client.fake.calls) - before == 1


def test_at_most_one_follow_up_per_question(client):
    h = new_session(client, goal="Interview practice", path="interview")
    client.fake.push(QUESTION,
                     feedback("partially_correct", follow_up="Can you give a concrete example?", next_item=None),
                     feedback("correct", follow_up="Another follow-up?", next_item=None))
    client.post("/api/sessions/current/start", headers=h)
    b1 = client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "first"}).json()
    assert any(m["kind"] == "followup" for m in b1["new_messages"])
    assert b1["question"]["status"] == "open"
    assert "follow_up_allowed\": true" in client.fake.prompt(-1)
    b2 = client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "second"}).json()
    assert not any(m["kind"] == "followup" for m in b2["new_messages"])
    assert b2["question"]["status"] == "answered"
    assert "follow_up_allowed\": false" in client.fake.prompt(-1)


def test_session_is_capped_at_its_length(client):
    h = new_session(client, goal="Quiz me", path="general", length=5)
    client.fake.push(QUESTION)
    client.post("/api/sessions/current/start", headers=h)
    for _ in range(5):
        client.fake.push(feedback())
        body = client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "x"}).json()
    assert body["session"]["questions_asked"] == 5
    assert body["session"]["status"] == "complete"
    assert any(m["kind"] == "summary" for m in body["new_messages"])


def test_invalid_or_disallowed_actions_are_rejected_then_retried(client):
    h = new_session(client, goal="Quiz me", path="general")
    bad_schema = {"action": "ask_next", "message": "", "next_item": None}
    disallowed = {"action": "summary", "message": "Done!"}
    client.fake.push(bad_schema, disallowed, QUESTION)
    body = client.post("/api/sessions/current/start", headers=h).json()
    assert body["question"]["prompt"] == QUESTION["next_item"]["prompt"]
    assert len(client.fake.calls) == 3
    # The validation errors were sent back to the model as tool_result errors.
    msgs = client.fake.calls[-1]["messages"]
    errors = [b for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
              for b in m["content"] if b.get("is_error")]
    assert len(errors) == 2


def test_model_calls_per_turn_are_capped(client):
    h = new_session(client, goal="Quiz me", path="general")
    chatter = response(type("T", (), {"type": "text", "text": "hmm"})(), stop_reason="end_turn")
    client.fake.push(chatter, chatter, chatter)
    r = client.post("/api/sessions/current/start", headers=h)
    assert r.status_code == 502
    assert len(client.fake.calls) == 3


def test_hints_retry_and_reveal_do_not_call_claude(client):
    h = new_session(client, goal="Quiz me", path="general")
    client.fake.push(QUESTION)
    client.post("/api/sessions/current/start", headers=h)
    n = len(client.fake.calls)
    hint = client.post("/api/sessions/current/turn", headers=h, json={"kind": "hint"}).json()
    assert hint["new_messages"][0]["content"] == "Think about the definition."
    assert client.post("/api/sessions/current/turn", headers=h, json={"kind": "reveal"}).status_code == 409
    client.fake.push(feedback(next_item=None))
    client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "x"})
    assert client.post("/api/sessions/current/turn", headers=h, json={"kind": "retry"}).status_code == 200
    reveal = client.post("/api/sessions/current/turn", headers=h, json={"kind": "reveal"}).json()
    assert reveal["question"]["reference_answer"] == "A model answer."
    assert len(client.fake.calls) == n + 1  # only the answer used Claude


def test_refusal_is_reported_cleanly(client):
    h = new_session(client, goal="Quiz me", path="general")
    client.fake.push(response(stop_reason="refusal"))
    r = client.post("/api/sessions/current/start", headers=h)
    assert r.status_code == 422 and "can't help" in r.json()["detail"]


def test_tool_use_blocks_with_text_are_handled(client):
    h = new_session(client, goal="Quiz me", path="general")
    text_block = type("T", (), {"type": "text", "text": "Sure"})()
    client.fake.push(response(text_block, tool_use("record_turn", QUESTION)))
    body = client.post("/api/sessions/current/start", headers=h).json()
    assert body["question"]["kind"] == "question"


def test_feedback_does_not_repeat_the_next_question(client):
    """The next question has its own message (shown and spoken), so feedback must not preview it too."""
    h = new_session(client, goal="Quiz me on adding numbers", path="general")
    nxt = {"kind": "question", "prompt": "Interview question: What is 9 plus 4? Tell us how you got your answer.",
           "topic": "addition", "hints": ["Count on from 9."], "reference_answer": "13"}
    client.fake.push(QUESTION, feedback(
        message="Right, 7 plus 5 is 12. Next question: What is 9 plus 4? Tell us how you got your answer.",
        next_item=nxt))
    client.post("/api/sessions/current/start", headers=h)
    body = client.post("/api/sessions/current/turn", headers=h, json={"kind": "answer", "text": "12"}).json()
    fb = [m for m in body["new_messages"] if m["kind"] == "feedback"][0]
    q = [m for m in body["new_messages"] if m["kind"] == "question"][0]
    assert fb["content"] == "Right, 7 plus 5 is 12."
    assert "9 plus 4" in q["meta"]["prompt"]
    assert "9 plus 4" not in fb["content"]
