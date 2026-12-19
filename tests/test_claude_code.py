import json
import subprocess
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatch
from types import SimpleNamespace

import pytest

from rubai.brain import BrainError
from rubai.claude_code import (
    HIDDEN_TOOLS,
    LOGIN_HINT,
    ClaudeCodeBrain,
    connector_settings,
    disabled_connectors,
    hidden_tools,
    with_current_time,
)


class FakeRunner:
    """Stands in for run_streaming and records how Claude Code was called.

    Each output is a result dict, a list of stream events, a raw string or an
    exception to raise.
    """

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, args, on_line, **kwargs):
        self.calls.append(SimpleNamespace(args=args, **kwargs))
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        lines = out if isinstance(out, list) else [out]
        for line in lines:
            on_line(json.dumps(line) if isinstance(line, dict) else line)
        return SimpleNamespace(stderr="", returncode=0)


def ok(result, session_id="sess-1"):
    return {
        "type": "result",
        "is_error": False,
        "result": result,
        "session_id": session_id,
    }


def make(tmp_path, *outputs):
    runner = FakeRunner(*outputs)
    brain = ClaudeCodeBrain(executable="claude", workdir=tmp_path, runner=runner)
    return brain, runner


def test_answer_and_command_line(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    brain, runner = make(tmp_path, ok("Hello Ruben"))

    assert brain.ask("Hi") == "Hello Ruben"
    call = runner.calls[0]
    assert call.args[:2] == ["claude", "-p"]
    # The question comes with the local date and time.
    assert call.input.startswith("[Now: ")
    assert call.input.endswith("]\nHi")
    # Only ToolSearch: connector tools are loaded on demand, not all upfront.
    assert call.args[call.args.index("--tools") + 1] == "ToolSearch"
    assert "--disable-slash-commands" in call.args
    assert call.args[call.args.index("--max-turns") + 1] == "8"
    assert call.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert "--resume" not in call.args
    # Never bill an API account: the key must not reach Claude Code.
    assert "ANTHROPIC_API_KEY" not in call.env
    # No connector for "Hi": the prompt without the connectors paragraph.
    prompt_file = call.args[call.args.index("--system-prompt-file") + 1]
    assert prompt_file.endswith("system-prompt.txt")
    assert "ToolSearch" not in (tmp_path / "system-prompt.txt").read_text("utf-8")
    prompt = (tmp_path / "system-prompt-connectors.txt").read_text(encoding="utf-8")
    # Connector tools are loaded one by one by exact name, not by keywords.
    assert '"select:<exact name>"' in prompt
    mcp = json.loads((tmp_path / "mcp.json").read_text(encoding="utf-8"))
    assert mcp["mcpServers"]["rubai"]["args"] == ["-m", "rubai.skills.mcp_server"]
    assert mcp["mcpServers"]["rubai"]["env"]["RUBAI_WORKDIR"] == str(tmp_path)


def test_connectors_are_loaded_and_checked(tmp_path):
    brain, runner = make(tmp_path, ok("ok"))
    brain.ask("What's on my calendar?")
    args = runner.calls[0].args
    # Your claude.ai connectors and MCP servers are no longer skipped...
    assert "--strict-mcp-config" not in args
    # ...but every call goes through R.U.B.A.I's permission check.
    assert args[args.index("--permission-prompt-tool") + 1] == "mcp__rubai__approve"
    # A connector is loaded: the prompt explains how to use its tools.
    prompt_file = args[args.index("--system-prompt-file") + 1]
    assert prompt_file.endswith("system-prompt-connectors.txt")
    prompt = (tmp_path / "system-prompt-connectors.txt").read_text(encoding="utf-8")
    assert "says yes" in prompt


def test_a_yes_approves_the_pending_action_for_one_answer(tmp_path):
    from rubai import permissions

    seen = []
    brain, runner = make(tmp_path, ok("Je l'envoie ?"), ok("Envoyé."))
    runner_call = runner.__call__

    def spy(args, **kwargs):
        seen.append((tmp_path / permissions.APPROVAL_FILE).exists())
        return runner_call(args, **kwargs)

    brain._runner = spy
    brain.ask("Envoie un mail à Paul")
    permissions.decide("mcp__claude_ai_Gmail__send_message", {}, tmp_path)
    brain.ask("Oui")
    assert seen == [False, True]
    # The approval is removed once the answer is done.
    assert not (tmp_path / permissions.APPROVAL_FILE).exists()


def test_conversation_resumes_the_session(tmp_path):
    brain, runner = make(tmp_path, ok("One", "abc"), ok("Two", "abc"))
    brain.ask("first")
    brain.ask("second")
    args = runner.calls[1].args
    assert args[args.index("--resume") + 1] == "abc"


def test_reset_starts_a_new_session(tmp_path):
    brain, runner = make(tmp_path, ok("One", "abc"), ok("Two", "def"))
    brain.ask("first")
    brain.reset()
    brain.ask("second")
    assert "--resume" not in runner.calls[1].args


def test_not_logged_in(tmp_path):
    brain, _ = make(
        tmp_path, {"is_error": True, "result": "Not logged in · Please run /login"}
    )
    with pytest.raises(BrainError) as e:
        brain.ask("Hi")
    assert str(e.value) == LOGIN_HINT


def test_usage_limit(tmp_path):
    brain, _ = make(
        tmp_path, {"is_error": True, "result": "Claude usage limit reached"}
    )
    with pytest.raises(BrainError, match="usage limit"):
        brain.ask("Hi")


def test_garbage_output(tmp_path):
    brain, _ = make(tmp_path, "not json")
    with pytest.raises(BrainError, match="Claude Code error"):
        brain.ask("Hi")


def test_timeout(tmp_path):
    brain, _ = make(tmp_path, subprocess.TimeoutExpired("claude", 1))
    with pytest.raises(BrainError, match="too long"):
        brain.ask("Hi")


def test_claude_code_missing(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _: None)
    brain = ClaudeCodeBrain(workdir=tmp_path)
    ready, hint = brain.status()
    assert not ready and "not found" in hint
    with pytest.raises(BrainError):
        brain.ask("Hi")


def test_reports_the_model_that_answered(tmp_path):
    answer = ok("Hi")
    answer["modelUsage"] = {
        "claude-haiku-5-5": {"outputTokens": 3},
        "claude-sonnet-5-5": {"outputTokens": 120},
    }
    brain, _ = make(tmp_path, answer)
    brain.ask("Hi")
    assert brain.last_model == "claude-sonnet-5-5"


def test_model_choice_is_passed_to_claude_code(tmp_path):
    brain, runner = make(tmp_path, ok("One"), ok("Two"))
    brain.ask("first", model="opus")
    brain.ask("second")
    first, second = runner.calls[0].args, runner.calls[1].args
    assert first[first.index("--model") + 1] == "opus"
    assert "--model" not in second


def stream_event(event):
    return {"type": "stream_event", "event": event}


def test_token_counts_are_streamed_live(tmp_path, monkeypatch):
    monkeypatch.setattr("rubai.claude_code.USAGE_EVENT_INTERVAL", 0)
    final = ok("Hi")
    final["usage"] = {
        "input_tokens": 12,
        "cache_read_input_tokens": 3000,
        "cache_creation_input_tokens": 50,
        "output_tokens": 40,
    }
    events = [
        "some log line that is not JSON",
        stream_event(
            {
                "type": "message_start",
                "message": {
                    "usage": {"input_tokens": 12, "cache_read_input_tokens": 3000}
                },
            }
        ),
        stream_event({"type": "content_block_delta", "delta": {"text": "Hi"}}),
        stream_event({"type": "message_delta", "usage": {"output_tokens": 15}}),
        stream_event({"type": "message_delta", "usage": {"output_tokens": 40}}),
        stream_event({"type": "message_stop"}),
        final,
    ]
    brain, runner = make(tmp_path, events, ok("Again"))
    seen = []
    assert brain.ask("Hi", on_event=seen.append) == "Hi"
    usage = [e for e in seen if e["type"] == "usage"]
    assert [e["usage"]["output"] for e in usage] == [0, 15, 40]
    assert usage[-1]["usage"]["cache_read"] == 3000
    args = runner.calls[0].args
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert "--include-partial-messages" in args
    # The final numbers come from Claude Code's result.
    assert brain.last_usage.to_dict() == {
        "input": 12,
        "cache_read": 3000,
        "cache_write": 50,
        "output": 40,
        "total": 3102,
    }
    brain.ask("Again")  # no usage reported: counts as zero
    assert brain.session_usage.total == 3102
    brain.reset()
    assert brain.session_usage.total == 0


def test_answer_text_is_streamed_for_the_voice(tmp_path):
    text_block = {"type": "content_block_start", "content_block": {"type": "text"}}
    tool_block = {"type": "content_block_start", "content_block": {"type": "tool_use"}}
    events = [
        stream_event(text_block),
        stream_event(
            {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": "Je regarde"},
            }
        ),
        stream_event(tool_block),
        stream_event(
            {
                "type": "content_block_delta",
                "delta": {"type": "input_json_delta", "partial_json": "{}"},
            }
        ),
        stream_event(text_block),
        stream_event(
            {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": "Tu as "},
            }
        ),
        stream_event(
            {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": "deux mails."},
            }
        ),
        ok("Tu as deux mails."),
    ]
    brain, _ = make(tmp_path, events)
    seen = []
    assert brain.ask("Mes mails ?", on_event=seen.append) == "Tu as deux mails."
    text = "".join(e["text"] for e in seen if e["type"] == "text")
    # The tool input is not spoken, and the text before the tool call ends.
    assert text == "Je regarde\nTu as deux mails."


def test_run_streaming_with_a_real_process(tmp_path):
    import sys

    from rubai.claude_code import run_streaming

    script = "import sys\nfor w in sys.stdin.read().split(): print(w, flush=True)\n"
    lines = []
    proc = run_streaming(
        [sys.executable, "-c", script],
        input="one two",
        cwd=tmp_path,
        env=None,
        timeout=20,
        on_line=lines.append,
    )
    assert proc.returncode == 0
    assert [line.strip() for line in lines] == ["one", "two"]

    with pytest.raises(subprocess.TimeoutExpired):
        run_streaming(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            input="",
            cwd=tmp_path,
            env=None,
            timeout=0.5,
            on_line=lines.append,
        )


def test_too_many_steps(tmp_path):
    brain, _ = make(
        tmp_path, {"type": "result", "is_error": True, "subtype": "error_max_turns"}
    )
    with pytest.raises(BrainError, match="too many steps"):
        brain.ask("Hi")


def test_steps_are_reported(tmp_path):
    answer = ok("Hi")
    answer["num_turns"] = 4
    brain, _ = make(tmp_path, answer)
    brain.ask("Hi")
    assert brain.last_steps == 4


def test_a_long_pause_starts_a_new_conversation(tmp_path, monkeypatch):
    brain, runner = make(
        tmp_path, ok("One", "abc"), ok("Two", "abc"), ok("Three", "def")
    )
    brain._idle_seconds = 60
    brain.ask("first")
    brain.ask("second")  # right after: same conversation
    assert "--resume" in runner.calls[1].args
    brain._last_answer_at -= 120  # two minutes later
    brain.ask("third")
    assert "--resume" not in runner.calls[2].args


def test_the_current_time_is_given_with_the_question():
    now = datetime(2026, 12, 12, 12, 51, tzinfo=timezone(timedelta(hours=1)))
    assert with_current_time("Qu'ai-je lundi ?", now) == (
        "[Now: Saturday 12 December 2026, 12:51 (UTC+01:00)]\nQu'ai-je lundi ?"
    )


def test_thinking_is_off_unless_asked(tmp_path):
    brain, runner = make(tmp_path, ok("One"), ok("Two"))
    brain.ask("Hi")
    assert runner.calls[0].env["CLAUDE_CODE_DISABLE_THINKING"] == "1"
    assert runner.calls[0].env["MAX_THINKING_TOKENS"] == "0"
    assert json.loads(runner.calls[0].env["CLAUDE_CODE_EXTRA_BODY"]) == {
        "thinking": {"type": "disabled"}
    }
    args = runner.calls[0].args
    assert (
        json.loads(args[args.index("--settings") + 1])["alwaysThinkingEnabled"] is False
    )
    brain.thinking = True
    brain.ask("Hi")
    assert "CLAUDE_CODE_DISABLE_THINKING" not in runner.calls[1].env


def test_useless_connector_tools_are_hidden(tmp_path):
    brain, runner = make(tmp_path, ok("Hi"))
    brain.ask("Hi")
    args = runner.calls[0].args
    hidden = args[args.index("--disallowedTools") + 1].split(",")
    assert hidden[: len(HIDDEN_TOOLS)] == list(HIDDEN_TOOLS)
    assert "mcp__*__notion-*skill*" in hidden
    # Nothing a voice assistant uses is hidden.
    for pattern in hidden:
        assert "calendar-list-events" not in pattern
        assert "search" not in pattern


def test_hidden_tools_setting():
    assert hidden_tools("") == list(HIDDEN_TOOLS)
    assert hidden_tools("none") == []
    assert hidden_tools(" mcp__a__x , mcp__b__* ") == ["mcp__a__x", "mcp__b__*"]


def finished_step(input_tokens, cache_read):
    usage = {"input_tokens": input_tokens, "cache_read_input_tokens": cache_read}
    return [
        {
            "type": "stream_event",
            "event": {"type": "message_start", "message": {"usage": usage}},
        },
        {"type": "stream_event", "event": {"type": "message_stop"}},
    ]


def test_a_long_history_starts_a_new_conversation(tmp_path):
    brain, runner = make(
        tmp_path,
        [*finished_step(100, 9000), ok("One", "abc")],
        [*finished_step(200, 30000), ok("Two", "abc")],
        [*finished_step(100, 31000), ok("Three", "abc")],
        ok("Four", "def"),
    )
    brain._max_context = 25000
    brain.ask("first")
    assert brain.last_context == 9100
    brain.ask("second")
    assert "--resume" in runner.calls[1].args
    assert brain.last_context == 30200
    # Over the limit, but a "yes" must reach the conversation it answers.
    brain.ask("oui vas-y")
    assert "--resume" in runner.calls[2].args
    brain.ask("next question")
    assert "--resume" not in runner.calls[3].args


def test_claude_docs_is_turned_off(tmp_path):
    brain, runner = make(tmp_path, ok("Hi"))
    brain.ask("Hi")
    args = runner.calls[0].args
    denied = json.loads(args[args.index("--settings") + 1])["deniedMcpServers"]
    names = [entry["serverName"] for entry in denied]
    assert "claude.ai Claude Docs" in names
    assert "claude_ai_Claude_Docs" in names
    hidden = args[args.index("--disallowedTools") + 1].split(",")
    assert "mcp__claude_ai_Claude_Docs__*" in hidden


def test_disabled_connectors_setting():
    assert disabled_connectors("") == ["Claude Docs"]
    assert disabled_connectors("none") == []
    assert disabled_connectors("Gmail, onenote") == ["Gmail", "onenote"]
    names = [
        e["serverName"] for e in connector_settings(["onenote"])["deniedMcpServers"]
    ]
    assert names == ["onenote", "claude.ai onenote", "claude_ai_onenote"]


def denied_servers(call):
    args = call.args
    settings = json.loads(args[args.index("--settings") + 1])
    return {entry["serverName"] for entry in settings["deniedMcpServers"]}


def test_only_the_connectors_a_question_needs_are_loaded(tmp_path):
    brain, runner = make(
        tmp_path, ok("1", "abc"), ok("2", "abc"), ok("3", "abc"), ok("4", "def")
    )
    brain.ask("Bonjour, qui es-tu ?")
    denied = denied_servers(runner.calls[0])
    assert {"Notion", "Gmail", "onenote", "Claude Docs"} <= denied
    assert "--resume" not in runner.calls[0].args

    brain.ask("Qu'ai-je lundi dans mon agenda ?")
    denied = denied_servers(runner.calls[1])
    assert "Notion" not in denied and "claude.ai Notion" not in denied
    assert "Gmail" in denied
    hidden = runner.calls[1].args[runner.calls[1].args.index("--disallowedTools") + 1]
    assert "mcp__claude_ai_Notion__*" not in hidden.split(",")

    # A follow-up without keywords keeps the calendar.
    brain.ask("Et à 10h ?")
    assert "Notion" not in denied_servers(runner.calls[2])

    # A new conversation starts with no connector.
    brain.reset()
    brain.ask("Raconte une blague")
    assert "Notion" in denied_servers(runner.calls[3])


def test_routing_can_be_turned_off(tmp_path):
    brain, runner = make(tmp_path, ok("Hi"))
    brain.routing = False
    brain.ask("Bonjour")
    denied = denied_servers(runner.calls[0])
    assert "Notion" not in denied
    assert "Claude Docs" in denied


class WarmFakeRunner(FakeRunner):
    def __init__(self, *outputs):
        super().__init__(*outputs)
        self.prewarmed = []
        self.spares = []
        self.closed = False

    def prewarm(self, args, cwd, env, spare=False):
        (self.spares if spare else self.prewarmed).append((args, env))

    def close(self):
        self.closed = True


def test_next_question_is_prepared_in_advance(tmp_path):
    runner = WarmFakeRunner(ok("One"), ok("Two"))
    brain = ClaudeCodeBrain(executable="claude", workdir=tmp_path, runner=runner)
    brain.prewarm()
    # The process started in advance has the command line of the question.
    brain.ask("hello")
    assert runner.prewarmed[-1][0] == runner.calls[0].args
    # A new conversation: prepared without --resume, with the model in use.
    brain.ask("again", model="haiku")
    brain.reset()
    args = runner.prewarmed[-1][0]
    assert "--resume" not in args
    assert args[args.index("--model") + 1] == "haiku"
    # A saved conversation: prepared with its session.
    brain.import_state({"session_id": "sess-9"})
    args = runner.prewarmed[-1][0]
    assert args[args.index("--resume") + 1] == "sess-9"
    brain.close()
    assert runner.closed


def test_a_second_process_is_kept_ready_with_notion(tmp_path):
    runner = WarmFakeRunner(ok("Hi"))
    brain = ClaudeCodeBrain(executable="claude", workdir=tmp_path, runner=runner)
    brain.prewarm()
    main_args, _ = runner.prewarmed[-1]
    spare_args, spare_env = runner.spares[-1]
    assert "claude_ai_Notion" in str(denied_servers_of(main_args))
    assert "claude_ai_Notion" not in str(denied_servers_of(spare_args))
    # Ready for a calendar question: calendar tools sent at once.
    assert spare_env["ENABLE_TOOL_SEARCH"] == "false"
    # Once Notion is part of the conversation, no second process is needed.
    brain.ask("Qu'est-ce que j'ai demain ?")
    count = len(runner.spares)
    brain._prewarm_spare()
    assert len(runner.spares) == count


def denied_servers_of(args):
    settings_json = json.loads(args[args.index("--settings") + 1])
    return [d["serverName"] for d in settings_json["deniedMcpServers"]]


def test_calendar_questions_skip_tool_search(tmp_path):
    brain, runner = make(tmp_path, ok("Rien"), ok("Ok"))
    brain.ask("Qu'est-ce que j'ai demain ?")
    call = runner.calls[0]
    assert call.env["ENABLE_TOOL_SEARCH"] == "false"
    hidden = call.args[call.args.index("--disallowedTools") + 1].split(",")
    tool = "mcp__claude_ai_Notion__"
    assert not any(fnmatch(tool + "notion-calendar-list-events", p) for p in hidden)
    assert not any(fnmatch(tool + "notion-calendar-create-events", p) for p in hidden)
    for name in ("notion-search", "notion-fetch", "notion-create-pages", "notion-x"):
        assert any(fnmatch(tool + name, p) for p in hidden), name
    # A question about Notion pages: every Notion tool, through ToolSearch.
    brain.ask("Ajoute une note dans Notion")
    call = runner.calls[1]
    assert "ENABLE_TOOL_SEARCH" not in call.env
    hidden = call.args[call.args.index("--disallowedTools") + 1].split(",")
    assert not any(fnmatch(tool + "notion-search", p) for p in hidden)


def test_a_long_pause_starts_the_next_conversation_in_advance(tmp_path):
    runner = WarmFakeRunner(ok("Hi"))
    brain = ClaudeCodeBrain(executable="claude", workdir=tmp_path, runner=runner)
    brain._idle_seconds = 0.05
    brain.ask("hello")
    assert brain.session_id == "sess-1"
    brain._idle_timer.join(timeout=5)
    assert brain.session_id is None
    assert "--resume" not in runner.prewarmed[-1][0]
    brain.close()


def stream(*events):
    return [{"type": "stream_event", "event": e} for e in events]


def action_answer(text, tool_id="toolu_1", tool="mcp__rubai__pc_open"):
    """Claude writes a sentence, then calls an action tool, in one message."""
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 9}}}]
    if text:
        events += [
            {"type": "content_block_start", "content_block": {"type": "text"}},
            {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": text},
            },
        ]
    events += [
        {
            "type": "content_block_start",
            "content_block": {"type": "tool_use", "id": tool_id, "name": tool},
        },
        {"type": "message_stop"},
    ]
    return stream(*events)


