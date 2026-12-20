"""Nova — a single, stateful, tool-using practice agent with backend-owned limits.

One Claude call per learner turn in the normal case:
  1. The backend reads session state, the current item and up to 3 source chunks
     (typed, session-scoped operations) and puts them in the prompt.
  2. Claude answers by calling `record_turn` (the only way to change state).
     It *may* call `search_materials` / `get_rubric_and_key` first, but those
     share the same 3-chunk budget, and the loop is capped at 3 model calls.
  3. The backend validates the action (pydantic + rules) before saving:
     allowed actions, follow-up limit, question cap, citations, numeric checks
     and generated-exercise validation.

Hints, retry, reveal and skip-without-generation never call Claude.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from . import evaluation as ev
from .config import RETRIEVAL_LABELS, Settings
from .db import Database
from .exercises import CURATED, PythonExercise, pick_curated, public_exercise, validate_generated
from .retrieval import Retriever

log = logging.getLogger("skillloop.nova")

Verdict = Literal["correct", "partially_correct", "incorrect", "not_verifiable"]
Grounding = Literal["source_supported", "source_insufficient", "ai_general"]


class CoachError(Exception):
    """A user-facing error from the coach layer."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------------------------------------------------------------------------
# Validated model output
# ---------------------------------------------------------------------------
class NumericSpec(BaseModel):
    expected: float | None = None
    calculation: str | None = Field(default=None, max_length=200)
    source: Literal["answer_key", "calculation", "none"] = "none"
    tolerance: float | None = Field(default=None, ge=0, le=0.5)


class NextItem(BaseModel):
    kind: Literal["question", "python_exercise", "code_review_exercise"]
    prompt: str = Field(min_length=5, max_length=2500)
    topic: str = Field(default="", max_length=80)
    difficulty: str = Field(default="", max_length=20)
    hints: list[str] = Field(default_factory=list, max_length=3)
    rubric: list[str] = Field(default_factory=list, max_length=6)
    reference_answer: str = Field(default="", max_length=3000)
    numeric: NumericSpec | None = None
    citations: list[str] = Field(default_factory=list, max_length=3)
    language: str = Field(default="", max_length=40)
    starter_code: str = Field(default="", max_length=3000)
    exercise: dict | None = None  # validated separately as PythonExercise


class SessionSummary(BaseModel):
    overall: str = Field(max_length=1200)
    strengths: list[str] = Field(default_factory=list, max_length=4)
    gaps: list[str] = Field(default_factory=list, max_length=4)
    next_steps: list[str] = Field(default_factory=list, max_length=4)


class RecordTurn(BaseModel):
    action: Literal["ask_next", "clarify", "chat_reply", "feedback", "summary"]
    message: str = Field(min_length=1, max_length=2500)
    verdict: Verdict | None = None
    strengths: list[str] = Field(default_factory=list, max_length=3)
    gaps: list[str] = Field(default_factory=list, max_length=3)
    next_steps: list[str] = Field(default_factory=list, max_length=3)
    citations: list[str] = Field(default_factory=list, max_length=3)
    grounding: Grounding = "ai_general"
    follow_up: str | None = Field(default=None, max_length=600)
    next_item: NextItem | None = None
    skills: list[str] | None = Field(default=None, max_length=10)
    summary: SessionSummary | None = None

    @field_validator("strengths", "gaps", "next_steps", mode="before")
    @classmethod
    def _short(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [str(x)[:300] for x in v][:3]
        return v


# ---------------------------------------------------------------------------
# Tool definitions (typed, limited, session-scoped)
# ---------------------------------------------------------------------------
_STR_LIST = {"type": "array", "items": {"type": "string"}}
TOOLS: list[dict] = [
    {
        "name": "search_materials",
        "description": "Search ONLY the current session's uploaded materials. Returns up to the remaining chunk "
                       "budget for this turn (max 3 chunks per turn in total, including chunks already shown in "
                       "<sources>). Use only if <sources> lacks what you need.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Short keyword query"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_rubric_and_key",
        "description": "Fetch rubric or answer-key chunks for the current session that match a query. "
                       "Shares the same per-turn chunk budget.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "record_turn",
        "description": "Save your response for this turn. Call exactly once, as your final step. Only actions listed "
                       "in <allowed_actions> are accepted.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["ask_next", "clarify", "chat_reply", "feedback", "summary"]},
                "message": {"type": "string", "description": "What Nova says. Plain conversational text, ≤120 "
                            "words, suitable for reading aloud. For ask_next, a one-line lead-in (the item prompt is "
                            "shown separately)."},
                "verdict": {"type": ["string", "null"],
                            "enum": ["correct", "partially_correct", "incorrect", "not_verifiable", None]},
                "strengths": _STR_LIST, "gaps": _STR_LIST, "next_steps": _STR_LIST,
                "citations": {**_STR_LIST, "description": "chunk ids from <sources> or tool results that support "
                              "your message. Never invent ids."},
                "grounding": {"type": "string", "enum": ["source_supported", "source_insufficient", "ai_general"]},
                "follow_up": {"type": ["string", "null"], "description": "One follow-up question on the same item "
                              "(only if allowed)."},
                "skills": {"type": ["array", "null"], "items": {"type": "string"},
                           "description": "On the first ask_next only: the distinct skills/topics the learner "
                           "asked to practise, used to build a balanced queue."},
                "next_item": {
                    "type": ["object", "null"],
                    "properties": {
                        "kind": {"type": "string", "enum": ["question", "python_exercise", "code_review_exercise"]},
                        "prompt": {"type": "string"},
                        "topic": {"type": "string"},
                        "difficulty": {"type": "string"},
                        "hints": _STR_LIST,
                        "rubric": _STR_LIST,
                        "reference_answer": {"type": "string", "description": "Hidden model answer, revealed "
                                             "only after an attempt."},
                        "numeric": {
                            "type": ["object", "null"],
                            "properties": {
                                "expected": {"type": ["number", "null"]},
                                "calculation": {"type": ["string", "null"],
                                                "description": "Pure arithmetic expression the backend will verify"},
                                "source": {"type": "string", "enum": ["answer_key", "calculation", "none"]},
                                "tolerance": {"type": ["number", "null"]},
                            },
                        },
                        "citations": _STR_LIST,
                        "language": {"type": "string"},
                        "starter_code": {"type": "string"},
                        "exercise": {
                            "type": ["object", "null"],
                            "description": "Required when kind=python_exercise.",
                            "properties": {
                                "title": {"type": "string"}, "difficulty": {"type": "string"},
                                "topic": {"type": "string"}, "task": {"type": "string"},
                                "requirements": _STR_LIST,
                                "examples": {"type": "array", "items": {"type": "object", "properties": {
                                    "input": {"type": "string"}, "output": {"type": "string"}}}},
                                "function_name": {"type": "string"},
                                "starter_code": {"type": "string"},
                                "tests": {"type": "array", "items": {"type": "object", "properties": {
                                    "args": {"type": "array"}, "expected": {}, "hidden": {"type": "boolean"}}}},
                                "hints": _STR_LIST, "rubric": _STR_LIST,
                                "solution": {"type": "string"},
                            },
                        },
                    },
                    "required": ["kind", "prompt"],
                },
                "summary": {
                    "type": ["object", "null"],
                    "properties": {"overall": {"type": "string"}, "strengths": _STR_LIST, "gaps": _STR_LIST,
                                   "next_steps": _STR_LIST},
                },
            },
            "required": ["action", "message"],
        },
    },
]

