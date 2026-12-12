"""R.U.B.A.I web server (FastAPI).

- GET  /            -> the user interface (web/ folder)
- POST /api/chat    -> send text to Claude, return its answer
- POST /api/reset   -> clear the conversation
- GET  /api/health  -> app status (backend, ready, model, language, skills)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, skills
from .brain import BrainError, create_brain
from .config import settings

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class ChatRequest(BaseModel):
    text: str = Field(..., max_length=4000)


class ChatResponse(BaseModel):
    reply: str


def create_app(brain: Any | None = None) -> FastAPI:
    app = FastAPI(title="R.U.B.A.I", version=__version__)
    app.state.brain = brain or create_brain()

    @app.get("/api/health")
    def health() -> dict:
        ready, hint = app.state.brain.status()
        return {
            "status": "ok",
            "version": __version__,
            "backend": app.state.brain.backend,
            "model": app.state.brain.model_label,
            "ready": ready,
            "setup_hint": hint,
            "language": settings.language,
            "skills": [s.name for s in skills.all_skills()],
        }

    # Plain "def" (not async): FastAPI runs it in a worker thread,
    # so the call to Claude does not block the server.
    @app.post("/api/chat", response_model=ChatResponse)
    def chat(req: ChatRequest) -> ChatResponse:
        try:
            return ChatResponse(reply=app.state.brain.ask(req.text))
        except BrainError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.post("/api/reset")
    def reset() -> dict:
        app.state.brain.reset()
        return {"status": "ok"}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


app = create_app()
