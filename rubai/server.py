"""R.U.B.A.I web server (FastAPI).

- GET  /            -> the user interface (web/ folder)
- POST /api/transcribe -> audio recording -> text (local Whisper);
                        partial=true while the user is still talking
- POST /api/chat    -> send text to Claude, return its answer
- POST /api/chat/stream -> same, as server-sent events with live token counts
- POST /api/speak   -> text -> MP3 spoken by a neural voice
- POST /api/reset   -> clear the off-the-record conversation
- /api/conversations, /api/folders -> saved conversations, in folders
- POST /api/provider -> switch the brain (claude-code, anthropic, ollama, openai)
- POST /api/app-tool -> run one app tool (used by Claude Code's MCP process)
- GET  /api/health  -> app status (provider, ready, models, language, skills)
- GET  /brain       -> the Brain section: 3D map of the Notion notes
- GET  /api/brain   -> the cached Notion graph and the sync status
- POST /api/brain/refresh -> read Notion again in the background
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import (
    __version__,
    app_control,
    livekit_call,
    pc_link,
    providers,
    skills,
    spotify,
)
from .brain import MODEL_CHOICES, BrainError, create_brain, model_list
from .config import settings
from .conversations import (
    EPHEMERAL,
    BrainContexts,
    ConversationStore,
    NotFound,
    export_state,
)
from .notion_graph import BrainSync, NotionError
from .routing import APP_NOTE_MARKER
from .stt import Transcriber, TranscriptionError
from .tts import SpeechError, default_voice, is_known_voice, synthesize, voices_for

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class ChatRequest(BaseModel):
    text: str = Field(..., max_length=4000)
    # Optional model for this question: "", "opus", "sonnet" or "haiku".
    model: str | None = None
    # Saved conversation this question belongs to. None = ephemeral mode:
    # nothing is saved.
    conversation_id: int | None = None
    # What the user is looking at, in one short line ("page=brain;
    # note=Labo 7"), so the AI knows where it is acting.
    screen: str | None = Field(None, max_length=300)


class Message(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(..., max_length=20000)
    model: str | None = None


class NewConversation(BaseModel):
    title: str | None = Field(None, max_length=200)
    folder_id: int | None = None
    # Messages to start with, e.g. the exchanges of the ephemeral mode.
    messages: list[Message] = Field(default_factory=list, max_length=500)
    # True: keep the brain's current (ephemeral) context in this conversation.
    from_ephemeral: bool = False


class ConversationChanges(BaseModel):
    title: str | None = Field(None, max_length=200)
    # Send "folder_id": null to take the conversation out of its folder.
    folder_id: int | None = None


class FolderRequest(BaseModel):
    name: str = Field(..., max_length=200)


class ChatResponse(BaseModel):
    reply: str
    model: str | None = None
    # Tokens of this answer and of the whole conversation (see usage.py).
    usage: dict[str, int] | None = None
    session_usage: dict[str, int] | None = None
    # Model calls for this answer (one per tool round).
    steps: int | None = None
    # Commands for the interface, from the app tools the AI used (open the
    # Brain on a note, change the voice...), see app_control.py.
    ui: list[dict[str, Any]] = Field(default_factory=list)


class AppToolRequest(BaseModel):
    tool: str = Field(..., max_length=60)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ProviderRequest(BaseModel):
    # One of providers.PROVIDERS: claude-code, anthropic, ollama, openai.
    provider: str = Field(..., max_length=40)


class TranscribeResponse(BaseModel):
    text: str
    # True when a partial request was skipped because Whisper was busy.
    skipped: bool = False


class CallRequest(BaseModel):
    voice: str | None = Field(None, max_length=80)


class SpeakRequest(BaseModel):
    text: str = Field(..., max_length=5000)
    voice: str | None = None


def create_app(
    brain: Any | None = None,
    transcriber: Any | None = None,
    store: ConversationStore | None = None,
    notion: BrainSync | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Load the Whisper model at startup so the first local transcription
        # is not slow ("auto" may need it in browsers without speech recognition).
        if settings.stt in ("local", "auto"):
            app.state.transcriber.preload_in_background()
        # Claude Code starts now, not when you ask the first question.
        prewarm(app.state.brain)
        yield
        close = getattr(app.state.brain, "close", None)
        if close:
            close()

    app = FastAPI(title="R.U.B.A.I", version=__version__, lifespan=lifespan)
    app.state.brain = brain or create_brain()
    app.state.transcriber = transcriber or Transcriber()
    app.state.synthesize = synthesize
    app.state.store = store or ConversationStore(settings.home / "rubai.db")
    app.state.contexts = BrainContexts(app.state.store)
    app.state.notion = notion or BrainSync(
        settings.notion_token, settings.home / "notion_brain.json"
    )

    def switch_provider(provider_id: str) -> None:
        if getattr(app.state.brain, "provider", None) != provider_id:
            with app.state.contexts.lock:
                old = app.state.brain
                app.state.brain = providers.create_provider(provider_id)
                app.state.contexts.new_brain()
                if getattr(old, "close", None):
                    old.close()
            prewarm(app.state.brain)
        providers.save_provider(provider_id)

    app.state.control = app_control.AppControl(
        graph=lambda: app.state.notion.graph(),
        sync=lambda: app.state.notion.refresh(),
        voices=voices_for,
        models=lambda: brain_models(app.state.brain),
        providers=lambda: providers.provider_infos(app.state.brain),
        switch_provider=switch_provider,
        store=app.state.store,
    )
    app_control.current = app.state.control

    # Where the pc_* tools run: here, or on the PC linked with the PC agent.
    app.state.pc_link = pc_link.PCLink()
    pc_link.current = app.state.pc_link
    internal_token = pc_link.create_internal_token()

    @app.get("/api/health")
    def health() -> dict:
        brain = app.state.brain
        ready, hint = brain.status()
        return {
            "status": "ok",
            "version": __version__,
            "backend": brain.backend,
            "provider": getattr(brain, "provider", brain.backend),
            "providers": providers.provider_infos(brain),
            "model": brain.model_label,
            "models": brain_models(brain),
            "ready": ready,
            "setup_hint": hint,
            "language": settings.language,
            "stt": settings.stt,
            "whisper_model": app.state.transcriber.model_size,
            "whisper_ready": app.state.transcriber.ready,
            "livekit": livekit_call.enabled(),
            "voices": voices_for(),
            "default_voice": default_voice(),
            "skills": [s.name for s in skills.all_skills()],
            "pc_control": app.state.pc_link.status(),
            "spotify": {
                "configured": bool(spotify.client_id()),
                "connected": spotify.connected(),
            },
            "session_usage": answer_details()["session_usage"],
        }

    # Plain "def" (not async): FastAPI runs it in a worker thread,
    # so the call to Claude does not block the server.
    @app.post("/api/chat", response_model=ChatResponse)
    def chat(req: ChatRequest) -> ChatResponse:
        try:
            if req.model and not model_allowed(app.state.brain, req.model):
                raise BrainError(f"Unknown model {req.model!r}.")
            answer = ask(req)
        except BrainError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return ChatResponse(**answer)

    def ask(req: ChatRequest, on_event: Any = None) -> dict[str, Any]:
        """Ask the brain, which may act in the app with its tools.

        Returns the reply with its details (tokens, model, UI commands).
        """
        control: app_control.AppControl = app.state.control
        control.begin(req.conversation_id, req.screen or "")
        try:
            reply = ask_brain(req, on_event)
        finally:
            ui = control.finish()
        for cmd in ui:
            if cmd.get("do") == "deleted_chat":
                app.state.contexts.forget(cmd["id"])
        return {**answer_details(), "reply": reply, "ui": ui}

    def ask_brain(req: ChatRequest, on_event: Any = None) -> str:
        """Ask the brain in the right conversation, and save it if needed.

        The screen line is added for the brain only, not saved.
        """
        brain = app.state.brain
        contexts: BrainContexts = app.state.contexts
        store: ConversationStore = app.state.store
        key = req.conversation_id if req.conversation_id is not None else EPHEMERAL
        text = req.text
        if req.screen:
            text += f"{APP_NOTE_MARKER}screen] {req.screen.strip()}"
        with contexts.lock:
            try:
                contexts.switch(brain, key)
            except NotFound as e:
                raise BrainError(str(e)) from e
            kwargs = {"on_event": on_event} if on_event else {}
            reply = brain.ask(text, model=req.model or None, **kwargs)
            # (The AI may just have deleted this conversation, as asked.)
            if key != EPHEMERAL and any(c["id"] == key for c in store.conversations()):
                store.add_message(key, "user", req.text.strip())
                store.add_message(
                    key, "assistant", reply, getattr(brain, "last_model", None)
                )
                store.save_brain_state(key, export_state(brain))
            return reply

    def answer_details() -> dict[str, Any]:
        brain = app.state.brain
        details: dict[str, Any] = {"model": getattr(brain, "last_model", None)}
        for name in ("usage", "session_usage"):
            counts = getattr(brain, "last_usage" if name == "usage" else name, None)
            details[name] = counts.to_dict() if counts is not None else None
        details["steps"] = getattr(brain, "last_steps", None)
        return details

    @app.post("/api/chat/stream")
    async def chat_stream(req: ChatRequest) -> StreamingResponse:
        """Like /api/chat, but streams events while Claude answers.

        Each event is a JSON line "data: {...}": {"type": "usage", "usage": ...}
        several times, then {"type": "done", "reply": ...} or
        {"type": "error", "detail": ...}.
        """
        if req.model and not model_allowed(app.state.brain, req.model):
            raise HTTPException(status_code=400, detail=f"Unknown model {req.model!r}.")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        def emit(event: dict[str, Any] | None) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def work() -> None:
            try:
                emit({"type": "done", **ask(req, on_event=emit)})
            except BrainError as e:
                emit({"type": "error", "detail": str(e)})
            except Exception:  # noqa: BLE001 - always end the stream cleanly
                log.exception("Unexpected error while answering")
                emit(
                    {"type": "error", "detail": "Unexpected error, see the server log."}
                )
            finally:
                emit(None)

        loop.run_in_executor(None, work)

        async def events():
            while (event := await queue.get()) is not None:
                yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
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

    @app.post("/api/livekit/token")
    def livekit_token(req: CallRequest) -> dict:
        """Join a voice call with R.U.B.A.I over LiveKit (docs/LIVEKIT.md)."""
        voice = req.voice or default_voice()
        if not is_known_voice(voice):
            raise HTTPException(status_code=400, detail=f"Unknown voice {voice!r}.")
        try:
            return livekit_call.new_call(voice)
        except livekit_call.CallUnavailable as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

    @app.post("/api/reset")
    def reset() -> dict:
        """Forget the off-the-record conversation (saved ones are kept)."""
        app.state.contexts.clear_ephemeral(app.state.brain)
        return {"status": "ok"}

    # ------------------------------------------------ saved conversations
    def not_found(e: NotFound) -> HTTPException:
        return HTTPException(status_code=404, detail=str(e))

    @app.get("/api/conversations")
    def list_conversations() -> dict:
        store: ConversationStore = app.state.store
        return {"folders": store.folders(), "conversations": store.conversations()}

    @app.post("/api/conversations")
    def create_conversation(req: NewConversation) -> dict:
        store: ConversationStore = app.state.store
        try:
            conversation = store.create_conversation(
                req.title, req.folder_id, [m.model_dump() for m in req.messages]
            )
        except NotFound as e:
            raise not_found(e) from e
        if req.from_ephemeral:
            app.state.contexts.adopt(app.state.brain, conversation["id"])
        return conversation

    @app.get("/api/conversations/{conversation_id}")
    def get_conversation(conversation_id: int) -> dict:
        try:
            return app.state.store.conversation(conversation_id)
        except NotFound as e:
            raise not_found(e) from e

    @app.patch("/api/conversations/{conversation_id}")
    def update_conversation(conversation_id: int, req: ConversationChanges) -> dict:
        changes = req.model_dump(include=req.model_fields_set)
        if changes.get("title") is None:
            changes.pop("title", None)
        try:
            return app.state.store.update_conversation(conversation_id, changes)
        except NotFound as e:
            raise not_found(e) from e

    @app.delete("/api/conversations/{conversation_id}")
    def delete_conversation(conversation_id: int) -> dict:
        try:
            app.state.store.delete_conversation(conversation_id)
        except NotFound as e:
            raise not_found(e) from e
        app.state.contexts.forget(conversation_id)
        return {"status": "ok"}

    @app.post("/api/folders")
    def create_folder(req: FolderRequest) -> dict:
        return app.state.store.create_folder(req.name)

    @app.patch("/api/folders/{folder_id}")
    def rename_folder(folder_id: int, req: FolderRequest) -> dict:
        try:
            return app.state.store.rename_folder(folder_id, req.name)
        except NotFound as e:
            raise not_found(e) from e

    @app.delete("/api/folders/{folder_id}")
    def delete_folder(folder_id: int) -> dict:
        try:
            app.state.store.delete_folder(folder_id)
        except NotFound as e:
            raise not_found(e) from e
        return {"status": "ok"}

    @app.post("/api/provider")
    def set_provider(req: ProviderRequest) -> dict:
        """Switch the brain. The new one starts a fresh conversation."""
        if req.provider not in providers.PROVIDERS:
            raise HTTPException(
                status_code=400, detail=f"Unknown provider {req.provider!r}."
            )
        switch_provider(req.provider)
        return health()

    @app.post("/api/app-tool")
    def app_tool(req: AppToolRequest) -> dict:
        """Run one app tool for Claude Code's MCP process (see skills/app.py)."""
        return {"text": app.state.control.call(req.tool, req.arguments)}

    # ------------------------------------------------------------ PC control
    @app.post("/api/pc-tool")
    def pc_tool(
        req: AppToolRequest,
        request: Request,
        x_rubai_internal: str = Header(default=""),
    ) -> dict:
        """Run one pc_* tool for Claude Code's MCP process (same machine only)."""
        client = request.client.host if request.client else ""
        if not pc_link.is_loopback(client) or not pc_link.token_matches(
            x_rubai_internal, internal_token
        ):
            raise HTTPException(403, "Only R.U.B.A.I itself can use this.")
        if not req.tool.startswith("pc_"):
            raise HTTPException(400, "Not a PC tool.")
        return {"text": app.state.pc_link.run(req.tool, req.arguments)}

    @app.websocket("/api/pc-link")
    async def pc_link_socket(websocket: WebSocket) -> None:
        """The PC agent of your laptop connects here (docs/PC_CONTROL.md)."""
        await app.state.pc_link.serve(websocket)

    @app.get("/api/pc-link")
    def pc_link_status() -> dict:
        return app.state.pc_link.status()

    # ------------------------------------------- Spotify sign-in (PC control)
    @app.get("/api/spotify/login")
    def spotify_login() -> RedirectResponse:
        """Open this page once to let R.U.B.A.I start music (docs/PC_CONTROL.md)."""
        try:
            return RedirectResponse(spotify.login_url())
        except spotify.SpotifyError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/spotify/callback")
    def spotify_callback(
        code: str = "", state: str = "", error: str = ""
    ) -> HTMLResponse:
        if error or not code:
            message = f"Spotify sign-in cancelled ({error or 'no code'})."
        else:
            try:
                spotify.finish_login(code, state)
                message = "Spotify is connected. You can close this tab."
            except spotify.SpotifyError as e:
                message = str(e)
        return HTMLResponse(
            "<!DOCTYPE html><meta charset='utf-8'><title>R.U.B.A.I</title>"
            "<body style='background:#050b1a;color:#cfe8ff;font:18px system-ui;"
            "display:grid;place-items:center;height:100vh;margin:0'>"
            f"<p>{html.escape(message)}</p>"
        )

    @app.post("/api/spotify/logout")
    def spotify_logout() -> dict:
        spotify.sign_out()
        return {"connected": False}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    # ---------------------------------------------------- Brain (Notion map)
    @app.get("/brain")
    def brain_page() -> FileResponse:
        return FileResponse(WEB_DIR / "brain.html")

    @app.get("/api/brain")
    def brain_graph() -> dict:
        notion: BrainSync = app.state.notion
        return {"status": notion.status(), "graph": notion.graph()}

    @app.get("/api/brain/status")
    def brain_status() -> dict:
        return app.state.notion.status()

    @app.post("/api/brain/refresh")
    def brain_refresh() -> dict:
        try:
            return app.state.notion.refresh()
        except NotionError as e:
            raise HTTPException(400, str(e)) from e

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


def prewarm(brain: Any) -> None:
    """Let the brain get ready for the next question in the background."""
    start = getattr(brain, "prewarm", None)
    if start:
        threading.Thread(target=start, daemon=True).start()


def brain_models(brain: Any) -> list[dict[str, str]]:
    """Models the user can pick for this brain ("" = its default)."""
    if hasattr(brain, "models"):
        return brain.models()
    return model_list(MODEL_CHOICES)


def model_allowed(brain: Any, model: str) -> bool:
    if hasattr(brain, "accepts_model"):
        return brain.accepts_model(model)
    return model in {m["id"] for m in brain_models(brain)}


app = create_app()
