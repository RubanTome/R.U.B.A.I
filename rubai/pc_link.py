"""Where the pc_* tools run: on this computer, or on your linked PC.

R.U.B.A.I can run on your laptop or on a server (a home server, a VM...).
When it runs on a server, the computer to control is not the one running
R.U.B.A.I: a small PC agent (rubai/pc_agent.py) runs on the laptop, opens a
connection to the server (laptop -> server, so the laptop opens no port), and
runs the pc_* tools the server sends it.

    voice -> server (brain) -> pc_* tool -> PCLink -> websocket -> PC agent
                                                                 -> pc_tools

The link is protected by a shared secret (RUBAI_PC_TOKEN on both sides), and
the agent refuses an unencrypted link (ws://) except on a private network
(home network, Tailscale, the same machine). See docs/PC_CONTROL.md.

RUBAI_PC_CONTROL picks where the tools run:
  auto   (default) = on the linked PC when one is connected, here otherwise
  local            = always here (R.U.B.A.I runs on the PC it controls)
  remote           = only on the linked PC (R.U.B.A.I runs on a server)
  off              = no pc_* tools at all

Claude Code's MCP process runs the skills outside the server: it forwards
each call to the server (POST /api/pc-tool, from this machine only, with a
secret kept in R.U.B.A.I's work folder).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
import uuid
from typing import Any

import httpx

from . import pc_tools
from .config import settings

log = logging.getLogger("rubai.pc_link")

MODES = {"auto", "local", "remote", "off"}
# The longest tool (pc_run) stops after 60 s; leave room for the trip.
CALL_TIMEOUT = 90
INTERNAL_TOKEN_FILE = "internal-token"
INTERNAL_HEADER = "X-Rubai-Internal"


def mode(value: str | None = None) -> str:
    value = (settings.pc_control_mode if value is None else value).strip().lower()
    aliases = {"true": "auto", "on": "auto", "yes": "auto", "1": "auto", "": "auto"}
    aliases |= {"false": "off", "no": "off", "0": "off"}
    value = aliases.get(value, value)
    return value if value in MODES else "auto"


def pc_token() -> str:
    """Secret shared by the server and the PC agent. Read when needed."""
    return os.getenv("RUBAI_PC_TOKEN", "").strip()


def token_matches(given: str, expected: str | None = None) -> bool:
    expected = pc_token() if expected is None else expected
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


# ------------------------------------------------------- server <-> agent
class PCLink:
    """The server's end of the link: at most one PC agent at a time."""

    def __init__(self, link_mode: str | None = None) -> None:
        self.mode = mode(link_mode)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.websocket: Any = None
        self.agent: dict[str, Any] = {}
        self.pending: dict[str, concurrent.futures.Future[str]] = {}
        self.lock = threading.Lock()

    # -- status
    def connected(self) -> bool:
        return self.websocket is not None

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "linked": self.connected(),
            "pc": self.agent.get("name", "") if self.connected() else "",
            "token_set": bool(pc_token()),
        }

    # -- running a tool
    def run(self, name: str, arguments: dict[str, Any]) -> str:
        if self.mode == "off":
            return "Error: PC control is turned off (RUBAI_PC_CONTROL=off)."
        if self.connected() and self.mode in {"auto", "remote"}:
            return self.call_agent(name, arguments)
        if self.mode == "remote":
            return (
                "Error: the user's PC is not linked. On the PC, start the agent: "
                "python -m rubai.pc_agent (see docs/PC_CONTROL.md)."
            )
        return pc_tools.execute(name, arguments)

    def call_agent(self, name: str, arguments: dict[str, Any]) -> str:
        """Send one tool call to the agent and wait for its answer (worker thread)."""
        websocket, loop = self.websocket, self.loop
        if websocket is None or loop is None:
            return "Error: the user's PC just disconnected."
        call_id = uuid.uuid4().hex
        future: concurrent.futures.Future[str] = concurrent.futures.Future()
        with self.lock:
            self.pending[call_id] = future
        message = {"type": "call", "id": call_id, "tool": name, "arguments": arguments}
        try:
            asyncio.run_coroutine_threadsafe(
                websocket.send_text(json.dumps(message)), loop
            ).result(10)
            return future.result(CALL_TIMEOUT)
        except concurrent.futures.TimeoutError:
            return "Error: the user's PC did not answer in time."
        except Exception as e:  # noqa: BLE001 - a broken link is reported, not raised
            return f"Error: the link to the user's PC failed ({e})."
        finally:
            with self.lock:
                self.pending.pop(call_id, None)

    # -- the websocket endpoint (server event loop)
    async def serve(self, websocket: Any) -> None:
        """Handle one agent connection, from the handshake to the end."""
        auth = websocket.headers.get("authorization", "")
        given = auth.removeprefix("Bearer ").strip()
        if self.mode in {"off", "local"} or not token_matches(given):
            # 1008 = policy violation: wrong or missing secret, or link disabled.
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            hello = json.loads(await asyncio.wait_for(websocket.receive_text(), 10))
        except Exception:  # noqa: BLE001 - no hello in time, or bad JSON
            await _quiet_close(websocket, 1008)
            return
        previous = self.websocket
        self.loop = asyncio.get_running_loop()
        self.websocket = websocket
        self.agent = {
            "name": str(hello.get("name", "PC"))[:60],
            "os": str(hello.get("os", ""))[:60],
            "since": time.time(),
        }
        log.info("PC linked: %s (%s)", self.agent["name"], self.agent["os"])
        if previous is not None:
            # The newest PC wins (the laptop you just woke up).
            await _quiet_close(previous)
        try:
            while True:
                data = json.loads(await websocket.receive_text())
                if data.get("type") != "result":
                    continue
                with self.lock:
                    future = self.pending.get(str(data.get("id")))
                if future is not None and not future.done():
                    future.set_result(str(data.get("text", "")))
        except Exception:  # noqa: BLE001 - disconnection ends the loop
            pass
        finally:
            if self.websocket is websocket:
                self.websocket = None
                log.info("PC unlinked: %s", self.agent.get("name"))
                with self.lock:
                    for future in self.pending.values():
                        if not future.done():
                            future.set_result("Error: the user's PC disconnected.")


