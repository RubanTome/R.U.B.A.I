"""Skill registry for R.U.B.A.I.

A skill is a tool that Claude can decide to use during a conversation
(tool use). Each skill declares:
  - a name and a description (Claude uses them to decide when to call it),
  - a JSON schema for its parameters,
  - a Python function that does the work and returns text,
  - confirm=True if it changes something (sends, writes, deletes): R.U.B.A.I
    then asks you before running it, whatever brain is in use.

The same skills work with every brain (see rubai/providers.py): they are
served to Claude Code over MCP, and given as tools to the Claude API, Ollama
and OpenAI-compatible models, each in its own format.

To add a skill (Notion, Gmail, webcam...), create a file in this folder,
define a function decorated with @skill(...) and import the module at the
bottom of this file. Nothing else changes: the brain discovers it on its own.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class Skill:
    name: str
    description: str
    input_schema: dict[str, Any]
    run: Callable[..., str]
    # True when the skill changes something: it waits for the user's "yes".
    confirm: bool = False

    def to_tool(self) -> dict[str, Any]:
        """Format expected by the Claude API in the `tools` parameter."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }

    def to_openai_tool(self) -> dict[str, Any]:
        """Format of OpenAI-compatible APIs (Ollama, OpenRouter, LM Studio...)."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }


_REGISTRY: dict[str, Skill] = {}


def skill(
    name: str,
    description: str,
    input_schema: dict[str, Any] | None = None,
    confirm: bool = False,
):
    """Decorator that registers a function as a skill.

    confirm=True for a skill that changes something (sends, writes, deletes).
    """

    def decorator(func: Callable[..., str]) -> Callable[..., str]:
        _REGISTRY[name] = Skill(
            name=name,
            description=description,
            input_schema=input_schema
            or {"type": "object", "properties": {}, "additionalProperties": False},
            run=func,
            confirm=confirm,
        )
        return func

    return decorator


def all_skills() -> list[Skill]:
    return list(_REGISTRY.values())


def get_skill(name: str) -> Skill | None:
    return _REGISTRY.get(name)


def tool_definitions() -> list[dict[str, Any]]:
    return [s.to_tool() for s in _REGISTRY.values()]


def openai_tool_definitions() -> list[dict[str, Any]]:
    return [s.to_openai_tool() for s in _REGISTRY.values()]


def run_skill(name: str, arguments: dict[str, Any]) -> str:
    if name not in _REGISTRY:
        raise KeyError(f"Unknown skill: {name}")
    return _REGISTRY[name].run(**arguments)


# --- Active skills ---------------------------------------------------------
# Importing a module is enough to register its skills.
from ..config import settings as _settings  # noqa: E402
from . import app, clock  # noqa: E402, F401

# The computer itself (apps, music, files, keyboard...). Off with
# RUBAI_PC_CONTROL=false, for example when R.U.B.A.I runs on a server.
if _settings.pc_control:
    from . import pc  # noqa: F401

# Next steps (not built yet):
# from . import notion   # read / search your Notion notes
# from . import mail     # read / summarize your emails
# from . import webcam   # understand your gestures through the camera
