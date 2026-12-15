"""Ollama: small open models running on your own computer, free and offline.

R.U.B.A.I talks to Ollama with its native API (http://localhost:11434/api)
rather than its OpenAI-compatible one, because only the native API lets us:
- set the context window (num_ctx): Ollama's default is small, and the tool
  definitions of a few plugins can fill it, so the model would silently
  forget the start of the conversation;
- turn the "thinking" of reasoning models off (think=false): spoken answers
  must come fast;
- know what each installed model can do (tools, thinking, vision) and how big
  it is, to show it in the app;
- download a model from the app (pull).

The agent loop, the history and the confirmation rule are the ones of
OpenAICompatBrain: this class only translates the messages.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import httpx

from .brain import BrainError
from .config import settings
from .openai_compat import OpenAICompatBrain

# Small models that answer well in French and can use tools, offered in the
# app's "Get a model" list (id, label, approximate download size).
RECOMMENDED_MODELS = [
    {
        "id": "ministral-3:3b",
        "label": "Ministral 3 3B",
        "size": "3 GB",
        "note": "Mistral, fast on any PC",
    },
    {
        "id": "ministral-3:8b",
        "label": "Ministral 3 8B",
        "size": "6 GB",
        "note": "Mistral, smarter, 8 GB+ of RAM",
    },
    {
        "id": "qwen3:4b",
        "label": "Qwen 3 4B",
        "size": "2.5 GB",
        "note": "Good with tools",
    },
    {
        "id": "qwen3:8b",
        "label": "Qwen 3 8B",
        "size": "5 GB",
        "note": "Good with tools, 8 GB+ of RAM",
    },
    {
        "id": "llama3.2:3b",
        "label": "Llama 3.2 3B",
        "size": "2 GB",
        "note": "Very light",
    },
]

# Context windows offered in the app (tokens). Bigger = more plugins and a
# longer conversation, but more memory and slower answers on a CPU.
CONTEXT_CHOICES = [4096, 8192, 16384, 32768]
DEFAULT_NUM_CTX = 8192

SETUP_HINT = (
    "No Ollama model installed yet. Install Ollama from https://ollama.com, "
    "then pick a model in the Agent page (or run `ollama pull ministral-3:3b`)."
)


class OllamaBrain(OpenAICompatBrain):
    """A model served by Ollama, through its native /api/chat endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        num_ctx: int | None = None,
        http: httpx.Client | None = None,
        **kwargs: Any,
    ):
        url = (base_url if base_url is not None else settings.ollama_url).rstrip("/")
        super().__init__(
            provider="ollama",
            label="Ollama",
            base_url=url,
            model=model if model is not None else settings.ollama_model,
            http=http,
            setup_hint=SETUP_HINT,
            **kwargs,
        )
        # RUBAI_OLLAMA_URL is the OpenAI-compatible address (.../v1): the
        # native API lives at the root.
        self.root = url.removesuffix("/v1")
        self.num_ctx = int(num_ctx or settings.ollama_num_ctx or DEFAULT_NUM_CTX)
        # What each model can do, from /api/show, by model name and digest.
        self._show: dict[str, tuple[str, dict[str, Any]]] = {}
        self._tags: list[dict[str, Any]] = []

    # ------------------------------------------------------------ models
    def _available_models(self) -> list[str]:
        if not self.base_url:
            return []
        if time.monotonic() - self._models_at < 15:
            return self._models
        self._models_at = time.monotonic()
        try:
            response = self._http.get(self.root + "/api/tags", timeout=2)
            response.raise_for_status()
            items = response.json().get("models") or []
            self._tags = [i for i in items if isinstance(i, dict) and i.get("name")]
            self._models = sorted(str(i["name"]) for i in self._tags)
            self._models_error = None
        except (httpx.HTTPError, ValueError, AttributeError):
            self._tags, self._models = [], []
            self._models_error = self._unreachable()
        return self._models

    def model_details(self) -> list[dict[str, Any]]:
        """Installed models with their size and what they can do, for the app."""
        self._available_models()
        details = []
        for tag in sorted(self._tags, key=lambda t: str(t["name"])):
            name = str(tag["name"])
            info = tag.get("details") or {}
            caps = self.capabilities(name, str(tag.get("digest") or ""))
            details.append(
                {
                    "id": name,
                    "family": info.get("family") or "",
                    "parameters": info.get("parameter_size") or "",
                    "quantization": info.get("quantization_level") or "",
                    "size": int(tag.get("size") or 0),
                    "tools": "tools" in caps,
                    "thinking": "thinking" in caps,
                    "vision": "vision" in caps,
                }
            )
        return details

    def _default_model(self) -> str:
        """The first installed model that can use tools (else the first one)."""
        names = self._available_models()
        digests = {str(t["name"]): str(t.get("digest") or "") for t in self._tags}
        for name in names:
            if "tools" in self.capabilities(name, digests.get(name, "")):
                return name
        return names[0] if names else ""

    def capabilities(self, model: str, digest: str = "") -> list[str]:
        """What a model can do ("completion", "tools", "thinking", "vision")."""
        cached = self._show.get(model)
        if cached and (not digest or cached[0] == digest):
            return list(cached[1].get("capabilities") or [])
        try:
            response = self._http.post(
                self.root + "/api/show", json={"model": model}, timeout=5
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError):
            return []
        if not isinstance(data, dict):
            return []
        self._show[model] = (digest, data)
        return list(data.get("capabilities") or [])

    def pull(self, model: str) -> Iterator[dict[str, Any]]:
        """Download a model, yielding Ollama's progress events."""
        try:
            with self._http.stream(
                "POST",
                self.root + "/api/pull",
                json={"model": model, "stream": True},
                timeout=httpx.Timeout(30, read=None),
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    yield {"error": _detail(response)}
                    return
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        yield event
        except httpx.HTTPError:
            yield {"error": self._unreachable()}
            return
        self._models_at = 0.0  # list the models again

    # -------------------------------------------------------------- chat
    def _complete(self, model: str) -> dict[str, Any]:
        caps = self.capabilities(model)
        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": self._system_prompt()},
                *_to_native(self.history),
            ],
            "stream": False,
            "options": {"num_ctx": self.num_ctx},
            "keep_alive": "15m",
        }
        # Spoken answers must come fast: no long reasoning first.
        if "thinking" in caps:
            body["think"] = False
        tool_list = self._tool_list() if self._tools_ok else []
        # caps == [] means "unknown" (old Ollama): try with the tools.
        if tool_list and (not caps or "tools" in caps):
            body["tools"] = tool_list
        response = self._post_native(body)
        if response.status_code == 400 and "tools" in body:
            self._tools_ok = False
            body.pop("tools")
            response = self._post_native(body)
        self._check(response, model)
        try:
            data = response.json()
        except ValueError as e:
            raise BrainError("Ollama sent an unreadable answer.") from e
        return _from_native(data, model)

    def _post_native(self, body: dict[str, Any]) -> httpx.Response:
        try:
            return self._http.post(self.root + "/api/chat", json=body)
        except httpx.TimeoutException as e:
            raise BrainError("Ollama took too long to answer.") from e
        except httpx.HTTPError as e:
            raise BrainError(self._unreachable()) from e

    def _unreachable(self) -> str:
        return (
            f"Can't reach Ollama at {self.root}. Install it from https://ollama.com "
            "and start it (the Ollama app, or `ollama serve`)."
        )