def test_hook_is_set_on_the_action_tools(tmp_path):
    brain, runner = make(tmp_path, ok("ok"))
    brain.ask("Bonjour")
    args = runner.calls[0].args
    extra = json.loads(args[args.index("--settings") + 1])
    (entry,) = extra["hooks"]["PostToolUse"]
    assert "pc_open" in entry["matcher"] and "pc_find_files" not in entry["matcher"]
    (hook,) = entry["hooks"]
    assert hook["type"] == "http"
    assert hook["url"].endswith("/api/turn-hook")


def test_hook_can_be_turned_off(tmp_path, monkeypatch):
    import dataclasses

    from rubai import claude_code

    off = dataclasses.replace(claude_code.settings, end_after_action=False)
    monkeypatch.setattr(claude_code, "settings", off)
    brain, runner = make(tmp_path, ok("ok"))
    brain.ask("Bonjour")
    args = runner.calls[0].args
    assert "hooks" not in json.loads(args[args.index("--settings") + 1])


def test_answer_ends_after_an_action_with_its_sentence(tmp_path):
    payload = {
        "tool_use_id": "toolu_1",
        "tool_name": "mcp__rubai__pc_open",
        "tool_input": {"target": "anthropic.com"},
        "tool_response": "Opened https://anthropic.com in the browser.",
    }
    seen = {}

    class Runner(FakeRunner):
        def __call__(self, args, on_line, **kwargs):
            out = self.outputs[0]
            # Feed the events, ask the hook as Claude Code would, then end.
            for line in out[:-1]:
                on_line(json.dumps(line))
            seen["hook"] = brain.turn_hook(payload)
            on_line(json.dumps(out[-1]))
            self.outputs.pop(0)
            return SimpleNamespace(stderr="", returncode=0)

    result = {**ok(""), "num_turns": 2, "terminal_reason": "hook_stopped"}
    runner = Runner(action_answer("Voilà, c'est ouvert.") + [result])
    brain = ClaudeCodeBrain(executable="claude", workdir=tmp_path, runner=runner)
    # The reply is the sentence streamed before the tool call.
    assert brain.ask("Ouvre le site d'Anthropic") == "Voilà, c'est ouvert."
    assert seen["hook"] == {"continue": False, "stopReason": "Done."}
    assert brain.last_steps == 1


def test_answer_goes_on_when_nothing_was_said_first(tmp_path):
    brain, _ = make(tmp_path, action_answer("") + [ok("Voilà.")])
    brain.ask("Ouvre le site d'Anthropic")
    payload = {
        "tool_use_id": "toolu_1",
        "tool_name": "mcp__rubai__pc_open",
        "tool_input": {"target": "anthropic.com"},
        "tool_response": "Opened https://anthropic.com in the browser.",
    }
    assert brain.turn_hook(payload) == {}
    assert brain.turn_hook({}) == {}
