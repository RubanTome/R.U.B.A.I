"""The app's tools as skills: the AI drives R.U.B.A.I itself.

Descriptions are kept very short: they are sent with every question (and
cached). The work is done by rubai/app_control.py, in the server. When these
skills run inside Claude Code's MCP process, there is no server object here,
so each call is forwarded to the running server over HTTP.
"""

from __future__ import annotations

import os
from typing import Literal

import httpx

from .. import app_control
from . import skill

PAGES = ["voice", "brain", "agent", "vision", "settings", "conversations", "exchanges", "close"]
BRAIN_ACTIONS = [
    "labels_on", "labels_off", "glow_on", "glow_off", "spin_on", "spin_off",
    "whole_brain", "close_note", "lobe", "open_in_notion", "sync",
]  # fmt: skip
SETTINGS = ["voice", "model", "provider", "speech", "read_aloud"]
PICTURE_ACTIONS = ["show", "replace", "another", "close", "close_all"]
CHAT_ACTIONS = [
    "list", "new", "open", "save", "off_record", "clear", "rename", "move",
    "new_folder",
]  # fmt: skip


def _call(tool: str, timeout: float = 20, **arguments: str) -> str:
    control = app_control.current
    if control is not None:
        return control.call(tool, arguments)
    url = os.environ.get("RUBAI_URL", "http://127.0.0.1:8000")
    try:
        res = httpx.post(
            f"{url}/api/app-tool",
            json={"tool": tool, "arguments": arguments},
            timeout=timeout,
        )
        res.raise_for_status()
        return res.json()["text"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return f"Error: the app did not answer ({e})."


def _schema(**props: dict) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": [next(iter(props))],
        "additionalProperties": False,
    }


def _text(description: str = "") -> dict:
    return {"type": "string", **({"description": description} if description else {})}


def _enum(values: list[str]) -> dict:
    return {"type": "string", "enum": values}


@skill(
    "app_find_notes",
    "Search the user's notes (Notion, shown in the Brain). Returns id | title.",
    _schema(query=_text()),
)
def app_find_notes(query: str) -> str:
    return _call("app_find_notes", query=query)


@skill(
    "app_open_note",
    "Open the Brain on a note and zoom on it.",
    _schema(id=_text("id from app_find_notes")),
)
def app_open_note(id: str) -> str:  # noqa: A002 - the name the AI sees
    return _call("app_open_note", id=id)


@skill("app_go", "Show an app page or panel.", _schema(to=_enum(PAGES)))
def app_go(
    to: Literal["voice", "brain", "agent", "vision", "settings", "conversations", "exchanges", "close"],
) -> str:
    return _call("app_go", to=to)


@skill(
    "app_brain",
    "Brain view: labels, glow, spin, whole brain, a lobe, Notion sync.",
    _schema(action=_enum(BRAIN_ACTIONS), lobe=_text()),
)
def app_brain(
    action: Literal[
        "labels_on",
        "labels_off",
        "glow_on",
        "glow_off",
        "spin_on",
        "spin_off",
        "whole_brain",
        "close_note",
        "lobe",
        "open_in_notion",
        "sync",
    ],  # fmt: skip
    lobe: str = "",
) -> str:
    return _call("app_brain", action=action, lobe=lobe)


@skill(
    "app_settings",
    "Change a setting. Empty value lists the choices.",
    _schema(setting=_enum(SETTINGS), value=_text()),
)
def app_settings(
    setting: Literal["voice", "model", "provider", "speech", "read_aloud"],
    value: str = "",
) -> str:
    return _call("app_settings", setting=setting, value=value)


@skill(
    "app_conversations",
    "Saved conversations and folders. value: title, folder or new name.",
    _schema(action=_enum(CHAT_ACTIONS), value=_text()),
)
def app_conversations(
    action: Literal[
        "list",
        "new",
        "open",
        "save",
        "off_record",
        "clear",
        "rename",
        "move",
        "new_folder",
    ],  # fmt: skip
    value: str = "",
) -> str:
    return _call("app_conversations", action=action, value=value)


@skill(
    "app_delete_conversation",
    "Delete a saved conversation (empty title = the open one).",
    {**_schema(title=_text()), "required": []},
    confirm=True,
)
def app_delete_conversation(title: str = "") -> str:
    return _call("app_delete_conversation", title=title)


@skill(
    "app_picture",
    "Web pictures on Vision, in the hands' circle. No browser needed.",
    _schema(
        action=_enum(PICTURE_ACTIONS),
        query=_text("what to show, e.g. Tesla logo (show, replace)"),
    ),
)
def app_picture(
    action: Literal["show", "replace", "another", "close", "close_all"],
    query: str = "",
) -> str:
    # Several web sources may be tried in turn: more time than other tools.
    return _call("app_picture", timeout=45, action=action, query=query)
