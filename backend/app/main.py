"""SkillLoop FastAPI app: session API, uploads, Nova turns, speech proxy, and the built frontend."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import CoachError, Nova
from .config import BACKEND_DIR, Settings, settings as default_settings
from .db import Database
from .ingest import MATERIAL_ROLES, IngestError, extract_chunks
from .retrieval import Retriever
from .security import new_session_id, sign, verify
from .speech import SpeechClient, SpeechError

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("skillloop")

WEB_DIR = BACKEND_DIR / "web"  # `npm run build` in frontend/ writes here


class SessionConfig(BaseModel):
    path: Literal["study", "interview", "exercises", "general"] | None = None
    goal: str | None = Field(default=None, max_length=2000)
    requirements: str | None = Field(default=None, max_length=6000)
    difficulty: Literal["beginner", "intermediate", "advanced"] | None = None
    length: Literal[5, 10] | None = None
    mode: Literal["chat", "voice"] | None = None
    curated_python: bool | None = None


class TurnRequest(BaseModel):
    kind: Literal["message", "answer", "hint", "skip", "retry", "reveal", "next", "end", "code"]
    text: str = Field(default="", max_length=6000)
    code: str = Field(default="", max_length=12000)
    run: dict[str, Any] | None = None


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def create_app(settings: Settings | None = None, llm: Any | None = None,
               retriever: Retriever | None = None, speech: SpeechClient | None = None) -> FastAPI:
    cfg = settings or default_settings
    db = Database(cfg.sqlite_db_path)
    retr = retriever or Retriever(cfg, db)
    nova = Nova(cfg, db, retr, llm=llm)
    voice = speech or SpeechClient(cfg)

    app = FastAPI(title="SkillLoop", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.db, app.state.nova, app.state.retriever, app.state.settings = db, nova, retr, cfg
    if cfg.app_secret_generated:
        log.warning("APP_SECRET not set: using a temporary secret (sessions reset on restart).")

    @app.exception_handler(CoachError)
    async def _coach_error(_: Request, exc: CoachError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.exception_handler(SpeechError)
    async def _speech_error(_: Request, exc: SpeechError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    def session_id(x_session_token: str | None = Header(default=None)) -> str:
        sid = verify(x_session_token, cfg.app_secret)
        if not sid or not db.get_session(sid):
            raise HTTPException(401, "Your session has expired or was cleared. Start a new one.")
        return sid

    # --------------------------------------------------------------- health
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "capabilities": cfg.capabilities(), "material_roles": MATERIAL_ROLES}

    # ------------------------------------------------------------- sessions
    @app.post("/api/sessions")
    def create_session() -> dict:
        sid = new_session_id()
        db.create_session(sid)
        return {"token": sign(sid, cfg.app_secret), **nova.snapshot(sid)}

    @app.get("/api/sessions/current")
    def get_session(sid: str = Depends(session_id)) -> dict:
        return {**nova.snapshot(sid), "messages": db.list_messages(sid)}

    @app.patch("/api/sessions/current")
    def configure(body: SessionConfig, sid: str = Depends(session_id)) -> dict:
        s = db.get_session(sid)
        assert s
        fields = body.model_dump(exclude_none=True)
        curated = fields.pop("curated_python", None)
        if s["status"] != "setup":
            fields = {k: v for k, v in fields.items() if k == "mode"}  # only the mode can change mid-session
        elif curated is not None:
            fields["plan"] = {**s["plan"], "curated_python": bool(curated)}
        if fields:
            db.update_session(sid, **fields)
        return nova.snapshot(sid)

    @app.delete("/api/sessions/current")
    def clear_session(sid: str = Depends(session_id)) -> dict:
        """Clear session and delete my materials: indexed chunks, answers, feedback and messages."""
        try:
            retr.delete_session(sid)
        except Exception as exc:  # noqa: BLE001
            log.error("Failed to delete Azure chunks for a session: %s", type(exc).__name__)
            raise HTTPException(502, "Couldn't delete indexed chunks from Azure AI Search. Please try again.")
        db.delete_session(sid)
        return {"deleted": True}

    # ------------------------------------------------------------ materials
    @app.post("/api/sessions/current/materials")
    async def upload(file: UploadFile = File(...), role: str = Form("material"),
                     sid: str = Depends(session_id)) -> dict:
        if role not in MATERIAL_ROLES:
            raise HTTPException(400, "Unknown material type.")
        if len(db.list_materials(sid)) >= cfg.max_files_per_session:
            raise HTTPException(400, f"You can upload up to {cfg.max_files_per_session} files per session.")
        data = await file.read(cfg.max_upload_bytes + 1)
        filename = Path(file.filename or "upload.txt").name[:120]
        try:
            chunks, pages = extract_chunks(filename, data, cfg.max_upload_bytes)
        except IngestError as exc:
            raise HTTPException(422, str(exc))
        finally:
            del data
        if db.count_chunks(sid) + len(chunks) > cfg.max_chunks_per_session:
            raise HTTPException(400, "These materials are too long for one practice session. Upload a shorter "
                                     "excerpt.")
        material = db.add_material(sid, filename, role, pages, chunks)
        try:
            mode = retr.index_chunks(sid, chunks, filename, role)
        except Exception as exc:  # noqa: BLE001
            log.warning("Azure indexing failed (%s); local keyword search will be used", type(exc).__name__)
            mode = "local_keyword_after_error"
        log.info("Indexed material: %d chunks, mode=%s", len(chunks), mode)  # never log text
        return {"material": material, "index_mode": mode, "materials": db.list_materials(sid)}

    @app.delete("/api/sessions/current/materials/{material_id}")
    def delete_material(material_id: str, sid: str = Depends(session_id)) -> dict:
        chunk_ids = [c["id"] for c in db.session_chunks(sid) if c["material_id"] == material_id]
        try:
            retr.delete_material(sid, material_id, chunk_ids)
        except Exception:  # noqa: BLE001
            raise HTTPException(502, "Couldn't delete that file from Azure AI Search. Please try again.")
        if not db.delete_material(sid, material_id):
            raise HTTPException(404, "File not found in this session.")
        return {"materials": db.list_materials(sid)}

    # ---------------------------------------------------------------- turns
    @app.post("/api/sessions/current/start")
    def start(sid: str = Depends(session_id)) -> dict:
        s = db.get_session(sid)
        assert s
        if not s["goal"].strip() and not s["plan"].get("curated_python") and not db.list_materials(sid):
            raise HTTPException(400, "Tell Nova what you'd like to practise, or upload some material.")
        return {**nova.start(sid), "messages": db.list_messages(sid)}

    @app.post("/api/sessions/current/turn")
    def turn(body: TurnRequest, sid: str = Depends(session_id)) -> dict:
        result = nova.handle(sid, body.kind, text=body.text, code=body.code, run=body.run)
        return {**result, "messages": db.list_messages(sid)}

    # --------------------------------------------------------------- speech
    @app.post("/api/speech/stt")
    async def stt(request: Request, sid: str = Depends(session_id)) -> dict:
        body = await request.body()
        return {"text": voice.transcribe(body)}

    @app.post("/api/speech/tts")
    def tts(body: TTSRequest, sid: str = Depends(session_id)) -> Response:
        return Response(voice.synthesize(body.text), media_type="audio/mpeg",
                        headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------ built frontend
    if (WEB_DIR / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(404)
            candidate = (WEB_DIR / full_path).resolve()
            if full_path and candidate.is_file() and WEB_DIR.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(WEB_DIR / "index.html")

    return app


app = create_app()
