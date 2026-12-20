"""End the answer right after an action, without one more model call.

Every model call re-reads the whole context (system prompt, tool list,
conversation): about 3,000 tokens for R.U.B.A.I. A simple order like "open
the Anthropic website" used to take two calls: one to call pc_open, then one
more only to say "Voilà." once the tool had answered. That second call
doubled the tokens of every action.

Now the model writes its short sentence first, then calls the tool in the
same message ("Voilà, c'est ouvert." + pc_open). When that tool only acts
(nothing to read in its result) and it worked, the answer ends there: the
sentence is already written and spoken. If the model needs the result (a
search, a list, a file) or more steps, it calls the tool without writing
first, and everything works as before.

The rule is the same for every brain: Claude Code asks it through a hook
(see claude_code.py and POST /api/turn-hook), the other brains call it
between two tool rounds.
"""

from __future__ import annotations

import json
from typing import Any

# Tools that only act: their result is "done" or an error, nothing to read.
ACTION_TOOLS = frozenset(
    {
        "pc_open",
        "pc_play_music",
        "pc_media",
        "pc_windows",
        "pc_keyboard",
        "pc_close_app",
        "app_open_note",
        "app_go",
        "app_brain",
        "app_settings",
        "app_conversations",
        "app_delete_conversation",
        "app_picture",
    }
)
# Calls of those tools that read something after all (lists, status).
READS = {
    "pc_windows": lambda a: a.get("action") in ("list", "status"),
    "app_settings": lambda a: not str(a.get("value") or "").strip(),
    "app_conversations": lambda a: a.get("action") == "list",
}
# How a tool says it did not work (or answered with a list to read instead).
NOT_DONE = (
    "error",
    "no ",
    "unknown",
    "can't",
    "could not",
    "use one of",
    "actions:",
    "give ",
    "stopped",
    "settings:",
    "voices:",
    "models:",
    "providers:",
    "speech recognition:",
    "the brain is empty",
)
# Prefix of R.U.B.A.I's tools inside Claude Code.
MCP_PREFIX = "mcp__rubai__"


def ends_turn(name: str, arguments: Any, output: Any, spoke: bool) -> bool:
    """True if the answer can end after this tool call.

    name: the tool (with or without Claude Code's mcp__rubai__ prefix);
    output: what the tool answered; spoke: the model already wrote its
    sentence in the message that called the tool.
    """
    if not spoke:
        return False
    if name.startswith(MCP_PREFIX):
        name = name[len(MCP_PREFIX) :]
    if name not in ACTION_TOOLS:
        return False
    args = arguments if isinstance(arguments, dict) else {}
    read = READS.get(name)
    if read and read(args):
        return False
    return _worked(output)


def _worked(output: Any) -> bool:
    text = _text(output).strip().lower()
    return bool(text) and not text.startswith(NOT_DONE)


def _text(output: Any) -> str:
    """The tool's answer as text (Claude Code may wrap it in JSON or blocks)."""
    if isinstance(output, str):
        try:
            parsed = json.loads(output)
        except ValueError:
            return output
        if isinstance(parsed, str | dict | list):
            return _text(parsed)
        return output
    if isinstance(output, dict):
        for key in ("result", "text", "content"):
            if key in output:
                return _text(output[key])
        return ""
    if isinstance(output, list):
        return " ".join(_text(item) for item in output)
    return ""
