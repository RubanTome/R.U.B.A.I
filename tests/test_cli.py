"""The `rubai` command."""

import pytest

from rubai import cli


@pytest.fixture(autouse=True)
def no_color(monkeypatch):
    monkeypatch.setattr(cli, "COLOR", False)


def test_no_argument_means_start(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "cmd_start", lambda args: seen.append(args) or 0)
    assert cli.main([]) == 0
    assert seen[0].command == "start" and seen[0].no_browser is False


def test_start_options():
    args = cli.build_parser().parse_args(
        ["start", "--port", "8001", "--no-browser", "--app"]
    )
    assert args.port == 8001 and args.no_browser and args.app


def test_pc_passes_its_options_to_the_pc_agent(monkeypatch):
    from rubai import pc_agent

    seen = {}
    monkeypatch.setattr(
        pc_agent, "main", lambda argv: seen.setdefault("argv", argv) and 0
    )
    cli.main(["pc", "--server", "https://example.test", "--no-commands"])
    assert seen["argv"] == ["--server", "https://example.test", "--no-commands"]


def test_version(capsys):
    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.startswith("R.U.B.A.I v")


def test_banner_shows_logo_and_settings(monkeypatch):
    monkeypatch.setattr(cli.shutil, "get_terminal_size", lambda *_: _Size(120))
    text = cli.banner("http://localhost:8000")
    assert cli.EMBLEM[4] in text
    assert cli.WORDMARK[0] in text
    for label in ("Version", "Address", "Brain", "Speech", "Voice", "Language"):
        assert label in text
    assert "http://localhost:8000" in text
    # Wide terminal: the emblem and the name are side by side.
    assert any(
        cli.EMBLEM[1] in line and cli.WORDMARK[1] in line for line in text.splitlines()
    )


def test_banner_stacks_in_a_narrow_terminal(monkeypatch):
    monkeypatch.setattr(cli.shutil, "get_terminal_size", lambda *_: _Size(70))
    lines = cli.banner("http://localhost:8000").splitlines()
    assert not any(cli.EMBLEM[1] in line and cli.WORDMARK[1] in line for line in lines)


def test_colors_do_not_count_in_the_width(monkeypatch):
    monkeypatch.setattr(cli, "COLOR", True)
    assert cli._width(cli.paint("abc", cli.OK, bold=True)) == 3


def test_doctor_reports_missing_claude_code(monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda _: None)
    monkeypatch.setattr(cli, "_ollama_up", lambda _: False)
    monkeypatch.setattr(cli, "_port_free", lambda *_: True)
    monkeypatch.setattr("rubai.providers.startup_provider", lambda: "claude-code")
    assert cli.cmd_doctor(None) == 1
    assert "Claude Code" in capsys.readouterr().out


def test_start_opens_the_running_instance_instead_of_a_second_one(monkeypatch, capsys):
    monkeypatch.setenv("RUBAI_PORT", "8000")  # restored after the test
    opened = []
    monkeypatch.setattr(cli, "_running_rubai", lambda url: {"status": "ok"})
    monkeypatch.setattr(cli, "_open_browser", lambda url, app: opened.append(url))
    args = cli.build_parser().parse_args(["start", "--port", "8765"])
    assert cli.cmd_start(args) == 0
    assert opened == ["http://localhost:8765"]
    assert "already running" in capsys.readouterr().out


class _Size:
    def __init__(self, columns):
        self.columns = columns
        self.lines = 30