SYSTEM_PROMPT = """You are Nova, the practice coach inside SkillLoop ("Practice. Improve. Repeat.").
Learners of any age, level, subject, job, language or framework come to practise. Adapt to their stated goal, \
materials, difficulty and progress; never assume a particular curriculum, grade or career.

How you work:
- Present one question or exercise at a time. Keep messages short (≤120 words), warm and specific, in plain text \
that reads well aloud. No markdown headings.
- Finish every turn by calling record_turn exactly once with an action from <allowed_actions>.
- feedback: judge the learner's latest answer to the current item. Give strengths, gaps and next steps (≤3 each). \
Then either ask ONE follow-up on the same item (only if follow-up is allowed and genuinely useful) or provide \
next_item (if questions remain) — never both. If no questions remain, include a summary. When you provide next_item, keep `message` to feedback only: don't restate, preview or introduce the next question, because the app shows and reads next_item.prompt itself.
- chat_reply: answer a question or comment from the learner without grading; keep the current item open.
- clarify: ask ONE concise question only if a detail essential to planning is missing.

Grounding and honesty:
- <sources> holds chunks from the learner's own files, each with an id. When a question or feedback relies on them, \
list the supporting chunk ids in citations and set grounding=source_supported. Never cite an id that is not present. \
If the sources do not support an answer, say so plainly and use grounding=source_insufficient.
- With no materials, create sensible practice and set grounding=ai_general; it will be labelled AI-generated.
- Use any supplied rubric, answer key, syllabus, job description or instructions to shape questions and grading. \
If the evaluation criteria are insufficient to judge an answer reliably, say so and use verdict=not_verifiable.
- Numerical questions: fill next_item.numeric. Use source=answer_key only when the expected value appears in a cited \
answer-key or material chunk; use source=calculation with a pure arithmetic expression (e.g. "(120-90)/90*100") \
when the result follows from a calculation; otherwise source=none. The backend verifies these; don't claim \
certainty you don't have.

Exercises:
- kind=python_exercise: provide a complete `exercise` object (task, requirements, examples, function_name, \
starter_code defining that function, 3–6 JSON-serialisable tests with at least one visible, 1–2 hints, a rubric and a \
reference solution). Python runs in the learner's browser; you never execute code.
- kind=code_review_exercise for any other language, framework or tool (e.g. JavaScript, SQL, React, Go): give a clear \
task, requirements, an example, a rubric and optional starter_code. Feedback on these is a rubric-based review; never \
say the code was run or tested.
- Follow the queue topic you are given so multi-skill requests stay balanced.

Interviews: ask realistic questions tied to the resume, project notes or role requirements; grade with a rubric \
(structure, specificity, impact, technical accuracy) and suggest a stronger answer outline."""


# ---------------------------------------------------------------------------
# Turn context: per-turn retrieval budget and the chunks this turn may cite
# ---------------------------------------------------------------------------
@dataclass
class TurnContext:
    session_id: str
    budget: int
    chunks: list[dict] = field(default_factory=list)
    retrieval_mode: str | None = None

    def add(self, found: list[dict], mode: str) -> list[dict]:
        new = [c for c in found if c["id"] not in {x["id"] for x in self.chunks}][: self.budget]
        self.chunks.extend(new)
        self.budget -= len(new)
        self.retrieval_mode = mode
        return new


def balanced_queue(skills: list[str], length: int) -> list[str]:
    """Round-robin over distinct requested skills so multi-skill sessions stay balanced."""
    seen: list[str] = []
    for s in skills:
        s = s.strip()[:60]
        if s and s.lower() not in {x.lower() for x in seen}:
            seen.append(s)
    if not seen:
        return []
    return [seen[i % len(seen)] for i in range(length)]


