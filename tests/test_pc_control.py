"""PC control: app matching, opening rules, secrets, files, keys, Spotify."""

import json
import time
from pathlib import Path

import httpx
import pytest

from rubai import pc_control, skills, spotify
from rubai.pc_control import App, PCError


@pytest.fixture
def launched(monkeypatch):
    calls = []
    monkeypatch.setattr(pc_control, "launch", calls.append)
    monkeypatch.setattr(pc_control.webbrowser, "open", calls.append)
    return calls


APPS = [
    App("Spotify", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"),
    App("Word", "Microsoft.Office.WINWORD.EXE.15"),
    App("WordPad", "Microsoft.Windows.WordPad"),
    App("Visual Studio Code", "Microsoft.VisualStudioCode"),
    App("Calculatrice", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
]


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("spotify", "Spotify"),
        ("Spotify", "Spotify"),
        ("word", "Word"),
        ("visual studio", "Visual Studio Code"),
        ("calculatrice", "Calculatrice"),
        ("spotifi", "Spotify"),
    ],
)
def test_find_app(spoken, expected):
    assert pc_control.find_app(spoken, APPS).name == expected


def test_find_app_unknown():
    assert pc_control.find_app("photoshop", APPS) is None


def test_open_app_uses_start_menu_id(monkeypatch, launched):
    monkeypatch.setattr(pc_control, "SYSTEM", "Windows")
    monkeypatch.setattr(pc_control, "installed_apps", lambda: APPS)
    assert pc_control.open_target("Spotify") == "Opened Spotify."
    assert launched == [
        "shell:AppsFolder\\SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"
    ]


def test_open_app_falls_back_to_uri(monkeypatch, launched):
    monkeypatch.setattr(pc_control, "SYSTEM", "Windows")
    monkeypatch.setattr(pc_control, "installed_apps", lambda: [])
    pc_control.open_target("paramètres")
    assert launched == ["ms-settings:"]


def test_open_unknown_app(monkeypatch, launched):
    monkeypatch.setattr(pc_control, "installed_apps", lambda: [])
    with pytest.raises(PCError, match="No app"):
        pc_control.open_target("photoshop")


@pytest.mark.parametrize(
    ("target", "url"),
    [
        ("youtube.com", "https://youtube.com"),
        ("https://claude.ai/new", "https://claude.ai/new"),
        ("www.google.fr", "https://www.google.fr"),
    ],
)
def test_open_website(target, url, launched):
    pc_control.open_target(target)
    assert launched == [url]


def test_open_known_folder(launched, monkeypatch, tmp_path):
    monkeypatch.setattr(pc_control.Path, "home", lambda: tmp_path)
    (tmp_path / "Downloads").mkdir()
    pc_control.open_target("Téléchargements")
    assert launched == [str(tmp_path / "Downloads")]


def test_safe_uri_opens_but_unknown_scheme_is_refused(launched):
    pc_control.open_target("spotify:search:daft punk")
    assert launched == ["spotify:search:daft%20punk"]
    with pytest.raises(PCError):
        pc_control.open_target("javascript:alert(1)")
    with pytest.raises(PCError):
        pc_control.open_target("file:///etc/passwd")


def test_programs_and_secrets_are_not_opened(tmp_path, launched):
    script = tmp_path / "setup.bat"
    script.write_text("echo hi")
    with pytest.raises(PCError, match="pc_run"):
        pc_control.open_target(str(script))
    key = tmp_path / ".ssh" / "id_ed25519"
    key.parent.mkdir()
    key.write_text("secret")
    with pytest.raises(PCError, match="secrets"):
        pc_control.open_target(str(key))
    doc = tmp_path / "cv.pdf"
    doc.write_bytes(b"%PDF")
    pc_control.open_target(str(doc))
    assert launched == [str(doc)]


