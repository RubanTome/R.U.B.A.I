"""R.U.B.A.I web server (FastAPI).

- GET  /            -> the user interface (web/ folder)
- POST /api/chat    -> send text to Claude, return its answer
- POST /api/reset   -> clear the conversation
- GET  /api/health  -> app status (API key present, model, language, skills)
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, skills
from .brain import Brain, BrainError
from .config import settings

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class ChatRequest(BaseModel):
    text: str = Field(..., max_length=4000)


class ChatResponse(BaseModel):
    reply: str


def create_app(brain: Brain | None = None) -> FastAPI:
    app = FastAPI(title="R.U.B.A.I", version=__version__)
    app.state.brain = brain or Brain()

    @app.get("/api/health")
    def health() -> dict:
        return {
            "status": "ok",
            "version": __version__,
            "model": app.state.brain.model,
            "api_key": settings.api_key_present,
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
