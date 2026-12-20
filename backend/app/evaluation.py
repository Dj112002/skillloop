"""Deterministic checks the backend applies on top of Nova's judgement.

- Numeric answers are marked correct only when an expected value comes from a
  supplied answer key or from a calculation the backend itself verified.
- Citations are kept only if they point at chunks retrieved for this turn in
  this session. Nothing else can be cited.
"""
from __future__ import annotations

import ast
import math
import operator
import re

_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {
    "sqrt": math.sqrt, "log": math.log, "log10": math.log10, "exp": math.exp, "abs": abs,
    "round": round, "sin": math.sin, "cos": math.cos, "tan": math.tan, "min": min, "max": max,
}
_CONSTS = {"pi": math.pi, "e": math.e}


class CalcError(ValueError):
    pass


def safe_eval(expr: str) -> float:
    """Evaluate a pure arithmetic expression. No names, attributes or calls beyond a math whitelist."""
    if len(expr) > 200:
        raise CalcError("expression too long")
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise CalcError("not an arithmetic expression") from exc

    def ev(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise CalcError("exponent too large")
            return _BIN[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Name) and node.id in _CONSTS:
            return _CONSTS[node.id]
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS
                and not node.keywords and len(node.args) <= 3):
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise CalcError("unsupported element in expression")

    try:
        value = float(ev(tree))
    except (ZeroDivisionError, OverflowError, ValueError) as exc:
        raise CalcError(str(exc)) from exc
    if math.isnan(value) or math.isinf(value):
        raise CalcError("result is not a finite number")
    return value


_NUM_RE = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d*\.\d+|-?\d+(?:/\d+)?")


def extract_number(text: str) -> float | None:
    """Pull the final number out of a learner's answer ("x = 12.5", "1,200", "3/4", "45%")."""
    matches = _NUM_RE.findall(text or "")
    if not matches:
        return None
    raw = matches[-1].replace(",", "")
    try:
        if "/" in raw:
            num, den = raw.split("/")
            return float(num) / float(den)
        return float(raw)
    except (ValueError, ZeroDivisionError):
        return None


def numbers_match(expected: float, got: float, rel_tol: float = 1e-3, abs_tol: float = 1e-6) -> bool:
    return math.isclose(expected, got, rel_tol=rel_tol, abs_tol=abs_tol)


def check_numeric(question: dict, learner_answer: str) -> dict | None:
    """Return a deterministic verdict for numeric questions, or None if not numeric.

    question["data"]["numeric"] = {"expected": float|None, "calculation": str|None,
                                   "source": "answer_key"|"calculation"|"none", "tolerance": float|None}
    """
    spec = (question.get("data") or {}).get("numeric")
    if not spec:
        return None
    got = extract_number(learner_answer)
    expected: float | None = None
    basis = spec.get("source") or "none"
    note = ""
    if basis == "calculation" and spec.get("calculation"):
        try:
            expected = safe_eval(spec["calculation"])
            note = f"Verified by calculation: {spec['calculation']} = {expected:g}."
        except CalcError:
            basis, note = "none", "The reference calculation could not be verified."
    elif basis == "answer_key" and spec.get("expected") is not None and question.get("citations"):
        expected = float(spec["expected"])
        note = "Checked against the answer key you supplied."
    else:
        basis = "none"
        note = ("No answer key or verifiable calculation is available for this question, "
                "so the numeric result cannot be confirmed.")

    if expected is None:
        return {"verdict": "not_verifiable", "basis": basis, "note": note, "expected": None, "got": got}
    if got is None:
        return {"verdict": "incorrect", "basis": basis, "note": "No number found in your answer. " + note,
                "expected": expected, "got": None}
    tol = spec.get("tolerance")
    ok = numbers_match(expected, got, rel_tol=float(tol) if tol else 1e-3)
    return {"verdict": "correct" if ok else "incorrect", "basis": basis, "note": note,
            "expected": expected, "got": got}


def filter_citations(cited_ids: list[str], allowed_chunks: list[dict]) -> tuple[list[dict], list[str]]:
    """Keep only citations that refer to chunks retrieved for this turn. Returns (kept, dropped_ids)."""
    allowed = {c["id"]: c for c in allowed_chunks}
    kept, dropped, seen = [], [], set()
    for cid in cited_ids or []:
        if cid in allowed and cid not in seen:
            kept.append(allowed[cid])
            seen.add(cid)
        elif cid not in seen:
            dropped.append(cid)
    return kept, dropped


def citation_view(chunk: dict) -> dict:
    """What the UI shows for a source reference."""
    loc = f"p. {chunk['page']}" if chunk.get("page") else (chunk.get("heading") or "text")
    snippet = re.sub(r"\s+", " ", chunk["text"]).strip()
    return {
        "chunk_id": chunk["id"],
        "filename": chunk.get("filename", ""),
        "role": chunk.get("role", "material"),
        "page": chunk.get("page"),
        "heading": chunk.get("heading"),
        "location": loc,
        "snippet": snippet[:280] + ("…" if len(snippet) > 280 else ""),
    }
