"""The computer as skills: R.U.B.A.I opens apps, plays music, finds files...

Each skill only describes the tool; the work is done by rubai/pc_tools.py on
the computer being controlled: this one, or your laptop linked to a
R.U.B.A.I server through the PC agent (rubai/pc_link.py decides).
Descriptions are very short on purpose: they are sent with every question.

Acting at once: opening things, music and volume, finding and reading files,
listing and switching windows. Needs the user's "yes" (confirm=True): typing
or pressing keys, closing apps and running commands.

Turn them all off with RUBAI_PC_CONTROL=off.
"""

from __future__ import annotations

from typing import Literal

from .. import pc_control, pc_link, spotify
from . import skill


def _schema(required: list[str], **props: dict) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


def _text(description: str = "") -> dict:
    return {"type": "string", **({"description": description} if description else {})}


@skill(
    "pc_open",
    "Open an app, website, file or folder on the user's PC.",
    _schema(["target"], target=_text("app name, URL, path or folder (downloads...)")),
)
def pc_open(target: str) -> str:
    return pc_link.dispatch("pc_open", {"target": target})


@skill(
    "pc_play_music",
    "Play music on Spotify.",
    _schema(
        ["query"],
        query=_text("song, artist, album or playlist"),
        kind={"type": "string", "enum": spotify.KINDS},
    ),
)
def pc_play_music(
    query: str, kind: Literal["track", "artist", "album", "playlist"] = "track"
) -> str:
    return pc_link.dispatch("pc_play_music", {"query": query, "kind": kind})


@skill(
    "pc_media",
    "Media keys: pause/resume, next, previous, volume (1 step = 2%).",
    _schema(
        ["action"],
        action={"type": "string", "enum": pc_control.MEDIA_ACTIONS},
        steps={"type": "integer"},
    ),
)
def pc_media(
    action: Literal[
        "play_pause", "next", "previous", "stop", "volume_up", "volume_down", "mute"
    ],
    steps: int = 1,
) -> str:
    return pc_link.dispatch("pc_media", {"action": action, "steps": steps})


@skill(
    "pc_windows",
    "List open windows, bring one to the front, or show PC status.",
    _schema(
        ["action"],
        action={"type": "string", "enum": ["list", "focus", "status"]},
        name=_text("for focus"),
    ),
)
def pc_windows(action: Literal["list", "focus", "status"], name: str = "") -> str:
    return pc_link.dispatch("pc_windows", {"action": action, "name": name})


@skill(
    "pc_find_files",
    "Find files by name in the user's folders. Returns path | size | date.",
    _schema(["query"], query=_text("words of the name"), folder=_text()),
)
def pc_find_files(query: str, folder: str = "") -> str:
    return pc_link.dispatch("pc_find_files", {"query": query, "folder": folder})


@skill(
    "pc_read_file",
    "Read a text file.",
    _schema(["path"], path=_text()),
)
def pc_read_file(path: str) -> str:
    return pc_link.dispatch("pc_read_file", {"path": path})


@skill(
    "pc_keyboard",
    "Type text or press a shortcut (ctrl+c, alt+tab, win+d) in the active window.",
    _schema([], text=_text(), keys=_text()),
    confirm=True,
)
def pc_keyboard(text: str = "", keys: str = "") -> str:
    return pc_link.dispatch("pc_keyboard", {"text": text, "keys": keys})


@skill(
    "pc_close_app",
    "Close an app's windows (unsaved work is asked about).",
    _schema(["name"], name=_text()),
    confirm=True,
)
def pc_close_app(name: str) -> str:
    return pc_link.dispatch("pc_close_app", {"name": name})


@skill(
    "pc_run",
    "Run a PowerShell command (sh on Mac/Linux) and get its output.",
    _schema(["command"], command=_text()),
    confirm=True,
)
def pc_run(command: str) -> str:
    return pc_link.dispatch("pc_run", {"command": command})
