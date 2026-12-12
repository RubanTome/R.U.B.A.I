"""R.U.B.A.I web server (FastAPI).

- GET  /            -> the user interface (web/ folder)
- POST /api/transcribe -> audio recording -> text (local Whisper);
                        partial=true while the user is still talking
- POST /api/chat    -> send text to Claude, return its answer
- POST /api/speak   -> text -> MP3 spoken by a neural voice
- POST /api/reset   -> clear the conversation
- GET  /api/health  -> app status (backend, ready, model, language, skills)
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, skills
from .brain import MODEL_CHOICES, BrainError, create_brain
from .config import settings
from .stt import Transcriber, TranscriptionError
from .tts import SpeechError, default_voice, is_known_voice, synthesize, voices_for

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class ChatRequest(BaseModel):
    text: str = Field(..., max_length=4000)
    # Optional model for this question: "", "opus", "sonnet" or "haiku".
    model: str | None = None


class ChatResponse(BaseModel):
    reply: str
    model: str | None = None


class TranscribeResponse(BaseModel):
    text: str
    # True when a partial request was skipped because Whisper was busy.
    skipped: bool = False


class SpeakRequest(BaseModel):
    text: str = Field(..., max_length=5000)
    voice: str | None = None


def create_app(brain: Any | None = None, transcriber: Any | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Load the Whisper model at startup so the first local transcription
        # is not slow ("auto" may need it in browsers without speech recognition).
        if settings.stt in ("local", "auto"):
            app.state.transcriber.preload_in_background()
        yield

    app = FastAPI(title="R.U.B.A.I", version=__version__, lifespan=lifespan)
    app.state.brain = brain or create_brain()
    app.state.transcriber = transcriber or Transcriber()
    app.state.synthesize = synthesize

    @app.get("/api/health")
    def health() -> dict:
        ready, hint = app.state.brain.status()
        return {
            "status": "ok",
            "version": __version__,
            "backend": app.state.brain.backend,
            "model": app.state.brain.model_label,
            "models": [{"id": k, "label": v} for k, v in MODEL_CHOICES.items()],
            "ready": ready,
            "setup_hint": hint,
            "language": settings.language,
            "stt": settings.stt,
            "whisper_model": app.state.transcriber.model_size,
            "whisper_ready": app.state.transcriber.ready,
            "voices": voices_for(),
            "default_voice": default_voice(),
            "skills": [s.name for s in skills.all_skills()],
        }

    # Plain "def" (not async): FastAPI runs it in a worker thread,
    # so the call to Claude does not block the server.
    @app.post("/api/chat", response_model=ChatResponse)
    def chat(req: ChatRequest) -> ChatResponse:
        try:
            if req.model and req.model not in MODEL_CHOICES:
                raise BrainError(f"Unknown model {req.model!r}.")
            reply = app.state.brain.ask(req.text, model=req.model or None)
        except BrainError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return ChatResponse(
            reply=reply, model=getattr(app.state.brain, "last_model", None)
        )

    @app.post("/api/transcribe", response_model=TranscribeResponse)
    def transcribe(
        audio: UploadFile = File(...),  # noqa: B008
        partial: bool = Form(False),  # noqa: B008
    ) -> TranscribeResponse:
        # partial=true: the user is still talking, the text is shown live.
        try:
            text = app.state.transcriber.transcribe(audio.file.read(), partial=partial)
        except TranscriptionError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if text is None:
            return TranscribeResponse(text="", skipped=True)
        return TranscribeResponse(text=text)

    @app.post("/api/speak")
    async def speak(req: SpeakRequest) -> Response:
        voice = req.voice or default_voice()
        if not is_known_voice(voice):
            raise HTTPException(status_code=400, detail=f"Unknown voice {voice!r}.")
        try:
            audio = await app.state.synthesize(req.text, voice)
        except SpeechError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        return Response(content=audio, media_type="audio/mpeg")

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
