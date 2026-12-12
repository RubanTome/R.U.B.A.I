"""Subscription backend: talk to Claude through Claude Code (`claude -p`).

Instead of calling the Claude API with a paid API key, this backend runs the
Claude Code command line tool installed on your computer. Claude Code is signed
in with your Claude subscription (Pro, Max...), so every question counts against
your plan's usage limits and nothing is billed per request.

- Claude Code's built-in tools (files, shell, web...) are turned off.
- Claude gets R.U.B.A.I's own skills (served over MCP, see skills/mcp_server.py)
  plus the apps connected to your Claude account (Notion, Gmail, Calendar...)
  and your user-scope MCP servers. Reading is allowed; any change needs your
  confirmation first (see permissions.py).
- The conversation is kept by resuming the same Claude Code session.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from . import permissions
from .brain import SYSTEM_PROMPT, BrainError
from .config import settings

ROOT = Path(__file__).resolve().parent.parent

# Variables that would make Claude Code bill an API account instead of using
# your subscription login. They are removed before starting Claude Code.
API_BILLING_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

LOGIN_HINT = (
    "Claude Code is not signed in. Open a terminal, run `claude`, "
    "and sign in with your Claude account, then try again."
)
INSTALL_HINT = (
    "Claude Code was not found. Install it (https://claude.com/claude-code), "
    "sign in with your Claude account, then restart R.U.B.A.I."
)

CONNECTORS_PROMPT = """

You may have tools for the apps the user connected to their Claude account
(Notion, Gmail, Google Calendar...). Use them to answer questions about their
data. Reading is always allowed. Before anything that changes data (creating,
sending, updating, deleting), say in one short sentence exactly what you will
do and ask the user to confirm: such tools are blocked until they say yes.
If no tool exists for an app the user mentions, say it is not connected yet."""


class ClaudeCodeBrain:
    backend = "subscription"

    def __init__(
        self,
        executable: str | None = None,
        model: str | None = None,
        workdir: Path | None = None,
        runner: Any = subprocess.run,
        timeout: float = 180,
    ):
        self.executable = executable or shutil.which("claude")
        # None = the default model of your Claude Code / subscription.
        self.model = model if model is not None else settings.model
        self.workdir = Path(workdir or Path.home() / ".rubai")
        self.session_id: str | None = None
        # The model that actually answered last (reported by Claude Code).
        self.last_model: str | None = None
        self._runner = runner
        self._timeout = timeout
        self._lock = threading.Lock()

    # ------------------------------------------------------------ status
    def status(self) -> tuple[bool, str | None]:
        if not self.executable:
            return False, INSTALL_HINT
        return True, None

    @property
    def model_label(self) -> str:
        return self.model or "Claude Code default"

    def reset(self) -> None:
        with self._lock:
            self.session_id = None

    # -------------------------------------------------------------- chat
    def ask(self, text: str, model: str | None = None) -> str:
        """Ask Claude Code. `model` (opus, sonnet, haiku) overrides the default."""
        text = text.strip()
        if not text:
            raise BrainError("I didn't hear anything.")
        if not self.executable:
            raise BrainError(INSTALL_HINT)

        with self._lock:
            self._prepare_workdir()
            permissions.start_turn(text, self.workdir)
            try:
                data = self._call(text, model or self.model)
            finally:
                permissions.end_turn(self.workdir)
            self.session_id = data.get("session_id") or self.session_id
            self.last_model = _main_model(data) or self.last_model
            return (data.get("result") or "").strip() or "..."

    def _call(self, text: str, model: str | None) -> dict[str, Any]:
        args = [
            self.executable,
            "-p",
            "--output-format",
            "json",
            "--system-prompt-file",
            str(self.workdir / "system-prompt.txt"),
            # No built-in tools (shell, files, web).
            "--tools",
            "",
            # R.U.B.A.I skills, on top of your claude.ai connectors and
            # user-scope MCP servers, which Claude Code loads by itself.
            "--mcp-config",
            str(self.workdir / "mcp.json"),
            "--allowedTools",
            "mcp__rubai",
            # Every other tool call is checked by R.U.B.A.I: reading is
            # allowed, changes wait for your "yes".
            "--permission-prompt-tool",
            "mcp__rubai__approve",
            "--effort",
            "low",
        ]
        if model:
            args += ["--model", model]
        if self.session_id:
            args += ["--resume", self.session_id]

        env = {k: v for k, v in os.environ.items() if k not in API_BILLING_VARS}
        try:
            proc = self._runner(
                args,
                input=text,  # sent on stdin: no quoting issues on Windows
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=self.workdir,
                env=env,
                timeout=self._timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise BrainError("Claude took too long to answer, try again.") from e
        except OSError as e:
            raise BrainError(f"Could not start Claude Code ({e}).") from e

        try:
            data = json.loads(proc.stdout)
        except (json.JSONDecodeError, TypeError):
            detail = (proc.stderr or proc.stdout or "").strip()
            if "login" in detail.lower() or "auth" in detail.lower():
                raise BrainError(LOGIN_HINT) from None
            raise BrainError(
                f"Claude Code error: {detail[:300] or 'no output'}"
            ) from None

        if data.get("is_error"):
            message = str(data.get("result") or data.get("subtype") or "unknown error")
            lowered = message.lower()
            if "login" in lowered or "api key" in lowered or "auth" in lowered:
                raise BrainError(LOGIN_HINT)
            if "limit" in lowered:
                raise BrainError(
                    "Your Claude plan's usage limit is reached. "
                    f"Claude Code says: {message[:200]}"
                )
            raise BrainError(f"Claude Code error: {message[:300]}")
        return data

    def _prepare_workdir(self) -> None:
        """Write the system prompt and the MCP config Claude Code will read.

        Claude Code runs inside this folder (not the repository), so it does
        not pick up any project instructions by accident.
        """
        self.workdir.mkdir(parents=True, exist_ok=True)
        (self.workdir / "system-prompt.txt").write_text(
            SYSTEM_PROMPT + CONNECTORS_PROMPT, encoding="utf-8"
        )
        mcp_config = {
            "mcpServers": {
                "rubai": {
                    "command": sys.executable,
                    "args": ["-m", "rubai.skills.mcp_server"],
                    "env": {
                        "PYTHONPATH": str(ROOT),
                        "RUBAI_WORKDIR": str(self.workdir),
                    },
                }
            }
        }
        (self.workdir / "mcp.json").write_text(
            json.dumps(mcp_config, indent=2), encoding="utf-8"
        )


def _main_model(data: dict[str, Any]) -> str | None:
    """Return the model that wrote most of the answer, from Claude Code's usage."""
    usage = data.get("modelUsage")
    if not isinstance(usage, dict) or not usage:
        return None

    def output_tokens(item: tuple[str, Any]) -> int:
        stats = item[1] if isinstance(item[1], dict) else {}
        return int(stats.get("outputTokens") or stats.get("output_tokens") or 0)

    return max(usage.items(), key=output_tokens)[0]
