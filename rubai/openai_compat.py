"""Brains for models served with the OpenAI chat format.

Most model servers speak the same "chat completions" format as OpenAI:
- Ollama, to run open models on your own computer, free and offline
  (http://localhost:11434/v1);
- LM Studio, llama.cpp, vLLM (local servers);
- OpenRouter, OpenAI, Groq, Mistral... (online, with an API key).

One class covers them all. It keeps the conversation history and lets the
model use R.U.B.A.I skills (tool calling), with the same confirmation rule as
the other brains: a skill that changes something waits for your "yes".
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from . import permissions, tools, turn_end
from .brain import SYSTEM_PROMPT, BrainError, model_list
from .config import settings
from .usage import Usage

# Tool rounds allowed for one answer.
MAX_TOOL_ROUNDS = 5
# Seconds to wait for an answer (a local model on a CPU can be slow).
TIMEOUT = 180
# The list of installed models is asked again after this many seconds.
MODELS_CACHE_SECONDS = 15
# At most this many models are listed in the app (OpenRouter has hundreds:
# set RUBAI_OPENAI_MODEL to choose yours).
MAX_LISTED_MODELS = 40
# Reasoning models (Qwen 3, DeepSeek R1...) may write their thoughts between
# these tags: they must not be read aloud.
THINK_RE = re.compile(r"<think>.*?(</think>|$)", re.DOTALL | re.IGNORECASE)

TOOLS_PROMPT = """

