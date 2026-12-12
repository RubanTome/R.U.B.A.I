"""Settings read from environment variables (or the .env file)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    model: str = os.getenv("RUBAI_MODEL", "claude-opus-5-5")
    # Language used for speech recognition and the spoken voice (BCP 47 tag).
    language: str = os.getenv("RUBAI_LANGUAGE", "fr-FR")
    host: str = os.getenv("RUBAI_HOST", "127.0.0.1")
    port: int = int(os.getenv("RUBAI_PORT", "8000"))

    @property
    def api_key_present(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY"))


settings = Settings()
