"""Settings read from environment variables (or the .env file)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # "subscription" (default): use Claude Code signed in with your Claude plan.
    # "api": use the Claude API with ANTHROPIC_API_KEY (billed per request).
    backend: str = os.getenv("RUBAI_BACKEND", "subscription").strip().lower()
    # Optional model override. Empty = Claude Code's default model
    # (subscription) or claude-opus-5-5 (api).
    model: str | None = os.getenv("RUBAI_MODEL") or None
    # Speech-to-text: "local" (default) = Whisper on this computer, works in
    # every browser; "browser" = the browser's Web Speech API (Chrome/Edge).
    stt: str = os.getenv("RUBAI_STT", "local").strip().lower()
    # Whisper model size for local speech-to-text: tiny, base, small, medium,
    # large-v3, turbo... Bigger = more accurate but slower.
    whisper_model: str = os.getenv("RUBAI_WHISPER_MODEL", "small")
    # Language used for speech recognition and the spoken voice (BCP 47 tag).
    language: str = os.getenv("RUBAI_LANGUAGE", "fr-FR")
    host: str = os.getenv("RUBAI_HOST", "127.0.0.1")
    port: int = int(os.getenv("RUBAI_PORT", "8000"))

    @property
    def api_key_present(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY"))


settings = Settings()
