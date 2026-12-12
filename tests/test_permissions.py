import json

import pytest

from rubai import permissions as p


@pytest.mark.parametrize(
    "name",
    [
        "mcp__claude_ai_Notion__notion-search",
        "mcp__claude_ai_Notion__notion-fetch",
        "mcp__claude_ai_Google_Calendar__list_events",
        "mcp__claude_ai_Gmail__search_threads",
        "mcp__claude_ai_Gmail__get_message",
        "mcp__github__getIssue",
    ],
)
def test_reading_tools(name):
    assert p.is_read_only(name)


@pytest.mark.parametrize(
    "name",
    [
        "mcp__claude_ai_Notion__notion-create-pages",
        "mcp__claude_ai_Notion__notion-update-page",
        "mcp__claude_ai_Gmail__send_message",
        "mcp__claude_ai_Google_Calendar__create_event",
        "mcp__claude_ai_Gmail__search_and_delete",
        "mcp__weather__forecast",  # unknown verb: treated as a change
        "Bash",
    ],
)
def test_changing_tools(name):
    assert not p.is_read_only(name)


def test_confirmation_words():
    for text in ["Oui", "oui vas-y", "Vas-y", "OK", "d'accord", "yes please", "Go !"]:
        assert p.is_confirmation(text), text
    for text in ["non", "quelle heure est-il", "attends", "", "goal"]:
        assert not p.is_confirmation(text), text


def test_reading_is_allowed_and_rubai_skills_too(tmp_path):
    assert p.decide("mcp__claude_ai_Notion__notion-search", {}, tmp_path) == {
        "behavior": "allow"
    }
    assert p.decide("mcp__rubai__current_datetime", {}, tmp_path)["behavior"] == "allow"


def test_a_change_waits_for_the_users_yes(tmp_path):
    tool = "mcp__claude_ai_Gmail__send_message"
    # 1. Claude tries: refused, and the action is remembered as pending.
    p.start_turn("envoie un mail à Paul", tmp_path)
    answer = p.decide(tool, {"to": "paul"}, tmp_path)
    assert answer["behavior"] == "deny"
    assert "confirm" in answer["message"]
    p.end_turn(tmp_path)
    # 2. The user says yes: allowed during this answer.
    p.start_turn("Oui vas-y", tmp_path)
    assert p.decide(tool, {"to": "paul"}, tmp_path)["behavior"] == "allow"
    p.end_turn(tmp_path)
    # 3. The approval does not outlive its answer.
    p.start_turn("et envoie-en un autre", tmp_path)
    assert p.decide(tool, {}, tmp_path)["behavior"] == "deny"


def test_yes_without_a_pending_action_approves_nothing(tmp_path):
    p.start_turn("oui", tmp_path)
    assert (
        p.decide("mcp__claude_ai_Gmail__send_message", {}, tmp_path)["behavior"]
        == "deny"
    )


def test_no_after_a_pending_action(tmp_path):
    p.decide("mcp__claude_ai_Gmail__send_message", {}, tmp_path)
    p.start_turn("non laisse tomber", tmp_path)
    assert not (tmp_path / p.APPROVAL_FILE).exists()
    assert not (tmp_path / p.PENDING_FILE).exists()


def test_expired_or_broken_approval(tmp_path):
    (tmp_path / p.APPROVAL_FILE).write_text(json.dumps({"expires": 0}))
    assert p.decide("mcp__x__send", {}, tmp_path)["behavior"] == "deny"
    (tmp_path / p.APPROVAL_FILE).write_text("not json")
    assert p.decide("mcp__x__send", {}, tmp_path)["behavior"] == "deny"


async def _call_approve(tmp_path, monkeypatch):
    monkeypatch.setenv("RUBAI_WORKDIR", str(tmp_path))
    from rubai.skills.mcp_server import build_server

    server = build_server()
    return await server.call_tool(
        "approve", {"tool_name": "mcp__claude_ai_Gmail__send_message", "input": {}}
    )


def test_mcp_approve_tool_returns_one_text_block(tmp_path, monkeypatch):
    import anyio

    result = anyio.run(_call_approve, tmp_path, monkeypatch)
    blocks = result if isinstance(result, (list, tuple)) else result.content
    assert len(blocks) == 1
    assert json.loads(blocks[0].text)["behavior"] == "deny"
