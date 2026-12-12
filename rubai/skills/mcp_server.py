"""Expose R.U.B.A.I skills as an MCP server (stdio).

In subscription mode, Claude Code starts this server and can then call every
registered skill as a tool (named mcp__rubai__<skill>). The same skills are
used directly by the other brains (see rubai/tools.py), so a skill is written
once for all of them.

It also serves the `approve` tool: Claude Code asks it before using a tool
that is not allowed in advance (see rubai/permissions.py).

Run manually with:  python -m rubai.skills.mcp_server
"""

import json
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .. import permissions
from . import all_skills

APPROVE_TOOL = "approve"


def approve(tool_name: str, input: dict[str, Any], tool_use_id: str = "") -> str:  # noqa: A002
    """Claude Code's permission prompt: allow reading, ask before changes."""
    workdir = Path(os.environ.get("RUBAI_WORKDIR") or Path.home() / ".rubai")
    return json.dumps(permissions.decide(tool_name, input, workdir))


def build_server() -> MCPServer:
    server = MCPServer(name="rubai")
    for s in all_skills():
        server.add_tool(s.run, name=s.name, description=s.description)
    # Claude Code needs a plain text answer here, not structured content.
    server.add_tool(
        approve,
        name=APPROVE_TOOL,
        description="Permission check used by Claude Code. Do not call it yourself.",
        structured_output=False,
    )
    return server


if __name__ == "__main__":
    build_server().run("stdio")
