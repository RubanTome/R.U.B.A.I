"""Settings read from environment variables (or the .env file)."""

import os
from dataclasses import dataclass
from pathlib import Path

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
    # Default speech-to-text mode (can be changed in the app):
    #   "auto" (default) = the browser's speech recognition when it works
    #                      (Chrome/Edge), local Whisper otherwise (Brave, Firefox...)
    #   "browser"        = always the browser's Web Speech API
    #   "local"          = always Whisper on this computer
    stt: str = os.getenv("RUBAI_STT", "auto").strip().lower()
    # Whisper model: tiny, base, small, medium, large-v3, turbo...
    # Empty = "turbo" with an NVIDIA GPU, "small" on a CPU.
    whisper_model: str = os.getenv("RUBAI_WHISPER_MODEL", "").strip()
    # Whisper beam size: 1 = fastest, 5 = a bit more accurate.
    # Empty = 5 with an NVIDIA GPU, 1 on a CPU (about twice as fast).
    whisper_beam_size: str = os.getenv("RUBAI_WHISPER_BEAM_SIZE", "").strip()
    # Optional hint sentence for Whisper (names and words you use often).
    whisper_prompt: str = os.getenv("RUBAI_WHISPER_PROMPT", "").strip()
    # Default voice that reads answers: a neural voice id such as
    # fr-FR-DeniseNeural or fr-FR-HenriNeural. Empty = first voice of the
    # language. The voice can also be picked in the app.
    tts_voice: str = os.getenv("RUBAI_TTS_VOICE", "").strip()
    # Language used for speech recognition and the spoken voice (BCP 47 tag).
    language: str = os.getenv("RUBAI_LANGUAGE", "fr-FR")
    # After this many minutes without a question, the next one starts a new
    # conversation: a long history is re-read by Claude at every answer.
    # 0 = never.
    session_idle_minutes: float = float(
        os.getenv("RUBAI_SESSION_IDLE_MINUTES", "30") or 0
    )
    # Let Claude think before answering (subscription mode). Off by default:
    # short spoken answers rarely need it, and thinking costs output tokens.
    thinking: bool = os.getenv("RUBAI_THINKING", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    # Connector tools hidden from Claude (subscription mode), as comma-separated
    # Claude Code tool patterns. Empty = R.U.B.A.I's default list of tools a
    # voice assistant never needs; "none" = hide nothing.
    hidden_tools: str = os.getenv("RUBAI_HIDDEN_TOOLS", "").strip()
    # Connectors of your Claude account (or MCP servers) R.U.B.A.I turns off,
    # comma-separated, as named by `claude mcp list` without "claude.ai ".
    # Empty = "Claude Docs" (its instructions and tools cost ~1,500 tokens at
    # every step); "none" = keep them all.
    disabled_connectors: str = os.getenv("RUBAI_DISABLED_CONNECTORS", "").strip()
    # Only load the connectors a question talks about (simple keywords, see
    # rubai/routing.py). false = load every connector for every question.
    routing: bool = os.getenv("RUBAI_ROUTING", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    # When the conversation reaches this many tokens of context, the next
    # question starts a new conversation: every step re-reads the whole
    # history. 0 = never.
    session_max_tokens: int = int(os.getenv("RUBAI_SESSION_MAX_TOKENS", "25000") or 0)
    # Folder where R.U.B.A.I keeps its data (saved conversations: rubai.db).
    data_dir: Path = Path(
        os.getenv("RUBAI_DATA_DIR", "").strip() or Path.home() / ".rubai"
    ).expanduser()
    host: str = os.getenv("RUBAI_HOST", "127.0.0.1")
    port: int = int(os.getenv("RUBAI_PORT", "8000"))

    @property
    def api_key_present(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY"))


settings = Settings()
