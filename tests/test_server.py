from fastapi.testclient import TestClient

from rubai.brain import ApiBrain as Brain
from rubai.server import create_app
from rubai.stt import TranscriptionError
from tests.conftest import response, text_block


class FakeTranscriber:
    model_size = "tiny"
    ready = True

    def transcribe(self, audio):
        if not audio:
            raise TranscriptionError("No audio received.")
        return f"heard {len(audio)} bytes"


def make_client(fake_client, *responses):
    brain = Brain(client=fake_client(*responses))
    return TestClient(create_app(brain, FakeTranscriber())), brain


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


def test_chat(fake_client):
    client, _ = make_client(fake_client, response([text_block("Hello Ruben")]))
    res = client.post("/api/chat", json={"text": "Hi"})
    assert res.status_code == 200
    assert res.json() == {"reply": "Hello Ruben", "model": "claude-opus-5-5"}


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
    assert res.json() == {"text": "heard 5 bytes"}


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
