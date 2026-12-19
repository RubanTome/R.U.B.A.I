"""The pc_* tools, run on the computer that is being controlled.

This is where a pc_* call ends up, whatever brain made it: in the R.U.B.A.I
server when it runs on your PC, or in the PC agent (rubai/pc_agent.py) when
the server runs elsewhere and your laptop is linked to it (rubai/pc_link.py).

The "yes" for pc_keyboard, pc_close_app and pc_run is asked before the call
reaches this module (skills with confirm=True). The agent can still refuse
those tools on its own side (--no-commands).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import pc_control, spotify

# Tools that change something: the agent can refuse them with --no-commands.
SENSITIVE = {"pc_keyboard", "pc_close_app", "pc_run"}


def _keyboard(text: str = "", keys: str = "") -> str:
    if keys:
        result = pc_control.press_keys(keys)
        if text:
            result += " " + pc_control.type_text(text)
        return result
    return pc_control.type_text(text)


def _windows(action: str, name: str = "") -> str:
    if action == "focus":
        return pc_control.focus_window(name)
    if action == "status":
        return pc_control.system_status()
    return pc_control.describe_windows()


TOOLS: dict[str, Callable[..., str]] = {
    "pc_open": lambda target: pc_control.open_target(target),
    "pc_play_music": lambda query, kind="track": spotify.play(query, kind),
    "pc_media": lambda action, steps=1: pc_control.media(action, steps),
    "pc_windows": _windows,
    "pc_find_files": lambda query, folder="": pc_control.find_files(query, folder),
    "pc_read_file": lambda path: pc_control.read_file(path),
    "pc_keyboard": _keyboard,
    "pc_close_app": lambda name: pc_control.close_app(name),
    "pc_run": lambda command: pc_control.run_command(command),
}


def execute(name: str, arguments: dict[str, Any], allow_sensitive: bool = True) -> str:
    """Run one pc_* tool here. Errors come back as text for the AI."""
    func = TOOLS.get(name)
    if func is None:
        return f"Error: unknown PC tool {name!r}."
    if name in SENSITIVE and not allow_sensitive:
        return "Error: this PC does not allow that action (agent started with --no-commands)."
    if not isinstance(arguments, dict):
        return "Error: the tool arguments must be a JSON object."
    try:
        return func(**arguments)
    except pc_control.PCError as e:
        return f"Error: {e}"
    except TypeError as e:
        return f"Error: wrong arguments ({e})."
    except Exception as e:  # noqa: BLE001 - one broken action must not stop the agent
        return f"Error: {type(e).__name__}: {e}"
