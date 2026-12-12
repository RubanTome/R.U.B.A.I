import json
import subprocess
from types import SimpleNamespace

import pytest

from rubai.brain import BrainError
from rubai.claude_code import LOGIN_HINT, ClaudeCodeBrain


class FakeRunner:
    """Stands in for subprocess.run and records how Claude Code was called."""

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append(SimpleNamespace(args=args, **kwargs))
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, dict):
            out = json.dumps(out)
        return SimpleNamespace(stdout=out, stderr="", returncode=0)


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
    assert call.input == "Hi"
    assert call.args[call.args.index("--tools") + 1] == ""
    assert "--resume" not in call.args
    # Never bill an API account: the key must not reach Claude Code.
    assert "ANTHROPIC_API_KEY" not in call.env
    assert (tmp_path / "system-prompt.txt").read_text(encoding="utf-8")
    mcp = json.loads((tmp_path / "mcp.json").read_text(encoding="utf-8"))
    assert mcp["mcpServers"]["rubai"]["args"] == ["-m", "rubai.skills.mcp_server"]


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
