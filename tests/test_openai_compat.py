import json

import httpx
import pytest

from rubai import permissions, skills
from rubai.brain import BrainError
from rubai.openai_compat import OpenAICompatBrain


class FakeServer:
    """Answers like an OpenAI-compatible server (Ollama, OpenRouter...)."""

    def __init__(self, *answers, models=("llama3.2", "qwen3")):
        self.answers = list(answers)
        self.models = models
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            if self.models is None:
                return httpx.Response(404, json={"error": "no list"})
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        body = json.loads(request.content)
        self.requests.append(body)
        answer = self.answers.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json=answer)


def reply(text="", tool_calls=None, usage=None, model="qwen3"):
    message = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "model": model,
        "choices": [{"message": message}],
        "usage": usage or {"prompt_tokens": 100, "completion_tokens": 10},
    }


def call(name, arguments="{}", id="call_1"):
    return {
        "id": id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def make(server, **kwargs):
    http = httpx.Client(transport=httpx.MockTransport(server.handler))
    options = {"provider": "ollama", "label": "Ollama", "base_url": "http://x/v1"}
    return OpenAICompatBrain(**{**options, **kwargs}, http=http)


def test_simple_answer_uses_the_first_model():
    server = FakeServer(reply("Salut Ruben"))
    brain = make(server)

    assert brain.ask("Bonjour") == "Salut Ruben"
    sent = server.requests[0]
    assert sent["model"] == "llama3.2"
    assert sent["messages"][0]["role"] == "system"
    assert sent["messages"][-1] == {"role": "user", "content": "Bonjour"}
    assert "current_datetime" in [t["function"]["name"] for t in sent["tools"]]
    assert brain.last_usage.input == 100 and brain.last_usage.output == 10
    assert brain.status() == (True, None)


def test_models_and_choice():
    brain = make(FakeServer(reply("ok")))
    assert [m["id"] for m in brain.models()] == ["", "llama3.2", "qwen3"]
    assert brain.accepts_model("qwen3")
    assert not brain.accepts_model("gpt-9")
    brain.ask("hi", model="qwen3")


def test_configured_models_are_offered_first():
    brain = make(FakeServer(models=None), model="a/one, b/two")
    assert brain.model == "a/one"
    assert [m["id"] for m in brain.models()] == ["", "a/one", "b/two"]
    assert brain.status() == (True, None)


def test_runs_a_skill_and_sends_the_result_back():
    server = FakeServer(
        reply(tool_calls=[call("current_datetime")]),
        reply("Il est midi."),
    )
    brain = make(server)

    assert brain.ask("Quelle heure ?") == "Il est midi."
    tool_message = server.requests[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call_1"
    assert "timezone" in tool_message["content"]
    assert brain.last_steps == 2


def test_arguments_as_an_object_like_ollama():
    server = FakeServer(
        reply(tool_calls=[{"function": {"name": "current_datetime", "arguments": {}}}]),
        reply("ok"),
    )
    assert make(server).ask("heure") == "ok"


def test_thinking_is_not_read_aloud():
    brain = make(FakeServer(reply("<think>hmm, the user...</think>\nBonjour !")))
    assert brain.ask("Salut") == "Bonjour !"


def test_model_without_tools_answers_without_them():
    server = FakeServer(
        httpx.Response(
            400, json={"error": {"message": "model does not support tools"}}
        ),
        reply("ok"),
        reply("encore"),
    )
    brain = make(server)
    assert brain.ask("Salut") == "ok"
    assert "tools" not in server.requests[1]
    brain.ask("Et ?")
    assert "tools" not in server.requests[2]


def test_unreachable_server_gives_a_hint():
    def refuse(request):
        raise httpx.ConnectError("refused")

    brain = OpenAICompatBrain(
        provider="ollama",
        label="Ollama",
        base_url="http://x/v1",
        http=httpx.Client(transport=httpx.MockTransport(refuse)),
        model="qwen3",
    )
    ready, hint = brain.status()
    assert not ready and "ollama.com" in hint
    with pytest.raises(BrainError, match="ollama.com"):
        brain.ask("Salut")
    assert brain.history == []


def test_unknown_model_suggests_ollama_pull():
    server = FakeServer(httpx.Response(404, json={"error": "model 'x' not found"}))
    with pytest.raises(BrainError, match="ollama pull x"):
        make(server).ask("Salut", model="x")


def test_not_configured():
    brain = OpenAICompatBrain(
        provider="openai", label="OpenAI-compatible", base_url="", setup_hint="Set it"
    )
    assert brain.status() == (False, "Set it")
    with pytest.raises(BrainError, match="Set it"):
        brain.ask("Salut")


def test_api_key_is_sent():
    server = FakeServer(reply("ok"))
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return server.handler(request)

    brain = OpenAICompatBrain(
        provider="openai",
        label="OpenRouter",
        base_url="http://x/v1",
        api_key="sk-test",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    brain.ask("hi")
    assert set(seen) == {"Bearer sk-test"}


def test_history_and_state_round_trip():
    server = FakeServer(reply("un"), reply("deux"))
    brain = make(server)
    brain.ask("premier")
    state = brain.export_state()
    json.dumps(state)  # must be plain JSON

    other = make(server)
    other.import_state(state)
    other.ask("second")
    roles = [m["role"] for m in server.requests[1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    other.import_state(None)
    assert other.history == []


@pytest.fixture
def risky_skill():
    calls = []

    @skills.skill(name="send_note", description="Send a note.", confirm=True)
    def send_note() -> str:
        calls.append(1)
        return "sent"

    yield calls
    skills._REGISTRY.pop("send_note")


def test_skill_that_changes_something_waits_for_yes(risky_skill, rubai_home):
    server = FakeServer(
        reply(tool_calls=[call("send_note")]),
        reply("Je dois envoyer la note, je confirme ?"),
        reply(tool_calls=[call("send_note")]),
        reply("Envoyée."),
    )
    brain = make(server, workdir=rubai_home)

    brain.ask("Envoie la note")
    assert risky_skill == []
    refused = server.requests[1]["messages"][-1]["content"]
    assert "confirmation" in refused
    assert (rubai_home / permissions.PENDING_FILE).exists()

    assert brain.ask("oui") == "Envoyée."
    assert risky_skill == [1]
    assert not (rubai_home / permissions.APPROVAL_FILE).exists()


def test_an_action_said_first_ends_the_answer(monkeypatch):
    monkeypatch.setattr(skills.get_skill("app_go"), "run", lambda to: "Showing it.")
    server = FakeServer(reply("Voilà.", tool_calls=[call("app_go", '{"to": "brain"}')]))
    brain = make(server)
    assert brain.ask("Montre le cerveau") == "Voilà."
    assert len(server.requests) == 1


def test_an_action_without_a_sentence_goes_on(monkeypatch):
    monkeypatch.setattr(skills.get_skill("app_go"), "run", lambda to: "Showing it.")
    server = FakeServer(
        reply(tool_calls=[call("app_go", '{"to": "brain"}')]), reply("Voilà.")
    )
    assert make(server).ask("Montre le cerveau") == "Voilà."
    assert len(server.requests) == 2
