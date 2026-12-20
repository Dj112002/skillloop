"""SQLite storage for sessions, materials, chunks, questions, answers and messages.

Every query that touches session data takes a session_id and filters on it.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'setup',          -- setup | active | complete
    path TEXT NOT NULL DEFAULT 'general',          -- study | interview | exercises | general
    goal TEXT NOT NULL DEFAULT '',
    requirements TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT 'intermediate',
    length INTEGER NOT NULL DEFAULT 5,
    mode TEXT NOT NULL DEFAULT 'chat',             -- chat | voice
    clarify_used INTEGER NOT NULL DEFAULT 0,
    plan_json TEXT NOT NULL DEFAULT '{}',
    summary_json TEXT
);

CREATE TABLE IF NOT EXISTS materials (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'material',
    pages INTEGER,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    text TEXT NOT NULL,
    page INTEGER,
    heading TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_session ON chunks(session_id);

CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    kind TEXT NOT NULL,                            -- question | python_exercise | code_review_exercise
    prompt TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL DEFAULT '{}',          -- hints, rubric, answer key, exercise (incl. hidden solution)
    citations_json TEXT NOT NULL DEFAULT '[]',
    grounding TEXT NOT NULL DEFAULT 'ai_general',
    status TEXT NOT NULL DEFAULT 'open',           -- open | answered | skipped | revealed
    attempts INTEGER NOT NULL DEFAULT 0,
    hints_used INTEGER NOT NULL DEFAULT 0,
    followup_prompt TEXT,
    followup_used INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_questions_session ON questions(session_id);

CREATE TABLE IF NOT EXISTS answers (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    verdict TEXT,
    feedback_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,                            -- learner | nova
    kind TEXT NOT NULL DEFAULT 'chat',
    content TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
"""


def new_id() -> str:
    return uuid.uuid4().hex


