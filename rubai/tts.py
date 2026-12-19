"""Natural text-to-speech with Microsoft neural voices (edge-tts).

The browser's built-in voices depend on the browser and the system: Edge and
Chrome have good ones, Brave and Firefox only have robotic system voices. To
get the same quality everywhere, R.U.B.A.I can generate speech on the server
with the neural voices used by Microsoft Edge's "Read aloud" feature, through
the open source edge-tts package.

- Free, no account, male and female voices in many languages.
- Needs an Internet connection: the text of each answer is sent to Microsoft's
  speech service. It is an unofficial use of that service, so it could stop
  working; the app then falls back to the browser's voices.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from typing import Any

from .config import settings

# Voices with their own reading style: (base voice, rate, pitch).
JARVIS_FR = "rubai-jarvis-fr"
JARVIS_EN = "rubai-jarvis-en"
ELOISE = "fr-FR-EloiseNeural"
STYLES: dict[str, tuple[str, str, str]] = {
    # Eloise: the default voice, picked by Ruben for sounding human and
    # conversational (as he heard it in the app, a little faster). Microsoft
    # no longer lists her: the same voice is now called Yvette.
    ELOISE: ("fr-FR-YvetteNeural", "+5%", "+0Hz"),
    # "Jarvis style": a calm, low male voice made from a stock neural voice
    # with a lower pitch. NOT a copy of any actor's voice (cloning a real
    # person's voice is not something we do).
    JARVIS_FR: ("fr-FR-YvesNeural", "+0%", "-6Hz"),
    JARVIS_EN: ("en-GB-RyanNeural", "+0%", "-6Hz"),
    # Older names of voices Microsoft now calls Yves or Yvette (same sound),
    # kept so a voice saved in the settings still works.
    "fr-FR-HenriNeural": ("fr-FR-YvesNeural", "+5%", "+0Hz"),
    "fr-FR-RemyMultilingualNeural": ("fr-FR-YvesNeural", "+5%", "+0Hz"),
    "fr-FR-DeniseNeural": ("fr-FR-YvetteNeural", "+5%", "+0Hz"),
    "fr-FR-VivienneMultilingualNeural": ("fr-FR-YvetteNeural", "+5%", "+0Hz"),
}

# Plain voices are read a little faster than their natural pace.
DEFAULT_RATE = "+5%"
DEFAULT_PITCH = "+0Hz"

# A few of the best voices per language: (voice id, display name, gender).
# The first one is the default.
VOICES: dict[str, list[tuple[str, str, str]]] = {
    "fr": [
        (ELOISE, "Eloise", "female"),
        ("fr-CA-SylvieNeural", "Sylvie (Canada)", "female"),
        ("fr-BE-CharlineNeural", "Charline (Belgium)", "female"),
        ("fr-FR-YvesNeural", "Yves", "male"),
        (JARVIS_FR, "Yves, lower (Jarvis style)", "male"),
        ("fr-CA-AntoineNeural", "Antoine (Canada)", "male"),
        ("fr-BE-GerardNeural", "Gérard (Belgium)", "male"),
        ("fr-CH-FabriceNeural", "Fabrice (Switzerland)", "male"),
    ],
    "en": [
        ("en-US-AvaMultilingualNeural", "Ava", "female"),
        (JARVIS_EN, "R.U.B.A.I (Jarvis style)", "male"),
        ("en-US-AndrewMultilingualNeural", "Andrew", "male"),
        ("en-GB-SoniaNeural", "Sonia (UK)", "female"),
        ("en-GB-RyanNeural", "Ryan (UK)", "male"),
    ],
    "es": [
        ("es-ES-ElviraNeural", "Elvira", "female"),
        ("es-ES-AlvaroNeural", "Álvaro", "male"),
    ],
    "de": [
        ("de-DE-KatjaNeural", "Katja", "female"),
        ("de-DE-ConradNeural", "Conrad", "male"),
    ],
}

# Longest text sent in one request (answers are short; this is a safeguard).
MAX_TEXT_CHARS = 5000


class SpeechError(Exception):
    """Speech could not be generated (no Internet, service down...)."""


def voices_for(language: str | None = None) -> list[dict[str, str]]:
    code = (language or settings.language).split("-")[0].lower()
    voices = VOICES.get(code) or VOICES["en"]
    return [{"id": v, "name": n, "gender": g} for v, n, g in voices]


def default_voice(language: str | None = None) -> str:
    return settings.tts_voice or voices_for(language)[0]["id"]


def is_known_voice(voice: str) -> bool:
    return voice in STYLES or any(
        voice == v for group in VOICES.values() for v, _, _ in group
    )


# The voice service usually sends the first audio in ~0.7 s, but sometimes
# takes 2-3 s. If nothing came after this long, a second identical request
# is sent and whichever answers first is played.
HEDGE_SECONDS = 0.9


# Names the voices would spell letter by letter ("R point U point...").
# "Rubaï" is read like "Dubaï".
SPOKEN_NAMES = [
    (re.compile(r"\bR\.?U\.?B\.?A\.?[IÏ]\b", re.IGNORECASE), "Rubaï"),
    (re.compile(r"\bJ\.?A\.?R\.?V\.?I\.?S\b", re.IGNORECASE), "Jarvis"),
]


def speakable(text: str) -> str:
    """`text` with names written so that a voice says them as words."""
    for pattern, name in SPOKEN_NAMES:
        text = pattern.sub(name, text)
    return text


async def stream_speech(
    text: str,
    voice: str,
    communicate: Any = None,
    hedge_after: float | None = HEDGE_SECONDS,
) -> AsyncIterator[bytes]:
    """MP3 audio of `text` spoken by `voice`, piece by piece as it is made.

    The browser can start playing the first piece while the rest of the
    sentence is still being generated.
    """
    text = speakable(text.strip()[:MAX_TEXT_CHARS])
    if not text:
        raise SpeechError("Nothing to say.")
    racers: dict[asyncio.Task, AsyncIterator[bytes]] = {}

    def start() -> None:
        pieces = _stream_once(text, voice, communicate)
        racers[asyncio.ensure_future(anext(pieces))] = pieces

    start()
    pending = set(racers)
    if hedge_after is not None:
        done, _ = await asyncio.wait(pending, timeout=hedge_after)
        if not done:
            start()  # slow start: ask a second time, keep the fastest
        pending = set(racers)
    winner = None
    error: BaseException | None = None
    while pending and winner is None:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task.exception() is None and winner is None:
                winner = task
            elif task.exception() is not None:
                error = task.exception()
    for task in racers:
        if task is not winner:
            task.cancel()
            asyncio.ensure_future(_close(racers[task]))
    if winner is None:
        if isinstance(error, SpeechError):
            raise error
        raise SpeechError("Neural voice returned no audio.")
    yield winner.result()
    async for piece in racers[winner]:
        yield piece


async def _close(pieces: Any) -> None:
    try:
        await pieces.aclose()
    except Exception:  # noqa: BLE001 - a request we gave up on
        pass


async def _stream_once(
    text: str, voice: str, communicate: Any = None
) -> AsyncIterator[bytes]:
    """One request to the voice service."""
    base, rate, pitch = STYLES.get(voice, (voice, DEFAULT_RATE, DEFAULT_PITCH))
    if communicate is None:
        import edge_tts

        communicate = edge_tts.Communicate
    sent = False
    try:
        async for chunk in communicate(text, base, rate=rate, pitch=pitch).stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                sent = True
                yield chunk["data"]
    except Exception as e:  # noqa: BLE001 - network or service errors
        raise SpeechError(f"Neural voice unavailable ({e}).") from e
    if not sent:
        raise SpeechError("Neural voice returned no audio.")


async def synthesize(text: str, voice: str, communicate: Any = None) -> bytes:
    """Return MP3 audio of `text` spoken by `voice`."""
    audio = bytearray()
    async for piece in stream_speech(text, voice, communicate):
        audio.extend(piece)
    return bytes(audio)
