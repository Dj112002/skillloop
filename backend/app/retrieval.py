"""Document retrieval, always scoped to one server-issued session.

Modes (reported with every result so the UI never over-claims):
  azure_hybrid   - Azure AI Search keyword + vector (OpenAI text-embedding-3-small)
  azure_keyword  - Azure AI Search keyword only (no OPENAI_API_KEY)
  local_keyword  - in-process BM25 over SQLite chunks (no cloud search configured)
  local_keyword_after_error - Azure was configured but the call failed
"""
from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass

import httpx

from .config import Settings
from .db import Database
from .security import is_safe_session_id

log = logging.getLogger("skillloop.retrieval")
AZURE_API_VERSION = "2024-07-01"

_STOP = set(
    "a an and are as at be but by for from has have how i if in into is it its of on or our so that the "
    "their then there these this to was we what when where which who why will with you your about can "
    "do does should would could me my not".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:[.+#][a-z0-9]+)*", text.lower()) if t not in _STOP and len(t) > 1]


@dataclass
class SearchResult:
    chunks: list[dict]
    mode: str


class EmbeddingClient:
    """Minimal OpenAI embeddings client (separate key and billing from Claude)."""

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.settings = settings
        self.http = http or httpx.Client(timeout=30)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 64):
            resp = self.http.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                json={"model": self.settings.embedding_model, "input": texts[i: i + 64]},
            )
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            out.extend(d["embedding"] for d in data)
        return out


