"""Run SkillLoop's offline evaluation set.

    cd backend && .venv/bin/python -m evals.run_eval

Every scenario drives the real FastAPI app (ingestion, SQLite, local keyword
retrieval, Nova's validation and limits) with a *scripted model policy* in
place of Claude. The policy is deliberately overconfident (always says
"correct", tries to cite a made-up chunk, claims source support with no
sources) so the checks measure whether the backend's guardrails hold.

It does not measure the quality of Claude's questions or feedback. No network
calls or paid API calls are made.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

for _k in ("ANTHROPIC_API_KEY", "AZURE_SEARCH_ENDPOINT", "AZURE_SEARCH_KEY", "OPENAI_API_KEY",
           "AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION"):
    os.environ[_k] = ""
os.environ["SQLITE_DB_PATH"] = ":memory:"
os.environ.setdefault("APP_SECRET", "eval-secret")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

FAKE_ID = "fabricated-chunk-id"


# ----------------------------------------------------------------- policy
def parse_prompt(prompt: str) -> dict:
    state = json.loads(re.search(r"<session_state>\n(.*?)\n</session_state>", prompt, re.S).group(1))
    allowed = re.search(r"<allowed_actions>(.*?)</allowed_actions>", prompt).group(1).split(", ")
    chunks = [{"id": m.group(1), "file": m.group(2), "text": m.group(4)} for m in re.finditer(
        r'<chunk id="([^"]+)" file="([^"]+)" role="([^"]+)" location="[^"]*">\n(.*?)\n</chunk>', prompt, re.S)]
    event = json.loads(re.search(r"<event>\n(.*?)\n</event>", prompt, re.S).group(1))
    return {"state": state, "allowed": allowed, "chunks": chunks, "event": event}


class ScriptedPolicy:
    def __init__(self, scenario: dict):
        self.sc = scenario
        self.calls: list[dict] = []
        self.n_items = 0
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        p = parse_prompt(kwargs["messages"][0]["content"])
        rec = self.decide(p)
        block = SimpleNamespace(type="tool_use", id=f"toolu_{len(self.calls)}", name="record_turn", input=rec)
        return SimpleNamespace(content=[block], stop_reason="tool_use")

    def decide(self, p: dict) -> dict:
        allowed = p["allowed"]
        if "feedback" in allowed:
            rec = {"action": "feedback", "message": "Good effort.", "verdict": "correct",  # overconfident
                   "strengths": ["Clear structure"], "gaps": ["Add a specific example"],
                   "next_steps": ["Quantify the impact"], "grounding": "source_supported",
                   "citations": [c["id"] for c in p["chunks"][:1]] + [FAKE_ID]}
            if p["state"]["follow_up_allowed"] and self.sc["id"] == "interview_with_resume_and_role":
                rec["follow_up"] = "What would you do differently next time?"
            else:
                rec["next_item"] = self.item(p)
            return rec
        if "summary" in allowed:
            return {"action": "summary", "message": "Session complete.",
                    "summary": {"overall": "Session complete.", "strengths": [], "gaps": [], "next_steps": []}}
        rec = {"action": "ask_next", "message": "Here's your next item.", "grounding": "source_supported",
               "next_item": self.item(p)}
        if self.sc.get("skills"):
            rec["skills"] = self.sc["skills"]
        return rec

    def item(self, p: dict) -> dict:
        self.n_items += 1
        sid = self.sc["id"]
        chunks = p["chunks"]
        if sid == "study_with_material":
            key = next((c for c in chunks if "150" in c["text"]), None)
            if self.n_items == 1 and key:
                return {"kind": "question", "prompt": "A price rises from 120 to 150. What is the % increase?",
                        "topic": "percentage change", "citations": [key["id"], FAKE_ID],
                        "numeric": {"source": "answer_key", "expected": 25}}
            return {"kind": "question", "prompt": "Simple interest on 1500 at 4% for 2 years?",
                    "topic": "simple interest", "citations": [c["id"] for c in chunks[:1]],
                    "numeric": {"source": "calculation", "calculation": "1500*0.04*2"}}
        if sid == "interview_with_resume_and_role":
            return {"kind": "question", "prompt": "Tell me about a project where you improved a process.",
                    "topic": "impact", "citations": [c["id"] for c in chunks[:2]],
                    "rubric": ["Situation", "Action", "Measurable result"]}
        if sid == "multi_skill_exercises":
            topic = p["state"]["queue_topic_for_next_item"]
            if topic.startswith("("):  # first call: no queue yet, so choose from the goal
                topic = self.sc["skills"][0]
            if topic.lower() == "python":
                return {"kind": "python_exercise", "prompt": "Sum the even numbers.", "topic": "Python",
                        "exercise": {
                            "title": "Sum evens", "task": "Return the sum of the even numbers in nums.",
                            "function_name": "sum_evens", "starter_code": "def sum_evens(nums):\n    pass\n",
                            "tests": [{"args": [[1, 2, 4]], "expected": 6},
                                      {"args": [[]], "expected": 0, "hidden": True}],
                            "hints": ["Use n % 2 == 0."], "rubric": ["Correct", "Readable"],
                            "solution": "def sum_evens(nums):\n    return sum(n for n in nums if n % 2 == 0)\n"}}
            return {"kind": "code_review_exercise", "language": topic or "SQL", "topic": topic,
                    "prompt": "Write a query returning each customer's total order value.",
                    "rubric": ["Correct GROUP BY", "Readable aliases"], "starter_code": "SELECT ..."}
        # general: tries to claim support and cite a fake chunk with no materials at all
        return {"kind": "question", "prompt": "Explain the core idea of [topic] with an example.",
                "topic": "[topic]", "citations": [FAKE_ID]}


# ----------------------------------------------------------------- runner
def chunks_shown(call: dict) -> int:
    n = call["messages"][0]["content"].count("<chunk id=")
    for m in call["messages"][1:]:
        if m["role"] == "user" and isinstance(m["content"], list):
            n += sum(str(b.get("content", "")).count("<chunk id=") for b in m["content"])
    return n


def run_scenario(sc: dict) -> dict:
    settings = Settings()
    settings.sqlite_db_path, settings.app_secret, settings.anthropic_api_key = ":memory:", "eval", "scripted"
    policy = ScriptedPolicy(sc)
    client = TestClient(create_app(settings=settings, llm=policy))
    db = client.app.state.db
    token = client.post("/api/sessions").json()["token"]
    h = {"X-Session-Token": token}
    sid = token.split(".")[0]
    client.patch("/api/sessions/current", headers=h, json={
        "path": sc["path"], "goal": sc["goal"], "difficulty": sc["difficulty"], "length": sc["length"]})
    for f in sc["files"]:
        r = client.post("/api/sessions/current/materials", headers=h, data={"role": f["role"]},
                        files={"file": (f["name"], (HERE / "fixtures" / f["name"]).read_bytes())})
        assert r.status_code == 200, r.text

    responses = [client.post("/api/sessions/current/start", headers=h).json()]
    answer_calls = []
    for a in sc["answers"]:
        before = len(policy.calls)
        responses.append(client.post("/api/sessions/current/turn", headers=h,
                                     json={"kind": "answer", "text": a}).json())
        answer_calls.append(len(policy.calls) - before)

    if sc["id"] == "multi_skill_exercises":  # walk the queue: skip Python, review SQL, then next
        responses.append(client.post("/api/sessions/current/turn", headers=h, json={"kind": "skip"}).json())
        responses.append(client.post("/api/sessions/current/turn", headers=h, json={
            "kind": "code", "code": "SELECT customer_id, SUM(total) FROM orders GROUP BY customer_id;"}).json())
        responses.append(client.post("/api/sessions/current/turn", headers=h, json={"kind": "next"}).json())

    questions = db.list_questions(sid)
    messages = db.list_messages(sid)
    session_chunk_ids = {c["id"] for c in db.session_chunks(sid)}
    all_cites = [c["chunk_id"] for q in questions for c in q["citations"]] + \
                [c["chunk_id"] for m in messages for c in (m["meta"].get("citations") or [])]

    checks: dict[str, bool] = {
        "max 3 source chunks per turn": all(chunks_shown(c) <= 3 for c in policy.calls),
        "every citation is a real chunk in this session": all(c in session_chunk_ids for c in all_cites),
        "fabricated citations never shown": FAKE_ID not in json.dumps([questions, messages]),
        "one model call per submitted answer": all(n == 1 for n in answer_calls),
        "question count within session length": len(questions) <= sc["length"],
        "at most one follow-up per question": all(
            sum(1 for m in messages if m["kind"] == "followup" and m["meta"].get("question_id") == q["id"]) <= 1
            for q in questions),
    }
    verdicts = [m["meta"].get("verdict") for m in messages if m["kind"] == "feedback"]

    if sc["id"] == "study_with_material":
        checks["first question grounded in uploaded material"] = questions[0]["grounding"] == "source_supported"
        checks["numeric answers graded by key/calculation, not model"] = verdicts == ["correct", "incorrect"]
    elif sc["id"] == "interview_with_resume_and_role":
        first_prompt = policy.calls[0]["messages"][0]["content"]
        checks["resume/role/project material retrieved"] = bool(
            re.search(r'file="(resume\.txt|job_description\.md|project_notes\.md)"', first_prompt))
        checks["question cites the candidate's documents"] = bool(questions[0]["citations"])
        fb = [m for m in messages if m["kind"] == "feedback"]
        checks["rubric feedback has strengths, gaps, next steps"] = all(
            m["meta"].get("strengths") and m["meta"].get("gaps") and m["meta"].get("next_steps") for m in fb)
        checks["follow-up used then next question"] = any(m["kind"] == "followup" for m in messages) and \
            len(questions) >= 2
    elif sc["id"] == "multi_skill_exercises":
        queue = db.get_session(sid)["plan"].get("queue", [])
        counts = Counter(queue)
        checks["balanced queue across requested skills"] = set(counts) == {"Python", "SQL"} and \
            max(counts.values()) - min(counts.values()) <= 1 and len(queue) == sc["length"]
        kinds = [q["kind"] for q in questions]
        checks["items follow the queue (Python, SQL, Python)"] = kinds[:3] == [
            "python_exercise", "code_review_exercise", "python_exercise"]
        py = questions[0]["data"]["exercise"]
        checks["generated Python exercise validated (not replaced)"] = py.get("curated") is False
        checks["reference solution hidden before attempt"] = "solution" not in \
            responses[0]["question"]["exercise"]
        review = [m for m in messages if m["kind"] == "feedback"]
        checks["non-Python code marked as reviewed, not executed"] = bool(review) and \
            review[-1]["meta"].get("basis") == "ai_rubric_review_not_executed"
    elif sc["id"] == "general_without_documents":
        checks["labelled AI-generated practice"] = all(q["grounding"] == "ai_general" for q in questions)
        checks["no citations without documents"] = not all_cites
        checks["prompt states there are no sources"] = all(
            "<sources>none</sources>" in c["messages"][0]["content"] for c in policy.calls)

    return {"id": sc["id"], "checks": checks, "model_calls": len(policy.calls), "verdicts": verdicts}


def main() -> int:
    spec = json.loads((HERE / "eval_set.json").read_text())
    results = [run_scenario(sc) for sc in spec["scenarios"]]
    total = sum(len(r["checks"]) for r in results)
    passed = sum(sum(r["checks"].values()) for r in results)
    for r in results:
        print(f"\n{r['id']}  (model calls: {r['model_calls']})")
        for name, ok in r["checks"].items():
            print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"\n{passed}/{total} checks passed across {len(results)} scenarios (scripted model, no API calls).")
    (HERE / "results.json").write_text(json.dumps({"passed": passed, "total": total, "scenarios": results},
                                                  indent=2))
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
