from fastapi.testclient import TestClient

from rubai.brain import ApiBrain as Brain
from rubai.server import create_app
from tests.conftest import response, text_block


def make_client(fake_client, *responses):
    brain = Brain(client=fake_client(*responses))
    return TestClient(create_app(brain)), brain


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
    assert res.json() == {"reply": "Hello Ruben"}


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
