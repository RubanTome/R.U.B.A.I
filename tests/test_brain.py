import anthropic
import httpx
import pytest

from rubai.brain import ApiBrain as Brain
from rubai.brain import BrainError
from tests.conftest import response, text_block, tool_use_block


def test_simple_answer(fake_client):
    client = fake_client(response([text_block("Hi Ruben!")]))
    brain = Brain(client=client)

    assert brain.ask("Hello") == "Hi Ruben!"
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["messages"] == [{"role": "user", "content": "Hello"}]
    assert call["fallbacks"] == "default"
    assert "current_datetime" in [t["name"] for t in call["tools"]]


def test_history_is_kept(fake_client):
    client = fake_client(response([text_block("One")]), response([text_block("Two")]))
    brain = Brain(client=client)
    brain.ask("first")
    brain.ask("second")

    roles = [m["role"] for m in client.calls[1]["messages"]]
    assert roles == ["user", "assistant", "user"]


def test_uses_a_skill(fake_client):
    client = fake_client(
        response([tool_use_block("current_datetime")], stop_reason="tool_use"),
        response([text_block("It is noon.")]),
    )
    brain = Brain(client=client)

    assert brain.ask("What time is it?") == "It is noon."
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "toolu_1"
    assert "timezone" in tool_result["content"]


def test_unknown_skill_returns_an_error_to_claude(fake_client):
    client = fake_client(
        response([tool_use_block("does_not_exist")], stop_reason="tool_use"),
        response([text_block("Oops.")]),
    )
    Brain(client=client).ask("test")
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["is_error"] is True


def test_empty_text_is_rejected(fake_client):
    with pytest.raises(BrainError):
        Brain(client=fake_client()).ask("   ")


def test_refusal(fake_client):
    brain = Brain(client=fake_client(response([], stop_reason="refusal")))
    with pytest.raises(BrainError):
        brain.ask("declined request")
    assert brain.history == []


def test_api_error_rolls_back_the_message(fake_client):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.AuthenticationError(
        "bad key", response=httpx.Response(401, request=req), body=None
    )
    brain = Brain(client=fake_client(err))
    with pytest.raises(BrainError, match="API key"):
        brain.ask("Hello")
    assert brain.history == []


def test_reset(fake_client):
    brain = Brain(client=fake_client(response([text_block("ok")])))
    brain.ask("Hello")
    brain.reset()
    assert brain.history == []


def test_model_choice_for_one_question(fake_client):
    client = fake_client(response([text_block("ok")]), response([text_block("ok")]))
    brain = Brain(client=client)
    brain.ask("Hello", model="sonnet")
    brain.ask("Hello", model="haiku")
    assert client.calls[0]["model"] == "claude-sonnet-5-5"
    assert client.calls[0]["fallbacks"] == "default"
    assert client.calls[1]["model"] == "claude-haiku-5-5"
    # No server-side refusal fallback is offered for Haiku.
    assert "fallbacks" not in client.calls[1]


def test_token_usage_is_counted(fake_client):
    from types import SimpleNamespace

    first = response([tool_use_block("current_datetime")], stop_reason="tool_use")
    first.usage = SimpleNamespace(input_tokens=100, output_tokens=20)
    second = response([text_block("Il est midi.")])
    second.usage = SimpleNamespace(
        input_tokens=30, cache_read_input_tokens=100, output_tokens=10
    )
    brain = Brain(client=fake_client(first, second))
    events = []
    brain.ask("Quelle heure ?", on_event=events.append)
    assert [e["usage"]["output"] for e in events] == [20, 30]
    assert brain.last_usage.to_dict()["total"] == 260
    assert brain.session_usage.total == 260
    brain.reset()
    assert brain.session_usage.total == 0


def test_an_action_said_first_ends_the_answer(fake_client, monkeypatch):
    from rubai import skills

    monkeypatch.setattr(skills.get_skill("app_go"), "run", lambda to: "Showing it.")
    client = fake_client(
        response(
            [text_block("Voilà."), tool_use_block("app_go", {"to": "brain"})],
            stop_reason="tool_use",
        ),
    )
    brain = Brain(client=client)
    # No second call only to say "done": the sentence came with the action.
    assert brain.ask("Montre le cerveau") == "Voilà."
    assert len(client.calls) == 1
    assert brain.history[-1]["content"][0]["type"] == "tool_result"


def test_a_failed_action_is_explained(fake_client, monkeypatch):
    from rubai import skills

    monkeypatch.setattr(skills.get_skill("app_go"), "run", lambda to: "Error: no.")
    client = fake_client(
        response(
            [text_block("Voilà."), tool_use_block("app_go", {"to": "brain"})],
            stop_reason="tool_use",
        ),
        response([text_block("Désolé, ça n'a pas marché.")]),
    )
    assert Brain(client=client).ask("Montre le cerveau") == "Désolé, ça n'a pas marché."
