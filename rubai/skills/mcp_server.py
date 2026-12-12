"""Expose R.U.B.A.I skills as an MCP server (stdio).

In subscription mode, Claude Code starts this server and can then call every
registered skill as a tool (named mcp__rubai__<skill>). The same skills are
used directly by the API backend, so a skill is written once for both.

Run manually with:  python -m rubai.skills.mcp_server
"""

from mcp.server.mcpserver import MCPServer

from . import all_skills


def build_server() -> MCPServer:
    server = MCPServer(name="rubai")
    for s in all_skills():
        server.add_tool(s.run, name=s.name, description=s.description)
    return server


if __name__ == "__main__":
    build_server().run("stdio")
