"""Which tools Claude may use on its own, and which need your "yes".

In subscription mode Claude Code can use the apps you connected to your Claude
account (Notion, Gmail, Google Calendar...) and your own MCP servers. Claude
Code asks R.U.B.A.I before each tool call (the `approve` tool of the MCP
server, see skills/mcp_server.py), and R.U.B.A.I answers:

- reading (search, get, list, fetch...) is always allowed;
- anything that changes something (create, send, update, delete...) is refused
  until you confirm. Claude then describes the action and asks you; when your
  next message is a "yes" ("oui", "vas-y", "ok"...), the action is allowed
  during that answer only.

The confirmation is kept in two small files in R.U.B.A.I's work folder
(~/.rubai): `pending-action.json`, written when an action is refused, and
`approval.json`, written by R.U.B.A.I itself when you answer yes. Only your
own message can create the approval: nothing a tool returns can.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

PENDING_FILE = "pending-action.json"
APPROVAL_FILE = "approval.json"
# An approval only lasts for the answer that follows your "yes".
APPROVAL_SECONDS = 600

# Words in a tool name that mean it changes something. Checked first: a tool
# named "search_and_delete" is treated as a change.
WRITE_WORDS = {
    "add", "apply", "archive", "cancel", "complete", "create", "delete",
    "draft", "duplicate", "edit", "forward", "insert", "label", "mark",
    "move", "post", "remove", "rename", "reply", "resolve", "restore",
    "send", "set", "share", "submit", "trash", "unlabel", "update",
    "upload", "write",
}  # fmt: skip
# Words in a tool name that mean it only reads.
READ_WORDS = {
    "check", "count", "describe", "fetch", "find", "get", "list", "lookup",
    "query", "read", "retrieve", "search", "show", "view",
}  # fmt: skip

# Short answers that mean "yes, do it", in the languages R.U.B.A.I speaks.
CONFIRM_RE = re.compile(
    r"^\s*(oui|ouais|ok|okay|d'?accord|vas[- ]y|go|confirme|je confirme|"
    r"c'?est bon|valide|fais[- ]le|yes|yeah|yep|sure|do it|confirm|"
    r"sí|si|claro|ja|genau)\b",
    re.IGNORECASE,
)


def is_read_only(tool_name: str) -> bool:
    """Guess from its name whether a tool only reads data."""
    # "mcp__claude_ai_Notion__notion-search" -> "notion-search"
    short = tool_name.rsplit("__", 1)[-1]
    words = set(
        re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", short).lower())
    )
    if words & WRITE_WORDS:
        return False
    return bool(words & READ_WORDS)


def is_confirmation(text: str) -> bool:
    return bool(CONFIRM_RE.match(text or ""))


def decide(tool_name: str, tool_input: Any, workdir: Path) -> dict[str, Any]:
    """Answer Claude Code's permission request for one tool call."""
    if tool_name.startswith("mcp__rubai__"):
        if not _rubai_skill_needs_confirmation(tool_name):
            return {"behavior": "allow"}
    elif is_read_only(tool_name):
        return {"behavior": "allow"}
    return decide_write(tool_name, workdir)


def decide_write(tool_name: str, workdir: Path) -> dict[str, Any]:
    """A tool known to change something: allowed only after the user's yes."""
    if _approved(workdir):
        return {"behavior": "allow"}
    _write(workdir / PENDING_FILE, {"tool": tool_name, "time": time.time()})
    return {
        "behavior": "deny",
        "message": (
            "This action changes the user's data, so it needs their confirmation. "
            "Do not retry now: tell the user in one short sentence exactly what "
            "you are about to do, and ask them to say yes. When they confirm, "
            "do it."
        ),
    }


def _rubai_skill_needs_confirmation(tool_name: str) -> bool:
    """R.U.B.A.I's own skills say themselves if they change something."""
    from . import skills  # here: skills.mcp_server imports this module

    skill = skills.get_skill(tool_name.removeprefix("mcp__rubai__"))
    return bool(skill and skill.confirm)


def start_turn(user_text: str, workdir: Path) -> None:
    """Called before each question: turn a "yes" into a one-answer approval."""
    pending = workdir / PENDING_FILE
    approval = workdir / APPROVAL_FILE
    had_pending = pending.exists()
    pending.unlink(missing_ok=True)
    approval.unlink(missing_ok=True)
    if had_pending and is_confirmation(user_text):
        _write(approval, {"expires": time.time() + APPROVAL_SECONDS})


def end_turn(workdir: Path) -> None:
    """Called after each answer: an approval never outlives its answer."""
    (workdir / APPROVAL_FILE).unlink(missing_ok=True)


def _approved(workdir: Path) -> bool:
    try:
        data = json.loads((workdir / APPROVAL_FILE).read_text(encoding="utf-8"))
        return float(data.get("expires", 0)) > time.time()
    except (OSError, ValueError, AttributeError):
        return False


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
