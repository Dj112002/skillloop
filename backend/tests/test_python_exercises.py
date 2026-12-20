"""Python exercises: harness output, curated set, validation, hidden solutions, server never runs code."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.exercises import CURATED, validate_generated

from .conftest import HARNESS, new_session

# The harness is browser code (Pyodide). Tests load it to check exercise data and output format.
_ns: dict = {}
exec(compile(HARNESS.read_text(), str(HARNESS), "exec"), _ns)  # test-only, trusted file
run_tests = _ns["run_tests"]


def run(code: str, fn: str, tests: list[dict]) -> dict:
    return json.loads(run_tests(code, fn, json.dumps(tests)))


@pytest.mark.parametrize("ex", CURATED, ids=lambda e: e["id"])
def test_curated_reference_solutions_pass_all_tests(ex):
    out = run(ex["solution"], ex["function_name"], ex["tests"])
    assert out["ok"], out["error"]
    assert out["passed"] == out["total"] == len(ex["tests"])


@pytest.mark.parametrize("ex", CURATED, ids=lambda e: e["id"])
def test_curated_starter_code_does_not_already_pass(ex):
    out = run(ex["starter_code"], ex["function_name"], ex["tests"])
    assert out["passed"] < out["total"]
    validated, err = validate_generated(ex)
    assert validated is not None, err


def test_harness_reports_stdout_errors_and_mismatches():
    code = "def f(x):\n    print('debug', x)\n    return [x, x]\n"
    out = run(code, "f", [{"args": [1], "expected": [1, 1]}, {"args": [2], "expected": [2, 3]}])
    assert out["passed"] == 1 and out["total"] == 2
    assert "debug 1" in out["stdout"]
    assert out["tests"][1]["got"] == "[2, 2]"

    tuples = run("def f():\n    return (1, (2, 3))\n", "f", [{"args": [], "expected": [1, [2, 3]]}])
    assert tuples["passed"] == 1

    boom = run("def f():\n    return 1/0\n", "f", [{"args": [], "expected": 1}])
    assert boom["tests"][0]["error"].startswith("ZeroDivisionError") and "line 2" in boom["tests"][0]["error"]

    syntax = run("def f(:\n", "f", [{"args": [], "expected": 1}])
    assert not syntax["ok"] and syntax["error"].startswith("SyntaxError")

    missing = run("x = 1\n", "f", [{"args": [], "expected": 1}])
    assert "Define a function named f()" in missing["error"]

    no_input = run("def f():\n    return input()\n", "f", [{"args": [], "expected": ""}])
    assert "input() isn't available" in no_input["tests"][0]["error"]

    bools = run("def f():\n    return 1\n", "f", [{"args": [], "expected": True}])
    assert bools["passed"] == 0  # 1 is not True


def test_generated_exercise_validation():
    good = {
        "title": "Sum evens", "task": "Return the sum of even numbers in a list.",
        "function_name": "sum_evens", "starter_code": "def sum_evens(nums):\n    pass\n",
        "tests": [{"args": [[1, 2, 4]], "expected": 6}, {"args": [[]], "expected": 0, "hidden": True}],
        "solution": "def sum_evens(nums):\n    return sum(n for n in nums if n % 2 == 0)\n",
    }
    ex, err = validate_generated(good)
    assert ex and err is None
    for broken in (
        {**good, "function_name": "import"},
        {**good, "starter_code": "def other():\n    pass\n"},
        {**good, "tests": [{"args": [1], "expected": 1}]},
        {**good, "tests": [{"args": [[1]], "expected": 1, "hidden": True}] * 2},
        {**good, "tests": [{"args": [object()], "expected": 1}] * 2},
    ):
        assert validate_generated(broken)[0] is None


def _python_item(exercise):
    return {"action": "ask_next", "message": "Here's a Python exercise.", "grounding": "ai_general",
            "skills": ["Python"],
            "next_item": {"kind": "python_exercise", "prompt": "Exercise", "topic": "Python",
                          "exercise": exercise}}


def test_invalid_generated_exercise_falls_back_to_curated(client):
    h = new_session(client, goal="Create exercises for Python at beginner level", path="exercises")
    client.fake.push(_python_item({"title": "Broken", "function_name": "x"}))
    body = client.post("/api/sessions/current/start", headers=h).json()
    q = body["question"]
    assert q["kind"] == "python_exercise"
    assert q["exercise"]["curated"] is True
    assert "solution" not in q["exercise"]
    assert "curated one instead" in body["new_messages"][-1]["content"]


def test_solution_hidden_until_attempt_and_browser_results_drive_verdict(app_factory):
    client = app_factory(llm=None)  # offline: curated Python works without Claude
    h = new_session(client, curated_python=True, path="exercises", difficulty="beginner")
    body = client.post("/api/sessions/current/start", headers=h).json()
    q = body["question"]
    assert q["exercise"]["curated"] and "solution" not in q["exercise"]
    assert client.post("/api/sessions/current/turn", headers=h, json={"kind": "reveal"}).status_code == 409

    run_result = {"passed": 1, "total": 4, "tests": [{"index": 0, "passed": True}], "error": None}
    sub = client.post("/api/sessions/current/turn", headers=h,
                      json={"kind": "code", "code": "def f(): pass", "run": run_result}).json()
    fb = sub["new_messages"][-1]
    assert fb["meta"]["verdict"] == "partially_correct"
    assert fb["meta"]["basis"] == "browser_tests"

    rev = client.post("/api/sessions/current/turn", headers=h, json={"kind": "reveal"}).json()
    assert rev["question"]["exercise"]["solution"].startswith("def ")
    assert rev["new_messages"][-1]["meta"]["solution"]


def test_offline_mode_explains_what_is_unavailable(app_factory):
    client = app_factory(llm=None)
    caps = client.get("/api/health").json()["capabilities"]
    assert caps["coach"]["available"] is False and "ANTHROPIC_API_KEY" in caps["coach"]["message"]
    assert caps["speech"]["available"] is False and "AZURE_SPEECH_KEY" in caps["speech"]["message"]
    assert caps["retrieval"]["mode"] == "local_keyword"
    h = new_session(client, goal="Quiz me on [topic]", path="general")
    r = client.post("/api/sessions/current/start", headers=h)
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]
    r = client.post("/api/speech/tts", headers=h, json={"text": "hello"})
    assert r.status_code == 503


def test_server_code_never_executes_user_code():
    app_dir = Path(__file__).resolve().parent.parent / "app"
    banned = re.compile(r"\b(exec|eval)\s*\(|subprocess|os\.system|os\.popen|\bimport pty\b")
    offenders = [p.name for p in app_dir.glob("*.py") if banned.search(p.read_text())]
    assert offenders == []
