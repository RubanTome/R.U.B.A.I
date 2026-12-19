import json

import pytest

from rubai import providers
from rubai.brain import ApiBrain
from rubai.claude_code import ClaudeCodeBrain, allowed_rubai_tools
from rubai.openai_compat import OpenAICompatBrain


def test_every_provider_builds_a_brain_with_the_same_methods():
    for provider_id in providers.PROVIDERS:
        brain = providers.create_provider(provider_id)
        assert brain.provider == provider_id
        for method in (
            "ask",
            "reset",
            "status",
            "models",
            "export_state",
            "import_state",
        ):
            assert callable(getattr(brain, method)), (provider_id, method)


def test_provider_classes():
    assert isinstance(providers.create_provider("claude-code"), ClaudeCodeBrain)
    assert isinstance(providers.create_provider("anthropic"), ApiBrain)
    assert isinstance(providers.create_provider("ollama"), OpenAICompatBrain)
    with pytest.raises(ValueError):
        providers.create_provider("nope")


def test_startup_provider_defaults_to_claude_code():
    assert providers.startup_provider() == "claude-code"


def test_saved_choice_wins(rubai_home):
    providers.save_provider("ollama")
    assert (
        json.loads((rubai_home / "preferences.json").read_text())["provider"]
        == "ollama"
    )
    assert providers.startup_provider() == "ollama"


def test_infos_report_each_provider():
    infos = providers.provider_infos()
    assert [i["id"] for i in infos] == list(providers.PROVIDERS)
    for info in infos:
        assert set(info) == {"id", "label", "ready", "hint"}


def test_claude_code_state_round_trip(tmp_path):
    brain = ClaudeCodeBrain(executable="claude", workdir=tmp_path)
    brain.session_id = "abc"
    brain.connectors = {"Notion"}
    state = brain.export_state()
    assert state == {
        "session_id": "abc",
        "connectors": ["Notion"],
        "notion_pages": False,
    }

    other = ClaudeCodeBrain(executable="claude", workdir=tmp_path)
    other.import_state(state)
    assert other.session_id == "abc" and other.connectors == {"Notion"}
    other.import_state(None)
    assert other.session_id is None and other.connectors == set()


def test_api_brain_state_is_plain_json(fake_client):
    from tests.conftest import response, text_block

    brain = ApiBrain(client=fake_client(response([text_block("Salut")])))
    brain.ask("Bonjour")
    state = brain.export_state()
    json.dumps(state)
    assert state["history"][1]["content"][0]["text"] == "Salut"
    brain.import_state(None)
    assert brain.history == []


def test_claude_code_only_preallows_skills_that_read():
    from rubai import skills

    @skills.skill(name="delete_all", description="x", confirm=True)
    def delete_all() -> str:
        return "done"

    try:
        allowed = allowed_rubai_tools()
        assert "mcp__rubai__current_datetime" in allowed
        assert "mcp__rubai__delete_all" not in allowed
    finally:
        skills._REGISTRY.pop("delete_all")
