"""SkillLoop Python test harness.

Runs inside Pyodide in the learner's browser (a module Web Worker). It is never
executed by the FastAPI server. The backend test-suite loads this same file to
check that curated exercises and their reference solutions behave as expected.
"""
import contextlib
import copy
import io
import json
import math
import traceback

_MAX_OUT = 10000


def _normalize(v):
    if isinstance(v, (list, tuple)):
        return [_normalize(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _normalize(x) for k, x in v.items()}
    return v


def _equal(got, expected):
    got, expected = _normalize(got), _normalize(expected)
    if isinstance(expected, bool) or isinstance(got, bool):
        return isinstance(got, bool) and isinstance(expected, bool) and got == expected
    if isinstance(expected, (int, float)) and isinstance(got, (int, float)):
        return math.isclose(got, expected, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(expected, list) and isinstance(got, list):
        return len(got) == len(expected) and all(_equal(g, e) for g, e in zip(got, expected))
    if isinstance(expected, dict) and isinstance(got, dict):
        return got.keys() == expected.keys() and all(_equal(got[k], expected[k]) for k in expected)
    return got == expected


def _short(v, n=200):
    r = repr(v)
    return r if len(r) <= n else r[:n] + "…"


def _format_exc(exc):
    tb = traceback.extract_tb(exc.__traceback__)
    user_frames = [f for f in tb if f.filename == "<your code>"]
    where = f" (line {user_frames[-1].lineno})" if user_frames else ""
    return f"{type(exc).__name__}: {exc}{where}"


def _no_input(*_args, **_kwargs):
    raise RuntimeError("input() isn't available here. Use the function's arguments instead.")


def run_tests(user_code, function_name, tests_json):
    tests = json.loads(tests_json)
    out = io.StringIO()
    result = {"ok": False, "stdout": "", "error": None, "tests": [], "passed": 0, "total": len(tests)}
    ns = {"__name__": "__skillloop__", "input": _no_input}
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            exec(compile(user_code, "<your code>", "exec"), ns)  # browser-only (Pyodide)
        except BaseException as exc:  # noqa: BLE001 - includes SystemExit from user code
            result["error"] = _format_exc(exc)
        else:
            fn = ns.get(function_name)
            if not callable(fn):
                result["error"] = f"Define a function named {function_name}()."
            else:
                for i, t in enumerate(tests):
                    entry = {"index": i, "passed": False, "hidden": bool(t.get("hidden")),
                             "args": _short(t["args"]), "expected": _short(t.get("expected")),
                             "got": None, "error": None}
                    try:
                        got = fn(*copy.deepcopy(t["args"]))
                        entry["got"] = _short(got)
                        entry["passed"] = _equal(got, t.get("expected"))
                    except BaseException as exc:  # noqa: BLE001
                        entry["error"] = _format_exc(exc)
                    result["tests"].append(entry)
                result["passed"] = sum(1 for e in result["tests"] if e["passed"])
    text = out.getvalue()
    result["stdout"] = text[:_MAX_OUT] + ("\n… output truncated" if len(text) > _MAX_OUT else "")
    result["ok"] = result["error"] is None
    return json.dumps(result)