Use the tools only when the question needs them, and never invent their
results. Before any other tool that changes the user's data (send, write,
delete), say in one short sentence what you will do and ask the user to
confirm."""


class OpenAICompatBrain:
    """A model behind an OpenAI-compatible /chat/completions endpoint."""

    def __init__(
        self,
        provider: str,
        label: str,
        base_url: str,
        api_key: str = "",
        model: str = "",
        workdir: Path | None = None,
        http: httpx.Client | None = None,
        setup_hint: str = "",
        timeout: float = TIMEOUT,
    ):
        self.provider = provider
        self.backend = provider
        self.label = label
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        # Comma-separated models to offer in the app; the first is the default.
        # "" = the models the server offers, the first one by default.
        self._configured = [m.strip() for m in model.split(",") if m.strip()]
        self.model = self._configured[0] if self._configured else ""
        self.workdir = Path(workdir or settings.home)
        self._http = http or httpx.Client(timeout=timeout)
        self._setup_hint = setup_hint
        self.history: list[dict[str, Any]] = []
        self.last_model: str | None = None
        self.last_usage = Usage()
        self.session_usage = Usage()
        self.last_steps = 0
        # Some local models can't use tools: they are then sent none.
        self._tools_ok = True
        self._models: list[str] = []
        self._models_at = 0.0
        self._models_error: str | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ status
    def status(self) -> tuple[bool, str | None]:
        if not self.base_url:
            return False, self._setup_hint or f"{self.label} is not configured."
        names = self._available_models()
        if self._models_error:
            return False, self._models_error
        if not self.model and not names:
            return False, self._setup_hint or f"{self.label} offers no model."
        return True, None

    @property
    def model_label(self) -> str:
        return self.model or self._default_model() or f"{self.label} default"

    def models(self) -> list[dict[str, str]]:
        names = self._configured or self._available_models()[:MAX_LISTED_MODELS]
        return model_list({"": "Default", **{name: name for name in names}})

    def accepts_model(self, model: str) -> bool:
        """True for a model this brain can be asked to use."""
        return model in self._configured or model in self._available_models()

    def reset(self) -> None:
        with self._lock:
            self.history.clear()
            self.session_usage = Usage()

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {"history": json.loads(json.dumps(self.history))}

    def import_state(self, state: dict[str, Any] | None) -> None:
        with self._lock:
            history = (state or {}).get("history")
            self.history = list(history) if isinstance(history, list) else []
            self.session_usage = Usage()

    # -------------------------------------------------------------- chat
    def ask(self, text: str, model: str | None = None, on_event: Any = None) -> str:
        text = text.strip()
        if not text:
            raise BrainError("I didn't hear anything.")
        if not self.base_url:
            raise BrainError(self._setup_hint or f"{self.label} is not configured.")

        with self._lock:
            use_model = model or self.model or self._default_model()
            if not use_model:
                raise BrainError(
                    self._models_error
                    or self._setup_hint
                    or f"{self.label} offers no model."
                )
            checkpoint = len(self.history)
            self.history.append({"role": "user", "content": text})
            self.last_usage = Usage()
            self.last_steps = 0
            self.workdir.mkdir(parents=True, exist_ok=True)
            permissions.start_turn(text, self.workdir)
            try:
                return self._run(use_model, on_event)
            except BrainError:
                del self.history[checkpoint:]
                raise
            finally:
                permissions.end_turn(self.workdir)

    def _run(self, model: str, on_event: Any) -> str:
        for _ in range(MAX_TOOL_ROUNDS):
            data = self._complete(model)
            self._count(data.get("usage"), on_event)
            self.last_model = data.get("model") or model
            choices = data.get("choices") or []
            if not choices:
                raise BrainError(f"{self.label} sent an empty answer.")
            message = choices[0].get("message") or {}
            calls = message.get("tool_calls") or []
            content = message.get("content") or ""

            entry: dict[str, Any] = {"role": "assistant", "content": content}
            if calls:
                entry["tool_calls"] = calls
            self.history.append(entry)

            if not calls:
                return _clean(content) or "..."

            # The answer ends after the actions if the sentence came with
            # them (see turn_end.py): no extra call only to say "done".
            done = settings.end_after_action and bool(_clean(content))
            for call in calls:
                function = call.get("function") or {}
                name = function.get("name") or ""
                arguments = _arguments(function.get("arguments"))
                output, is_error = tools.run_tool(name, arguments, self.workdir)
                done = done and not is_error
                done = done and turn_end.ends_turn(name, arguments, output, True)
                self.history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or name,
                        "name": name,
                        "content": output,
                    }
                )
            if done:
                return _clean(content)
        raise BrainError("I got lost in my tools, could you rephrase?")

    def _complete(self, model: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": self._system_prompt()},
                *self.history,
            ],
            "stream": False,
        }
        tool_list = self._tool_list() if self._tools_ok else []
        if tool_list:
            body["tools"] = tool_list
        response = self._post("/chat/completions", body)
        if (
            response.status_code == 400
            and tool_list
            and "tool" in response.text.lower()
        ):
            # "model does not support tools": answer without them.
            self._tools_ok = False
            body.pop("tools")
            response = self._post("/chat/completions", body)
        self._check(response, model)
        try:
            return response.json()
        except ValueError as e:
            raise BrainError(f"{self.label} sent an unreadable answer.") from e

    def _system_prompt(self) -> str:
        return SYSTEM_PROMPT + TOOLS_PROMPT

    def _tool_list(self) -> list[dict[str, Any]]:
        """R.U.B.A.I skills and the tools of the connected plugins."""
        return tools.openai_tool_definitions()

    def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        try:
            return self._http.post(
                self.base_url + path, json=body, headers=self._headers()
            )
        except httpx.TimeoutException as e:
            raise BrainError(f"{self.label} took too long to answer.") from e
        except httpx.HTTPError as e:
            raise BrainError(self._unreachable()) from e

    def _check(self, response: httpx.Response, model: str) -> None:
        code = response.status_code
        if code < 400:
            return
        detail = _error_detail(response)
        if code in (401, 403):
            raise BrainError(f"{self.label} refused the API key. Check your .env file.")
        if code == 404 and "model" in detail.lower():
            hint = (
                f" Install it with: ollama pull {model}"
                if self.provider == "ollama"
                else ""
            )
            raise BrainError(f"Model {model} not found.{hint}")
        if code == 429:
            raise BrainError("Too many requests, try again in a few seconds.")
        raise BrainError(f"{self.label} error ({code}): {detail[:200]}")

    def _count(self, usage: Any, on_event: Any) -> None:
        usage = usage if isinstance(usage, dict) else {}
        prompt = int(usage.get("prompt_tokens") or 0)
        cached = int(
            (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        )
        step = Usage(
            input=max(prompt - cached, 0),
            cache_read=cached,
            output=int(usage.get("completion_tokens") or 0),
        )
        self.last_steps += 1
        self.last_usage = self.last_usage + step
        self.session_usage = self.session_usage + step
        if on_event:
            on_event(
                {
                    "type": "usage",
                    "usage": self.last_usage.to_dict(),
                    "steps": self.last_steps,
                }
            )

    # ------------------------------------------------------------ models
    def _available_models(self) -> list[str]:
        """Models offered by the server (cached a few seconds)."""
        if not self.base_url:
            return []
        if time.monotonic() - self._models_at < MODELS_CACHE_SECONDS:
            return self._models
        self._models_at = time.monotonic()
        try:
            response = self._http.get(
                self.base_url + "/models", headers=self._headers(), timeout=2
            )
            response.raise_for_status()
            items = response.json().get("data") or []
            self._models = sorted(
                str(item["id"])
                for item in items
                if isinstance(item, dict) and item.get("id")
            )
            self._models_error = None
        except httpx.HTTPStatusError as e:
            self._models = []
            code = e.response.status_code
            self._models_error = (
                f"{self.label} refused the API key. Check your .env file."
                if code in (401, 403)
                else None  # some servers have no model list: not an error
            )
        except (httpx.HTTPError, ValueError, AttributeError):
            self._models = []
            self._models_error = self._unreachable()
        return self._models

    def _default_model(self) -> str:
        names = self._available_models()
        return names[0] if names else ""

    # ----------------------------------------------------------- helpers
    def _headers(self) -> dict[str, str]:
        headers = {"X-Title": "R.U.B.A.I"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _unreachable(self) -> str:
        if self.provider == "ollama":
            return (
                f"Can't reach Ollama at {self.base_url}. Install it from "
                "https://ollama.com, then run `ollama pull qwen3` once."
            )
        return f"Can't reach {self.label} at {self.base_url}."


def _arguments(raw: Any) -> Any:
    """Tool arguments come as a JSON string (OpenAI) or an object (Ollama)."""
    if raw is None or raw == "":
        return {}
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return raw


def _clean(text: str) -> str:
    return THINK_RE.sub("", text or "").strip()


def _error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error)
    return str(error or data)
