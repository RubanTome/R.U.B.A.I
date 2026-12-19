"""Settings read from environment variables (or the .env file)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # Older name of RUBAI_PROVIDER: "subscription" = claude-code, "api" = anthropic.
    backend: str = os.getenv("RUBAI_BACKEND", "subscription").strip().lower()
    # The brain used when the app starts (it can be changed in the app):
    #   claude-code (default) = Claude Code signed in with your Claude plan
    #   anthropic             = the Claude API, billed per request
    #   ollama                = a model running on this computer with Ollama
    #   openai                = any OpenAI-compatible server (OpenRouter, LM Studio...)
    # Empty = deduced from RUBAI_BACKEND.
    provider: str = os.getenv("RUBAI_PROVIDER", "").strip().lower()
    # Optional model override. Empty = Claude Code's default model
    # (claude-code) or claude-opus-5-5 (anthropic).
    model: str | None = os.getenv("RUBAI_MODEL") or None
    # Ollama: address of its OpenAI-compatible API, and the model to use
    # (empty = the first model installed, see `ollama list`).
    ollama_url: str = os.getenv("RUBAI_OLLAMA_URL", "http://127.0.0.1:11434/v1").strip()
    ollama_model: str = os.getenv("RUBAI_OLLAMA_MODEL", "").strip()
    # Context window given to Ollama models, in tokens (empty = 8192, or the
    # value picked in the Agent page). Plugins' tools need room.
    ollama_num_ctx: int = int(os.getenv("RUBAI_OLLAMA_NUM_CTX", "0") or 0)
    # Any OpenAI-compatible server: OpenRouter (https://openrouter.ai/api/v1),
    # LM Studio (http://localhost:1234/v1), vLLM, llama.cpp, OpenAI...
    openai_url: str = os.getenv("RUBAI_OPENAI_URL", "").strip()
    openai_model: str = os.getenv("RUBAI_OPENAI_MODEL", "").strip()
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
    # fr-FR-EloiseNeural or rubai-jarvis-fr. Empty = first voice of the
    # language (Eloise in French). It can also be picked in the app.
    tts_voice: str = os.getenv("RUBAI_TTS_VOICE", "").strip()
    # Language used for speech recognition and the spoken voice (BCP 47 tag).
    language: str = os.getenv("RUBAI_LANGUAGE", "fr-FR")
    # Keep Claude Code running between questions (no start-up time before
    # each answer, see warm_claude.py). 0 = start it for every question.
    warm_claude: bool = os.getenv("RUBAI_WARM_CLAUDE", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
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
    # After an action that needs no answer back (open a site, play music...),
    # the answer ends with the sentence written before the tool call: no
    # second model call (see turn_end.py). false = always one more call.
    end_after_action: bool = os.getenv(
        "RUBAI_END_AFTER_ACTION", "true"
    ).strip().lower() not in {"0", "false", "no", "off"}
    # Calendar questions load the Notion calendar tools at once, without the
    # ToolSearch step: one round trip less. false = always use ToolSearch.
    calendar_fast: bool = os.getenv(
        "RUBAI_CALENDAR_FAST", "true"
    ).strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    # Connectors kept ready in a second Claude Code process (warm mode), so
    # the first question that needs one doesn't wait for a restart.
    # Comma-separated; "none" = no second process.
    prewarm_connectors: str = os.getenv("RUBAI_PREWARM_CONNECTORS", "Notion").strip()
    # When the conversation reaches this many tokens of context, the next
    # question starts a new conversation: every step re-reads the whole
    # history. 0 = never.
    session_max_tokens: int = int(os.getenv("RUBAI_SESSION_MAX_TOKENS", "25000") or 0)
    # Where the AI controls a computer (open apps and sites, play music, media
    # keys, find and read files; typing, closing apps and commands wait for
    # your "yes"). See docs/PC_CONTROL.md.
    #   auto (default) = the PC linked with the PC agent, else this computer
    #   local          = this computer
    #   remote         = only the linked PC (R.U.B.A.I runs on a server)
    #   off            = no pc_* tools at all
    pc_control_mode: str = os.getenv("RUBAI_PC_CONTROL", "auto").strip().lower()
    host: str = os.getenv("RUBAI_HOST", "127.0.0.1")
    port: int = int(os.getenv("RUBAI_PORT", "8000"))

    @property
    def pc_control(self) -> bool:
        return self.pc_control_mode not in {"off", "false", "no", "0"}

    @property
    def api_key_present(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY"))

    @property
    def openai_key(self) -> str:
        # Read when needed (not at import), so a key is never kept in a log.
        return (
            os.getenv("RUBAI_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
        ).strip()

    @property
    def notion_token(self) -> str:
        # Secret of a Notion internal integration, for the Brain view
        # (see docs/BRAIN.md). Read when needed, never logged.
        return (
            os.getenv("RUBAI_NOTION_TOKEN") or os.getenv("NOTION_TOKEN") or ""
        ).strip()

    # LiveKit "call" mode (optional, see docs/LIVEKIT.md). The standard
    # LiveKit variables, shared with the voice agent (rubai/voice_agent.py).
    @property
    def livekit_url(self) -> str:
        return os.getenv("LIVEKIT_URL", "").strip()

    @property
    def livekit_public_url(self) -> str:
        """The LiveKit address your browser uses (often wss://... on a server)."""
        return os.getenv("RUBAI_LIVEKIT_PUBLIC_URL", "").strip() or self.livekit_url

    @property
    def livekit_api_key(self) -> str:
        return os.getenv("LIVEKIT_API_KEY", "").strip()

    @property
    def livekit_api_secret(self) -> str:
        # Never logged nor sent to the browser: it signs the call tokens.
        return os.getenv("LIVEKIT_API_SECRET", "").strip()

    @property
    def home(self) -> Path:
        """R.U.B.A.I's work folder: Claude Code's session, confirmations, choices."""
        return Path(os.getenv("RUBAI_HOME") or Path.home() / ".rubai")


settings = Settings()
