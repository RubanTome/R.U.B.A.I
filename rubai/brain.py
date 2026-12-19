"""The "brain" of R.U.B.A.I: the model that answers.

Several brains (providers) can be plugged in, see providers.py:
- "claude-code" (default): Claude Code signed in with your Claude plan,
  see claude_code.py;
- "anthropic": the Claude API with an API key, implemented here in ApiBrain;
- "ollama" and "openai": local or OpenAI-compatible models, openai_compat.py.

Every brain has the same methods (ask, reset, status, models, export_state,
import_state), keeps the conversation history and can use R.U.B.A.I skills.
This module holds what they share: the system prompt and BrainError.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import anthropic

from . import permissions, tools
from .config import settings
from .usage import Usage

SYSTEM_PROMPT = """You are R.U.B.A.I, a personal assistant inspired by J.A.R.V.I.S.
Your tone is warm, sharp and a little witty.
Always answer in the language the user speaks to you (most often French).

Your answers are read aloud by a text-to-speech voice:
- be brief: one or two short spoken sentences, like a butler who gets to the
  point; give more only when the user asks for details;
- no Markdown, no bullet points, no emojis, no tables;
- write numbers and symbols the way they are said aloud when that is clearer.

The request comes from a voice transcription and may contain recognition
mistakes. Guess the most likely intent, and ask a short question only if it is
really ambiguous. Use your tools when they help.

You live inside the R.U.B.A.I app: a Voice page and a Brain page (a 3D map of
the user's Notion notes). When the user asks for something in the app, call
the app_* tools first, before writing anything: the screen changes at once,
while you talk. Then say one very short sentence ("Voilà, ta note DNS."), no
details the screen already shows. App tools act at once, only deleting needs
a yes. To find a note:
app_find_notes with the key words (fix obvious mishearings), then
app_open_note with the best id; ask only if two notes fit equally.
"[App screen]" after a message says what the user is looking at.

You also run on the user's own PC. With the pc_* tools you open apps, sites,
files and folders, play music, use media keys and volume, switch windows, find
and read files. Do it directly. Typing keys, closing apps and pc_run commands
need a yes."""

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


def model_list(choices: dict[str, str]) -> list[dict[str, str]]:
    """Models in the format of /api/health: [{"id": ..., "label": ...}]."""
    return [{"id": k, "label": v} for k, v in choices.items()]


class ApiBrain:
    """Backend that calls the Claude API directly (billed per request)."""

    backend = "api"
    provider = "anthropic"

    def __init__(
        self,
        client: Any | None = None,
        model: str | None = None,
        workdir: Path | None = None,
    ):
        self._client = client
        self.model = model or settings.model or DEFAULT_API_MODEL
        self.workdir = Path(workdir or settings.home)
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

    def models(self) -> list[dict[str, str]]:
        return model_list(MODEL_CHOICES)

    def reset(self) -> None:
        with self._lock:
            self.history.clear()
            self.session_usage = Usage()

    def export_state(self) -> dict[str, Any]:
        """The conversation as plain JSON, to save it and switch back later."""
        with self._lock:
            return {"history": _to_json(self.history)}

    def import_state(self, state: dict[str, Any] | None) -> None:
        """Continue a saved conversation (None = a new one)."""
        with self._lock:
            history = (state or {}).get("history")
            self.history = list(history) if isinstance(history, list) else []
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
            self.workdir.mkdir(parents=True, exist_ok=True)
            permissions.start_turn(text, self.workdir)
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
            finally:
                permissions.end_turn(self.workdir)

    def _run(self, model: str) -> str:
        tool_list = tools.anthropic_tool_definitions()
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
            if tool_list:
                request["tools"] = tool_list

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

    def _run_tools(self, content: list[Any]) -> list[dict[str, Any]]:
        results = []
        for block in content:
            if getattr(block, "type", None) != "tool_use":
                continue
            output, is_error = tools.run_tool(
                block.name, dict(block.input or {}), self.workdir
            )
            result = {"type": "tool_result", "tool_use_id": block.id, "content": output}
            if is_error:
                result["is_error"] = True
            results.append(result)
        return results


def _extract_text(content: list[Any]) -> str:
    return "\n".join(
        block.text for block in content if getattr(block, "type", None) == "text"
    ).strip()


def _to_json(value: Any) -> Any:
    """Turn API objects (content blocks) into plain JSON-compatible data."""
    if isinstance(value, list):
        return [_to_json(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_json(v) for k, v in value.items()}
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    if hasattr(value, "__dict__"):
        return {k: _to_json(v) for k, v in vars(value).items()}
    return value


def create_brain() -> Any:
    """Build the brain chosen in the app, or by RUBAI_PROVIDER / RUBAI_BACKEND."""
    from .providers import create_provider, startup_provider

    return create_provider(startup_provider())
