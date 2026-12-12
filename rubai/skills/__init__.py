"""Skill registry for R.U.B.A.I.

A skill is a tool that Claude can decide to use during a conversation
(tool use). Each skill declares:
  - a name and a description (Claude uses them to decide when to call it),
  - a JSON schema for its parameters,
  - a Python function that does the work and returns text.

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

    def to_tool(self) -> dict[str, Any]:
        """Format expected by the Claude API in the `tools` parameter."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


_REGISTRY: dict[str, Skill] = {}


def skill(name: str, description: str, input_schema: dict[str, Any] | None = None):
    """Decorator that registers a function as a skill."""

    def decorator(func: Callable[..., str]) -> Callable[..., str]:
        _REGISTRY[name] = Skill(
            name=name,
            description=description,
            input_schema=input_schema
            or {"type": "object", "properties": {}, "additionalProperties": False},
            run=func,
        )
        return func

    return decorator


def all_skills() -> list[Skill]:
    return list(_REGISTRY.values())


def tool_definitions() -> list[dict[str, Any]]:
    return [s.to_tool() for s in _REGISTRY.values()]


def run_skill(name: str, arguments: dict[str, Any]) -> str:
    if name not in _REGISTRY:
        raise KeyError(f"Unknown skill: {name}")
    return _REGISTRY[name].run(**arguments)


# --- Active skills ---------------------------------------------------------
# Importing a module is enough to register its skills.
from . import clock  # noqa: E402, F401

# Next steps (not built yet):
# from . import notion   # read / search your Notion notes
# from . import mail     # read / summarize your emails
# from . import webcam   # understand your gestures through the camera