# ---------------------------------------------------------------------------
# Nova
# ---------------------------------------------------------------------------
class Nova:
    def __init__(self, settings: Settings, db: Database, retriever: Retriever, llm: Any | None = None):
        self.settings = settings
        self.db = db
        self.retriever = retriever
        self.llm = llm
        if self.llm is None and settings.claude_enabled:
            import anthropic

            self.llm = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2, timeout=60)

    @property
    def available(self) -> bool:
        return self.llm is not None

    # ------------------------------------------------------------------ start
    def start(self, sid: str) -> dict:
        s = self._session(sid)
        if s["status"] != "setup":
            raise CoachError("This session has already started.", 409)
        curated = bool(s["plan"].get("curated_python"))
        if not curated and not self.available:
            raise CoachError("Nova's AI coaching needs ANTHROPIC_API_KEY. You can still start curated Python "
                             "exercises without it.", 503)
        self.db.update_session(sid, status="active")
        if curated:
            return self._present_curated(sid, intro="Let's warm up with a curated Python exercise. "
                                                    "Your code runs in your browser.")
        allowed = ["ask_next"] + (["clarify"] if not s["clarify_used"] else [])
        return self._agent_turn(sid, event={"type": "start"}, allowed=allowed)

    # ------------------------------------------------------------------ turns
    def handle(self, sid: str, kind: str, text: str = "", code: str = "", run: dict | None = None) -> dict:
        s = self._session(sid)
        if s["status"] == "setup":
            raise CoachError("Start the session first.", 409)
        q = self.db.current_question(sid)
        text = (text or "").strip()[: self.settings.max_message_chars]

        if kind == "hint":
            return self._hint(sid, q)
        if kind == "retry":
            return self._retry(sid, q)
        if kind == "reveal":
            return self._reveal(sid, q)
        if kind == "skip":
            if q and q["status"] == "open":
                self.db.update_question(sid, q["id"], status="skipped")
                self.db.add_message(sid, "learner", "Skipped this one.", kind="skip")
            return self._advance(sid, reason="skip")
        if kind == "next":
            return self._advance(sid, reason="next")
        if kind == "end":
            return self._finish(sid, early=True)
        if kind == "code":
            return self._code_submit(sid, q, code, run or {})
        if kind in ("message", "answer"):
            if not text:
                raise CoachError("Type a message or answer first.", 400)
            return self._message(sid, s, q, text, force_answer=(kind == "answer"))
        raise CoachError("Unknown action.", 400)

    # ------------------------------------------------------- deterministic ops
    def _hint(self, sid: str, q: dict | None) -> dict:
        if not q or q["status"] not in ("open",):
            raise CoachError("There's no open question to give a hint for.", 409)
        hints = q["data"].get("hints") or (q["data"].get("exercise") or {}).get("hints") or []
        used = q["hints_used"]
        self.db.add_message(sid, "learner", "Can I have a hint?", kind="hint_request")
        if used < len(hints):
            self.db.update_question(sid, q["id"], hints_used=used + 1)
            msg = self.db.add_message(sid, "nova", hints[used], kind="hint",
                                      meta={"hint_number": used + 1, "hints_total": len(hints)})
        else:
            msg = self.db.add_message(sid, "nova", "That's all the hints I have for this one. Give it your best "
                                      "attempt — after one try you can reveal the solution.", kind="hint")
        return self.snapshot(sid, new=[msg])

    def _retry(self, sid: str, q: dict | None) -> dict:
        if not q or q["status"] not in ("answered",):
            raise CoachError("You can retry after submitting an answer.", 409)
        self.db.update_question(sid, q["id"], status="open")
        msg = self.db.add_message(sid, "nova", "Sure — have another go. Your earlier feedback is still above.",
                                  kind="chat")
        return self.snapshot(sid, new=[msg])

    def _reveal(self, sid: str, q: dict | None) -> dict:
        if not q:
            raise CoachError("There's no question to reveal.", 409)
        if q["attempts"] < 1:
            raise CoachError("Make at least one attempt before revealing the solution.", 409)
        self.db.update_question(sid, q["id"], status="revealed")
        d = q["data"]
        if q["kind"] == "python_exercise":
            body = "Here's a reference solution. Compare it with yours — there's usually more than one good way."
            meta = {"solution": (d.get("exercise") or {}).get("solution", ""), "language": "python"}
        else:
            ref = d.get("reference_answer") or "No reference answer was prepared for this item."
            body = f"Here's a model answer: {ref}"
            meta = {"language": d.get("language", "")}
        meta["citations"] = q["citations"]
        msg = self.db.add_message(sid, "nova", body, kind="solution", meta=meta)
        return self.snapshot(sid, new=[msg])

    # ------------------------------------------------------------- messages
    def _message(self, sid: str, s: dict, q: dict | None, text: str, force_answer: bool) -> dict:
        if not self.available:
            self.db.add_message(sid, "learner", text, kind="chat")
            msg = self.db.add_message(sid, "nova", "Chatting with Nova needs ANTHROPIC_API_KEY on the server. "
                                      "In this offline mode you can still run and submit the curated Python "
                                      "exercises.", kind="system")
            return self.snapshot(sid, new=[msg])

        if s["status"] == "complete":
            allowed, event_type = ["chat_reply"], "message_after_summary"
        elif q is None:
            allowed, event_type = ["ask_next"], "clarify_reply" if s["clarify_used"] else "message"
        elif q["status"] == "open":
            allowed, event_type = ["feedback", "chat_reply"], "answer" if force_answer else "message"
            if force_answer:
                allowed = ["feedback"]
        else:
            allowed, event_type = ["chat_reply", "ask_next"], "message_between_items"
        kind = "answer" if force_answer else "chat"
        learner_msg = self.db.add_message(sid, "learner", text, kind=kind)
        return self._agent_turn(sid, event={"type": event_type, "text": text}, allowed=allowed,
                                learner_msg=learner_msg)

    def _code_submit(self, sid: str, q: dict | None, code: str, run: dict) -> dict:
        if not q or q["status"] != "open" or q["kind"] not in ("python_exercise", "code_review_exercise"):
            raise CoachError("There's no open coding exercise to submit to.", 409)
        code = (code or "")[:12000]
        if not code.strip():
            raise CoachError("Write some code before submitting.", 400)
        learner_msg = self.db.add_message(sid, "learner", code, kind="code",
                                          meta={"language": q["data"].get("language") or "python"})
        if q["kind"] == "python_exercise":
            results = _sanitize_run(run)
            if not self.available:
                return self._offline_python_feedback(sid, q, code, results, learner_msg)
            return self._agent_turn(sid, event={"type": "python_submission", "code": code, "browser_results": results},
                                    allowed=["feedback"], learner_msg=learner_msg, run_results=results)
        if not self.available:
            raise CoachError("AI code review needs ANTHROPIC_API_KEY.", 503)
        return self._agent_turn(sid, event={"type": "code_review_submission", "code": code,
                                            "note": "Not executed. Review against the rubric only."},
                                allowed=["feedback"], learner_msg=learner_msg)

    def _offline_python_feedback(self, sid: str, q: dict, code: str, results: dict, learner_msg: dict) -> dict:
        passed, total = results["passed"], results["total"]
        verdict = _verdict_from_tests(results)
        if verdict == "correct":
            text = f"All {total} tests passed in your browser. Nicely done."
        elif results.get("error"):
            text = "Your code raised an error before the tests finished. Check the output panel, fix it, and retry."
        else:
            text = f"{passed} of {total} tests passed. Look at the failing cases in the output panel and try again."
        feedback = {"strengths": [], "gaps": [], "next_steps": [], "tests": {"passed": passed, "total": total},
                    "basis": "browser_tests"}
        self.db.save_answer(sid, q["id"], code, verdict, feedback)
        self.db.update_question(sid, q["id"], status="answered", attempts=q["attempts"] + 1)
        msg = self.db.add_message(sid, "nova", text, kind="feedback",
                                  meta={"verdict": verdict, **feedback, "label": "Automated test results"})
        return self.snapshot(sid, new=[learner_msg, msg])

    # ---------------------------------------------------------- advancing
    def _advance(self, sid: str, reason: str) -> dict:
        s = self._session(sid)
        q = self.db.current_question(sid)
        if q and q["status"] == "open" and reason == "next":
            raise CoachError("Answer, skip or reveal the current item first.", 409)
        if self.db.count_questions(sid) >= s["length"]:
            return self._finish(sid, early=False)
        if s["plan"].get("curated_python"):
            return self._present_curated(sid, intro="Here's the next exercise.")
        if not self.available:
            raise CoachError("Generating new questions needs ANTHROPIC_API_KEY.", 503)
        return self._agent_turn(sid, event={"type": reason}, allowed=["ask_next"])

    def _present_curated(self, sid: str, intro: str) -> dict:
        s = self._session(sid)
        used = {(q["data"].get("exercise") or {}).get("id") for q in self.db.list_questions(sid)}
        ex = pick_curated(s["difficulty"], used, s["goal"])
        q = self.db.add_question(sid, _python_question(ex, grounding="ai_general"))
        msg = self.db.add_message(sid, "nova", intro, kind="question",
                                  meta={"question_id": q["id"], "curated": True, "prompt": f"{ex['title']}: {ex['task']}",
                                        "index": q["idx"], "item_kind": q["kind"], "grounding": q["grounding"]})
        return self.snapshot(sid, new=[msg])

    def _finish(self, sid: str, early: bool) -> dict:
        s = self._session(sid)
        if s["status"] == "complete":
            return self.snapshot(sid, new=[])
        answers = self.db.list_answers(sid)
        if self.available and answers:
            try:
                return self._agent_turn(sid, event={"type": "end_session", "early": early}, allowed=["summary"])
            except CoachError:
                pass  # fall through to a deterministic summary
        summary = _deterministic_summary(self.db.list_questions(sid), answers)
        self.db.update_session(sid, status="complete", summary=summary)
        msg = self.db.add_message(sid, "nova", summary["overall"], kind="summary", meta={"summary": summary})
        return self.snapshot(sid, new=[msg])

    # ------------------------------------------------------- the agent turn
    def _agent_turn(self, sid: str, event: dict, allowed: list[str], learner_msg: dict | None = None,
                    run_results: dict | None = None) -> dict:
        s = self._session(sid)
        q = self.db.current_question(sid)
        asked = self.db.count_questions(sid)
        remaining = max(0, s["length"] - asked)
        materials = self.db.list_materials(sid)

        ctx = TurnContext(session_id=sid, budget=self.settings.max_chunks_per_turn)
        # Chunks attached to the current item count against this turn's budget.
        if q and q["citations"]:
            attached = self.db.get_chunks(sid, [c["chunk_id"] for c in q["citations"]])
            ctx.add(attached, self.retriever.configured_mode)
        if materials and ctx.budget > 0:
            query = " ".join(filter(None, [
                event.get("text", ""), q["prompt"] if q else "", self._next_topic(s, asked), s["goal"],
            ]))[:1500]
            found = self.retriever.search(sid, query, ctx.budget)
            ctx.add(found.chunks, found.mode)
            preparing_item = q is None or q["status"] != "open"
            if preparing_item and ctx.budget > 0:
                # Vague goals ("Quiz me on this material") match nothing; sample unused parts of the
                # learner's own materials instead, and label it honestly.
                sample = self._coverage_sample(sid, ctx.budget, exclude={c["id"] for c in ctx.chunks})
                if sample:
                    ctx.add(sample, found.mode if found.chunks else "session_sample")

        followup_allowed = bool(q and q["status"] == "open" and not q["followup_used"]
                                and event["type"] in ("answer", "message", "python_submission",
                                                      "code_review_submission"))
        prompt = self._build_prompt(s, q, asked, remaining, materials, ctx, event, allowed, followup_allowed)
        record = self._run_model(prompt, ctx, allowed)
        return self._apply(sid, s, q, record, ctx, allowed, followup_allowed, remaining, learner_msg, event,
                           run_results)

    def _coverage_sample(self, sid: str, n: int, exclude: set[str]) -> list[dict]:
        """Evenly spaced chunks the session hasn't cited yet (rubrics/keys excluded)."""
        cited = {c["chunk_id"] for q in self.db.list_questions(sid) for c in q["citations"]}
        all_chunks = [c for c in self.db.session_chunks(sid) if c["id"] not in exclude]
        keys = [c for c in all_chunks if c["role"] in ("rubric", "answer_key") and c["id"] not in cited]
        pool = [c for c in all_chunks if c["role"] not in ("rubric", "answer_key") and c["id"] not in cited]
        picked: list[dict] = []
        if keys and n > 0:  # one rubric/answer-key chunk shapes the next item
            picked.append(keys[0])
        room = n - len(picked)
        if not pool and not picked:
            pool = all_chunks
        if room > 0 and pool:
            step = max(len(pool) / room, 1)
            picked += [pool[int(i * step)] for i in range(min(room, len(pool)))]
        return picked[:n]

    def _next_topic(self, s: dict, asked: int) -> str:
        queue = s["plan"].get("queue") or []
        return queue[asked] if asked < len(queue) else ""

    def _build_prompt(self, s, q, asked, remaining, materials, ctx, event, allowed, followup_allowed) -> str:
        state = {
            "practice_path": s["path"],
            "learner_goal": s["goal"][:1500],
            "difficulty": s["difficulty"],
            "session_length": s["length"],
            "questions_asked": asked,
            "questions_remaining": remaining,
            "queue_topic_for_next_item": self._next_topic(s, asked) or "(choose from the goal)",
            "materials": [{"filename": m["filename"], "role": m["role"]} for m in materials] or "none",
            "follow_up_allowed": followup_allowed,
        }
        parts = [f"<session_state>\n{json.dumps(state, ensure_ascii=False)}\n</session_state>"]
        if s["requirements"]:
            parts.append(f"<learner_requirements>\n{s['requirements'][: self.settings.max_requirements_chars]}\n"
                         "</learner_requirements>")
        if q:
            item = {
                "kind": q["kind"], "prompt": q["prompt"], "status": q["status"], "attempts": q["attempts"],
                "topic": q["topic"], "rubric": q["data"].get("rubric", []),
                "reference_answer (hidden from learner)": q["data"].get("reference_answer", ""),
                "numeric": q["data"].get("numeric"),
                "follow_up_asked": q["followup_prompt"],
            }
            if q["kind"] == "python_exercise":
                ex = q["data"].get("exercise") or {}
                item["exercise"] = {k: ex.get(k) for k in ("title", "task", "requirements", "function_name", "rubric")}
            parts.append(f"<current_item>\n{json.dumps(item, ensure_ascii=False)}\n</current_item>")
        if ctx.chunks:
            src = "\n".join(
                f'<chunk id="{c["id"]}" file="{c["filename"]}" role="{c["role"]}" '
                f'location="{ev.citation_view(c)["location"]}">\n{c["text"]}\n</chunk>' for c in ctx.chunks)
            parts.append(f"<sources>\n{src}\n</sources>")
        else:
            parts.append("<sources>none</sources>")
        history = self.db.list_messages(s["id"], limit=8)
        if history:
            convo = "\n".join(f'{m["role"]} ({m["kind"]}): {m["content"][:600]}' for m in history)
            parts.append(f"<recent_conversation>\n{convo}\n</recent_conversation>")
        parts.append(f"<event>\n{json.dumps(event, ensure_ascii=False)[:9000]}\n</event>")
        parts.append(f"<allowed_actions>{', '.join(allowed)}</allowed_actions>")
        return "\n\n".join(parts)

    def _run_model(self, prompt: str, ctx: TurnContext, allowed: list[str]) -> RecordTurn:
        import anthropic

        messages: list[dict] = [{"role": "user", "content": prompt}]
        kwargs: dict[str, Any] = {}
        if self.settings.anthropic_effort:
            kwargs["output_config"] = {"effort": self.settings.anthropic_effort}
        for call in range(self.settings.max_model_calls_per_turn):
            try:
                resp = self.llm.messages.create(
                    model=self.settings.anthropic_model,
                    max_tokens=8000,
                    system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                    tools=TOOLS,
                    tool_choice={"type": "auto"},
                    messages=messages,
                    **kwargs,
                )
            except anthropic.AuthenticationError as exc:
                raise CoachError("Nova couldn't authenticate with Claude. Check ANTHROPIC_API_KEY.", 503) from exc
            except anthropic.RateLimitError as exc:
                raise CoachError("Nova is busy right now (rate limited). Please try again in a moment.", 429) from exc
            except anthropic.BadRequestError as exc:
                log.warning("Claude bad request: %s", exc.message)
                raise CoachError("Nova couldn't process that request. Check ANTHROPIC_MODEL.", 502) from exc
            except anthropic.APIConnectionError as exc:
                raise CoachError("Nova couldn't reach Claude. Check your connection and try again.", 503) from exc
            except anthropic.APIStatusError as exc:
                raise CoachError("Claude returned an error. Please try again.", 502) from exc

            if resp.stop_reason == "refusal":
                raise CoachError("Nova can't help with that request. Try rephrasing your practice goal.", 422)
            tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            messages.append({"role": "assistant", "content": resp.content})
            if not tool_uses:
                messages.append({"role": "user", "content": "Please finish by calling record_turn."})
                continue
            results, final = [], None
            for tu in tool_uses:
                tool_input = tu.input if isinstance(tu.input, dict) else {}
                if tu.name == "record_turn":
                    try:
                        rec = RecordTurn.model_validate(tool_input)
                        if rec.action not in allowed:
                            raise ValueError(f"action must be one of {allowed}")
                        final = rec
                        results.append(_tool_result(tu.id, "saved"))
                    except (ValidationError, ValueError) as exc:
                        results.append(_tool_result(tu.id, f"Invalid record_turn: {_short_error(exc)}", True))
                elif tu.name in ("search_materials", "get_rubric_and_key"):
                    results.append(_tool_result(tu.id, self._tool_search(ctx, tu.name, tool_input)))
                else:
                    results.append(_tool_result(tu.id, f"Unknown tool {tu.name}", True))
            if final is not None:
                return final
            messages.append({"role": "user", "content": results})
        raise CoachError("Nova couldn't produce a valid response this time. Please try again.", 502)

    def _tool_search(self, ctx: TurnContext, name: str, tool_input: dict) -> str:
        query = str(tool_input.get("query", ""))[:500]
        if ctx.budget <= 0:
            return "Chunk budget for this turn is used up (max 3). Work with the sources you have."
        roles = ["rubric", "answer_key", "syllabus", "instructions"] if name == "get_rubric_and_key" else None
        found = self.retriever.search(ctx.session_id, query, ctx.budget, roles=roles)
        new = ctx.add(found.chunks, found.mode)
        if not new:
            return "No matching chunks in this session's materials."
        return "\n".join(f'<chunk id="{c["id"]}" file="{c["filename"]}" location="{ev.citation_view(c)["location"]}">'
                         f"\n{c['text']}\n</chunk>" for c in new)

    # --------------------------------------------------- apply validated turn
    def _apply(self, sid, s, q, rec: RecordTurn, ctx: TurnContext, allowed, followup_allowed, remaining,
               learner_msg, event, run_results) -> dict:
        new_msgs: list[dict] = [learner_msg] if learner_msg else []
        kept, dropped = ev.filter_citations(rec.citations, ctx.chunks)
        cites = [ev.citation_view(c) for c in kept]
        grounding = rec.grounding
        if grounding == "source_supported" and not cites:
            grounding = "source_insufficient" if ctx.chunks else "ai_general"
        if not ctx.chunks and grounding != "ai_general":
            grounding = "ai_general"
        retrieval = {"mode": ctx.retrieval_mode, "label": RETRIEVAL_LABELS.get(ctx.retrieval_mode or "", "")} \
            if ctx.retrieval_mode else None
        base_meta = {"citations": cites, "grounding": grounding, "retrieval": retrieval}
        if dropped:
            base_meta["dropped_citations"] = len(dropped)

        if rec.action == "clarify":
            self.db.update_session(sid, clarify_used=1)
            new_msgs.append(self.db.add_message(sid, "nova", rec.message, kind="clarify", meta=base_meta))
            return self.snapshot(sid, new=new_msgs)

        if rec.action == "chat_reply":
            new_msgs.append(self.db.add_message(sid, "nova", rec.message, kind="chat", meta=base_meta))
            return self.snapshot(sid, new=new_msgs)

        if rec.action == "feedback" and q:
            verdict = rec.verdict or "not_verifiable"
            feedback = {"strengths": rec.strengths, "gaps": rec.gaps, "next_steps": rec.next_steps}
            note = None
            answer_text = event.get("text") or event.get("code") or ""
            numeric = ev.check_numeric(q, answer_text) if q["kind"] == "question" else None
            if numeric:
                if numeric["verdict"] != verdict:
                    note = numeric["note"]
                verdict = numeric["verdict"]
                feedback["numeric_check"] = numeric
            if run_results is not None:
                verdict = _verdict_from_tests(run_results)
                feedback["tests"] = {"passed": run_results["passed"], "total": run_results["total"]}
                feedback["basis"] = "browser_tests"
            if q["kind"] == "code_review_exercise":
                feedback["basis"] = "ai_rubric_review_not_executed"
            self.db.save_answer(sid, q["id"], answer_text, verdict, feedback)
            use_followup = bool(rec.follow_up and followup_allowed)
            self.db.update_question(
                sid, q["id"], attempts=q["attempts"] + 1,
                status="open" if use_followup else "answered",
                **({"followup_prompt": rec.follow_up, "followup_used": 1} if use_followup else {}),
            )
            message = rec.message
            if rec.next_item and not use_followup:
                message = _strip_next_preview(message, rec.next_item.prompt)
            message += f"\n\n{note}" if note else ""
            new_msgs.append(self.db.add_message(sid, "nova", message, kind="feedback",
                                                meta={**base_meta, "verdict": verdict, **feedback}))
            if use_followup:
                new_msgs.append(self.db.add_message(sid, "nova", rec.follow_up, kind="followup",
                                                    meta={"question_id": q["id"]}))
                return self.snapshot(sid, new=new_msgs)
            if remaining <= 0:
                return self._complete_with(sid, rec, new_msgs)
            if rec.next_item:
                new_msgs += self._add_item(sid, s, rec, ctx, lead_in=None)
            return self.snapshot(sid, new=new_msgs)

        if rec.action == "summary":
            return self._complete_with(sid, rec, new_msgs)

        # ask_next
        if remaining <= 0:
            return self._complete_with(sid, rec, new_msgs)
        if rec.skills and not s["plan"].get("queue"):
            plan = dict(s["plan"])
            plan["queue"] = balanced_queue(rec.skills, s["length"])
            self.db.update_session(sid, plan=plan)
            s = self._session(sid)
        if not rec.next_item:
            raise CoachError("Nova didn't prepare a question. Please try again.", 502)
        new_msgs += self._add_item(sid, s, rec, ctx, lead_in=rec.message)
        return self.snapshot(sid, new=new_msgs)

    def _add_item(self, sid: str, s: dict, rec: RecordTurn, ctx: TurnContext, lead_in: str | None) -> list[dict]:
        item = rec.next_item
        assert item is not None
        kept, _ = ev.filter_citations(item.citations, ctx.chunks)
        cites = [ev.citation_view(c) for c in kept]
        # An item is "source_supported" only if it cites a chunk retrieved this turn; otherwise it is
        # labelled AI-generated practice in the UI.
        grounding = "source_supported" if cites else "ai_general"
        notes: list[str] = []
        if item.kind == "python_exercise":
            ex, err = validate_generated(item.exercise) if item.exercise else (None, "missing exercise data")
            if ex is None:
                used = {(q["data"].get("exercise") or {}).get("id") for q in self.db.list_questions(sid)}
                fallback = pick_curated(s["difficulty"], used, item.topic or s["goal"])
                notes.append("The generated exercise didn't pass validation, so here's a curated one instead.")
                log.info("Generated exercise rejected: %s", err)
                qdata = _python_question(fallback, grounding="ai_general")
            else:
                qdata = _python_question(ex.model_dump(), grounding=grounding, citations=cites)
        else:
            numeric = item.numeric.model_dump() if item.numeric else None
            if numeric and numeric["source"] == "answer_key":
                if not _number_in_chunks(numeric.get("expected"), kept):
                    numeric["source"] = "none"  # unsupported by any cited chunk
            qdata = {
                "kind": item.kind, "prompt": item.prompt, "topic": item.topic,
                "difficulty": item.difficulty or s["difficulty"], "citations": cites, "grounding": grounding,
                "data": {"hints": item.hints, "rubric": item.rubric, "reference_answer": item.reference_answer,
                         "numeric": numeric, "language": item.language, "starter_code": item.starter_code},
            }
        q = self.db.add_question(sid, qdata)
        text = " ".join(filter(None, [lead_in, *notes])) or "Next one:"
        return [self.db.add_message(sid, "nova", text, kind="question",
                                    meta={"question_id": q["id"], "citations": q["citations"],
                                          "grounding": q["grounding"], "prompt": q["prompt"],
                                          "index": q["idx"], "item_kind": q["kind"]})]

    def _complete_with(self, sid: str, rec: RecordTurn, new_msgs: list[dict]) -> dict:
        if rec.summary:
            summary = rec.summary.model_dump()
        else:
            summary = _deterministic_summary(self.db.list_questions(sid), self.db.list_answers(sid))
        self.db.update_session(sid, status="complete", summary=summary)
        new_msgs.append(self.db.add_message(sid, "nova", summary["overall"], kind="summary",
                                            meta={"summary": summary}))
        return self.snapshot(sid, new=new_msgs)

    # ------------------------------------------------------------- views
    def _session(self, sid: str) -> dict:
        s = self.db.get_session(sid)
        if not s:
            raise CoachError("Session not found.", 404)
        return s

    def snapshot(self, sid: str, new: list[dict] | None = None) -> dict:
        s = self._session(sid)
        q = self.db.current_question(sid)
        answers = self.db.list_answers(sid)
        return {
            "session": {
                "status": s["status"], "path": s["path"], "goal": s["goal"], "difficulty": s["difficulty"],
                "length": s["length"], "mode": s["mode"], "questions_asked": self.db.count_questions(sid),
                "answered": len({a["question_id"] for a in answers}),
                "correct": len({a["question_id"] for a in answers if a["verdict"] == "correct"}),
                "summary": s["summary"], "curated_python": bool(s["plan"].get("curated_python")),
                "queue": s["plan"].get("queue") or [],
            },
            "question": public_question(q) if q else None,
            "materials": self.db.list_materials(sid),
            "new_messages": new or [],
        }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def public_question(q: dict) -> dict:
    d = q["data"]
    revealed = q["status"] == "revealed"
    out = {
        "id": q["id"], "index": q["idx"], "kind": q["kind"], "prompt": q["prompt"], "topic": q["topic"],
        "difficulty": q["difficulty"], "status": q["status"], "attempts": q["attempts"],
        "hints_available": len(d.get("hints") or (d.get("exercise") or {}).get("hints") or []),
        "hints_used": q["hints_used"], "followup": q["followup_prompt"], "citations": q["citations"],
        "grounding": q["grounding"], "rubric": d.get("rubric", []), "language": d.get("language", ""),
        "starter_code": d.get("starter_code", ""), "numeric": bool(d.get("numeric")),
        "can_reveal": q["attempts"] >= 1,
    }
    if q["kind"] == "python_exercise" and d.get("exercise"):
        out["exercise"] = public_exercise(d["exercise"], reveal_solution=revealed)
    if revealed:
        out["reference_answer"] = d.get("reference_answer", "")
    return out


