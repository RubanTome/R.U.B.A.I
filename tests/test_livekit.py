import asyncio

import pytest

from rubai import livekit_call
from rubai.voice_agent_names import VOICE_ATTRIBUTE


@pytest.fixture
def livekit_env(monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "ws://127.0.0.1:7880")
    monkeypatch.setenv("LIVEKIT_API_KEY", "devkey")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "a-long-enough-secret-for-the-tests-123")


def test_call_mode_is_off_without_settings(monkeypatch):
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert not livekit_call.enabled()
    with pytest.raises(livekit_call.CallUnavailable):
        livekit_call.new_call()


def test_call_token_is_for_one_new_room(livekit_env, monkeypatch):
    api = pytest.importorskip("livekit.api")
    monkeypatch.setenv("RUBAI_LIVEKIT_PUBLIC_URL", "wss://rubai.example.org")
    call = livekit_call.new_call("rubai-jarvis-fr")
    assert call["url"] == "wss://rubai.example.org"
    claims = api.TokenVerifier(
        "devkey", "a-long-enough-secret-for-the-tests-123"
    ).verify(call["token"])
    assert claims.video.room == call["room"]
    assert claims.video.room_join
    assert claims.attributes[VOICE_ATTRIBUTE] == "rubai-jarvis-fr"
    # Another call, another room.
    assert livekit_call.new_call()["room"] != call["room"]


def test_token_endpoint(livekit_env, tmp_path):
    pytest.importorskip("livekit.api")
    from fastapi.testclient import TestClient

    from rubai.conversations import ConversationStore
    from rubai.server import create_app
    from tests.test_server import FakeTranscriber

    class Brain:
        backend = provider = "fake"

    store = ConversationStore(tmp_path / "rubai.db")
    app = create_app(Brain(), FakeTranscriber(), store=store)
    http = TestClient(app)
    ok = http.post("/api/livekit/token", json={"voice": "rubai-jarvis-fr"})
    assert ok.status_code == 200 and ok.json()["token"]
    bad = http.post("/api/livekit/token", json={"voice": "../etc"})
    assert bad.status_code == 400


# The voice agent itself needs the LiveKit agent framework (optional).
def test_agent_reads_the_streamed_answer():
    pytest.importorskip("livekit.agents")
    from rubai import voice_agent

    class FakeResponse:
        async def aiter_text(self):
            for chunk in [
                'data: {"type": "text", "text": "Bon',
                'jour."}\n\n',
                'data: {"type": "done"}\n\n',
            ]:
                yield chunk

    async def collect():
        return [e async for e in voice_agent.read_events(FakeResponse())]

    events = asyncio.run(collect())
    assert events == [{"type": "text", "text": "Bonjour."}, {"type": "done"}]


def test_agent_takes_the_last_user_sentence():
    pytest.importorskip("livekit.agents")
    from livekit.agents import llm

    from rubai import voice_agent

    ctx = llm.ChatContext()
    ctx.add_message(role="user", content="Bonjour")
    ctx.add_message(role="assistant", content="Salut")
    ctx.add_message(role="user", content="Quelle heure est-il ?")
    assert voice_agent.last_user_text(ctx) == "Quelle heure est-il ?"
    assert voice_agent.last_user_text(llm.ChatContext()) == ""
