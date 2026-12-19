from fastapi.testclient import TestClient

from rubai.brain import ApiBrain as Brain
from rubai.server import create_app
from rubai.stt import TranscriptionError
from rubai.tts import SpeechError
from tests.conftest import response, text_block


class FakeTranscriber:
    model_size = "tiny"
    ready = True

    def transcribe(self, audio, partial=False):
        if not audio:
            raise TranscriptionError("No audio received.")
        if partial and audio == b"busy":
            return None
        return f"heard {len(audio)} bytes" + (" so far" if partial else "")


async def fake_synthesize(text, voice):
    if voice == "fr-CA-SylvieNeural":
        raise SpeechError("offline")
    return f"mp3:{voice}:{text}".encode()


async def fake_stream_speech(text, voice):
    if voice == "fr-CA-SylvieNeural":
        raise SpeechError("offline")
    yield b"mp3:"
    yield f"{voice}:{text}".encode()


def make_client(fake_client, *responses):
    brain = Brain(client=fake_client(*responses))
    app = create_app(brain, FakeTranscriber())
    app.state.synthesize = fake_synthesize
    app.state.stream_speech = fake_stream_speech
    return TestClient(app), brain


def test_health(fake_client):
    client, _ = make_client(fake_client)
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert "current_datetime" in data["skills"]
    assert data["language"]
    assert data["backend"] == "api"
    assert data["ready"] is True


def test_home_page(fake_client):
    client, _ = make_client(fake_client)
    res = client.get("/")
    assert res.status_code == 200
    assert "R.U.B.A.I" in res.text
    assert client.get("/static/app.js").status_code == 200
    assert "/static/favicon.svg" in res.text
    for asset in ("logo.svg", "favicon.svg"):
        logo = client.get(f"/static/{asset}")
        assert logo.status_code == 200
        assert logo.headers["content-type"].startswith("image/svg+xml")


def test_chat(fake_client):
    client, _ = make_client(fake_client, response([text_block("Hello Ruben")]))
    res = client.post("/api/chat", json={"text": "Hi"})
    assert res.status_code == 200
    data = res.json()
    assert data["reply"] == "Hello Ruben"
    assert data["model"] == "claude-opus-5-5"
    assert data["usage"]["total"] == 0  # the fake response reports no usage


def test_empty_chat(fake_client):
    client, _ = make_client(fake_client)
    res = client.post("/api/chat", json={"text": ""})
    assert res.status_code == 400


def test_reset(fake_client):
    client, brain = make_client(fake_client, response([text_block("ok")]))
    client.post("/api/chat", json={"text": "Hi"})
    assert client.post("/api/reset").status_code == 200
    assert brain.history == []


def test_default_backend_is_subscription(monkeypatch):
    from rubai import brain as brain_module
    from rubai.claude_code import ClaudeCodeBrain

    assert brain_module.settings.backend == "subscription"
    assert isinstance(brain_module.create_brain(), ClaudeCodeBrain)


def test_transcribe(fake_client):
    client, _ = make_client(fake_client)
    res = client.post(
        "/api/transcribe", files={"audio": ("rec.webm", b"12345", "audio/webm")}
    )
    assert res.status_code == 200
    assert res.json() == {"text": "heard 5 bytes", "skipped": False}


def test_transcribe_empty(fake_client):
    client, _ = make_client(fake_client)
    res = client.post(
        "/api/transcribe", files={"audio": ("rec.webm", b"", "audio/webm")}
    )
    assert res.status_code == 400


def test_health_reports_speech_settings(fake_client):
    client, _ = make_client(fake_client)
    data = client.get("/api/health").json()
    assert data["stt"] in ("auto", "local", "browser")
    assert data["whisper_model"] == "tiny"


