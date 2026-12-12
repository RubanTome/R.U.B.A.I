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

from typing import Any

from .config import settings

# A few of the best voices per language: (voice id, display name, gender).
VOICES: dict[str, list[tuple[str, str, str]]] = {
    "fr": [
        ("fr-FR-DeniseNeural", "Denise", "female"),
        ("fr-FR-HenriNeural", "Henri", "male"),
        ("fr-FR-VivienneMultilingualNeural", "Vivienne", "female"),
        ("fr-FR-RemyMultilingualNeural", "Rémy", "male"),
        ("fr-FR-EloiseNeural", "Eloise", "female"),
        ("fr-CA-SylvieNeural", "Sylvie (Canada)", "female"),
        ("fr-CA-AntoineNeural", "Antoine (Canada)", "male"),
        ("fr-BE-CharlineNeural", "Charline (Belgium)", "female"),
        ("fr-CH-FabriceNeural", "Fabrice (Switzerland)", "male"),
    ],
    "en": [
        ("en-US-AvaMultilingualNeural", "Ava", "female"),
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
    return any(voice == v for group in VOICES.values() for v, _, _ in group)


async def synthesize(text: str, voice: str, communicate: Any = None) -> bytes:
    """Return MP3 audio of `text` spoken by `voice`."""
    text = text.strip()[:MAX_TEXT_CHARS]
    if not text:
        raise SpeechError("Nothing to say.")
    if communicate is None:
        import edge_tts

        communicate = edge_tts.Communicate
    audio = bytearray()
    try:
        async for chunk in communicate(text, voice, rate="+5%").stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk["data"])
    except Exception as e:  # noqa: BLE001 - network or service errors
        raise SpeechError(f"Neural voice unavailable ({e}).") from e
    if not audio:
        raise SpeechError("Neural voice returned no audio.")
    return bytes(audio)