@pytest.mark.parametrize(
    "path",
    [
        "/home/a/.ssh/config",
        "/home/a/project/.env",
        "/home/a/project/.env.local",
        "/home/a/.rubai/secrets.json",
        "C:/Users/a/AppData/Local/Google/Chrome/User Data/Default/Login Data",
        "/home/a/keys/server.pem",
        "/home/a/id_rsa",
    ],
)
def test_is_secret(path):
    assert pc_control.is_secret(Path(path))


@pytest.mark.parametrize(
    "path", ["/home/a/notes.md", "/home/a/id_rsa.pub", "/home/a/env.txt"]
)
def test_is_not_secret(path):
    assert not pc_control.is_secret(Path(path))


def test_find_and_read_files(tmp_path):
    (tmp_path / "Cours").mkdir()
    (tmp_path / "Cours" / "Rapport de stage final.txt").write_text("Bonjour")
    (tmp_path / "Cours" / "rapport-brouillon.md").write_text("x")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "rapport stage.txt").write_text("x")
    (tmp_path / ".env").write_text("TOKEN=1")

    out = pc_control.find_files("rapport stage", str(tmp_path))
    assert "Rapport de stage final.txt" in out
    assert "brouillon" not in out and "node_modules" not in out
    assert pc_control.find_files("env", str(tmp_path)) == "No file found."

    path = out.split(" | ")[0]
    assert pc_control.read_file(path) == "Bonjour"
    with pytest.raises(PCError, match="secrets"):
        pc_control.read_file(str(tmp_path / ".env"))


def test_read_file_refuses_binary_and_cuts_long_text(tmp_path):
    binary = tmp_path / "a.bin"
    binary.write_bytes(b"\x00\x01" * 10)
    with pytest.raises(PCError, match="not a text"):
        pc_control.read_file(str(binary))
    long = tmp_path / "long.txt"
    long.write_text("a" * 20000)
    text = pc_control.read_file(str(long))
    assert len(text) < 8100 and "cut" in text


def test_parse_keys():
    assert pc_control.parse_keys("ctrl+shift+esc") == [0x11, 0x10, 0x1B]
    assert pc_control.parse_keys("Alt + Tab") == [0x12, 0x09]
    assert pc_control.parse_keys("c+ctrl") == [0x11, ord("C")]
    assert pc_control.parse_keys("f5") == [0x74]
    with pytest.raises(PCError):
        pc_control.parse_keys("ctrl+banana")


def test_utf16_units():
    assert pc_control._utf16_units("é") == [0xE9]
    assert len(pc_control._utf16_units("🎵")) == 2


def test_windows_only_features_fail_clearly(monkeypatch):
    monkeypatch.setattr(pc_control, "SYSTEM", "Linux")
    with pytest.raises(PCError, match="Windows"):
        pc_control.press_keys("ctrl+c")
    with pytest.raises(PCError, match="Windows"):
        pc_control.focus_window("spotify")


def test_run_command():
    out = pc_control.run_command("echo hello")
    assert out.startswith("exit code 0") and "hello" in out
    assert "exit code 3" in pc_control.run_command("exit 3")


def test_pc_skills_and_confirmations():
    names = {s.name: s.confirm for s in skills.all_skills() if s.name.startswith("pc_")}
    assert names == {
        "pc_open": False,
        "pc_play_music": False,
        "pc_media": False,
        "pc_windows": False,
        "pc_find_files": False,
        "pc_read_file": False,
        "pc_keyboard": True,
        "pc_close_app": True,
        "pc_run": True,
    }


def test_pc_run_needs_a_yes(tmp_path):
    from rubai import tools

    text, is_error = tools.run_tool("pc_run", {"command": "echo hi"}, tmp_path)
    assert is_error and "confirmation" in text


def test_skill_errors_are_text(monkeypatch):
    monkeypatch.setattr(pc_control, "installed_apps", lambda: [])
    assert skills.run_skill("pc_open", {"target": "photoshop"}).startswith("Error:")


