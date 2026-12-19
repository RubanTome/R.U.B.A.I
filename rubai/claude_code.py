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
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from . import permissions, routing, skills, turn_end
from .brain import MODEL_CHOICES, SYSTEM_PROMPT, BrainError, model_list
from .config import settings
from .usage import Usage, UsageMeter
from .warm_claude import WarmRunner

log = logging.getLogger(__name__)

# Called with {"type": "usage", "usage": {...}} while Claude answers.
EventCallback = Callable[[dict[str, Any]], None]
# Tool rounds allowed for one answer (a search, then reading a page...).
MAX_TURNS = 8
# Environment that keeps Claude Code's context small: your CLAUDE.md files
# and auto memory are for coding sessions, R.U.B.A.I doesn't need them.
LEAN_ENV = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
}
# Connector tools a voice assistant never needs. Each tool name is listed in
# the context at every step, even before Claude loads it: hiding these keeps
# the list short. Patterns use Claude Code's permission syntax ("*" = any).
HIDDEN_TOOLS = (
    # Notion: workspace admin, skills, versions, files, views and sidebar.
    "mcp__*__notion-*skill*",
    "mcp__*__notion-*sidebar*",
    "mcp__*__notion-*version*",
    "mcp__*__notion-*suggested-edit*",
    "mcp__*__notion-*-view",
    "mcp__*__notion-*attachment*",
    "mcp__*__notion-*file*",
    "mcp__*__notion-*folder*",
    "mcp__*__notion-*setup*",
    "mcp__*__notion-get-tool-access",
    "mcp__*__notion-get-groups",
    "mcp__*__notion-create-database",
    "mcp__*__notion-delete-databases",
    "mcp__*__notion-update-data-source",
    "mcp__*__notion-convert-to-meetings-database",
    "mcp__*__notion-delete-comment",
    "mcp__*__notion-set-comment-reaction",
    "mcp__*__notion-update-page-favorites",
    "mcp__*__notion-list-page-backlinks",
    "mcp__*__notion-calendar-list-calendar-resources",
    # Gmail: labels admin, spam, sensitive labels, attachments.
    "mcp__*__*_sensitive_*",
    "mcp__*__*spam*",
    "mcp__*__create_label",
    "mcp__*__update_label",
    "mcp__*__delete_label",
    "mcp__*__download_gmail_attachment",
    # Notion AI's workspace context: large, and loaded upfront by Claude Code.
    "mcp__*__notion-get-context",
    # The local date and time already come with each question.
    "mcp__rubai__current_datetime",
)
# Connectors turned off by default: Claude Docs sends long instructions and
# loads three tools with their full definitions at every step, and a voice
# assistant doesn't write documents.
DISABLED_CONNECTORS = ("Claude Docs",)
# Live token counts are sent at most this often (seconds).
USAGE_EVENT_INTERVAL = 0.15


def run_streaming(
    args: list[str],
    *,
    input: str,  # noqa: A002 - same name as subprocess.run
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    on_line: Callable[[str], None],
) -> SimpleNamespace:
    """Run a command, give each line of its output to on_line as it arrives."""
    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        env=env,
    )
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    try:
        # Read stderr in the background so a chatty process can't block.
        stderr: list[str] = []
        reader = threading.Thread(target=lambda: stderr.append(proc.stderr.read()))
        reader.start()
        proc.stdin.write(input)
        proc.stdin.close()
        for line in proc.stdout:
            on_line(line)
        proc.wait()
        reader.join()
    finally:
        timed_out = not timer.is_alive() and proc.returncode not in (0, None)
        timer.cancel()
    if timed_out:
        raise subprocess.TimeoutExpired(args, timeout)
    return SimpleNamespace(returncode=proc.returncode, stderr="".join(stderr))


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

# Added to the system prompt only when a connector is loaded for the
# conversation (see routing.py): a "bonjour" doesn't pay for it.
CONNECTORS_PROMPT = """

Connected apps (Notion, Gmail...) list their tools by name only: load the one
you need with ToolSearch "select:<exact name>" (several: comma-separated),
never a keyword search, and ask it for little data. Reading is allowed. Before
any change, say in one sentence what you will do: it is blocked until the
user says yes. An app with no tool is not connected."""
PROMPT_FILE = "system-prompt.txt"
CONNECTORS_PROMPT_FILE = "system-prompt-connectors.txt"