async def _quiet_close(websocket: Any, code: int = 1000) -> None:
    try:
        await websocket.close(code=code)
    except Exception:  # noqa: BLE001
        pass


# Set by the server. None in Claude Code's MCP process.
current: PCLink | None = None


# ------------------------------------------------------- the skills' entry
def dispatch(name: str, arguments: dict[str, Any]) -> str:
    """Run a pc_* tool where it belongs. Called by skills/pc.py."""
    if current is not None:
        return current.run(name, arguments)
    if mode() == "local":
        return pc_tools.execute(name, arguments)
    return _forward(name, arguments)


def _forward(name: str, arguments: dict[str, Any]) -> str:
    """From Claude Code's MCP process: let the server decide where it runs."""
    url = os.environ.get("RUBAI_URL", f"http://127.0.0.1:{settings.port}")
    try:
        res = httpx.post(
            f"{url}/api/pc-tool",
            json={"tool": name, "arguments": arguments},
            headers={INTERNAL_HEADER: read_internal_token()},
            timeout=CALL_TIMEOUT + 10,
        )
        res.raise_for_status()
        return res.json()["text"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return f"Error: R.U.B.A.I's server did not answer ({e})."


# ------------------------------------------------------- internal secret
def create_internal_token() -> str:
    """Written by the server at start; the MCP process proves it is local with it."""
    token = secrets.token_urlsafe(32)
    path = settings.home / INTERNAL_TOKEN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return token


def read_internal_token() -> str:
    try:
        return (settings.home / INTERNAL_TOKEN_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def is_loopback(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return host == "localhost"
