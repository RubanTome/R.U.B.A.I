import pytest

from rubai.turn_end import ends_turn


@pytest.mark.parametrize(
    ("name", "arguments", "output"),
    [
        ("pc_open", {"target": "spotify"}, "Opened Spotify."),
        ("mcp__rubai__pc_open", {"target": "x"}, '{"result":"Opened x."}'),
        ("pc_media", {"action": "next"}, [{"type": "text", "text": "Done: next."}]),
        ("app_go", {"to": "brain"}, "Showing the brain page."),
        ("app_settings", {"setting": "voice", "value": "Eloise"}, "Voice set to E."),
    ],
)
def test_an_action_that_worked_ends_the_answer(name, arguments, output):
    assert ends_turn(name, arguments, output, spoke=True)


def test_nothing_said_first_goes_on():
    assert not ends_turn("pc_open", {"target": "x"}, "Opened x.", spoke=False)


@pytest.mark.parametrize(
    ("name", "arguments", "output"),
    [
        # Tools whose result must be read.
        ("pc_find_files", {"query": "cv"}, "C:/cv.pdf | 1 MB | 2026-12-01"),
        ("app_find_notes", {"query": "dns"}, "abc | DNS"),
        ("pc_run", {"command": "ipconfig"}, "IPv4 192.168.1.2"),
        ("mcp__claude_ai_Notion__notion-search", {}, "results"),
        # Calls of action tools that read a list.
        ("app_settings", {"setting": "voice", "value": ""}, "Voices: Eloise, Yves"),
        ("pc_windows", {"action": "list"}, "chrome | Inbox"),
        ("app_conversations", {"action": "list"}, "Saved: a, b"),
        # Failures: Claude must explain them.
        ("pc_open", {"target": "x"}, "Error: No app called 'x' found."),
        ("app_settings", {"setting": "voice", "value": "Bob"}, "No voice 'Bob'."),
        ("app_brain", {"action": "lobe", "lobe": "x"}, "No lobe 'x'. Lobes: a."),
        ("pc_open", {"target": "x"}, ""),
    ],
)
def test_reads_and_failures_go_on(name, arguments, output):
    assert not ends_turn(name, arguments, output, spoke=True)
