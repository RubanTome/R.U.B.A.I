"""Run R.U.B.A.I skills for the brains that call tools themselves.

Claude Code runs the skills over MCP (see skills/mcp_server.py). The other
brains (Claude API, Ollama, OpenAI-compatible) get the tool calls back from
the model and run them here, with the same rule as Claude Code: a skill that
changes something (confirm=True) waits for the user's "yes" (permissions.py).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import permissions, skills


def openai_tool_definitions() -> list[dict[str, Any]]:
    """Every tool a model may call, in the OpenAI format."""
    return skills.openai_tool_definitions()


def run_tool(name: str, arguments: Any, workdir: Path) -> tuple[str, bool]:
    """Run one tool call. Returns (text for the model, is_error)."""
    skill = skills.get_skill(name)
    if skill is None:
        return f"Error: unknown tool {name!r}.", True
    if not isinstance(arguments, dict):
        return "Error: the tool arguments must be a JSON object.", True
    if skill.confirm:
        decision = permissions.decide(f"mcp__rubai__{name}", arguments, workdir)
        if decision["behavior"] != "allow":
            return decision["message"], True
    try:
        return skill.run(**arguments), False
    except Exception as e:  # noqa: BLE001 - a broken skill must not crash everything
        return f"Error: {e}", True