# ------------------------------------------------------------------ Spotify
def test_spotify_without_setup_opens_search(monkeypatch, launched):
    monkeypatch.delenv("RUBAI_SPOTIFY_CLIENT_ID", raising=False)
    out = spotify.play("Daft Punk One More Time")
    assert launched == ["spotify:search:Daft%20Punk%20One%20More%20Time"]
    assert "clicks play" in out


def _fake_spotify(devices):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            (request.method, request.url.path, request.url.params, request.content)
        )
        if request.url.path == "/v1/search":
            return httpx.Response(
                200,
                json={
                    "tracks": {
                        "items": [
                            {
                                "name": "One More Time",
                                "uri": "spotify:track:abc",
                                "artists": [{"name": "Daft Punk"}],
                            }
                        ]
                    }
                },
            )
        if request.url.path == "/v1/me/player/devices":
            return httpx.Response(
                200, json={"devices": devices.pop(0) if devices else []}
            )
        if request.url.path == "/v1/me/player/play":
            return httpx.Response(204)
        if request.url.path == "/api/token":
            return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def _signed_in(rubai_home, expires_at):
    rubai_home.mkdir(parents=True, exist_ok=True)
    (rubai_home / "spotify.json").write_text(
        json.dumps(
            {"access_token": "tok", "refresh_token": "ref", "expires_at": expires_at}
        )
    )


def test_spotify_plays_on_the_computer(monkeypatch, rubai_home, launched):
    monkeypatch.setenv("RUBAI_SPOTIFY_CLIENT_ID", "cid")
    _signed_in(rubai_home, time.time() + 1000)
    client, calls = _fake_spotify(
        [[{"id": "phone", "type": "Smartphone"}, {"id": "pc", "type": "Computer"}]]
    )
    assert spotify.play("one more time", client=client) == (
        "Playing One More Time by Daft Punk."
    )
    method, path, params, body = calls[-1]
    assert (method, path, params["device_id"]) == ("PUT", "/v1/me/player/play", "pc")
    assert json.loads(body) == {"uris": ["spotify:track:abc"]}
    assert launched == []


def test_spotify_starts_the_app_and_refreshes_token(monkeypatch, rubai_home, launched):
    monkeypatch.setenv("RUBAI_SPOTIFY_CLIENT_ID", "cid")
    monkeypatch.setattr(spotify.time, "sleep", lambda s: None)
    _signed_in(rubai_home, 0)
    client, calls = _fake_spotify([[], [{"id": "pc", "type": "Computer"}]])
    assert spotify.play("one more time", client=client).startswith("Playing")
    assert launched == ["spotify:"]
    assert calls[0][1] == "/api/token"
    saved = json.loads((rubai_home / "spotify.json").read_text())
    assert saved["access_token"] == "new" and saved["refresh_token"] == "ref"


def test_spotify_login_url_and_state(monkeypatch):
    monkeypatch.setenv("RUBAI_SPOTIFY_CLIENT_ID", "cid")
    url = spotify.login_url()
    assert "code_challenge_method=S256" in url and "client_id=cid" in url
    assert "127.0.0.1" in url
    with pytest.raises(spotify.SpotifyError, match="expired"):
        spotify.finish_login("code", "wrong-state")


# ------------------------------------------------------------------ PC link
def test_link_url_and_security(monkeypatch):
    from rubai import pc_agent

    assert pc_agent.link_url("https://rubai.example.com") == (
        "wss://rubai.example.com/api/pc-link"
    )
    assert pc_agent.link_url("http://192.168.1.20:8000/") == (
        "ws://192.168.1.20:8000/api/pc-link"
    )
    assert pc_agent.link_url("rubai.tail1234.ts.net") == (
        "wss://rubai.tail1234.ts.net/api/pc-link"
    )
    pc_agent.check_secure("ws://127.0.0.1:8000/api/pc-link")
    pc_agent.check_secure("ws://192.168.1.20:8000/api/pc-link")
    pc_agent.check_secure("ws://100.101.102.103:8000/api/pc-link")  # Tailscale
    pc_agent.check_secure("wss://8.8.8.8/api/pc-link")
    with pytest.raises(pc_agent.AgentError, match="not encrypted"):
        pc_agent.check_secure("ws://8.8.8.8:8000/api/pc-link")
    pc_agent.check_secure("ws://8.8.8.8:8000/api/pc-link", insecure=True)


