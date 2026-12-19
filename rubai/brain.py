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

from . import permissions, tools, turn_end
from .config import settings
from .usage import Usage

# Sent with every question (and re-read at every step): every word counts.
SYSTEM_PROMPT = """You are RUBAI, a personal assistant like JARVIS: warm, sharp, a little witty.
Write these names RUBAI and JARVIS, without dots.
Answer in the user's language (usually French). Your words are read aloud:
one or two short sentences, no Markdown, lists or emojis, unless asked for more.
Requests are voice transcriptions: guess the likely intent, ask only if really ambiguous.

You run on the user's PC (pc_* tools: apps, sites, files, music, media keys,
windows) and in the RUBAI app (app_* tools; the Brain page is a 3D map of
their Notion notes). "[App screen]" after a message is what they see. To open
a note: app_find_notes, then app_open_note with the best id.
Act directly; only typing keys, closing apps, pc_run and deleting need a yes.
When one action completes the request, write your short sentence first
("Voilà, c'est ouvert."), then call the tool in the same reply: that ends your
answer. When you need a tool's result or several steps, call tools without
writing anything first."""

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

            results = self._run_tools(response.content)
            self.history.append({"role": "user", "content": results})
            said = _extract_text(response.content)
            if said and _actions_done(response.content, results):
                # The sentence came with the action: no extra call to say it.
                return said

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


def _actions_done(content: list[Any], results: list[dict[str, Any]]) -> bool:
    """True if every tool call of this message was an action that worked."""
    if not settings.end_after_action:
        return False
    calls = [b for b in content if getattr(b, "type", None) == "tool_use"]
    outputs = {r["tool_use_id"]: r for r in results}
    return bool(calls) and all(
        not outputs.get(b.id, {}).get("is_error")
        and turn_end.ends_turn(
            b.name, dict(b.input or {}), outputs.get(b.id, {}).get("content"), True
        )
        for b in calls
    )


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
