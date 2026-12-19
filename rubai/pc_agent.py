"""The PC agent: lets a R.U.B.A.I server control this computer.

Run it on the laptop you talk to R.U.B.A.I from, when R.U.B.A.I itself runs
on a server:

    python -m rubai.pc_agent --server https://rubai.example.ts.net

The agent opens a connection to the server (so this computer opens no port),
says hello with the shared secret (RUBAI_PC_TOKEN, the same on both sides),
then waits for pc_* tool calls and runs them here (rubai/pc_tools.py). If the
link drops, it reconnects by itself.

Safety:
- the secret is checked by the server before anything else;
- an unencrypted link (ws:// or http://) is refused unless the server is on
  a private network (home network, Tailscale, NetBird, this machine): use https:// or
  wss:// otherwise, or --insecure if you really know why;
- --no-commands refuses typing, closing apps and shell commands, whatever
  the server asks.

Other commands:
    python -m rubai.pc_agent --new-token       # print a new random secret
    python -m rubai.pc_agent --spotify-login   # let this PC start music
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import platform
import secrets
import socket
import sys
import threading
import urllib.parse
from typing import Any

from . import pc_tools

log = logging.getLogger("rubai.pc_agent")

LINK_PATH = "/api/pc-link"
MAX_BACKOFF = 60
# 100.64.0.0/10 = Tailscale (and other carrier-grade NAT) addresses.
# Addresses of private networks between your devices: Tailscale and NetBird
# both use this range.
MESH_NETWORK = ipaddress.ip_network("100.64.0.0/10")


class AgentError(Exception):
    pass


def link_url(server: str) -> str:
    """'https://host:8000' -> 'wss://host:8000/api/pc-link'."""
    server = server.strip().rstrip("/")
    if "://" not in server:
        server = "https://" + server
    parts = urllib.parse.urlsplit(server)
    scheme = {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"}.get(parts.scheme)
    if scheme is None or not parts.hostname:
        raise AgentError(f"Not a server address: {server!r}.")
    path = parts.path if parts.path.endswith(LINK_PATH) else parts.path + LINK_PATH
    return urllib.parse.urlunsplit((scheme, parts.netloc, path, "", ""))


def is_private_host(host: str) -> bool:
    """True for this machine, a home network, Tailscale, NetBird or .local."""
    if host in {"localhost"} or host.endswith(
        (
            ".local",
            ".ts.net",
            ".netbird.cloud",
            ".netbird.selfhosted",
            ".lan",
            ".home.arpa",
        )
    ):
        return True
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not (ip.is_private or ip.is_loopback or ip in MESH_NETWORK):
            return False
    return bool(addresses)


def check_secure(url: str, insecure: bool = False) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "wss" or insecure:
        return
    if not is_private_host(parts.hostname or ""):
        raise AgentError(
            f"{parts.hostname} is on the internet and the link is not encrypted. "
            "Use an https:// address (or Tailscale / NetBird), or --insecure."
        )


def hello(no_commands: bool) -> dict[str, Any]:
    return {
        "type": "hello",
        "name": platform.node() or "PC",
        "os": f"{platform.system()} {platform.release()}",
        "no_commands": no_commands,
    }


def handle(message: str, send, no_commands: bool) -> None:
    """Run one call from the server and send the answer back."""
    try:
        data = json.loads(message)
    except ValueError:
        return
    if data.get("type") != "call":
        return
    tool = str(data.get("tool", ""))
    log.info("Running %s", tool)
    text = pc_tools.execute(
        tool, data.get("arguments") or {}, allow_sensitive=not no_commands
    )
    send(json.dumps({"type": "result", "id": data.get("id"), "text": text}))


def run(
    server: str,
    token: str,
    no_commands: bool = False,
    insecure: bool = False,
    once: bool = False,
    stop: threading.Event | None = None,
) -> None:
    """Stay linked to the server until stopped (Ctrl+C)."""
    from websockets.exceptions import ConnectionClosed, InvalidStatus
    from websockets.sync.client import connect

    url = link_url(server)
    check_secure(url, insecure)
    if not token:
        raise AgentError("Set RUBAI_PC_TOKEN (the same secret as on the server).")
    stop = stop or threading.Event()
    backoff = 1.0
    while not stop.is_set():
        try:
            with connect(
                url,
                additional_headers={"Authorization": f"Bearer {token}"},
                open_timeout=10,
                ping_interval=20,
                ping_timeout=20,
                max_size=2**20,
            ) as websocket:
                websocket.send(json.dumps(hello(no_commands)))
                log.info("Linked to %s. R.U.B.A.I can now use this PC.", url)
                print(f"Linked to {url}. Ctrl+C to stop.", flush=True)
                backoff = 1.0
                lock = threading.Lock()

                def send(text: str, ws=websocket, lock=lock) -> None:
                    with lock:
                        try:
                            ws.send(text)
                        except ConnectionClosed:
                            pass

                while not stop.is_set():
                    try:
                        message = websocket.recv(timeout=1)
                    except TimeoutError:
                        continue
                    # One thread per call: a long command doesn't block music.
                    threading.Thread(
                        target=handle, args=(message, send, no_commands), daemon=True
                    ).start()
        except InvalidStatus as e:
            status = e.response.status_code
            if status in {401, 403}:
                raise AgentError(
                    "The server refused the link: check RUBAI_PC_TOKEN on both sides "
                    "(and RUBAI_PC_CONTROL is not local or off on the server)."
                ) from e
            log.warning("Server answered %s", status)
        except ConnectionClosed as e:
            if e.rcvd and e.rcvd.code == 1008:
                raise AgentError(
                    "The server refused the link: check RUBAI_PC_TOKEN on both sides "
                    "(and RUBAI_PC_CONTROL is not local or off on the server)."
                ) from e
            log.warning("Link closed, reconnecting.")
        except (OSError, TimeoutError) as e:
            log.warning("Server unreachable (%s), retrying in %.0f s.", e, backoff)
        if once or stop.is_set():
            return
        stop.wait(backoff)
        backoff = min(backoff * 2, MAX_BACKOFF)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rubai.pc_agent",
        description="Let a R.U.B.A.I server control this computer.",
    )
    parser.add_argument(
        "--server",
        default=os.getenv("RUBAI_SERVER", ""),
        help="address of the R.U.B.A.I server (or RUBAI_SERVER)",
    )
    parser.add_argument(
        "--no-commands",
        action="store_true",
        help="refuse typing, closing apps and shell commands",
    )
    parser.add_argument(
        "--insecure", action="store_true", help="allow an unencrypted internet link"
    )
    parser.add_argument("--new-token", action="store_true", help="print a new secret")
    parser.add_argument(
        "--spotify-login", action="store_true", help="sign in to Spotify on this PC"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    if args.new_token:
        print(secrets.token_urlsafe(32))
        return 0
    if args.spotify_login:
        from . import spotify

        try:
            spotify.login_on_this_pc()
        except spotify.SpotifyError as e:
            print(e, file=sys.stderr)
            return 1
        print("Spotify is connected on this PC.")
        return 0
    if not args.server:
        parser.error("give --server (or set RUBAI_SERVER)")
    # Read here, never printed or logged.
    token = os.getenv("RUBAI_PC_TOKEN", "").strip()
    try:
        run(args.server, token, args.no_commands, args.insecure)
    except AgentError as e:
        print(e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
