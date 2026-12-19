"""Run tools for the brains that call tools themselves.

Claude Code runs the skills over MCP (see skills/mcp_server.py). The other
brains (Claude API, Ollama, OpenAI-compatible) get the tool calls back from
the model and run them here, with the same rule as Claude Code: a tool that
changes something waits for the user's "yes" (permissions.py).

Two kinds of tools are offered:
- R.U.B.A.I's own skills (rubai/skills/);
- the tools of the plugins connected in the Agent page (plugins.py): Notion,
  Gmail, OneNote... through their MCP servers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import permissions, plugins, skills


def _plugin_tools() -> list[plugins.PluginTool]:
    return plugins.current.tools() if plugins.current else []


def openai_tool_definitions() -> list[dict[str, Any]]:
    """Every tool a model may call, in the OpenAI format."""
    return skills.openai_tool_definitions() + [t.to_openai() for t in _plugin_tools()]


def anthropic_tool_definitions() -> list[dict[str, Any]]:
    """Every tool a model may call, in the Claude API format."""
    return skills.tool_definitions() + [t.to_anthropic() for t in _plugin_tools()]


def run_tool(name: str, arguments: Any, workdir: Path) -> tuple[str, bool]:
    """Run one tool call. Returns (text for the model, is_error)."""
    skill = skills.get_skill(name)
    tool = plugins.current.find(name) if skill is None and plugins.current else None
    if skill is None and tool is None:
        return f"Error: unknown tool {name!r}.", True
    if not isinstance(arguments, dict):
        return "Error: the tool arguments must be a JSON object.", True
    if tool is not None:
        if plugins.current.needs_confirmation(tool):
            # The plugin says it writes: always wait for the "yes".
            decision = permissions.decide_write(
                f"mcp__{tool.plugin}__{tool.name}", workdir
            )
            if decision["behavior"] != "allow":
                return decision["message"], True
        return plugins.current.call(tool, arguments)
    if skill.confirm:
        decision = permissions.decide(f"mcp__rubai__{name}", arguments, workdir)
        if decision["behavior"] != "allow":
            return decision["message"], True
    try:
        return skill.run(**arguments), False
    except Exception as e:  # noqa: BLE001 - a broken skill must not crash everything
        return f"Error: {e}", True
