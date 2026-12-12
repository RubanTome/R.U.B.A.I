"""The "brain" of R.U.B.A.I: the conversation with Claude.

Two backends are available (setting RUBAI_BACKEND):
- "subscription" (default): Claude Code signed in with your Claude plan,
  see claude_code.py;
- "api": the Claude API with an API key, implemented here in ApiBrain.

Both keep the conversation history and let Claude use R.U.B.A.I skills.
"""

from __future__ import annotations

import threading
from typing import Any

import anthropic

from . import skills
from .config import settings
from .usage import Usage

SYSTEM_PROMPT = """You are R.U.B.A.I, a personal assistant inspired by J.A.R.V.I.S.
Your tone is warm, sharp and a little witty.
Always answer in the language the user speaks to you (most often French).

Your answers are read aloud by a text-to-speech voice:
- answer in short, natural spoken sentences (usually 2 to 4 sentences);
- no Markdown, no bullet points, no emojis, no tables;
- write numbers and symbols the way they are said aloud when that is clearer.

The request comes from a voice transcription and may contain recognition
mistakes. Guess the most likely intent, and ask a short question only if it is
really ambiguous. Use your tools when they help."""

# Maximum number of tool -> Claude round trips for a single question.
MAX_TOOL_ROUNDS = 5
DEFAULT_API_MODEL = "claude-opus-5-5"

# Models the user can pick in the app. "" = the backend's default model.
# Claude Code understands these aliases directly; the API needs full IDs.
MODEL_CHOICES = {"": "Default", "opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku"}
API_MODEL_IDS = {
    "opus": "claude-opus-5-5",
    "sonnet": "claude-sonnet-5-5",
    "haiku": "claude-haiku-5-5",
}


class BrainError(Exception):
    """A readable error to show to the user."""


class ApiBrain:
    """Backend that calls the Claude API directly (billed per request)."""

    backend = "api"

    def __init__(self, client: Any | None = None, model: str | None = None):
        self._client = client
        self.model = model or settings.model or DEFAULT_API_MODEL
        self.history: list[dict[str, Any]] = []
        self.last_model: str | None = None
        # Tokens of the last answer, and of the whole conversation.
        self.last_usage = Usage()
        self.session_usage = Usage()
        # Number of model calls (steps) of the last answer.
        self.last_steps = 0
        self._on_event: Any = None
        self._lock = threading.Lock()

    def status(self) -> tuple[bool, str | None]:
        if self._client is None and not settings.api_key_present:
            return False, (
                "No Claude API key found. Copy .env.example to .env, paste your key "
                "into ANTHROPIC_API_KEY, then restart the app."
            )
        return True, None

    @property
    def model_label(self) -> str:
        return self.model

    @property
    def client(self) -> Any:
        # Created on first use, so the app starts even without an API key.
        if self._client is None:
            self._client = anthropic.Anthropic()
        return self._client

    def reset(self) -> None:
        with self._lock:
            self.history.clear()
            self.session_usage = Usage()

    def ask(self, text: str, model: str | None = None, on_event: Any = None) -> str:
        """Send the user's text to Claude and return its answer.

        `model` is an optional choice from MODEL_CHOICES for this question.
        on_event, if given, receives the token counts after each tool round.
        """
        text = text.strip()
        if not text:
            raise BrainError("I didn't hear anything.")

        with self._lock:
            checkpoint = len(self.history)
            self.history.append({"role": "user", "content": text})
            self.last_usage = Usage()
            self.last_steps = 0
            self._on_event = on_event
            try:
                return self._run(API_MODEL_IDS.get(model or "", self.model))
            except BrainError:
                del self.history[checkpoint:]
                raise
            except anthropic.AuthenticationError as e:
                del self.history[checkpoint:]
                raise BrainError(
                    "API key rejected. Check ANTHROPIC_API_KEY in your .env file."
                ) from e
            except anthropic.RateLimitError as e:
                del self.history[checkpoint:]
                raise BrainError(
                    "Too many requests, try again in a few seconds."
                ) from e
            except anthropic.APIConnectionError as e:
                del self.history[checkpoint:]
                raise BrainError("Can't reach Claude. Check your connection.") from e
            except anthropic.APIStatusError as e:
                del self.history[checkpoint:]
                raise BrainError(f"Claude API error ({e.status_code}).") from e
            except anthropic.AnthropicError as e:
                # For example: no API key configured.
                del self.history[checkpoint:]
                raise BrainError(
                    "Claude is not configured. Add your key to the .env file "
                    "(ANTHROPIC_API_KEY=...)."
                ) from e

    def _run(self, model: str) -> str:
        tools = skills.tool_definitions()
        for _ in range(MAX_TOOL_ROUNDS):
            request: dict[str, Any] = {
                "model": model,
                "max_tokens": 16000,
                "system": SYSTEM_PROMPT,
                "messages": self.history,
                # Low effort: fast answers, ideal for a spoken conversation.
                "output_config": {"effort": "low"},
            }
            if "haiku" not in model:
                # If a safety filter declines the request, the API automatically
                # retries it on a suitable fallback model (not offered for Haiku).
                request["betas"] = ["server-side-fallback-2026-07-01"]
                request["fallbacks"] = "default"
            if tools:
                request["tools"] = tools

            response = self.client.beta.messages.create(**request)
            self._count(getattr(response, "usage", None))

            if response.stop_reason == "refusal":
                raise BrainError("Sorry, I can't help with that request.")

            self.last_model = getattr(response, "model", None) or model

            # Send the content back unchanged (thinking blocks included) so
            # Claude keeps track of the conversation.
            self.history.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                return _extract_text(response.content) or "..."

            self.history.append(
                {"role": "user", "content": self._run_tools(response.content)}
            )

        raise BrainError("I got lost in my tools, could you rephrase?")

    def _count(self, usage: Any) -> None:
        step = Usage.from_api(usage)
        self.last_steps += 1
        self.last_usage = self.last_usage + step
        self.session_usage = self.session_usage + step
        if self._on_event:
            self._on_event(
                {
                    "type": "usage",
                    "usage": self.last_usage.to_dict(),
                    "steps": self.last_steps,
                }
            )

    @staticmethod
    def _run_tools(content: list[Any]) -> list[dict[str, Any]]:
        results = []
        for block in content:
            if getattr(block, "type", None) != "tool_use":
                continue
            try:
                output = skills.run_skill(block.name, dict(block.input or {}))
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": output}
                )
            except Exception as e:  # noqa: BLE001 - a broken skill must not crash everything
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"Error: {e}",
                        "is_error": True,
                    }
                )
        return results


def _extract_text(content: list[Any]) -> str:
    return "\n".join(
        block.text for block in content if getattr(block, "type", None) == "text"
    ).strip()


def create_brain() -> Any:
    """Build the brain selected by RUBAI_BACKEND."""
    if settings.backend == "api":
        return ApiBrain()
    if settings.backend == "subscription":
        from .claude_code import ClaudeCodeBrain

        return ClaudeCodeBrain()
    raise ValueError(
        f"Unknown RUBAI_BACKEND {settings.backend!r} (use 'subscription' or 'api')."
    )