class Database:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # One shared connection guarded by a lock: simple and safe for a single worker.
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(SCHEMA)  # CREATE ... IF NOT EXISTS: never drops data
            self._conn.commit()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    # --- sessions ---------------------------------------------------------
    def create_session(self, session_id: str) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO sessions (id, created_at) VALUES (?, ?)", (session_id, time.time()))

    def get_session(self, session_id: str) -> dict | None:
        with self.tx() as c:
            row = c.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        s = dict(row)
        s["plan"] = json.loads(s.pop("plan_json") or "{}")
        s["summary"] = json.loads(s.pop("summary_json")) if s.get("summary_json") else None
        return s

    def update_session(self, session_id: str, **fields: Any) -> None:
        if "plan" in fields:
            fields["plan_json"] = json.dumps(fields.pop("plan"))
        if "summary" in fields:
            fields["summary_json"] = json.dumps(fields.pop("summary"))
        allowed = {"status", "path", "goal", "requirements", "difficulty", "length", "mode",
                   "clarify_used", "plan_json", "summary_json"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"Unknown session fields: {bad}")
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.tx() as c:
            c.execute(f"UPDATE sessions SET {cols} WHERE id = ?", (*fields.values(), session_id))

    def delete_session(self, session_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM sessions WHERE id = ?", (session_id,))  # cascades

    # --- materials & chunks ----------------------------------------------
    def add_material(self, session_id: str, filename: str, role: str, pages: int | None,
                     chunks: list[dict]) -> dict:
        mid = new_id()
        now = time.time()
        with self.tx() as c:
            c.execute(
                "INSERT INTO materials (id, session_id, filename, role, pages, chunk_count, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (mid, session_id, filename, role, pages, len(chunks), now),
            )
            for i, ch in enumerate(chunks):
                ch["id"] = f"{session_id[:16]}_{mid[:12]}_{i}"
                ch["material_id"] = mid
                c.execute(
                    "INSERT INTO chunks (id, session_id, material_id, ordinal, text, page, heading)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (ch["id"], session_id, mid, i, ch["text"], ch.get("page"), ch.get("heading")),
                )
        return {"id": mid, "filename": filename, "role": role, "pages": pages, "chunk_count": len(chunks)}

    def list_materials(self, session_id: str) -> list[dict]:
        with self.tx() as c:
            rows = c.execute(
                "SELECT id, filename, role, pages, chunk_count FROM materials WHERE session_id = ? ORDER BY created_at",
                (session_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_material(self, session_id: str, material_id: str) -> bool:
        with self.tx() as c:
            cur = c.execute("DELETE FROM materials WHERE id = ? AND session_id = ?", (material_id, session_id))
        return cur.rowcount > 0

    def count_chunks(self, session_id: str) -> int:
        with self.tx() as c:
            return c.execute("SELECT COUNT(*) FROM chunks WHERE session_id = ?", (session_id,)).fetchone()[0]

    def session_chunks(self, session_id: str, roles: list[str] | None = None) -> list[dict]:
        sql = ("SELECT ch.id, ch.text, ch.page, ch.heading, ch.material_id, m.filename, m.role"
               " FROM chunks ch JOIN materials m ON m.id = ch.material_id WHERE ch.session_id = ?")
        params: list[Any] = [session_id]
        if roles:
            sql += f" AND m.role IN ({','.join('?' * len(roles))})"
            params += roles
        sql += " ORDER BY m.created_at, ch.ordinal"
        with self.tx() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def get_chunks(self, session_id: str, chunk_ids: list[str]) -> list[dict]:
        """Fetch chunks by id, *only* within this session."""
        if not chunk_ids:
            return []
        q = ",".join("?" * len(chunk_ids))
        with self.tx() as c:
            rows = c.execute(
                "SELECT ch.id, ch.text, ch.page, ch.heading, ch.material_id, m.filename, m.role"
                f" FROM chunks ch JOIN materials m ON m.id = ch.material_id"
                f" WHERE ch.session_id = ? AND ch.id IN ({q})",
                (session_id, *chunk_ids),
            ).fetchall()
        by_id = {r["id"]: dict(r) for r in rows}
        return [by_id[i] for i in chunk_ids if i in by_id]

    # --- questions --------------------------------------------------------
    def add_question(self, session_id: str, q: dict) -> dict:
        qid = new_id()
        idx = self.count_questions(session_id) + 1
        with self.tx() as c:
            c.execute(
                "INSERT INTO questions (id, session_id, idx, kind, prompt, topic, difficulty, data_json,"
                " citations_json, grounding, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (qid, session_id, idx, q["kind"], q["prompt"], q.get("topic", ""), q.get("difficulty", ""),
                 json.dumps(q.get("data", {})), json.dumps(q.get("citations", [])),
                 q.get("grounding", "ai_general"), time.time()),
            )
        return self.get_question(session_id, qid)  # type: ignore[return-value]

    def count_questions(self, session_id: str) -> int:
        with self.tx() as c:
            return c.execute("SELECT COUNT(*) FROM questions WHERE session_id = ?", (session_id,)).fetchone()[0]

    def get_question(self, session_id: str, question_id: str) -> dict | None:
        with self.tx() as c:
            row = c.execute("SELECT * FROM questions WHERE id = ? AND session_id = ?",
                            (question_id, session_id)).fetchone()
        return _question(row)

    def current_question(self, session_id: str) -> dict | None:
        with self.tx() as c:
            row = c.execute("SELECT * FROM questions WHERE session_id = ? ORDER BY idx DESC LIMIT 1",
                            (session_id,)).fetchone()
        return _question(row)

    def list_questions(self, session_id: str) -> list[dict]:
        with self.tx() as c:
            rows = c.execute("SELECT * FROM questions WHERE session_id = ? ORDER BY idx", (session_id,)).fetchall()
        return [_question(r) for r in rows]  # type: ignore[misc]

    def update_question(self, session_id: str, question_id: str, **fields: Any) -> None:
        allowed = {"status", "attempts", "hints_used", "followup_prompt", "followup_used"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"Unknown question fields: {bad}")
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.tx() as c:
            c.execute(f"UPDATE questions SET {cols} WHERE id = ? AND session_id = ?",
                      (*fields.values(), question_id, session_id))

    # --- answers ----------------------------------------------------------
    def save_answer(self, session_id: str, question_id: str, content: str, verdict: str | None,
                    feedback: dict) -> str:
        aid = new_id()
        with self.tx() as c:
            c.execute(
                "INSERT INTO answers (id, session_id, question_id, content, verdict, feedback_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (aid, session_id, question_id, content, verdict, json.dumps(feedback), time.time()),
            )
        return aid

    def list_answers(self, session_id: str) -> list[dict]:
        with self.tx() as c:
            rows = c.execute("SELECT * FROM answers WHERE session_id = ? ORDER BY created_at",
                             (session_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["feedback"] = json.loads(d.pop("feedback_json") or "{}")
            out.append(d)
        return out

    # --- messages ---------------------------------------------------------
    def add_message(self, session_id: str, role: str, content: str, kind: str = "chat",
                    meta: dict | None = None) -> dict:
        mid = new_id()
        now = time.time()
        with self.tx() as c:
            c.execute(
                "INSERT INTO messages (id, session_id, role, kind, content, meta_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (mid, session_id, role, kind, content, json.dumps(meta or {}), now),
            )
        return {"id": mid, "role": role, "kind": kind, "content": content, "meta": meta or {}, "created_at": now}

    def list_messages(self, session_id: str, limit: int | None = None) -> list[dict]:
        sql = "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at, rowid"
        with self.tx() as c:
            rows = c.execute(sql, (session_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
            d.pop("session_id", None)
            out.append(d)
        return out[-limit:] if limit else out


def _question(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["data"] = json.loads(d.pop("data_json") or "{}")
    d["citations"] = json.loads(d.pop("citations_json") or "[]")
    return d
