"""Extract text from uploaded PDF / TXT / Markdown and split it into chunks.

PDF chunks keep their 1-based page number; Markdown chunks keep the nearest
heading path. Document text is never logged.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md", ".markdown"}
MATERIAL_ROLES = {
    "material": "Study material",
    "syllabus": "Syllabus / test topics / requirements",
    "rubric": "Rubric or evaluation criteria",
    "answer_key": "Answer key",
    "resume": "Resume",
    "job_description": "Job description / role requirements",
    "project_notes": "Project notes / documents",
    "instructions": "Interview or exercise instructions",
}
CHUNK_CHARS = 900
CHUNK_OVERLAP = 120


class IngestError(ValueError):
    """A user-facing problem with an uploaded file."""


def extract_chunks(filename: str, data: bytes, max_bytes: int) -> tuple[list[dict], int | None]:
    """Return (chunks, page_count). Raises IngestError with a friendly message."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestError("Unsupported file type. Upload a PDF, TXT or Markdown (.md) file.")
    if len(data) == 0:
        raise IngestError("That file is empty.")
    if len(data) > max_bytes:
        raise IngestError(f"That file is larger than {max_bytes // (1024 * 1024)} MB.")

    # Spool to a temp file for extraction, then always delete it.
    fd, tmp_path = tempfile.mkstemp(suffix=ext, prefix="skillloop_")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if ext == ".pdf":
            return _pdf_chunks(tmp_path), _pdf_pages(tmp_path)
        text = _decode(Path(tmp_path).read_bytes())
        if not text.strip():
            raise IngestError("That file has no readable text.")
        if ext in {".md", ".markdown"}:
            return _markdown_chunks(text), None
        return _plain_chunks(text), None
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _pdf_pages(path: str) -> int:
    from pypdf import PdfReader

    return len(PdfReader(path).pages)


def _pdf_chunks(path: str) -> list[dict]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001
                raise IngestError("This PDF is password-protected. Remove the password and try again.") from exc
        chunks: list[dict] = []
        for page_no, page in enumerate(reader.pages, start=1):
            text = _clean(page.extract_text() or "")
            for piece in _split(text):
                chunks.append({"text": piece, "page": page_no, "heading": None})
    except PdfReadError as exc:
        raise IngestError("This PDF could not be read. It may be damaged.") from exc
    if not chunks:
        raise IngestError(
            "This PDF has no extractable text. It may be a scanned image. "
            "Try a text-based PDF, or paste the content into a .txt file."
        )
    return chunks


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _markdown_chunks(text: str) -> list[dict]:
    chunks: list[dict] = []
    path: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        body = _clean("\n".join(buf))
        heading = " › ".join(path) if path else None
        for piece in _split(body):
            chunks.append({"text": piece, "page": None, "heading": heading})
        buf.clear()

    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            flush()
            level = len(m.group(1))
            path[:] = path[: level - 1] + [m.group(2).strip()]
        else:
            buf.append(line)
    flush()
    if not chunks:
        raise IngestError("That Markdown file has no readable text.")
    return chunks


def _plain_chunks(text: str) -> list[dict]:
    return [{"text": p, "page": None, "heading": None} for p in _split(_clean(text))]


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split(text: str) -> list[str]:
    """Split on paragraph boundaries into ~CHUNK_CHARS pieces with small overlap."""
    if not text:
        return []
    if len(text) <= CHUNK_CHARS:
        return [text]
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    cur = ""
    for p in paras:
        while len(p) > CHUNK_CHARS:  # very long paragraph: hard split on sentence/space
            cut = p.rfind(". ", 0, CHUNK_CHARS)
            cut = cut + 1 if cut > CHUNK_CHARS // 2 else p.rfind(" ", 0, CHUNK_CHARS)
            cut = cut if cut > 0 else CHUNK_CHARS
            if cur:
                pieces.append(cur)
                cur = ""
            pieces.append(p[:cut].strip())
            p = p[max(cut - CHUNK_OVERLAP, cut // 2, 1):].strip()
        if len(cur) + len(p) + 2 <= CHUNK_CHARS:
            cur = f"{cur}\n\n{p}" if cur else p
        else:
            if cur:
                pieces.append(cur)
            tail = cur[-CHUNK_OVERLAP:] if cur else ""
            cur = f"{tail} {p}".strip() if tail and len(tail) + len(p) < CHUNK_CHARS else p
    if cur:
        pieces.append(cur)
    return pieces