def test_speak_returns_mp3(fake_client):
    client, _ = make_client(fake_client)
    res = client.post(
        "/api/speak", json={"text": "Bonjour", "voice": "fr-FR-HenriNeural"}
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/mpeg"
    assert res.content == b"mp3:fr-FR-HenriNeural:Bonjour"


def test_speak_rejects_unknown_voices(fake_client):
    client, _ = make_client(fake_client)
    res = client.post("/api/speak", json={"text": "Bonjour", "voice": "evil"})
    assert res.status_code == 400


def test_speak_reports_service_errors(fake_client):
    client, _ = make_client(fake_client)
    res = client.post(
        "/api/speak", json={"text": "Bonjour", "voice": "fr-CA-SylvieNeural"}
    )
    assert res.status_code == 503


def test_speak_stream_plays_while_it_arrives(fake_client):
    client, _ = make_client(fake_client)
    res = client.get(
        "/api/speak/stream", params={"text": "Bonjour", "voice": "rubai-jarvis-fr"}
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/mpeg"
    assert res.content == b"mp3:rubai-jarvis-fr:Bonjour"
    bad = client.get("/api/speak/stream", params={"text": "a", "voice": "evil"})
    assert bad.status_code == 400
    offline = client.get(
        "/api/speak/stream", params={"text": "a", "voice": "fr-CA-SylvieNeural"}
    )
    assert offline.status_code == 503


def test_health_lists_voices(fake_client):
    client, _ = make_client(fake_client)
    data = client.get("/api/health").json()
    assert data["default_voice"]
    assert any(v["gender"] == "male" for v in data["voices"])


def test_chat_with_a_model_choice(fake_client):
    client, _ = make_client(fake_client, response([text_block("ok")]))
    res = client.post("/api/chat", json={"text": "Hi", "model": "haiku"})
    assert res.json()["model"] == "claude-haiku-5-5"


def test_chat_with_an_unknown_model(fake_client):
    client, _ = make_client(fake_client)
    res = client.post("/api/chat", json={"text": "Hi", "model": "gpt"})
    assert res.status_code == 400


def test_health_lists_models(fake_client):
    client, _ = make_client(fake_client)
    ids = [m["id"] for m in client.get("/api/health").json()["models"]]
    assert ids == ["", "opus", "sonnet", "haiku"]


def test_partial_transcription(fake_client):
    client, _ = make_client(fake_client)
    res = client.post(
        "/api/transcribe",
        files={"audio": ("a.webm", b"abc", "audio/webm")},
        data={"partial": "true"},
    )
    assert res.json() == {"text": "heard 3 bytes so far", "skipped": False}
    res = client.post(
        "/api/transcribe",
        files={"audio": ("a.webm", b"busy", "audio/webm")},
        data={"partial": "true"},
    )
    assert res.json() == {"text": "", "skipped": True}


def read_events(res):
    import json

    return [
        json.loads(line[len("data: ") :])
        for line in res.text.splitlines()
        if line.startswith("data: ")
    ]


def test_chat_stream_sends_usage_then_the_answer(fake_client):
    from types import SimpleNamespace

    answer = response([text_block("Bonjour")])
    answer.usage = SimpleNamespace(input_tokens=7, output_tokens=3)
    client, _ = make_client(fake_client, answer)
    res = client.post("/api/chat/stream", json={"text": "Salut"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    events = read_events(res)
    assert events[0] == {
        "type": "usage",
        "usage": {
            "input": 7,
            "cache_read": 0,
            "cache_write": 0,
            "output": 3,
            "total": 10,
        },
        "steps": 1,
    }
    done = events[-1]
    assert done["type"] == "done"
    assert done["reply"] == "Bonjour"
    assert done["session_usage"]["total"] == 10
    assert done["steps"] == 1
    assert client.get("/api/health").json()["session_usage"]["total"] == 10


def test_chat_stream_errors(fake_client):
    client, _ = make_client(fake_client)
    events = read_events(client.post("/api/chat/stream", json={"text": "  "}))
    assert events == [{"type": "error", "detail": "I didn't hear anything."}]
    res = client.post("/api/chat/stream", json={"text": "Hi", "model": "gpt"})
    assert res.status_code == 400


def test_health_lists_providers(fake_client):
    client, _ = make_client(fake_client)
    data = client.get("/api/health").json()
    assert data["provider"] == "anthropic"
    ids = [p["id"] for p in data["providers"]]
    assert ids == ["claude-code", "anthropic", "ollama", "openai"]
    assert [m["id"] for m in data["models"]] == ["", "opus", "sonnet", "haiku"]


def test_switch_provider(fake_client, rubai_home):
    client, _ = make_client(fake_client)
    res = client.post("/api/provider", json={"provider": "claude-code"})
    assert res.status_code == 200
    assert res.json()["provider"] == "claude-code"
    assert client.app.state.brain.provider == "claude-code"
    assert "claude-code" in (rubai_home / "preferences.json").read_text()

    res = client.post("/api/provider", json={"provider": "skynet"})
    assert res.status_code == 400


def test_chat_rejects_a_model_of_another_provider(fake_client):
    client, _ = make_client(fake_client)
    res = client.post("/api/chat", json={"text": "Hi", "model": "llama3.2"})
    assert res.status_code == 400


def test_pages_and_scripts_are_always_checked(fake_client):
    client, _ = make_client(fake_client)
    for path in ("/", "/static/app.js"):
        res = client.get(path)
        assert res.status_code == 200
        assert res.headers["cache-control"] == "no-cache"
    # Conditional requests still get a cheap "not modified".
    etag = client.get("/static/app.js").headers.get("etag")
    if etag:
        assert (
            client.get("/static/app.js", headers={"If-None-Match": etag}).status_code
            == 304
        )


def test_pages_link_scripts_with_a_content_version(fake_client):
    """An update changes the script URLs, so a stale cache can't mix versions."""
    import hashlib
    import re

    from rubai.server import WEB_DIR

    client, _ = make_client(fake_client)
    for path in ("/", "/brain", "/agent", "/vision"):
        res = client.get(path)
        assert res.status_code == 200
        links = re.findall(r'(?:src|href)="/static/([^"?]+)\?v=(\w+)"', res.text)
        assert any(name == "common.js" for name, _ in links)
        for name, version in links:
            digest = hashlib.sha1((WEB_DIR / name).read_bytes()).hexdigest()
            assert digest.startswith(version)
        assert client.get("/static/common.js?v=" + links[0][1]).status_code == 200


def test_prewarm_uses_the_model_picked_in_the_app(monkeypatch):
    import threading

    from rubai import server

    done = threading.Event()

    class Brain:
        provider = "claude-code"
        backend = "subscription"
        _last_model_asked = None

        def prewarm(self):
            self.model_at_start = self._last_model_asked
            done.set()

    monkeypatch.setattr(server, "selected_model", lambda brain: "haiku")
    brain = Brain()
    server.prewarm(brain)
    assert done.wait(5)
    assert brain.model_at_start == "haiku"


def test_app_commands_are_streamed_and_can_be_followed(fake_client):
    from tests.conftest import tool_use_block

    client, _ = make_client(
        fake_client,
        response([tool_use_block("app_go", {"to": "brain"})], stop_reason="tool_use"),
        response([text_block("Voilà.")]),
    )
    events = read_events(
        client.post("/api/chat/stream", json={"text": "Va dans Brain"})
    )
    ui = [i for i, e in enumerate(events) if e["type"] == "ui"]
    assert events[ui[0]]["command"] == {"do": "navigate", "to": "/brain"}
    assert events[-1]["type"] == "done"
    assert ui[0] < len(events) - 1  # before the answer is over
    # The Brain page reads the rest of the answer after that command.
    rest = read_events(client.get(f"/api/chat/live?from={ui[0] + 1}"))
    assert rest == events[ui[0] + 1 :]
    assert rest[-1]["reply"] == "Voilà."


def test_a_live_answer_can_be_followed_while_it_goes_on():
    import asyncio

    from rubai.server import LiveAnswer

    async def scenario():
        live = LiveAnswer()
        live.add({"n": 1})
        seen = []

        async def reader():
            async for event in live.follow(0):
                seen.append(event["n"])

        task = asyncio.create_task(reader())
        await asyncio.sleep(0.01)
        live.add({"n": 2})
        live.add(None)
        await asyncio.wait_for(task, 1)
        return seen

    assert asyncio.run(scenario()) == [1, 2]


def test_turn_hook_asks_the_brain_from_this_computer_only(fake_client, monkeypatch):
    from rubai import pc_link

    client, brain = make_client(fake_client)
    payload = {"tool_name": "mcp__rubai__pc_open", "tool_use_id": "t1"}
    # The test client is not a loopback address: refused.
    assert client.post("/api/turn-hook", json=payload).status_code == 403

    monkeypatch.setattr(pc_link, "is_loopback", lambda host: True)
    # A brain without the hook (Claude API): Claude goes on.
    assert client.post("/api/turn-hook", json=payload).json() == {}
    brain.turn_hook = lambda p: {"continue": False} if p["tool_use_id"] else {}
    assert client.post("/api/turn-hook", json=payload).json() == {"continue": False}
