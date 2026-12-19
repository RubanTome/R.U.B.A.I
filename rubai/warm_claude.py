"""Keep Claude Code running between questions, for faster answers.

Starting `claude -p` takes time before Claude even sees the question: Node.js
starts, the settings are read, the MCP servers (R.U.B.A.I's skills, your
connectors) are started and listed. That is about 2 seconds on a fast Linux
machine, often more on Windows, for every single question.

Instead, R.U.B.A.I starts Claude Code once in "stream-json" input mode: the
process stays open and waits for the next question on its standard input,
with everything already loaded. A new process is only started when the
command line has to change (another model, another set of connectors, a new
conversation) or when the old one stopped. The next one can even be started
in advance (`prewarm`), so it is ready when you speak.

Same answers, same tokens: the conversation is the same Claude Code session,
only the start-up time is gone.
"""

from __future__ import annotations

import atexit
import json
import logging
import queue
import subprocess
import threading
import time
import weakref
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

log = logging.getLogger(__name__)

# Last lines of Claude Code's error output kept, to explain a failure.
STDERR_LINES = 40

_all_runners: weakref.WeakSet[WarmRunner] = weakref.WeakSet()


def split_resume(args: list[str]) -> tuple[list[str], str | None]:
    """The command line without `--resume <id>`, and that id (or None)."""
    base: list[str] = []
    session = None
    skip = False
    for i, arg in enumerate(args):
        if skip:
            skip = False
            continue
        if arg == "--resume" and i + 1 < len(args):
            session = args[i + 1]
            skip = True
            continue
        base.append(arg)
    return base, session


class _Process:
    """One Claude Code process in stream-json mode, with its output read."""

    def __init__(
        self,
        args: list[str],
        cwd: Path,
        env: dict[str, str] | None,
        popen: Callable[..., Any],
    ):
        self.base, self.session = split_resume(args)
        self.cwd = Path(cwd)
        self.env = env
        self.proc = popen(
            [*args, "--input-format", "stream-json"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=cwd,
            env=env,
        )
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.stderr: list[str] = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        except (OSError, ValueError):
            pass
        finally:
            self.lines.put(None)  # the process stopped

    def _read_stderr(self) -> None:
        try:
            for line in self.proc.stderr:
                self.stderr.append(line)
                del self.stderr[:-STDERR_LINES]
        except (OSError, ValueError):
            pass

    def alive(self) -> bool:
        return self.proc.poll() is None

    def fits(self, args: list[str], cwd: Path, env: dict[str, str] | None) -> bool:
        """True if this process can answer a call with this command line."""
        base, session = split_resume(args)
        return (
            self.alive()
            and base == self.base
            and session == self.session
            and Path(cwd) == self.cwd
            and env == self.env
        )

    def stop(self) -> None:
        if self.alive():
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class WarmRunner:
    """Runs Claude Code like `run_streaming`, but keeps the process open.

    Same call as run_streaming: (args, input=, cwd=, env=, timeout=, on_line=),
    returns an object with returncode and stderr.
    """

    def __init__(self, popen: Callable[..., Any] = subprocess.Popen):
        self._popen = popen
        self._process: _Process | None = None
        # A second process ready for another command line (more connectors).
        self._spare: _Process | None = None
        self._lock = threading.Lock()
        _all_runners.add(self)

    def prewarm(
        self,
        args: list[str],
        cwd: Path,
        env: dict[str, str] | None,
        spare: bool = False,
    ) -> None:
        """Start the process for the next question now, if it isn't running.

        spare=True keeps it as a second process, next to the current one: the
        next question uses whichever fits its command line.
        """
        with self._lock:
            for process in (self._process, self._spare):
                if process and process.fits(args, cwd, env):
                    return
            if spare:
                if self._spare:
                    self._spare.stop()
                self._spare = _Process(args, cwd, env, self._popen)
            else:
                self._replace(args, cwd, env)

    def close(self) -> None:
        with self._lock:
            for process in (self._process, self._spare):
                if process:
                    process.stop()
            self._process = None
            self._spare = None

    def _replace(
        self, args: list[str], cwd: Path, env: dict[str, str] | None
    ) -> _Process:
        if self._process:
            # Stopped in the background: the new one starts at once.
            _stop_later(self._process)
        self._process = None
        self._process = _Process(args, cwd, env, self._popen)
        return self._process

    def __call__(
        self,
        args: list[str],
        *,
        input: str,  # noqa: A002 - same name as subprocess.run
        cwd: Path,
        env: dict[str, str] | None,
        timeout: float,
        on_line: Callable[[str], None],
    ) -> SimpleNamespace:
        with self._lock:
            process = self._process
            if not (process and process.fits(args, cwd, env)):
                if self._spare and self._spare.fits(args, cwd, env):
                    # The spare one was ready for this command line.
                    if self._process:
                        _stop_later(self._process)
                    self._process, self._spare = self._spare, None
                    process = self._process
                else:
                    process = self._replace(args, cwd, env)
            message = {"type": "user", "message": {"role": "user", "content": input}}
            try:
                process.proc.stdin.write(json.dumps(message) + "\n")
                process.proc.stdin.flush()
            except OSError:
                # It stopped while waiting: start again once.
                process = self._replace(args, cwd, env)
                process.proc.stdin.write(json.dumps(message) + "\n")
                process.proc.stdin.flush()

            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                try:
                    line = process.lines.get(timeout=max(left, 0.01))
                except queue.Empty:
                    process.proc.kill()
                    self._process = None
                    raise subprocess.TimeoutExpired(args, timeout) from None
                if line is None:
                    # The process ended without an answer: report it as
                    # run_streaming does (the caller reads stderr).
                    process.proc.wait()
                    self._process = None
                    return SimpleNamespace(
                        returncode=process.proc.returncode,
                        stderr="".join(process.stderr),
                    )
                on_line(line)
                result = _result(line)
                if result is not None:
                    # Same conversation next time: `--resume <this session>`.
                    session = result.get("session_id")
                    if isinstance(session, str):
                        process.session = session
                    if self._spare:
                        # It loaded the conversation before this answer.
                        _stop_later(self._spare)
                        self._spare = None
                    return SimpleNamespace(returncode=0, stderr="")


def _stop_later(process: _Process) -> None:
    """Stop a process without making the caller wait for it."""
    threading.Thread(target=process.stop, daemon=True).start()


def _result(line: str) -> dict[str, Any] | None:
    """The final event of an answer, or None for any other line."""
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        return None
    if isinstance(message, dict) and message.get("type") == "result":
        return message
    return None


@atexit.register
def _close_all() -> None:
    for runner in list(_all_runners):
        runner.close()