def _python_question(ex: dict, grounding: str, citations: list | None = None) -> dict:
    return {
        "kind": "python_exercise", "prompt": ex["task"], "topic": ex.get("topic", "python"),
        "difficulty": ex.get("difficulty", ""), "citations": citations or [], "grounding": grounding,
        "data": {"exercise": ex, "hints": ex.get("hints", []), "rubric": ex.get("rubric", []), "language": "python"},
    }


def _sanitize_run(run: dict) -> dict:
    tests = run.get("tests") if isinstance(run.get("tests"), list) else []
    total = int(run.get("total") or len(tests) or 0)
    passed = int(run.get("passed") or sum(1 for t in tests if isinstance(t, dict) and t.get("passed")))
    total = max(0, min(total, 50))
    passed = max(0, min(passed, total))
    return {
        "passed": passed, "total": total,
        "error": (str(run.get("error"))[:1500] if run.get("error") else None),
        "timed_out": bool(run.get("timed_out")),
        "stdout": str(run.get("stdout") or "")[:1500],
        "tests": [{"index": t.get("index"), "passed": bool(t.get("passed")), "got": str(t.get("got", ""))[:200],
                   "expected": str(t.get("expected", ""))[:200], "error": str(t.get("error") or "")[:300]}
                  for t in tests[:20] if isinstance(t, dict)],
    }


