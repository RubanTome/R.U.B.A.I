"""Saved conversations, organised in folders (SQLite).

By default R.U.B.A.I is ephemeral: you talk, it answers, nothing is saved.
When saving is turned on in the app, each conversation and its messages are
kept in a small SQLite file (rubai.db in R.U.B.A.I's folder, ~/.rubai),
on your own computer.

This module also switches the brain between conversations (see
`BrainContexts`): every conversation keeps its own context with Claude.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    brain_state TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_conversation ON messages(conversation_id, id);
"""

ROLES = ("user", "assistant")
TITLE_LENGTH = 60


class NotFound(Exception):
    """The folder or conversation does not exist."""


def title_from(text: str) -> str:
    """A short title made from the first question."""
    text = " ".join(text.split())
    if len(text) <= TITLE_LENGTH:
        return text or "New conversation"
    return text[: TITLE_LENGTH - 1].rsplit(" ", 1)[0] + "…"


class ConversationStore:
    def __init__(self, path: Path | str):
        self.path = path
        self._db: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        # Opened on first use: the file is only created if saving is used.
        if self._db is None:
            if str(self.path) != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self.path), check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript(SCHEMA)
            self._db = db
        return self._db

    def _run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            db = self._connect()
            with db:
                return db.execute(sql, params)

    # ------------------------------------------------------------ folders
    def folders(self) -> list[dict[str, Any]]:
        rows = self._run("SELECT id, name FROM folders ORDER BY name COLLATE NOCASE")
        return [dict(r) for r in rows.fetchall()]

    def create_folder(self, name: str) -> dict[str, Any]:
        name = _clean_name(name, "New folder")
        cur = self._run(
            "INSERT INTO folders (name, created_at) VALUES (?, ?)", (name, time.time())
        )
        return {"id": cur.lastrowid, "name": name}

    def rename_folder(self, folder_id: int, name: str) -> dict[str, Any]:
        name = _clean_name(name, "New folder")
        cur = self._run("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id))
        if not cur.rowcount:
            raise NotFound(f"Folder {folder_id} not found.")
        return {"id": folder_id, "name": name}

    def delete_folder(self, folder_id: int) -> None:
        """Delete a folder. Its conversations are kept, outside any folder."""
        cur = self._run("DELETE FROM folders WHERE id = ?", (folder_id,))
        if not cur.rowcount:
            raise NotFound(f"Folder {folder_id} not found.")

    # ------------------------------------------------------ conversations
    def conversations(self) -> list[dict[str, Any]]:
        rows = self._run(
            """SELECT c.id, c.title, c.folder_id, c.updated_at,
                      (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)
                      AS message_count
               FROM conversations c ORDER BY c.updated_at DESC, c.id DESC"""
        )
        return [dict(r) for r in rows.fetchall()]

    def create_conversation(
        self,
        title: str | None = None,
        folder_id: int | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        messages = [m for m in messages or [] if m.get("role") in ROLES]
        if not title:
            first = next((m["text"] for m in messages if m["role"] == "user"), "")
            title = title_from(first)
        self._check_folder(folder_id)
        now = time.time()
        cur = self._run(
            "INSERT INTO conversations (title, folder_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (_clean_name(title, "New conversation"), folder_id, now, now),
        )
        conversation_id = cur.lastrowid
        for m in messages:
            self.add_message(conversation_id, m["role"], m["text"], m.get("model"))
        return self.conversation(conversation_id)

    def conversation(self, conversation_id: int) -> dict[str, Any]:
        row = self._run(
            "SELECT id, title, folder_id, created_at, updated_at FROM conversations"
            " WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if row is None:
            raise NotFound(f"Conversation {conversation_id} not found.")
        messages = self._run(
            "SELECT role, text, model, created_at FROM messages"
            " WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        ).fetchall()
        return {**dict(row), "messages": [dict(m) for m in messages]}

    def update_conversation(
        self, conversation_id: int, changes: dict[str, Any]
    ) -> dict[str, Any]:
        """Rename (title) and/or move (folder_id, None = no folder)."""
        self.conversation(conversation_id)  # raises NotFound
        if "title" in changes:
            self._run(
                "UPDATE conversations SET title = ? WHERE id = ?",
                (_clean_name(changes["title"], "New conversation"), conversation_id),
            )
        if "folder_id" in changes:
            self._check_folder(changes["folder_id"])
            self._run(
                "UPDATE conversations SET folder_id = ? WHERE id = ?",
                (changes["folder_id"], conversation_id),
            )
        return self.conversation(conversation_id)

    def delete_conversation(self, conversation_id: int) -> None:
        cur = self._run("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        if not cur.rowcount:
            raise NotFound(f"Conversation {conversation_id} not found.")

    def add_message(
        self, conversation_id: int, role: str, text: str, model: str | None = None
    ) -> None:
        now = time.time()
        self._run(
            "INSERT INTO messages (conversation_id, role, text, model, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (conversation_id, role, text, model, now),
        )
        self._run(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )

    def brain_state(self, conversation_id: int) -> dict[str, Any] | None:
        row = self._run(
            "SELECT brain_state FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
        if row is None:
            raise NotFound(f"Conversation {conversation_id} not found.")
        try:
            return json.loads(row["brain_state"]) if row["brain_state"] else None
        except ValueError:
            return None

    def save_brain_state(self, conversation_id: int, state: dict[str, Any] | None) -> None:
        try:
            data = json.dumps(state) if state else None
        except (TypeError, ValueError):
            # Not JSON (for example SDK objects): the text messages are enough
            # to rebuild the context later.
            data = None
        self._run(
            "UPDATE conversations SET brain_state = ? WHERE id = ?",
            (data, conversation_id),
        )

    def _check_folder(self, folder_id: int | None) -> None:
        if folder_id is None:
            return
        row = self._run("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if row is None:
            raise NotFound(f"Folder {folder_id} not found.")


def _clean_name(name: str | None, default: str) -> str:
    name = " ".join((name or "").split())[:120]
    return name or default


# ---------------------------------------------------------------- brain
EPHEMERAL = "ephemeral"


class BrainContexts:
    """Gives each conversation its own context with the brain.

    The brain holds one conversation at a time. Before a question for another
    conversation (or for the ephemeral mode), the current context is put
    aside and the target one is restored:
      - in memory while the server runs (exact, fast);
      - from the saved brain state (for example the Claude Code session id);
      - otherwise rebuilt from the saved text messages, when the brain allows it.
    """

    def __init__(self, store: ConversationStore):
        self.store = store
        self.active: Any = EPHEMERAL
        self._kept: dict[Any, Any] = {}
        self.lock = threading.RLock()

    def switch(self, brain: Any, key: Any) -> None:
        """Make `key` (a conversation id or EPHEMERAL) the brain's context."""
        with self.lock:
            if key == self.active:
                return
            if self.active is not None:
                self._kept[self.active] = export_state(brain)
            state = self._kept.pop(key, None)
            if state is None and key != EPHEMERAL:
                state = self.store.brain_state(key)
                if state is not None and state.get("backend") != _backend(brain):
                    state = None  # made by another brain: not usable here
                if state is None:
                    state = _state_from_messages(brain, self.store.conversation(key))
            import_state(brain, state)
            self.active = key

    def adopt(self, brain: Any, key: Any) -> None:
        """The current ephemeral context becomes conversation `key`."""
        with self.lock:
            if self.active == EPHEMERAL:
                self.store.save_brain_state(key, export_state(brain))
                self.active = key

    def forget(self, key: Any) -> None:
        """A conversation was deleted."""
        with self.lock:
            self._kept.pop(key, None)
            if self.active == key:
                self.active = None  # the next question starts fresh

    def new_brain(self) -> None:
        """Another brain (provider) took over: it starts with a fresh context."""
        with self.lock:
            self._kept.clear()
            self.active = EPHEMERAL

    def clear_ephemeral(self, brain: Any) -> None:
        with self.lock:
            if self.active == EPHEMERAL:
                brain.reset()
            else:
                self._kept.pop(EPHEMERAL, None)


def _backend(brain: Any) -> str | None:
    return getattr(brain, "provider", None) or getattr(brain, "backend", None)


def export_state(brain: Any) -> dict[str, Any] | None:
    if hasattr(brain, "export_state"):
        state = brain.export_state()
    elif hasattr(brain, "session_id"):
        state = {"session_id": brain.session_id}
    elif hasattr(brain, "history"):
        state = {"history": list(brain.history)}
    else:
        return None
    return {**(state or {}), "backend": _backend(brain)}


def import_state(brain: Any, state: dict[str, Any] | None) -> None:
    if state is not None:
        state = {k: v for k, v in state.items() if k != "backend"}
    if hasattr(brain, "import_state"):
        brain.import_state(state)
        return
    brain.reset()
    if not state:
        return
    if "session_id" in state and hasattr(brain, "session_id"):
        brain.session_id = state["session_id"]
    if "history" in state and hasattr(brain, "history"):
        brain.history[:] = list(state["history"])


def _state_from_messages(brain: Any, conversation: dict[str, Any]) -> dict | None:
    """Plain text history, for brains that keep the messages themselves."""
    if not hasattr(brain, "history") and not hasattr(brain, "import_state"):
        return None
    history = [
        {"role": m["role"], "content": m["text"]} for m in conversation["messages"]
    ]
    return {"history": history} if history else None