class ClaudeCodeBrain:
    backend = "subscription"
    provider = "claude-code"

    def __init__(
        self,
        executable: str | None = None,
        model: str | None = None,
        workdir: Path | None = None,
        runner: Any = None,
        timeout: float = 180,
    ):
        self.executable = executable or shutil.which("claude")
        # None = the default model of your Claude Code / subscription.
        self.model = model if model is not None else settings.model
        self.workdir = Path(workdir or settings.home)
        self.session_id: str | None = None
        # The model that actually answered last (reported by Claude Code).
        self.last_model: str | None = None
        # Tokens of the last answer, and of the whole conversation.
        self.last_usage = Usage()
        self.session_usage = Usage()
        # Number of model calls (steps) of the last answer.
        self.last_steps = 0
        self._last_answer_at = 0.0
        self._idle_seconds = settings.session_idle_minutes * 60
        self.thinking = settings.thinking
        # Connectors loaded in this conversation (see routing.py).
        self.routing = settings.routing
        self.connectors: set[str] = set()
        # True once the conversation needed Notion pages, not only its calendar.
        self.notion_pages = False
        # Context size (tokens) of the last step of the last answer.
        self.last_context = 0
        self._max_context = settings.session_max_tokens
        if runner is None:
            runner = WarmRunner() if settings.warm_claude else run_streaming
        self._runner = runner
        self._timeout = timeout
        # The model of the last question, to start the next process with it.
        self._last_model_asked = self.model
        self._lock = threading.Lock()
        # Tool calls of the current answer written after a sentence: the
        # answer may end after them (see turn_end.py and turn_hook).
        self._spoke_before: dict[str, bool] = {}
        self._spoke_lock = threading.Lock()
        # Ends the conversation after a long pause, ahead of the next question.
        self._idle_timer: threading.Timer | None = None

    # ------------------------------------------------------------ status
    def status(self) -> tuple[bool, str | None]:
        if not self.executable:
            return False, INSTALL_HINT
        return True, None

    @property
    def model_label(self) -> str:
        return self.model or "Claude Code default"

    def models(self) -> list[dict[str, str]]:
        return model_list(MODEL_CHOICES)

    def reset(self) -> None:
        with self._lock:
            self.session_id = None
            self.last_context = 0
            self.session_usage = Usage()
            self.connectors = set()
            self.notion_pages = False
            self.prewarm()

    def close(self) -> None:
        """Stop the Claude Code process kept open, if any."""
        if self._idle_timer:
            self._idle_timer.cancel()
        close = getattr(self._runner, "close", None)
        if close:
            close()

    def export_state(self) -> dict[str, Any]:
        """The conversation (Claude Code keeps it; we only need its session id)."""
        with self._lock:
            return {
                "session_id": self.session_id,
                "connectors": sorted(self.connectors),
                "notion_pages": self.notion_pages,
            }

    def import_state(self, state: dict[str, Any] | None) -> None:
        """Continue a saved conversation (None = a new one)."""
        state = state or {}
        with self._lock:
            session_id = state.get("session_id")
            self.session_id = session_id if isinstance(session_id, str) else None
            self.connectors = {
                c for c in state.get("connectors") or [] if c in routing.ROUTES
            }
            self.notion_pages = bool(state.get("notion_pages"))
            self.last_context = 0
            self.session_usage = Usage()
            # A resumed conversation is not reset for being idle.
            self._last_answer_at = time.monotonic()
            self.prewarm()

    # -------------------------------------------------------------- chat
    def ask(
        self,
        text: str,
        model: str | None = None,
        on_event: EventCallback | None = None,
    ) -> str:
        """Ask Claude Code. `model` (opus, sonnet, haiku) overrides the default.

        on_event, if given, receives the token counts live while Claude answers.
        """
        text = text.strip()
        if not text:
            raise BrainError("I didn't hear anything.")
        if not self.executable:
            raise BrainError(INSTALL_HINT)

        with self._lock:
            idle = time.monotonic() - self._last_answer_at
            if self.session_id and self._idle_seconds and idle > self._idle_seconds:
                # Long pause: start fresh instead of re-reading an old history.
                self.session_id = None
            too_long = self._max_context and self.last_context > self._max_context
            # Long history: start fresh rather than re-read it all at each step
            # (but keep it for a "yes" that confirms an action Claude proposed).
            if self.session_id and too_long and not permissions.is_confirmation(text):
                self.session_id = None
            if not self.session_id:
                self.connectors = set()
                self.notion_pages = False
            # Keep the connectors already used: a follow-up question ("and on
            # Tuesday?") may have no keyword, and the cache stays valid.
            self.connectors |= routing.needed_connectors(text)
            self.notion_pages |= routing.needs_notion_pages(text)
            self._prepare_workdir()
            permissions.start_turn(text, self.workdir)
            self._last_model_asked = model or self.model
            try:
                data = self._call(
                    with_current_time(text), model or self.model, on_event
                )
            finally:
                permissions.end_turn(self.workdir)
            self._last_answer_at = time.monotonic()
            self.last_usage = Usage.from_api(data.get("usage"))
            self.last_steps = int(data.get("_steps") or data.get("num_turns") or 0)
            self.last_context = int(data.get("_context") or 0)
            self.session_usage = self.session_usage + self.last_usage
            self.session_id = data.get("session_id") or self.session_id
            self.last_model = _main_model(data) or self.last_model
            reply = (data.get("result") or "").strip() or "..."
        # Get the second process ready for the next question meanwhile.
        threading.Thread(target=self._prewarm_spare, daemon=True).start()
        self._schedule_idle_reset()
        return reply

    def _schedule_idle_reset(self) -> None:
        """After a long pause, start the next conversation in advance.

        Otherwise the first question after the pause pays a Claude Code start.
        """
        if self._idle_timer:
            self._idle_timer.cancel()
        if not self._idle_seconds:
            return
        self._idle_timer = threading.Timer(self._idle_seconds + 1, self._idle_reset)
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def _idle_reset(self) -> None:
        with self._lock:
            idle = time.monotonic() - self._last_answer_at
            if not self.session_id or idle < self._idle_seconds:
                return
            self.session_id = None
            self.connectors = set()
            self.notion_pages = False
            self.last_context = 0
            self.prewarm()

    def _prompt_file(self, connectors: set[str]) -> str:
        """The system prompt, with the connectors paragraph only if needed."""
        if self.routing and not connectors:
            return PROMPT_FILE
        return CONNECTORS_PROMPT_FILE

    def turn_hook(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Claude Code's PostToolUse hook: end the answer after an action?

        Called by POST /api/turn-hook while Claude answers (so without the
        lock ask() holds). An empty answer lets Claude go on.
        """
        tool_use_id = str(payload.get("tool_use_id") or "")
        with self._spoke_lock:
            spoke = self._spoke_before.get(tool_use_id, False)
        if turn_end.ends_turn(
            str(payload.get("tool_name") or ""),
            payload.get("tool_input"),
            payload.get("tool_response"),
            spoke,
        ):
            return {"continue": False, "stopReason": "Done."}
        return {}

    def _command(
        self, model: str | None, connectors: set[str] | None = None
    ) -> tuple[list[str], dict[str, str]]:
        """The command line and environment of the next call to Claude Code.

        connectors: the routed connectors to load (default: this conversation's).
        """
        connectors = self.connectors if connectors is None else connectors
        args = [
            self.executable,
            "-p",
            # One JSON event per line, including partial messages: the token
            # counts can be shown while Claude is still answering.
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--system-prompt-file",
            str(self.workdir / self._prompt_file(connectors)),
            # No built-in tools (shell, files, web) except ToolSearch: with it,
            # the tools of your connectors are only listed by name and loaded
            # when Claude needs one. Without it, Claude Code sends every tool
            # definition of every connector with each request (tens of
            # thousands of tokens, re-sent at each tool round).
            "--tools",
            "ToolSearch",
            # No skills or slash commands listed in the context either.
            "--disable-slash-commands",
            # R.U.B.A.I skills, on top of your claude.ai connectors and
            # user-scope MCP servers, which Claude Code loads by itself.
            "--mcp-config",
            str(self.workdir / "mcp.json"),
            # R.U.B.A.I skills that only read run without asking; the
            # others go through the permission check below, like connectors.
            "--allowedTools",
            *allowed_rubai_tools(),
            "ToolSearch",
            "--max-turns",
            str(MAX_TURNS),
            # Every other tool call is checked by R.U.B.A.I: reading is
            # allowed, changes wait for your "yes".
            "--permission-prompt-tool",
            "mcp__rubai__approve",
            "--effort",
            "low",
        ]
        off = disabled_connectors()
        if self.routing:
            # Connectors this conversation doesn't talk about stay off.
            off += [n for n in routing.ROUTES if n not in connectors and n not in off]
        # Unused connectors are not loaded (no instructions, no tools), and
        # thinking stays off even if "always think" is on in your settings.
        extra_settings = {
            **connector_settings(off),
            "alwaysThinkingEnabled": self.thinking,
        }
        if settings.end_after_action:
            extra_settings["hooks"] = turn_hook_settings(settings.port)
        args += ["--settings", json.dumps(extra_settings)]
        hidden = hidden_tools() + connector_tools(off)
        calendar_only = (
            settings.calendar_fast
            and self.routing
            and connectors == {"Notion"}
            and not self.notion_pages
            and "Notion" not in off
        )
        if calendar_only:
            # Only the calendar tools of Notion, sent at once: no ToolSearch
            # round trip before reading the agenda (about 1.5 s less).
            hidden += notion_calendar_hidden()
        if hidden:
            # Hidden tools are not even listed by name in the context.
            args += ["--disallowedTools", ",".join(hidden)]
        if model:
            args += ["--model", model]
        if self.session_id:
            args += ["--resume", self.session_id]

        env = {k: v for k, v in os.environ.items() if k not in API_BILLING_VARS}
        env.update(LEAN_ENV)
        if not self.thinking:
            # No extended thinking: fewer output tokens, faster answers.
            env["CLAUDE_CODE_DISABLE_THINKING"] = "1"
            env["MAX_THINKING_TOKENS"] = "0"
            # Those only stop Claude Code from asking for thinking; recent
            # models (Haiku 5.5) then think on their own ("adaptive"), which
            # cost ~2 s before the first word. Say "no thinking" explicitly.
            env["CLAUDE_CODE_EXTRA_BODY"] = json.dumps(
                {"thinking": {"type": "disabled"}}
            )
        if calendar_only:
            env["ENABLE_TOOL_SEARCH"] = "false"
        return args, env

    def prewarm(self) -> None:
        """Start Claude Code for the next question now, if it can be kept open.

        With the warm runner (see warm_claude.py), the start-up time of Claude
        Code is then paid while nobody waits, not after you spoke.
        """
        prewarm = getattr(self._runner, "prewarm", None)
        if not prewarm or not self.executable:
            return
        try:
            self._prepare_workdir()
            args, env = self._command(self._last_model_asked)
            prewarm(args, cwd=self.workdir, env=env)
        except OSError as e:
            log.warning("Could not start Claude Code in advance: %s", e)
        self._prewarm_spare()

    def _prewarm_spare(self) -> None:
        """Keep a second process ready with the connectors used most often.

        The first calendar question of a conversation then doesn't wait for
        Claude Code to restart with Notion (about 4 s on a laptop).
        """
        prewarm = getattr(self._runner, "prewarm", None)
        extra = prewarm_connectors() - self.connectors
        if not prewarm or not self.executable or not extra or not self.routing:
            return
        try:
            # No lock: reset() and import_state() call this while holding it.
            args, env = self._command(self._last_model_asked, self.connectors | extra)
            prewarm(args, cwd=self.workdir, env=env, spare=True)
        except (OSError, TypeError) as e:
            log.warning("Could not start a second Claude Code in advance: %s", e)

    def _call(
        self, text: str, model: str | None, on_event: EventCallback | None = None
    ) -> dict[str, Any]:
        args, env = self._command(model)
        meter = UsageMeter()
        result: dict[str, Any] = {}
        other_output: list[str] = []
        last_sent = 0.0

        said_something = False
        # The answer's words, in case it ends right after an action (the
        # final "result" of Claude Code is then empty).
        words: list[str] = []
        # True once the message being written has text (before a tool call).
        message_has_text = False
        with self._spoke_lock:
            self._spoke_before = {}

        def track(event: dict[str, Any]) -> None:
            nonlocal message_has_text
            kind = event.get("type")
            if kind == "message_start":
                message_has_text = False
            elif kind == "content_block_start":
                block = event.get("content_block") or {}
                if block.get("type") == "tool_use" and block.get("id"):
                    with self._spoke_lock:
                        self._spoke_before[block["id"]] = message_has_text
                elif block.get("type") == "text" and words:
                    words.append("\n")
            elif kind == "content_block_delta":
                delta = event.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    words.append(delta["text"])
                    if delta["text"].strip():
                        message_has_text = True

        def stream_text(event: dict[str, Any]) -> None:
            # The words of the answer, as Claude writes them: the page can
            # start speaking the first sentence while the rest is written.
            nonlocal said_something
            kind = event.get("type")
            if kind == "content_block_start" and said_something:
                block = event.get("content_block") or {}
                if block.get("type") == "text":
                    # New text after a tool call: end the previous sentence.
                    on_event({"type": "text", "text": "\n"})
            elif kind == "content_block_delta":
                delta = event.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    said_something = True
                    on_event({"type": "text", "text": delta["text"]})

        def on_line(line: str) -> None:
            nonlocal result, last_sent
            line = line.strip()
            if not line:
                return
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                other_output.append(line)
                return
            if not isinstance(message, dict):
                return
            if message.get("type") == "result" or "is_error" in message:
                result = message
            elif message.get("type") == "stream_event":
                event = message.get("event") or {}
                track(event)
                if on_event:
                    stream_text(event)
                changed = meter.feed(event)
                now = time.monotonic()
                if changed and on_event and now - last_sent >= USAGE_EVENT_INTERVAL:
                    last_sent = now
                    on_event(
                        {
                            "type": "usage",
                            "usage": meter.usage.to_dict(),
                            "steps": meter.steps,
                        }
                    )

        try:
            proc = self._runner(
                args,
                input=text,  # sent on stdin: no quoting issues on Windows
                cwd=self.workdir,
                env=env,
                timeout=self._timeout,
                on_line=on_line,
            )
        except subprocess.TimeoutExpired as e:
            raise BrainError("Claude took too long to answer, try again.") from e
        except OSError as e:
            raise BrainError(f"Could not start Claude Code ({e}).") from e

        if not result:
            detail = (proc.stderr or "\n".join(other_output) or "").strip()
            if "login" in detail.lower() or "auth" in detail.lower():
                raise BrainError(LOGIN_HINT)
            raise BrainError(f"Claude Code error: {detail[:300] or 'no output'}")
        data = result
        data["_context"] = meter.last_context
        # Model calls (num_turns also counts a turn ended by the hook).
        data["_steps"] = meter.steps
        if not (data.get("result") or "").strip():
            # Ended by the hook after an action: the sentence was streamed.
            data["result"] = "".join(words).strip()

        if data.get("subtype") == "error_max_turns":
            raise BrainError(
                "That took too many steps, could you ask something more precise?"
            )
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
        (self.workdir / PROMPT_FILE).write_text(SYSTEM_PROMPT, encoding="utf-8")
        (self.workdir / CONNECTORS_PROMPT_FILE).write_text(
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
                        # The app tools forward their calls to this server.
                        "RUBAI_URL": f"http://127.0.0.1:{settings.port}",
                    },
                    # The app tools are loaded with every question (short,
                    # and cached): no ToolSearch step before driving the app.
                    "alwaysLoad": True,
                }
            }
        }
        (self.workdir / "mcp.json").write_text(
            json.dumps(mcp_config, indent=2), encoding="utf-8"
        )


def turn_hook_settings(port: int) -> dict[str, Any]:
    """Claude Code hook asking R.U.B.A.I whether an action ends the answer.

    An HTTP hook (no program to start): R.U.B.A.I's server answers it, see
    POST /api/turn-hook. Only the tools that act are matched, so reading
    tools cost no request at all.
    """
    names = "|".join(sorted(turn_end.ACTION_TOOLS))
    return {
        "PostToolUse": [
            {
                "matcher": f"mcp__rubai__({names})",
                "hooks": [
                    {
                        "type": "http",
                        "url": f"http://127.0.0.1:{port}/api/turn-hook",
                        "timeout": 5,
                    }
                ],
            }
        ]
    }


def allowed_rubai_tools() -> list[str]:
    """R.U.B.A.I skills Claude Code may run without asking (not confirm=True)."""
    return [f"mcp__rubai__{s.name}" for s in skills.all_skills() if not s.confirm]


def hidden_tools(value: str | None = None) -> list[str]:
    """Tool patterns hidden from Claude: RUBAI_HIDDEN_TOOLS or the default list."""
    value = settings.hidden_tools if value is None else value.strip()
    if not value:
        return list(HIDDEN_TOOLS)
    if value.lower() == "none":
        return []
    return [p.strip() for p in value.split(",") if p.strip()]


def disabled_connectors(value: str | None = None) -> list[str]:
    """Connectors turned off: RUBAI_DISABLED_CONNECTORS or the default list."""
    value = settings.disabled_connectors if value is None else value.strip()
    if not value:
        return list(DISABLED_CONNECTORS)
    if value.lower() == "none":
        return []
    return [n.strip() for n in value.split(",") if n.strip()]


def prewarm_connectors(value: str | None = None) -> set[str]:
    """Connectors kept ready in a second process (RUBAI_PREWARM_CONNECTORS)."""
    value = settings.prewarm_connectors if value is None else value.strip()
    if value.lower() in ("", "none"):
        return set()
    return {n.strip() for n in value.split(",") if n.strip() in routing.ROUTES}


# Calendar tools of the Notion connector that a voice assistant uses.
NOTION_CALENDAR_UNUSED = (
    "notion-calendar-list-coworkers-events",
    "notion-calendar-list-calendar-resources",
    "notion-calendar-list-contacts",
)


def notion_calendar_hidden() -> list[str]:
    """Tool patterns hiding every Notion tool but the calendar ones.

    Built from prefixes (notion-a*, notion-b*, notion-co*...), so a tool Notion
    adds later is hidden too. Claude Code accepts * anywhere in a pattern.
    """
    letters = "abcdefghijklmnopqrstuvwxyz"
    keep = "cal"  # notion-calendar-...
    prefixes = [keep[:i] + c for i in range(len(keep)) for c in letters if c != keep[i]]
    return [f"mcp__*Notion__notion-{p}*" for p in prefixes] + [
        f"mcp__*Notion__{name}" for name in NOTION_CALENDAR_UNUSED
    ]


def connector_settings(names: list[str]) -> dict[str, Any]:
    """Claude Code settings that keep these connectors from loading at all."""
    denied = []
    for name in names:
        # A connector is called "claude.ai Notion" by `claude mcp list` and
        # "claude_ai_Notion" in tool names; a user MCP server keeps its name.
        for variant in (name, f"claude.ai {name}", "claude_ai_" + _slug(name)):
            entry = {"serverName": variant}
            if entry not in denied:
                denied.append(entry)
    return {"deniedMcpServers": denied}


def connector_tools(names: list[str]) -> list[str]:
    """Tool patterns of these connectors, hidden too in case one still loads."""
    patterns = []
    for name in names:
        patterns += [f"mcp__claude_ai_{_slug(name)}__*", f"mcp__{_slug(name)}__*"]
    return patterns


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def with_current_time(text: str, now: datetime | None = None) -> str:
    """Put the local date and time in front of the question.

    Claude doesn't know the time, nor reliably the day of the week. Without it,
    a question like "what do I have on Monday?" costs extra tool rounds (load
    the clock tool, call it), and each round re-reads the whole context. The
    line goes in the message, not the system prompt, so the cached prompt
    stays the same from one question to the next.
    """
    now = now or datetime.now().astimezone()
    offset = now.strftime("%z")
    stamp = f"{now:%A %d %B %Y, %H:%M} (UTC{offset[:3]}:{offset[3:]})"
    return f"[Now: {stamp}]\n{text}"


def _main_model(data: dict[str, Any]) -> str | None:
    """Return the model that wrote most of the answer, from Claude Code's usage."""
    usage = data.get("modelUsage")
    if not isinstance(usage, dict) or not usage:
        return None

    def output_tokens(item: tuple[str, Any]) -> int:
        stats = item[1] if isinstance(item[1], dict) else {}
        return int(stats.get("outputTokens") or stats.get("output_tokens") or 0)

    return max(usage.items(), key=output_tokens)[0]