def _to_native(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-style messages -> Ollama's native messages."""
    out = []
    for m in history:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            out.append(
                {
                    "role": "assistant",
                    "content": m.get("content") or "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": (c.get("function") or {}).get("name") or "",
                                "arguments": _as_object(
                                    (c.get("function") or {}).get("arguments")
                                ),
                            }
                        }
                        for c in m["tool_calls"]
                    ],
                }
            )
        elif m.get("role") == "tool":
            out.append(
                {
                    "role": "tool",
                    "content": m.get("content") or "",
                    "tool_name": m.get("name") or "",
                }
            )
        else:
            out.append({"role": m.get("role"), "content": m.get("content") or ""})
    return out


def _from_native(data: Any, model: str) -> dict[str, Any]:
    """Ollama's native answer -> the OpenAI shape the agent loop reads."""
    if not isinstance(data, dict):
        return {"choices": []}
    message = data.get("message") or {}
    calls = [
        {
            "id": f"call_{i}",
            "type": "function",
            "function": {
                "name": (c.get("function") or {}).get("name") or "",
                "arguments": json.dumps(
                    _as_object((c.get("function") or {}).get("arguments"))
                ),
            },
        }
        for i, c in enumerate(message.get("tool_calls") or [])
        if isinstance(c, dict)
    ]
    out_message: dict[str, Any] = {
        "role": "assistant",
        "content": message.get("content") or "",
    }
    if calls:
        out_message["tool_calls"] = calls
    return {
        "model": data.get("model") or model,
        "choices": [{"message": out_message}],
        "usage": {
            "prompt_tokens": int(data.get("prompt_eval_count") or 0),
            "completion_tokens": int(data.get("eval_count") or 0),
        },
    }


def _as_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


def _detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(data, dict) and data.get("error"):
        return str(data["error"])[:200]
    return str(data)[:200]
