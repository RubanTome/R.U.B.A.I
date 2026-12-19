import json

import httpx

from rubai import providers
from rubai.ollama import OllamaBrain, _from_native, _to_native


class FakeOllama:
    """Answers like Ollama's native API."""

    def __init__(self, *answers, caps=("completion", "tools")):
        self.answers = list(answers)
        self.caps = list(caps)
        self.chats = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "ministral-3:3b",
                            "size": 3_000_000_000,
                            "digest": "abc",
                            "details": {
                                "family": "mistral3",
                                "parameter_size": "3.8B",
                                "quantization_level": "Q4_K_M",
                            },
                        }
                    ]
                },
            )
        if path == "/api/show":
            return httpx.Response(200, json={"capabilities": self.caps})
        if path == "/api/pull":
            lines = [
                {"status": "pulling manifest"},
                {"status": "downloading", "total": 10, "completed": 5},
                {"status": "success"},
            ]
            return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))
        body = json.loads(request.content)
        self.chats.append(body)
        return httpx.Response(200, json=self.answers.pop(0))


def answer(text="", tool_calls=None):
    message = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "model": "ministral-3:3b",
        "message": message,
        "prompt_eval_count": 120,
        "eval_count": 8,
    }


def make_brain(server, tmp_path, **kwargs):
    return OllamaBrain(
        base_url="http://ollama.test/v1",
        model="",
        http=httpx.Client(transport=httpx.MockTransport(server.handler)),
        workdir=tmp_path,
        **kwargs,
    )


def test_lists_installed_models_with_details(tmp_path):
    brain = make_brain(FakeOllama(), tmp_path)
    assert brain.status() == (True, None)
    [model] = brain.model_details()
    assert model["id"] == "ministral-3:3b"
    assert model["parameters"] == "3.8B"
    assert model["tools"] is True
    assert model["thinking"] is False


def test_native_chat_sets_context_and_counts_tokens(tmp_path):
    server = FakeOllama(answer("Bonjour Ruben."), caps=("completion", "thinking"))
    brain = make_brain(server, tmp_path, num_ctx=16384)
    assert brain.ask("Salut") == "Bonjour Ruben."
    body = server.chats[0]
    assert body["options"] == {"num_ctx": 16384}
    assert body["think"] is False
    # The model can't use tools: none are sent.
    assert "tools" not in body
    assert brain.last_usage.total == 128


def test_native_tool_round_trip(tmp_path):
    server = FakeOllama(
        answer(
            tool_calls=[{"function": {"name": "current_datetime", "arguments": {}}}]
        ),
        answer("Il est midi."),
    )
    brain = make_brain(server, tmp_path)
    assert brain.ask("Quelle heure ?") == "Il est midi."
    assert "tools" in server.chats[0]
    second = server.chats[1]["messages"]
    assert second[-2]["tool_calls"][0]["function"]["arguments"] == {}
    assert second[-1]["role"] == "tool"
    assert second[-1]["tool_name"] == "current_datetime"


def test_pull_streams_progress(tmp_path):
    brain = make_brain(FakeOllama(), tmp_path)
    events = list(brain.pull("ministral-3:3b"))
    assert events[-1] == {"status": "success"}
    assert events[1]["completed"] == 5


def test_message_translation_round_trip():
    native = _from_native(
        answer(tool_calls=[{"function": {"name": "x", "arguments": {"a": 1}}}]), "m"
    )
    message = native["choices"][0]["message"]
    assert json.loads(message["tool_calls"][0]["function"]["arguments"]) == {"a": 1}
    back = _to_native([message])
    assert back[0]["tool_calls"][0]["function"]["arguments"] == {"a": 1}


def test_each_provider_keeps_its_model():
    providers.save_model("ollama", "ministral-3:8b")
    providers.save_model("claude-code", "haiku")
    assert providers.saved_model("ollama") == "ministral-3:8b"
    providers.save_model("ollama", "")
    assert providers.saved_model("ollama") == ""
    assert providers.saved_model("claude-code") == "haiku"


def test_pull_is_refused_from_another_site(fake_client):
    from tests.test_server import make_client

    client, _ = make_client(fake_client)
    response = client.post(
        "/api/ollama/pull",
        json={"model": "ministral-3:3b"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    response = client.post(
        "/api/ollama/pull",
        json={"model": "ministral-3:3b"},
        headers={"Host": "evil.example:8000"},
    )
    assert response.status_code == 403


def test_model_picked_in_the_app_is_used_by_default(fake_client):
    from tests.conftest import response, text_block
    from tests.test_server import make_client

    client, brain = make_client(fake_client, response([text_block("Ok")]))
    assert client.post("/api/model", json={"model": "nope"}).status_code == 400
    health = client.post("/api/model", json={"model": "haiku"}).json()
    assert health["selected_model"] == "haiku"
    client.post("/api/chat", json={"text": "Salut"})
    assert brain.client.calls[0]["model"] == "claude-haiku-5-5"