def _verdict_from_tests(results: dict) -> str:
    if results["total"] == 0 or results.get("timed_out"):
        return "incorrect"
    if results["passed"] == results["total"]:
        return "correct"
    return "partially_correct" if results["passed"] > 0 else "incorrect"


_NEXT_LEAD = re.compile(
    r"(?:\b(?:next question|next one|next up|up next|now|let's try(?: this)?|try this|now for the next(?: one| question)?|"
    r"here(?:'s| is) (?:the|your) next(?: one| question)?|question\s*\d+)\s*[:\-\u2013\u2014]\s*)$",
    re.IGNORECASE,
)


def _strip_next_preview(message: str, next_prompt: str) -> str:
    """Remove a preview of the next question from feedback text.

    The next question gets its own message that the UI shows and reads aloud, so a copy inside the
    feedback would be read twice. Cuts the message where the next prompt's opening words appear,
    plus any lead-in such as "Next question:" just before it.
    """
    def norm(text: str) -> tuple[str, list[int]]:
        chars, index = [], []
        for i, ch in enumerate(text):
            if ch.isalnum():
                chars.append(ch.lower())
                index.append(i)
        return "".join(chars), index

    flat, index = norm(message)
    prompts = [next_prompt]
    label, sep, rest = next_prompt.partition(":")
    if sep and len(label.split()) <= 4:  # e.g. "Interview question: ..." may be quoted without its label
        prompts.append(rest)
    hits = []
    for text in prompts:
        probe = norm(text)[0][:24]
        if len(probe) >= 12 and (pos := flat.find(probe)) >= 0:
            hits.append(pos)
    if not hits:
        return message
    pos = min(hits)
    head = message[: index[pos]].rstrip(" \t\"'\u201c\u2018(")
    head = _NEXT_LEAD.sub("", head).rstrip()
    return head or "Thanks for your answer. Here's my feedback."


