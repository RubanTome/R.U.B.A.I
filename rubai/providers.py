"""The brains (providers) R.U.B.A.I can use, and the one chosen in the app.

Like a harness such as Hermes Agent, R.U.B.A.I is not tied to one model: the
voice, the skills and the confirmation rule stay the same, only the brain
that thinks changes. Each provider builds a brain with the same methods
(ask, reset, status, models, export_state, import_state).

| id          | Brain                                   | Cost                      |
|-------------|-----------------------------------------|---------------------------|
| claude-code | Claude Code signed in with your plan    | included in your plan     |
| anthropic   | Claude API                              | billed per request        |
| ollama      | open models on your computer (Ollama)   | free, works offline       |
| openai      | any OpenAI-compatible server            | depends on the server     |

The provider picked in the app is saved in ~/.rubai/preferences.json and used
again at the next start; otherwise RUBAI_PROVIDER (or RUBAI_BACKEND) decides.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .config import settings

PREFERENCES_FILE = "preferences.json"
DEFAULT_PROVIDER = "claude-code"
# Older RUBAI_BACKEND values.
LEGACY_BACKENDS = {"subscription": "claude-code", "api": "anthropic"}


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    build: Callable[[], Any]


def _claude_code() -> Any:
    from .claude_code import ClaudeCodeBrain

    return ClaudeCodeBrain()


def _anthropic() -> Any:
    from .brain import ApiBrain

    return ApiBrain()


def _ollama() -> Any:
    from .ollama import OllamaBrain

    return OllamaBrain(num_ctx=load_preferences().get("ollama_num_ctx") or None)


def _openai() -> Any:
    from .openai_compat import OpenAICompatBrain

    return OpenAICompatBrain(
        provider="openai",
        label="OpenAI-compatible",
        base_url=settings.openai_url,
        api_key=settings.openai_key,
        model=settings.openai_model,
        setup_hint=(
            "Set RUBAI_OPENAI_URL in your .env file (for example "
            "https://openrouter.ai/api/v1 with RUBAI_OPENAI_API_KEY, or "
            "http://localhost:1234/v1 for LM Studio), then restart R.U.B.A.I."
        ),
    )


PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        Provider("claude-code", "Claude Code (your Claude plan)", _claude_code),
        Provider("anthropic", "Claude API (pay per use)", _anthropic),
        Provider("ollama", "Ollama (local, free)", _ollama),
        Provider("openai", "OpenAI-compatible (OpenRouter, LM Studio...)", _openai),
    )
}


def create_provider(provider_id: str) -> Any:
    """Build the brain of a provider."""
    if provider_id not in PROVIDERS:
        names = ", ".join(PROVIDERS)
        raise ValueError(f"Unknown provider {provider_id!r} (use one of: {names}).")
    return PROVIDERS[provider_id].build()


def startup_provider() -> str:
    """The provider to start with: the app's last choice, else the settings."""
    saved = load_preferences().get("provider")
    if saved in PROVIDERS:
        return saved
    if settings.provider:
        if settings.provider not in PROVIDERS:
            raise ValueError(
                f"Unknown RUBAI_PROVIDER {settings.provider!r} "
                f"(use one of: {', '.join(PROVIDERS)})."
            )
        return settings.provider
    if settings.backend in LEGACY_BACKENDS:
        return LEGACY_BACKENDS[settings.backend]
    raise ValueError(
        f"Unknown RUBAI_BACKEND {settings.backend!r} (use 'subscription' or 'api')."
    )


# Brains built only to check whether a provider is ready, kept between checks.
_probes: dict[str, Any] = {}


def provider_infos(active: Any | None = None) -> list[dict[str, Any]]:
    """Every provider with its state, for the picker in the app."""
    infos = []
    for p in PROVIDERS.values():
        try:
            if getattr(active, "provider", None) == p.id:
                brain = active
            else:
                brain = _probes.get(p.id) or _probes.setdefault(p.id, p.build())
            ready, hint = brain.status()
        except Exception as e:  # noqa: BLE001 - one broken provider must not hide the others
            ready, hint = False, str(e)
        infos.append({"id": p.id, "label": p.label, "ready": ready, "hint": hint})
    return infos


def load_preferences() -> dict[str, Any]:
    try:
        data = json.loads(
            (settings.home / PREFERENCES_FILE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_preference(key: str, value: Any) -> None:
    """Remember one choice made in the app for the next start."""
    data = {**load_preferences(), key: value}
    path = settings.home / PREFERENCES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_provider(provider_id: str) -> None:
    """Remember the provider picked in the app for the next start."""
    save_preference("provider", provider_id)


def saved_model(provider_id: str) -> str:
    """The model picked in the app for this provider ("" = its default)."""
    models = load_preferences().get("models")
    value = models.get(provider_id) if isinstance(models, dict) else None
    return value if isinstance(value, str) else ""


def save_model(provider_id: str, model: str) -> None:
    """Remember the model picked for one provider: each brain keeps its own."""
    models = load_preferences().get("models")
    models = dict(models) if isinstance(models, dict) else {}
    if model:
        models[provider_id] = model
    else:
        models.pop(provider_id, None)
    save_preference("models", models)
