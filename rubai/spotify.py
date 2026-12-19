"""Play music on Spotify by voice.

Two levels:
- Without any setup, R.U.B.A.I opens the Spotify app on a search for what
  you asked (spotify:search:...). You click play.
- With a Spotify app of your own (free to create, see docs/PC_CONTROL.md) and
  RUBAI_SPOTIFY_CLIENT_ID, R.U.B.A.I signs in once with your account
  (OAuth with PKCE: no client secret to keep) and then finds the song and
  starts it on your computer by itself. Spotify only allows playback
  control for Premium accounts.

The sign-in tokens are kept in ~/.rubai/spotify.json (readable by you only)
and never sent to the browser or the AI.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from . import pc_control
from .config import settings

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"  # noqa: S105 - an URL
API = "https://api.spotify.com/v1"
SCOPES = "user-read-playback-state user-modify-playback-state"
TOKEN_FILE = "spotify.json"
KINDS = ["track", "artist", "album", "playlist"]
DEVICE_WAIT_SECONDS = 10


class SpotifyError(Exception):
    pass


def client_id() -> str:
    return os.getenv("RUBAI_SPOTIFY_CLIENT_ID", "").strip()


def redirect_uri() -> str:
    # Spotify accepts http only for the loopback address 127.0.0.1.
    return f"http://127.0.0.1:{settings.port}/api/spotify/callback"


# --------------------------------------------------------------- sign-in
_pending: dict[str, tuple[str, float]] = {}  # state -> (verifier, time)


def login_url() -> str:
    if not client_id():
        raise SpotifyError(
            "Set RUBAI_SPOTIFY_CLIENT_ID first (see docs/PC_CONTROL.md)."
        )
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    state = secrets.token_urlsafe(24)
    now = time.time()
    for key, (_, made) in list(_pending.items()):
        if now - made > 600:
            del _pending[key]
    _pending[state] = (verifier, now)
    query = {
        "client_id": client_id(),
        "response_type": "code",
        "redirect_uri": redirect_uri(),
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "scope": SCOPES,
        "state": state,
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(query)}"


def finish_login(code: str, state: str, client: httpx.Client | None = None) -> None:
    pending = _pending.pop(state or "", None)
    if pending is None:
        raise SpotifyError("This sign-in link expired. Start again from R.U.B.A.I.")
    verifier, _ = pending
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(),
        "client_id": client_id(),
        "code_verifier": verifier,
    }
    _save(_token_request(data, client))


def login_on_this_pc(timeout: float = 300) -> None:
    """Sign in from the PC agent, without the R.U.B.A.I server.

    Opens the Spotify page in the browser and catches its answer on the same
    address as the server would (so one redirect URI works for both).
    """
    import webbrowser
    from http.server import BaseHTTPRequestHandler, HTTPServer

    url = login_url()
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server's name
            parts = urllib.parse.urlsplit(self.path)
            if parts.path != "/api/spotify/callback":
                self.send_error(404)
                return
            result.update(dict(urllib.parse.parse_qsl(parts.query)))
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"R.U.B.A.I: you can close this tab.")

        def log_message(self, *args: Any) -> None:
            pass

    try:
        server = HTTPServer(("127.0.0.1", settings.port), Handler)
    except OSError as e:
        raise SpotifyError(
            f"Port {settings.port} is busy: stop R.U.B.A.I on this PC first, "
            "or sign in from its page (/api/spotify/login)."
        ) from e
    server.timeout = 1
    webbrowser.open(url)
    print(f"Sign in to Spotify in your browser (or open {url})", flush=True)
    deadline = time.monotonic() + timeout
    with server:
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if not result.get("code"):
        raise SpotifyError(
            f"Spotify sign-in cancelled ({result.get('error', 'timeout')})."
        )
    finish_login(result["code"], result.get("state", ""))


def _token_request(data: dict[str, str], client: httpx.Client | None) -> dict[str, Any]:
    http = client or httpx.Client(timeout=15)
    try:
        res = http.post(TOKEN_URL, data=data)
    except httpx.HTTPError as e:
        raise SpotifyError(f"Spotify did not answer ({e}).") from e
    if res.status_code != 200:
        raise SpotifyError(f"Spotify refused the sign-in ({res.status_code}).")
    token = res.json()
    token["expires_at"] = time.time() + int(token.get("expires_in", 3600)) - 60
    return token


def _token_path() -> Path:
    return settings.home / TOKEN_FILE


def _save(token: dict[str, Any]) -> None:
    path = _token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    old = _load() or {}
    if "refresh_token" not in token and "refresh_token" in old:
        token["refresh_token"] = old["refresh_token"]
    path.write_text(json.dumps(token), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _load() -> dict[str, Any] | None:
    try:
        return json.loads(_token_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def connected() -> bool:
    return bool(client_id() and _load())


def sign_out() -> None:
    _token_path().unlink(missing_ok=True)


def _access_token(client: httpx.Client | None) -> str:
    token = _load()
    if not token:
        raise SpotifyError("not connected")
    if time.time() < float(token.get("expires_at", 0)):
        return token["access_token"]
    if not token.get("refresh_token"):
        raise SpotifyError("not connected")
    fresh = _token_request(
        {
            "grant_type": "refresh_token",
            "refresh_token": token["refresh_token"],
            "client_id": client_id(),
        },
        client,
    )
    _save(fresh)
    return fresh["access_token"]


# --------------------------------------------------------------- playing
def play(query: str, kind: str = "track", client: httpx.Client | None = None) -> str:
    """Find and play music. Falls back to opening the search in the app."""
    query = (query or "").strip()
    if not query:
        raise pc_control.PCError("Say what to play.")
    kind = kind if kind in KINDS else "track"
    if not connected():
        return _open_search(query)
    http = client or httpx.Client(timeout=15)
    try:
        return _play_with_api(http, query, kind)
    except SpotifyError as e:
        if str(e) == "not connected":
            return _open_search(query)
        raise pc_control.PCError(str(e)) from e


def _open_search(query: str) -> str:
    pc_control.launch("spotify:search:" + urllib.parse.quote(query))
    return (
        f"Spotify is open on the search for {query!r}: the user clicks play. "
        "(Full voice control needs the Spotify sign-in, see the PC control guide.)"
    )


def _api(http: httpx.Client, method: str, path: str, **kwargs: Any) -> httpx.Response:
    headers = {"Authorization": f"Bearer {_access_token(http)}"}
    try:
        return http.request(method, f"{API}{path}", headers=headers, **kwargs)
    except httpx.HTTPError as e:
        raise SpotifyError(f"Spotify did not answer ({e}).") from e


def _play_with_api(http: httpx.Client, query: str, kind: str) -> str:
    res = _api(http, "GET", "/search", params={"q": query, "type": kind, "limit": 1})
    if res.status_code == 401:
        raise SpotifyError("not connected")
    res.raise_for_status()
    items = (res.json().get(f"{kind}s") or {}).get("items") or []
    items = [i for i in items if i]
    if not items:
        return f"Nothing found on Spotify for {query!r}."
    item = items[0]
    label = item.get("name", query)
    artists = ", ".join(a["name"] for a in item.get("artists", [])[:2] if a.get("name"))
    if artists:
        label += f" by {artists}"

    device = _device(http)
    body = {"uris": [item["uri"]]} if kind == "track" else {"context_uri": item["uri"]}
    res = _api(http, "PUT", "/me/player/play", params={"device_id": device}, json=body)
    if res.status_code == 403:
        raise SpotifyError("Spotify only lets Premium accounts start music remotely.")
    if res.status_code >= 400:
        raise SpotifyError(f"Spotify could not play it ({res.status_code}).")
    return f"Playing {label}."


def _device(http: httpx.Client) -> str:
    """The device to play on, starting the Spotify app when none is open."""
    deadline = None
    while True:
        res = _api(http, "GET", "/me/player/devices")
        devices = res.json().get("devices", []) if res.status_code == 200 else []
        if devices:
            active = [d for d in devices if d.get("is_active")]
            computer = [d for d in devices if d.get("type") == "Computer"]
            return (active or computer or devices)[0]["id"]
        if deadline is None:
            pc_control.launch("spotify:")
            deadline = time.monotonic() + DEVICE_WAIT_SECONDS
        elif time.monotonic() > deadline:
            raise SpotifyError(
                "The Spotify app did not show up. Open it, then try again."
            )
        time.sleep(1)