def test_link_modes(monkeypatch):
    from rubai import pc_link

    assert pc_link.mode("true") == "auto" and pc_link.mode("false") == "off"
    assert pc_link.mode("REMOTE") == "remote" and pc_link.mode("weird") == "auto"
    remote = pc_link.PCLink("remote")
    assert "not linked" in remote.run("pc_run", {"command": "echo hi"})
    local = pc_link.PCLink("local")
    assert "hi" in local.run("pc_run", {"command": "echo hi"})
    assert "turned off" in pc_link.PCLink("off").run("pc_open", {"target": "x"})


def test_agent_refuses_sensitive_tools_with_no_commands():
    from rubai import pc_tools

    text = pc_tools.execute("pc_run", {"command": "echo hi"}, allow_sensitive=False)
    assert "no-commands" in text
    assert pc_tools.execute("nope", {}).startswith("Error: unknown")


@pytest.fixture
def live_server(monkeypatch):
    """A real R.U.B.A.I server on a free port, with a PC token."""
    import socket
    import threading

    import uvicorn

    from rubai import pc_link, server

    monkeypatch.setenv("RUBAI_PC_TOKEN", "s3cret-token")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    previous = pc_link.current
    app = server.create_app()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # lifespan="off": no Whisper preload thread (it would abort the
    # interpreter at exit, and it downloads a model).
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield app, port
    srv.should_exit = True
    thread.join(5)
    pc_link.current = previous


def test_agent_links_and_runs_tools(live_server, monkeypatch):
    import threading

    from rubai import pc_agent

    app, port = live_server
    link = app.state.pc_link
    stop = threading.Event()
    agent = threading.Thread(
        target=pc_agent.run,
        args=(f"http://127.0.0.1:{port}", "s3cret-token"),
        kwargs={"stop": stop},
        daemon=True,
    )
    agent.start()
    for _ in range(100):
        if link.connected():
            break
        time.sleep(0.05)
    assert link.connected() and link.status()["linked"]

    # The tool runs in the agent, which answers through the link.
    assert "linked-pc" in link.run("pc_run", {"command": "echo linked-pc"})

    # Claude Code's MCP process goes through /api/pc-tool with the local secret.
    res = httpx.post(
        f"http://127.0.0.1:{port}/api/pc-tool",
        json={"tool": "pc_run", "arguments": {"command": "echo via-mcp"}},
        headers={"X-Rubai-Internal": "wrong"},
    )
    assert res.status_code == 403
    from rubai import pc_link

    monkeypatch.setenv("RUBAI_URL", f"http://127.0.0.1:{port}")
    assert "via-mcp" in pc_link._forward("pc_run", {"command": "echo via-mcp"})

    stop.set()
    agent.join(5)
    for _ in range(100):
        if not link.connected():
            break
        time.sleep(0.05)
    assert not link.connected()


def test_agent_with_wrong_token_is_refused(live_server):
    from rubai import pc_agent

    _, port = live_server
    with pytest.raises(pc_agent.AgentError, match="refused"):
        pc_agent.run(f"http://127.0.0.1:{port}", "wrong", once=True)


def test_netbird_counts_as_a_private_network():
    from rubai import pc_agent

    assert pc_agent.is_private_host("homelab.netbird.cloud")
    assert pc_agent.is_private_host("homelab.netbird.selfhosted")
    assert pc_agent.is_private_host("100.92.14.3")
    pc_agent.check_secure("ws://100.92.14.3:8000/api/pc-link")
