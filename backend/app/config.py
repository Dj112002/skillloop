"""Settings loaded from environment variables (and an optional .env file).

Every provider is optional: when a credential is missing the app still starts
and `capabilities()` explains which feature is unavailable.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

# Load the project-level .env (never committed). Real env vars win.
load_dotenv(PROJECT_DIR / ".env", override=False)


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass
class Settings:
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-haiku-5-5"))
    # Effort is sent as output_config.effort. Set ANTHROPIC_EFFORT="" for models without effort support.
    anthropic_effort: str = field(default_factory=lambda: _env("ANTHROPIC_EFFORT", "low"))

    azure_search_endpoint: str = field(default_factory=lambda: _env("AZURE_SEARCH_ENDPOINT").rstrip("/"))
    azure_search_key: str = field(default_factory=lambda: _env("AZURE_SEARCH_KEY"))
    azure_search_index: str = field(default_factory=lambda: _env("AZURE_SEARCH_INDEX", "skillloop-chunks"))

    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    azure_speech_key: str = field(default_factory=lambda: _env("AZURE_SPEECH_KEY"))
    azure_speech_region: str = field(default_factory=lambda: _env("AZURE_SPEECH_REGION"))
    azure_speech_voice: str = field(default_factory=lambda: _env("AZURE_SPEECH_VOICE", "en-US-AvaMultilingualNeural"))
    azure_speech_language: str = field(default_factory=lambda: _env("AZURE_SPEECH_LANGUAGE", "en-US"))

    sqlite_db_path: str = field(
        default_factory=lambda: _env("SQLITE_DB_PATH", str(PROJECT_DIR / "data" / "skillloop.db"))
    )
    app_secret: str = field(default_factory=lambda: _env("APP_SECRET"))

    # Hard limits (the backend owns these, not the model)
    max_questions: int = 10
    allowed_lengths: tuple[int, ...] = (5, 10)
    max_followups_per_question: int = 1
    max_chunks_per_turn: int = 3
    max_model_calls_per_turn: int = 3
    max_upload_bytes: int = 5 * 1024 * 1024
    max_files_per_session: int = 5
    max_chunks_per_session: int = 400
    max_message_chars: int = 6000
    max_requirements_chars: int = 6000
    max_tts_chars: int = 1200
    max_audio_bytes: int = 3 * 1024 * 1024

    def __post_init__(self) -> None:
        db = Path(self.sqlite_db_path)
        if self.sqlite_db_path != ":memory:" and not db.is_absolute():
            self.sqlite_db_path = str((PROJECT_DIR / db).resolve())
        if not self.app_secret:
            # Fine for local dev; sessions just won't survive a restart.
            self.app_secret = secrets.token_urlsafe(32)
            self.app_secret_generated = True
        else:
            self.app_secret_generated = False

    # --- capability flags -------------------------------------------------
    @property
    def claude_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def azure_search_enabled(self) -> bool:
        return bool(self.azure_search_endpoint and self.azure_search_key and self.azure_search_index)

    @property
    def embeddings_enabled(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def speech_enabled(self) -> bool:
        return bool(self.azure_speech_key and self.azure_speech_region)

    @property
    def retrieval_mode(self) -> str:
        if self.azure_search_enabled and self.embeddings_enabled:
            return "azure_hybrid"
        if self.azure_search_enabled:
            return "azure_keyword"
        return "local_keyword"

    def capabilities(self) -> dict:
        return {
            "coach": {
                "available": self.claude_enabled,
                "model": self.anthropic_model if self.claude_enabled else None,
                "message": None
                if self.claude_enabled
                else "Nova's AI coaching is unavailable because ANTHROPIC_API_KEY is not set. "
                "Curated Python exercises still work.",
            },
            "speech": {
                "available": self.speech_enabled,
                "message": None
                if self.speech_enabled
                else "Voice is unavailable because AZURE_SPEECH_KEY / AZURE_SPEECH_REGION are not set. "
                "Chat works normally.",
            },
            "retrieval": {
                "mode": self.retrieval_mode,
                "label": RETRIEVAL_LABELS[self.retrieval_mode],
            },
            "limits": {
                "max_questions": self.max_questions,
                "allowed_lengths": list(self.allowed_lengths),
                "max_upload_mb": self.max_upload_bytes // (1024 * 1024),
                "max_files": self.max_files_per_session,
                "file_types": [".pdf", ".txt", ".md"],
            },
        }


RETRIEVAL_LABELS = {
    "azure_hybrid": "Azure AI Search (keyword + vector hybrid)",
    "azure_keyword": "Azure AI Search (keyword only; no embedding key configured)",
    "local_keyword": "Local keyword search (fallback; no cloud search configured)",
    "local_keyword_after_error": "Local keyword search (fallback after an Azure AI Search error)",
    "session_sample": "Sampled from your uploaded materials (no search match for this request)",
}

settings = Settings()