class Retriever:
    def __init__(self, settings: Settings, db: Database, http: httpx.Client | None = None,
                 embedder: EmbeddingClient | None = None):
        self.settings = settings
        self.db = db
        self.http = http or httpx.Client(timeout=20)
        self.embedder = embedder or (EmbeddingClient(settings) if settings.embeddings_enabled else None)
        self._index_ready = False

    @property
    def configured_mode(self) -> str:
        return self.settings.retrieval_mode

    # --- indexing ---------------------------------------------------------
    def index_chunks(self, session_id: str, chunks: list[dict], filename: str, role: str) -> str:
        """Index chunks in Azure when configured. Chunks always live in SQLite too."""
        if not self.settings.azure_search_enabled:
            return "local_keyword"
        self._require_safe(session_id)
        self._ensure_index()
        vectors = None
        if self.embedder:
            vectors = self.embedder.embed([c["text"] for c in chunks])
        docs = []
        for i, ch in enumerate(chunks):
            doc = {
                "@search.action": "mergeOrUpload",
                "id": ch["id"],
                "session_id": session_id,
                "material_id": ch["material_id"],
                "filename": filename,
                "role": role,
                "page": ch.get("page"),
                "heading": ch.get("heading"),
                "content": ch["text"],
            }
            if vectors:
                doc["content_vector"] = vectors[i]
            docs.append(doc)
        for i in range(0, len(docs), 500):
            self._azure("POST", f"/indexes/{self.settings.azure_search_index}/docs/index",
                        {"value": docs[i: i + 500]})
        return self.configured_mode

    def delete_session(self, session_id: str) -> None:
        """Remove every indexed chunk belonging to this session from Azure."""
        if not self.settings.azure_search_enabled:
            return
        self._require_safe(session_id)
        index = self.settings.azure_search_index
        while True:
            try:
                resp = self._azure("POST", f"/indexes/{index}/docs/search", {
                    "search": "*", "filter": f"session_id eq '{session_id}'", "select": "id", "top": 1000,
                })
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    return  # index not created yet, so nothing was ever indexed
                raise
            ids = [d["id"] for d in resp.get("value", [])]
            if not ids:
                return
            self._azure("POST", f"/indexes/{index}/docs/index",
                        {"value": [{"@search.action": "delete", "id": i} for i in ids]})
            if len(ids) < 1000:
                return

    def delete_material(self, session_id: str, material_id: str, chunk_ids: list[str]) -> None:
        if not self.settings.azure_search_enabled or not chunk_ids:
            return
        self._require_safe(session_id)
        try:
            self._azure("POST", f"/indexes/{self.settings.azure_search_index}/docs/index",
                        {"value": [{"@search.action": "delete", "id": i} for i in chunk_ids]})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise

    # --- search -----------------------------------------------------------
    def search(self, session_id: str, query: str, k: int, roles: list[str] | None = None) -> SearchResult:
        k = max(0, min(k, self.settings.max_chunks_per_turn))
        if k == 0 or not query.strip():
            return SearchResult([], self.configured_mode)
        if self.settings.azure_search_enabled:
            try:
                return SearchResult(self._azure_search(session_id, query, k, roles), self.configured_mode)
            except Exception as exc:  # noqa: BLE001 - fall back, but say so
                log.warning("Azure AI Search failed (%s); using local keyword fallback", type(exc).__name__)
                return SearchResult(self._local_search(session_id, query, k, roles), "local_keyword_after_error")
        return SearchResult(self._local_search(session_id, query, k, roles), "local_keyword")

    def _azure_search(self, session_id: str, query: str, k: int, roles: list[str] | None) -> list[dict]:
        self._require_safe(session_id)
        flt = f"session_id eq '{session_id}'"
        if roles:
            safe_roles = [r for r in roles if re.fullmatch(r"[a-z_]+", r)]
            flt += " and (" + " or ".join(f"role eq '{r}'" for r in safe_roles) + ")"
        body: dict = {
            "search": query[:1000],
            "filter": flt,
            "top": k,
            "select": "id,session_id",
            "queryType": "simple",
            "searchMode": "any",
        }
        if self.embedder:
            vec = self.embedder.embed([query[:2000]])[0]
            body["vectorQueries"] = [{"kind": "vector", "vector": vec, "fields": "content_vector", "k": k}]
            body["vectorFilterMode"] = "preFilter"
        resp = self._azure("POST", f"/indexes/{self.settings.azure_search_index}/docs/search", body)
        hits = [d for d in resp.get("value", []) if d.get("session_id") == session_id]  # belt and braces
        ids = [d["id"] for d in hits][:k]
        # Re-read text/metadata from SQLite, scoped to this session.
        return self.db.get_chunks(session_id, ids)

    def _local_search(self, session_id: str, query: str, k: int, roles: list[str] | None) -> list[dict]:
        docs = self.db.session_chunks(session_id, roles)
        if not docs:
            return []
        q_terms = tokenize(query)
        if not q_terms:
            return []
        tokenized = [tokenize(f"{d.get('heading') or ''} {d['text']}") for d in docs]
        n = len(docs)
        avg_len = sum(len(t) for t in tokenized) / n or 1
        df: Counter[str] = Counter()
        for toks in tokenized:
            df.update(set(toks))
        scores = []
        for d, toks in zip(docs, tokenized):
            tf = Counter(toks)
            score = 0.0
            for term in set(q_terms):
                if term not in tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                f = tf[term]
                score += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * len(toks) / avg_len))
            if score > 0:
                scores.append((score, d))
        scores.sort(key=lambda s: -s[0])
        return [d for _, d in scores[:k]]

    # --- Azure helpers ----------------------------------------------------
    def _require_safe(self, session_id: str) -> None:
        if not is_safe_session_id(session_id):
            raise ValueError("Invalid session id")

    def _azure(self, method: str, path: str, body: dict | None = None) -> dict:
        resp = self.http.request(
            method,
            f"{self.settings.azure_search_endpoint}{path}",
            params={"api-version": AZURE_API_VERSION},
            headers={"api-key": self.settings.azure_search_key, "Content-Type": "application/json"},
            json=body,
        )
        if resp.status_code == 404 and method == "GET":
            return {"_status": 404}
        resp.raise_for_status()
        return resp.json() if resp.content else {}

    def _ensure_index(self) -> None:
        if self._index_ready:
            return
        name = self.settings.azure_search_index
        existing = self._azure("GET", f"/indexes/{name}")
        if existing.get("_status") == 404:
            self._azure("PUT", f"/indexes/{name}", index_definition(name, self.settings.embedding_dimensions))
        self._index_ready = True


def index_definition(name: str, dims: int) -> dict:
    return {
        "name": name,
        "fields": [
            {"name": "id", "type": "Edm.String", "key": True, "filterable": True},
            {"name": "session_id", "type": "Edm.String", "filterable": True},
            {"name": "material_id", "type": "Edm.String", "filterable": True},
            {"name": "filename", "type": "Edm.String", "filterable": False},
            {"name": "role", "type": "Edm.String", "filterable": True},
            {"name": "page", "type": "Edm.Int32", "filterable": False},
            {"name": "heading", "type": "Edm.String", "searchable": True},
            {"name": "content", "type": "Edm.String", "searchable": True, "analyzer": "standard.lucene"},
            {
                "name": "content_vector",
                "type": "Collection(Edm.Single)",
                "searchable": True,
                "retrievable": False,
                "dimensions": dims,
                "vectorSearchProfile": "skillloop-vector-profile",
            },
        ],
        "vectorSearch": {
            "algorithms": [{"name": "skillloop-hnsw", "kind": "hnsw"}],
            "profiles": [{"name": "skillloop-vector-profile", "algorithm": "skillloop-hnsw"}],
        },
    }
