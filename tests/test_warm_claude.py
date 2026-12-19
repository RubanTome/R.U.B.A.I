import json
import subprocess
import sys
import textwrap

import pytest

from rubai.warm_claude import WarmRunner, split_resume

# A fake Claude Code: answers each stream-json message with a result line,
# keeps one session per process, and says how many questions it has seen.
FAKE_CLAUDE = textwrap.dedent(
    """
    import json, os, sys
    session = "sess-" + str(os.getpid())
    if "--resume" in sys.argv:
        session = sys.argv[sys.argv.index("--resume") + 1]
    assert sys.argv[-2:] == ["--input-format", "stream-json"]
    count = 0
    for line in sys.stdin:
        message = json.loads(line)
        text = message["message"]["content"]
        count += 1
        if text == "crash":
            print("boom", file=sys.stderr, flush=True)
            sys.exit(3)
        if text == "slow":
            import time; time.sleep(30)
        print(json.dumps({"type": "stream_event", "event": {}}), flush=True)
        print(json.dumps({
            "type": "result", "result": f"{text} #{count} pid={os.getpid()}",
            "session_id": session,
        }), flush=True)
    """
)


@pytest.fixture
def claude(tmp_path):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE_CLAUDE)
    return [sys.executable, str(script), "-p"]


def ask(runner, args, text, tmp_path, timeout=20):
    lines = []
    proc = runner(
        args, input=text, cwd=tmp_path, env=None, timeout=timeout, on_line=lines.append
    )
    results = [json.loads(x) for x in lines if '"result"' in x]
    return proc, (results[-1] if results else None)


def test_split_resume():
    assert split_resume(["claude", "-p", "--resume", "abc", "--x"]) == (
        ["claude", "-p", "--x"],
        "abc",
    )
    assert split_resume(["claude", "-p"]) == (["claude", "-p"], None)


def test_the_process_stays_open_for_the_same_conversation(claude, tmp_path):
    runner = WarmRunner()
    try:
        _, first = ask(runner, claude, "hello", tmp_path)
        assert first["result"].startswith("hello #1")
        session = first["session_id"]
        # The brain continues the conversation with --resume <session>.
        _, second = ask(runner, [*claude, "--resume", session], "again", tmp_path)
        assert second["result"].startswith("again #2")
        assert second["result"].split("pid=")[1] == first["result"].split("pid=")[1]
        # Another model (another command line): a new process.
        _, third = ask(runner, [*claude, "--model", "haiku"], "new", tmp_path)
        assert third["result"].startswith("new #1")
    finally:
        runner.close()


def test_prewarm_starts_the_next_process_in_advance(claude, tmp_path):
    runner = WarmRunner()
    try:
        runner.prewarm(claude, cwd=tmp_path, env=None)
        started = runner._process
        runner.prewarm(claude, cwd=tmp_path, env=None)  # already running
        assert runner._process is started
        _, answer = ask(runner, claude, "hi", tmp_path)
        assert answer["result"].startswith("hi #1")
        assert runner._process is started
    finally:
        runner.close()
    assert not started.alive()


def test_a_process_that_stops_is_replaced(claude, tmp_path):
    runner = WarmRunner()
    try:
        proc, answer = ask(runner, claude, "crash", tmp_path)
        assert answer is None
        assert proc.returncode == 3
        assert "boom" in proc.stderr
        _, answer = ask(runner, claude, "hello", tmp_path)
        assert answer["result"].startswith("hello #1")
    finally:
        runner.close()


def test_timeout_kills_the_process(claude, tmp_path):
    runner = WarmRunner()
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            ask(runner, claude, "slow", tmp_path, timeout=0.5)
        assert runner._process is None
    finally:
        runner.close()


def test_a_spare_process_answers_when_it_fits(claude, tmp_path):
    runner = WarmRunner()
    with_notion = [*claude, "--notion"]
    try:
        runner.prewarm(claude, cwd=tmp_path, env=None)
        runner.prewarm(with_notion, cwd=tmp_path, env=None, spare=True)
        main, spare = runner._process, runner._spare
        assert main.alive() and spare.alive()
        # The question needs Notion: the spare process answers, no new start.
        _, answer = ask(runner, with_notion, "agenda", tmp_path)
        assert answer["result"].startswith("agenda #1")
        assert runner._process is spare
        assert runner._spare is None
        # A spare one started before an answer is dropped after it (it
        # loaded the conversation without that answer).
        runner.prewarm(claude, cwd=tmp_path, env=None, spare=True)
        stale = runner._spare
        ask(runner, with_notion, "again", tmp_path)
        assert runner._spare is None
        stale.proc.wait(timeout=5)
    finally:
        runner.close()
