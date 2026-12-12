from fastapi.testclient import TestClient

from rubai.brain import Brain
from rubai.server import create_app
from tests.conftest import response, text_block


def make_client(fake_client, *responses):
    brain = Brain(client=fake_client(*responses))
    return TestClient(create_app(brain)), brain


def test_health(fake_client):
    client, _ = make_client(fake_client)
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert "date_et_heure" in data["skills"]


def test_page_d_accueil(fake_client):
    client, _ = make_client(fake_client)
    res = client.get("/")
    assert res.status_code == 200
    assert "R.U.B.A.I" in res.text
    assert client.get("/static/app.js").status_code == 200


def test_chat(fake_client):
    client, _ = make_client(fake_client, response([text_block("Bonjour Ruben")]))
    res = client.post("/api/chat", json={"text": "Salut"})
    assert res.status_code == 200
    assert res.json() == {"reply": "Bonjour Ruben"}


def test_chat_vide(fake_client):
    client, _ = make_client(fake_client)
    res = client.post("/api/chat", json={"text": ""})
    assert res.status_code == 400


def test_reset(fake_client):
    client, brain = make_client(fake_client, response([text_block("ok")]))
    client.post("/api/chat", json={"text": "Salut"})
    assert client.post("/api/reset").status_code == 200
    assert brain.history == []
