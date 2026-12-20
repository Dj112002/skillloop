"""Shared fixtures. No test makes a network call or a paid API call."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

# Blank every provider credential *before* the app is imported (so .env can't leak in).
for _k in ("ANTHROPIC_API_KEY", "AZURE_SEARCH_ENDPOINT", "AZURE_SEARCH_KEY", "OPENAI_API_KEY",
           "AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION"):
    os.environ[_k] = ""
os.environ["SQLITE_DB_PATH"] = ":memory:"
os.environ["APP_SECRET"] = "test-secret"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "fixtures"
HARNESS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "workers" / "harness.py"


def tool_use(name: str, inp: dict, idx: int = 0) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=f"toolu_{name}_{idx}", name=name, input=inp)


def response(*blocks: Any, stop_reason: str = "tool_use") -> SimpleNamespace:
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason)


class FakeLLM:
    """Stands in for anthropic.Anthropic(). `script` items are dicts (record_turn input),
    SimpleNamespace responses, or callables(kwargs) -> response."""

    def __init__(self, script: list[Any] | None = None):
        self.script = list(script or [])
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def push(self, *items: Any) -> None:
        self.script.extend(items)

    def _create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        if not self.script:
            raise AssertionError("FakeLLM script exhausted")
        item = self.script.pop(0)
        if callable(item):
            item = item(kwargs)
        if isinstance(item, dict):
            return response(tool_use("record_turn", item, len(self.calls)))
        return item

    def prompt(self, call: int = -1) -> str:
        return self.calls[call]["messages"][0]["content"]


def make_settings(**overrides: Any) -> Settings:
    s = Settings()
    s.sqlite_db_path = ":memory:"
    s.app_secret = "test-secret"
    s.anthropic_api_key = overrides.pop("anthropic_api_key", "test-key-not-used")
    for k, v in overrides.items():
        setattr(s, k, v)
    return s


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def app_factory() -> Callable[..., TestClient]:
    def _make(llm: Any = None, **settings_overrides: Any) -> TestClient:
        if llm is None:  # never build a real Anthropic client in tests
            settings_overrides.setdefault("anthropic_api_key", "")
        settings = make_settings(**settings_overrides)
        app = create_app(settings=settings, llm=llm)
        client = TestClient(app)
        client.app_state = app.state  # type: ignore[attr-defined]
        return client
    return _make


@pytest.fixture
def client(app_factory, fake_llm) -> TestClient:
    c = app_factory(llm=fake_llm)
    c.fake = fake_llm  # type: ignore[attr-defined]
    return c


def new_session(client: TestClient, **config: Any) -> dict:
    r = client.post("/api/sessions")
    assert r.status_code == 200
    token = r.json()["token"]
    headers = {"X-Session-Token": token}
    if config:
        assert client.patch("/api/sessions/current", json=config, headers=headers).status_code == 200
    return headers


def upload(client: TestClient, headers: dict, path: Path | str, role: str = "material",
           content: bytes | None = None, filename: str | None = None):
    name = filename or Path(path).name
    data = content if content is not None else Path(path).read_bytes()
    return client.post("/api/sessions/current/materials", headers=headers,
                       files={"file": (name, data)}, data={"role": role})


def sid_of(headers: dict) -> str:
    return headers["X-Session-Token"].split(".")[0]


QUESTION = {
    "action": "ask_next",
    "message": "Let's begin.",
    "grounding": "ai_general",
    "next_item": {"kind": "question", "prompt": "Explain the idea in your own words.", "topic": "basics",
                  "hints": ["Think about the definition.", "Give an example."], "rubric": ["Accurate"],
                  "reference_answer": "A model answer."},
}


def feedback(verdict: str = "correct", **extra: Any) -> dict:
    base = {
        "action": "feedback", "message": "Nice work.", "verdict": verdict, "strengths": ["Clear"],
        "gaps": [], "next_steps": ["Keep going"], "grounding": "ai_general",
        "next_item": {"kind": "question", "prompt": "Next question here?", "topic": "more",
                      "hints": ["h1"], "reference_answer": "ref"},
    }
    base.update(extra)
    return base


def make_pdf(pages: list[str]) -> bytes:
    """Build a tiny text PDF (Helvetica) without extra dependencies."""
    objs: list[bytes] = []
    kids = " ".join(f"{3 + i * 2} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font_id = 3 + len(pages) * 2
    for i, text in enumerate(pages):
        content_id = 4 + i * 2
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
                    f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode())
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode() if text else b""
        objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
