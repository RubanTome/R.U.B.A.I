"""Talk to R.U.B.A.I from anywhere, over LiveKit (optional "call" mode).

When R.U.B.A.I runs on a server, your voice has to travel over the Internet.
LiveKit is an open source real-time audio server (WebRTC, the technology of
video calls): it carries your voice to the server and the answer back with
very little delay, adapts to a weak connection, removes echo and noise, and
notices when you start or stop talking.

This module is the LiveKit "agent" that joins your call. It only glues
LiveKit to the R.U.B.A.I server you already have, through its HTTP API:

    your mic ─► LiveKit ─► agent ─► /api/transcribe   (Whisper, on the server)
                                  ─► /api/chat/stream (the same brain, streamed)
                                  ─► /api/speak       (the same voices)
    speaker ◄── LiveKit ◄── agent ◄┘  sentence by sentence

Same brain, same conversation, same tokens as the Voice page. Voice
activity detection (Silero, a small local model) decides when you finished
your sentence, and you can interrupt R.U.B.A.I by talking over it.

Run it next to the R.U.B.A.I server and a LiveKit server (see
docs/LIVEKIT.md):

    python -m rubai.voice_agent start      (or "dev" while developing)
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from typing import Any

import httpx
from livekit import rtc
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    Agent,
    AgentServer,
    AgentSession,
    APIConnectionError,
    APIConnectOptions,
    JobContext,
    JobProcess,
    NotGivenOr,
    cli,
    llm,
    stt,
    tts,
)
from livekit.agents.language import LanguageCode

# Imported here, on the main thread: LiveKit refuses to register a plugin from
# another thread, and on Windows the agent loads its jobs in threads.
from livekit.plugins import silero

from .config import settings
from .voice_agent_names import VOICE_ATTRIBUTE

log = logging.getLogger(__name__)

# Edge neural voices are 24 kHz mono MP3.
SAMPLE_RATE = 24000
# Waiting for the brain: as long as R.U.B.A.I itself waits for Claude.
CHAT_TIMEOUT = 200.0


def rubai_url() -> str:
    """Where the R.U.B.A.I server is, seen from the agent."""
    return os.getenv("RUBAI_URL", f"http://127.0.0.1:{settings.port}").rstrip("/")


def last_user_text(chat_ctx: llm.ChatContext) -> str:
    """The sentence the user just said (the brain keeps its own history)."""
    for item in reversed(chat_ctx.items):
        if getattr(item, "type", None) == "message" and item.role == "user":
            return (item.text_content or "").strip()
    return ""


# ------------------------------------------------------------------ STT
class RubaiSTT(stt.STT):
    """Speech to text with R.U.B.A.I's own Whisper (POST /api/transcribe).

    Not streamed: LiveKit cuts your speech with voice activity detection and
    sends each sentence when you stop talking.
    """

    def __init__(self, client: httpx.AsyncClient, language: str | None = None):
        super().__init__(
            capabilities=stt.STTCapabilities(streaming=False, interim_results=False)
        )
        self._client = client
        self._language = (language or settings.language).split("-")[0]

    @property
    def model(self) -> str:
        return "whisper"

    @property
    def provider(self) -> str:
        return "rubai"

    async def _recognize_impl(
        self,
        buffer: Any,
        *,
        language: NotGivenOr[str] = "",
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ) -> stt.SpeechEvent:
        wav = rtc.combine_audio_frames(buffer).to_wav_bytes()
        try:
            res = await self._client.post(
                "/api/transcribe",
                files={"audio": ("speech.wav", wav, "audio/wav")},
                timeout=conn_options.timeout + 60,
            )
            res.raise_for_status()
            text = (res.json().get("text") or "").strip()
        except httpx.HTTPError as e:
            raise APIConnectionError(f"R.U.B.A.I transcription failed: {e}") from e
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            request_id=uuid.uuid4().hex,
            alternatives=[
                stt.SpeechData(language=LanguageCode(self._language), text=text)
            ],
        )


# ------------------------------------------------------------------ LLM
class RubaiLLM(llm.LLM):
    """The R.U.B.A.I brain (POST /api/chat/stream), its words as they come."""

    def __init__(self, client: httpx.AsyncClient):
        super().__init__()
        self._client = client

    @property
    def model(self) -> str:
        return "rubai"

    @property
    def provider(self) -> str:
        return "rubai"

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[Any] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        **_: Any,
    ) -> RubaiLLMStream:
        return RubaiLLMStream(
            self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options
        )


class RubaiLLMStream(llm.LLMStream):
    async def _run(self) -> None:
        text = last_user_text(self.chat_ctx)
        if not text:
            return
        request_id = uuid.uuid4().hex
        said = False

        def send(words: str) -> None:
            self._event_ch.send_nowait(
                llm.ChatChunk(
                    id=request_id,
                    delta=llm.ChoiceDelta(role="assistant", content=words),
                )
            )

        body = {"text": text, "screen": "call (voice only, no screen)"}
        client: httpx.AsyncClient = self._llm._client  # type: ignore[attr-defined]
        try:
            async with client.stream(
                "POST", "/api/chat/stream", json=body, timeout=CHAT_TIMEOUT
            ) as res:
                if res.status_code != 200:
                    detail = (await res.aread()).decode(errors="replace")[:300]
                    send(error_sentence(detail))
                    return
                async for event in read_events(res):
                    kind = event.get("type")
                    if kind == "text":
                        said = True
                        send(event.get("text") or "")
                    elif kind == "done" and not said:
                        # A brain that doesn't stream: the whole answer.
                        send(event.get("reply") or "")
                    elif kind == "error":
                        send(error_sentence(event.get("detail")))
        except httpx.HTTPError as e:
            raise APIConnectionError(f"R.U.B.A.I is unreachable: {e}") from e


def error_sentence(detail: Any) -> str:
    detail = str(detail or "").strip()
    if settings.language.startswith("fr"):
        return f"Désolé, j'ai un problème. {detail}"
    return f"Sorry, something went wrong. {detail}"


async def read_events(res: httpx.Response):
    """The "data: {...}" server-sent events of /api/chat/stream."""
    buffer = ""
    async for chunk in res.aiter_text():
        buffer += chunk
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            if block.startswith("data: "):
                try:
                    yield json.loads(block[6:])
                except json.JSONDecodeError:
                    continue


# ------------------------------------------------------------------ TTS
class RubaiTTS(tts.TTS):
    """R.U.B.A.I's voices (POST /api/speak), one sentence at a time.

    LiveKit cuts the streamed answer into sentences and asks for each one,
    so the first sentence is heard while the brain writes the next ones.
    """

    def __init__(self, client: httpx.AsyncClient, voice: str | None = None):
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=SAMPLE_RATE,
            num_channels=1,
        )
        self._client = client
        self.voice = voice

    @property
    def model(self) -> str:
        return "edge-tts"

    @property
    def provider(self) -> str:
        return "rubai"

    def synthesize(
        self,
        text: str,
        *,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ) -> RubaiSpeech:
        return RubaiSpeech(tts=self, input_text=text, conn_options=conn_options)


class RubaiSpeech(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        engine: RubaiTTS = self._tts  # type: ignore[assignment]
        try:
            res = await engine._client.post(
                "/api/speak",
                json={"text": self.input_text, "voice": engine.voice},
                timeout=self._conn_options.timeout + 30,
            )
            res.raise_for_status()
        except httpx.HTTPError as e:
            raise APIConnectionError(f"R.U.B.A.I voice failed: {e}") from e
        output_emitter.initialize(
            request_id=uuid.uuid4().hex,
            sample_rate=SAMPLE_RATE,
            num_channels=1,
            mime_type="audio/mpeg",
        )
        output_emitter.push(res.content)
        output_emitter.flush()


# ---------------------------------------------------------------- agent
def make_session(client: httpx.AsyncClient, vad: Any, voice: str | None) -> Any:
    """The voice pipeline: VAD → Whisper → brain → voice, with barge-in."""
    return AgentSession(
        stt=RubaiSTT(client),
        llm=RubaiLLM(client),
        tts=RubaiTTS(client, voice),
        vad=vad,
        turn_handling={
            # The end of your sentence: a short silence (local VAD, no
            # cloud model).
            "turn_detection": "vad",
            "endpointing": {"min_delay": 0.4},
            # Talking over R.U.B.A.I stops it.
            "interruption": {"enabled": True, "mode": "vad"},
            # Never ask the brain before you finished: it would cost tokens.
            "preemptive_generation": {"enabled": False},
        },
    )


def load_vad(proc: JobProcess) -> None:
    """Loaded once per worker process, before any call."""
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=load_vad)


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    await ctx.connect()
    participant = await ctx.wait_for_participant()
    voice = participant.attributes.get(VOICE_ATTRIBUTE) or None
    client = httpx.AsyncClient(base_url=rubai_url())
    ctx.add_shutdown_callback(client.aclose)
    session = make_session(client, ctx.proc.userdata["vad"], voice)
    # The brain has its own instructions; this agent only relays.
    await session.start(room=ctx.room, agent=Agent(instructions=""))


def main() -> None:
    cli.run_app(server)


if __name__ == "__main__":
    main()