def _number_in_chunks(expected: float | None, chunks: list[dict]) -> bool:
    if expected is None:
        return False
    for c in chunks:
        for raw in re.findall(r"-?\d[\d,]*\.?\d*", c["text"]):
            try:
                if ev.numbers_match(float(expected), float(raw.replace(",", "").rstrip("."))):
                    return True
            except ValueError:
                continue
    return False


def _tool_result(tool_use_id: str, content: str, is_error: bool = False) -> dict:
    r = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error:
        r["is_error"] = True
    return r


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:4])
    return str(exc)[:300]


def _deterministic_summary(questions: list[dict], answers: list[dict]) -> dict:
    by_q: dict[str, str | None] = {}
    for a in answers:
        by_q[a["question_id"]] = a["verdict"]
    correct = sum(1 for v in by_q.values() if v == "correct")
    partial = sum(1 for v in by_q.values() if v == "partially_correct")
    skipped = sum(1 for q in questions if q["status"] == "skipped")
    topics = [q["topic"] for q in questions if q["topic"]]
    overall = (f"You worked through {len(questions)} item(s): {correct} correct, {partial} partly correct"
               f"{f', {skipped} skipped' if skipped else ''}. ")
    overall += "Great consistency — keep looping!" if questions and correct == len(questions) else \
        "Revisit the items marked for review, then run another loop."
    weak = [q["topic"] for q in questions if by_q.get(q["id"]) in ("incorrect", "partially_correct") and q["topic"]]
    return {
        "overall": overall,
        "strengths": [f"Solid on {t}" for t in topics if t not in weak][:3],
        "gaps": [f"Review {t}" for t in dict.fromkeys(weak)][:3],
        "next_steps": ["Retry the items you skipped or missed", "Start a new session at the same difficulty"],
    }
