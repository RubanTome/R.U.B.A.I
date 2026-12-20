"""The app's own tools: the AI drives R.U.B.A.I by itself.

When you say "go to the brain and find the Lab 7 DNS page", the AI (Claude,
Ollama...) understands what you want and acts with these tools, step by step:
it searches your notes, reads the candidates, picks the right one and opens
it. Nothing is decided by keywords: the AI reasons, the tools act.

The same tools work with every brain (see skills/app.py):
- the Claude API, Ollama and OpenAI-compatible models call them directly
  (function calling), and they run here, in the server;
- Claude Code calls them over MCP; the MCP server runs in its own process,
  so it forwards each call to this server (POST /api/app-tool).

Kept cheap on purpose: very short tool descriptions, compact results (a few
lines of text), the Brain is searched locally (no Notion call, no token), and
the screen the user is looking at fits in one line.

A tool never answers the user itself: it returns a short text for the AI and
queues "UI commands" for the browser ({"do": "brain", "focus": id}...), sent
with the AI's answer. Deleting a conversation waits for the user's "yes",
like every other change (permissions.py).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from . import image_search
from .routing import normalize

# Notes listed by app_find_notes, and conversations by app_conversations.
MAX_RESULTS = 8

# Spoken number words -> digits, so "labo sept" finds "Labo 7".
NUMBER_WORDS = {
    "zero": "0", "un": "1", "une": "1", "deux": "2", "trois": "3", "quatre": "4",
    "cinq": "5", "six": "6", "sept": "7", "huit": "8", "neuf": "9", "dix": "10",
    "onze": "11", "douze": "12", "treize": "13", "quatorze": "14",
    "quinze": "15", "seize": "16", "vingt": "20",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12", "twenty": "20",
    # Frequent mishearings of "sept".
    "set": "7", "sete": "7",
}  # fmt: skip

# Words of a command that are not part of what to look for.
FILLER = set(
    """
    a ai alle aller allez au aux avec brain c ca ce cerveau cette cherche
    chercher cherches comment d dans de des di dis du e elle en est et ete
    exemple fais genre j je l la le les localise localiser m ma me mes moi mon
    montre montrer montres n ne nommee note notes ou ouvre ouvrir page pages par
    peux plait pourrais pour qu que qui retrouve retrouver s se section sil stp
    sur svp t ta te tes toi ton trouve trouver trouves tu un une va vas veux
    voir voudrais vous y zoom zoome zoomer appelee appelle intitulee affiche
    afficher dedans liste svp quoi est-ce estce lui ici la-bas fiche celui
    celle avec one with
    an and called can could find for go in is it look me my named of on open
    please search show take the titled to where which you
    """.split()
)


def words(text: str) -> list[str]:
    """Normalized words of a text, with spoken numbers turned into digits.

    Spelled letters are joined back: "D N S" or "D.N.S." becomes "dns".
    """
    clean = re.sub(r"[^a-z0-9]+", " ", normalize(text))
    out: list[str] = []
    letters: list[str] = []
    for w in clean.split():
        if len(w) == 1 and w.isalpha():
            letters.append(w)
            continue
        if letters:
            out.append("".join(letters) if len(letters) > 1 else letters[0])
            letters = []
        out.append(NUMBER_WORDS.get(w, w))
    if letters:
        out.append("".join(letters) if len(letters) > 1 else letters[0])
    return out


def query_words(text: str) -> list[str]:
    """What is left of a command once its filler words are gone."""
    return [w for w in words(text) if w not in FILLER]


def _word_match(q: str, t: str) -> bool:
    if q.isdigit() or t.isdigit():
        return q == t
    if q == t or (len(q) >= 3 and t.startswith(q)) or (len(t) >= 3 and q.startswith(t)):
        return True
    # A small recognition mistake ("labot" for "labo", "dnss" for "dns").
    return len(q) >= 4 and SequenceMatcher(None, q, t).ratio() >= 0.8


def _similar(q: str, t: str) -> bool:
    """Close enough to be a mishearing ("dhcp" is not "dns", "reso" is "reseau")."""
    if q.isdigit() or t.isdigit() or len(q) < 3 or len(t) < 3:
        return False
    return SequenceMatcher(None, q, t).ratio() >= 0.6


def rank_notes(
    query: list[str], nodes: list[dict[str, Any]]
) -> list[tuple[float, float, dict[str, Any]]]:
    """Notes that match the query, best first: (score, title coverage, note).

    A query word found in the title counts 1, a near match in the title 0.6,
    a word found only in the note's path (its parent pages) or its first
    lines 0.5. Score = average over the query words.
    """
    if not query:
        return []
    by_id = {n["id"]: n for n in nodes}
    ranked = []
    for node in nodes:
        title = words(str(node.get("title") or ""))
        if not title:
            continue
        context: list[str] = []
        parent, seen = node.get("parent"), set()
        while parent in by_id and parent not in seen and len(seen) < 4:
            seen.add(parent)
            context += words(by_id[parent].get("title") or "")
            parent = by_id[parent].get("parent")
        context += words(str(node.get("excerpt") or "")[:300])
        total = 0.0
        for q in query:
            if any(_word_match(q, t) for t in title):
                total += 1
            elif any(_similar(q, t) for t in title):
                total += 0.6
            elif any(_word_match(q, c) for c in context):
                total += 0.5
        if not total:
            continue
        covered = sum(1 for t in title if any(_word_match(q, t) for q in query))
        ranked.append((total / len(query), covered / len(title), node))
    ranked.sort(key=lambda r: (r[0], r[1], r[2].get("degree", 0)), reverse=True)
    return ranked


def best_matches(
    query: list[str], items: list[dict[str, Any]], key: str = "title", limit: int = 3
) -> list[dict[str, Any]]:
    """Items whose title has most of the query words, best first.

    Score = share of the query words found in the title, then share of the
    title covered (a short exact title beats a long one), then how connected
    the note is.
    """
    if not query:
        return []
    scored = []
    for item in items:
        title = words(str(item.get(key) or ""))
        if not title:
            continue
        hits = sum(1 for q in query if any(_word_match(q, t) for t in title))
        if not hits:
            continue
        covered = sum(1 for t in title if any(_word_match(q, t) for q in query))
        score = hits / len(query)
        if score < 0.6:
            continue
        scored.append((score, covered / len(title), item.get("degree", 0), item))
    scored.sort(key=lambda s: (s[0], s[1], s[2]), reverse=True)
    return [s[3] for s in scored[:limit]]


# ------------------------------------------------------------------ tools


class AppControl:
    """Runs the app tools with the app's own data (Notion cache, voices...)."""

    def __init__(
        self,
        *,
        graph: Callable[[], dict[str, Any] | None],
        sync: Callable[[], Any],
        voices: Callable[[], list[dict[str, str]]],
        models: Callable[[], list[dict[str, str]]],
        providers: Callable[[], list[dict[str, Any]]],
        switch_provider: Callable[[str], Any],
        store: Any,
        find_images: Callable[[str], list[dict[str, str]]] = image_search.search_images,
    ):
        self._graph = graph
        self._sync = sync
        self._voices = voices
        self._models = models
        self._providers = providers
        self._switch_provider = switch_provider
        self._store = store
        self.find_images = find_images
        self._lock = threading.Lock()
        # State of the answer being written: see begin() and finish().
        self.ui: list[dict[str, Any]] = []
        self._on_command: Callable[[dict[str, Any]], None] | None = None
        self.conversation_id: int | None = None
        self.screen = ""
        self._later: list[Callable[[], Any]] = []
        self.tools: dict[str, Callable[..., str]] = {
            "app_find_notes": self.find_notes,
            "app_open_note": self.open_note,
            "app_go": self.go,
            "app_brain": self.brain,
            "app_settings": self.settings,
            "app_conversations": self.conversations,
            "app_delete_conversation": self.delete_conversation,
            "app_picture": self.picture,
        }

    # -------------------------------------------------------- one answer
    def begin(
        self,
        conversation_id: int | None = None,
        screen: str = "",
        on_command: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Called before the AI answers: a clean list of UI commands.

        on_command, if given, gets each UI command as soon as a tool asks for
        it, so the page can act while the answer is still being said.
        """
        with self._lock:
            self.ui = []
            self._on_command = on_command
            self._later = []
            self.conversation_id = conversation_id
            self.screen = screen or ""

    def finish(self) -> list[dict[str, Any]]:
        """Called after the answer: the UI commands, and what had to wait."""
        with self._lock:
            ui, later = self.ui, self._later
            self.ui, self._later = [], []
            self._on_command = None
        for action in later:
            action()
        return ui

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Run one tool; errors come back as text for the AI."""
        tool = self.tools.get(name)
        if tool is None:
            return f"Error: unknown app tool {name!r}."
        try:
            return tool(**{k: v for k, v in (arguments or {}).items() if v is not None})
        except TypeError as e:
            return f"Error: wrong arguments ({e})."

    def _push(self, **command: Any) -> None:
        with self._lock:
            self.ui.append(command)
            listener = self._on_command
        if listener:
            listener(dict(command))

    def _on_brain_page(self) -> bool:
        return "page=brain" in self.screen

    # -------------------------------------------------------- the Brain
    def _nodes(self) -> list[dict[str, Any]]:
        return (self._graph() or {}).get("nodes") or []

    def _where(self, node: dict[str, Any], by_id: dict[str, Any]) -> str:
        parent = by_id.get(node.get("parent") or "")
        return f" (in {parent['title']})" if parent else ""

    def find_notes(self, query: str) -> str:
        nodes = self._nodes()
        if not nodes:
            return "The Brain is empty: Notion is not synced yet (app_brain sync)."
        wanted = query_words(query) or words(query)
        ranked = [r[2] for r in rank_notes(wanted, nodes)]
        if len(ranked) < MAX_RESULTS:
            # A badly heard name: add the titles that look the most like it.
            said = " ".join(wanted)
            taken = {n["id"] for n in ranked}
            alike = sorted(
                (
                    (
                        SequenceMatcher(
                            None, said, " ".join(words(n["title"]))
                        ).ratio(),
                        n,
                    )
                    for n in nodes
                    if n["id"] not in taken
                ),
                key=lambda a: a[0],
                reverse=True,
            )
            ranked += [n for r, n in alike[: MAX_RESULTS - len(ranked)] if r >= 0.45]
        found = ranked[:MAX_RESULTS]
        if not found:
            return f"No note matches {query!r}. Try other words."
        if self._on_brain_page():
            # Light them up while the AI decides.
            self._push(do="brain", candidates=[n["id"] for n in found], query=query)
        by_id = {n["id"]: n for n in nodes}
        return "\n".join(
            f"{n['id']} | {n['title']}{self._where(n, by_id)}" for n in found
        )

    def open_note(self, id: str) -> str:  # noqa: A002 - the name the AI sees
        nodes = self._nodes()
        by_id = {n["id"]: n for n in nodes}
        node = by_id.get(id.strip())
        if node is None:
            return "Unknown note id: use an id from app_find_notes."
        self._push(do="brain", focus=node["id"], query=node["title"])
        return f"Opened {node['title']!r}{self._where(node, by_id)} on the Brain page."

    def brain(self, action: str, lobe: str = "") -> str:
        action = action.strip().lower()
        if action == "sync":
            try:
                self._sync()
            except Exception as e:  # noqa: BLE001 - not configured: say so
                return f"Can't sync: {e}"
            self._push(do="brain_sync")
            return "Notion sync started (no token used)."
        if action == "lobe":
            lobes = (self._graph() or {}).get("lobes") or []
            hits = best_matches(words(lobe), lobes, limit=1)
            if not hits:
                names = ", ".join(lo["title"] for lo in lobes) or "none"
                return f"No lobe {lobe!r}. Lobes: {names}."
            self._push(do="brain_lobe", id=hits[0]["id"])
            return f"Showing the {hits[0]['title']!r} lobe."
        if action == "open_in_notion":
            self._push(do="open_notion")
            return "Opening the selected note in Notion."
        views = {"whole_brain": ("home", None), "close_note": ("close", None)}
        for tool in ("labels", "glow", "spin"):
            views[f"{tool}_on"] = (tool, True)
            views[f"{tool}_off"] = (tool, False)
        if action not in views:
            return f"Unknown action. Use one of: {', '.join(views)}, lobe, sync, open_in_notion."
        tool, on = views[action]
        command: dict[str, Any] = {"do": "brain_view", "tool": tool}
        if on is not None:
            command["on"] = on
        self._push(**command)
        return "Done."

    # -------------------------------------------------------- pages
    def go(self, to: str) -> str:
        to = to.strip().lower()
        pages = {"voice": "/", "brain": "/brain", "agent": "/agent", "vision": "/vision"}
        if to in pages:
            self._push(do="navigate", to=pages[to])
            return f"Showing the {to} page."
        panels = {"settings": "settings", "conversations": "library",
                  "exchanges": "transcript", "close": None}  # fmt: skip
        if to not in panels:
            return "Use one of: voice, brain, agent, vision, settings, conversations, exchanges, close."
        self._push(do="panel", name=panels[to])
        return "Done."

    # -------------------------------------------------------- settings
    def settings(self, setting: str, value: str = "") -> str:
        setting, value = setting.strip().lower(), value.strip()
        if setting == "voice":
            voices = self._voices()
            if not value:
                return "Voices: " + ", ".join(
                    f"{v['name']} ({v['gender']})" for v in voices
                )
            gender = {"man": "male", "male": "male", "woman": "female",
                      "female": "female"}.get(value.lower())  # fmt: skip
            pick = (
                next((v for v in voices if v["gender"] == gender), None)
                if gender
                else next(iter(best_matches(words(value), voices, "name", 1)), None)
            )
            if pick is None:
                return f"No voice {value!r}. Call with an empty value to list them."
            self._push(do="voice", id=pick["id"])
            return f"Voice set to {pick['name']}."
        if setting == "model":
            models = self._models()
            match = next(
                (m for m in models if value.lower() in (m["id"], m["label"].lower())),
                None,
            )
            if match is None:
                return "Models: " + ", ".join(m["label"] for m in models)
            self._push(do="model", id=match["id"])
            return f"Model set to {match['label']}."
        if setting == "provider":
            infos = self._providers()
            match = next(
                (
                    p
                    for p in infos
                    if value
                    and normalize(value)
                    in (p["id"], normalize(p["label"].split(" (")[0]))
                ),
                None,
            )
            if match is None:
                return "Providers: " + ", ".join(
                    f"{p['id']}{'' if p.get('ready', True) else ' (not set up)'}"
                    for p in infos
                )
            # Switched once this answer is done (it is the brain answering).
            with self._lock:
                self._later.append(lambda: self._switch_provider(match["id"]))
            self._push(do="provider")
            return f"Switching to {match['label']} after this answer."
        if setting == "speech":
            mode = {"browser": "browser", "whisper": "local", "local": "local",
                    "auto": "auto"}.get(value.lower())  # fmt: skip
            if mode is None:
                return "Speech recognition: browser, whisper or auto."
            self._push(do="stt", value=mode)
            return f"Speech recognition set to {value}."
        if setting == "read_aloud":
            on = value.lower() not in ("off", "false", "no", "0")
            self._push(do="read_aloud", on=on)
            return f"Reading answers aloud: {'on' if on else 'off'}."
        return "Settings: voice, model, provider, speech, read_aloud."

    # -------------------------------------------------------- conversations
    def _find_chat(self, title: str) -> dict[str, Any] | None:
        chats = self._store.conversations()
        if not title:
            return next((c for c in chats if c["id"] == self.conversation_id), None)
        hits = best_matches(query_words(title) or words(title), chats, limit=1)
        return hits[0] if hits else None

    def conversations(self, action: str, value: str = "") -> str:
        action, value = action.strip().lower(), value.strip()
        simple = {"new": "new_chat", "save": "save_chat",
                  "off_record": "off_record", "clear": "clear_chat"}  # fmt: skip
        if action in simple:
            self._push(do=simple[action])
            return "Done."
        if action == "list":
            folders = {f["id"]: f["name"] for f in self._store.folders()}
            chats = self._store.conversations()[: MAX_RESULTS * 2]
            current = self.conversation_id
            lines = [
                f"{c['title']}"
                + (
                    f" [folder {folders[c['folder_id']]}]"
                    if c.get("folder_id") in folders
                    else ""
                )
                + (" (open)" if c["id"] == current else "")
                for c in chats
            ]
            return (
                "Conversations: "
                + ("; ".join(lines) or "none")
                + ". Folders: "
                + (", ".join(folders.values()) or "none")
            )
        if action == "open":
            chat = self._find_chat(value)
            if chat is None:
                return f"No conversation {value!r}. Use action list."
            self._push(do="open_chat", id=chat["id"])
            return f"Opened {chat['title']!r}."
        if action == "new_folder":
            folder = self._store.create_folder(value)
            self._push(do="library")
            return f"Folder {folder['name']!r} created."
        if action in ("rename", "move"):
            chat = self._find_chat("")
            if chat is None:
                return "No saved conversation is open (the talk is off the record)."
            if action == "rename":
                if not value:
                    return "Give the new title as value."
                done = self._store.update_conversation(chat["id"], {"title": value})
                self._push(do="library")
                return f"Renamed to {done['title']!r}."
            folders = self._store.folders()
            hits = best_matches(words(value), folders, "name", 1)
            if not hits:
                return "No such folder. Folders: " + (
                    ", ".join(f["name"] for f in folders) or "none"
                )
            self._store.update_conversation(chat["id"], {"folder_id": hits[0]["id"]})
            self._push(do="library")
            return f"Moved to folder {hits[0]['name']!r}."
        return "Actions: list, new, open, save, off_record, clear, rename, move, new_folder."

    def delete_conversation(self, title: str = "") -> str:
        """Runs only after the user's "yes" (confirm=True in skills/app.py)."""
        chat = self._find_chat(title)
        if chat is None:
            return "No such conversation."
        self._store.delete_conversation(chat["id"])
        self._push(do="deleted_chat", id=chat["id"])
        return f"Deleted {chat['title']!r}."

    # -------------------------------------------------------- Vision
    def picture(self, action: str = "show", query: str = "") -> str:
        """Web pictures on the Vision page, in the circle of the hands.

        show: a new picture; replace: a new picture in place of the last one
        (no query: another result of the same search); another: the next
        result of the last search; close / close_all: take them away.
        """
        action, query = action.strip().lower(), query.strip()
        if action == "replace" and not query:
            action = "another"
        if action in ("another", "close", "close_all"):
            self._push(do="vision_picture", action=action)
            return {"another": "Showing another picture.", "close": "Closed.",
                    "close_all": "Closed all the pictures."}[action]  # fmt: skip
        if action not in ("show", "replace"):
            return "Actions: show, replace, another, close, close_all."
        if not query:
            return "Give what to look for."
        pictures = self.find_images(query)
        if not pictures:
            return (
                f"No picture found for {query!r} (web picture search failed). "
                "Don't open a browser: say so, or try a simpler query."
            )
        if "page=vision" not in self.screen:
            self._push(do="navigate", to="/vision")
        command: dict[str, Any] = {
            "do": "vision_image",
            "query": query,
            "pictures": pictures,
        }
        if action == "replace":
            command["replace"] = True
        self._push(**command)
        return f"Shown on Vision: {pictures[0]['title'] or query}."


# The app's tools, once the server has started (see server.py). The skills in
# skills/app.py use it, or forward the call to the server when they run in
# Claude Code's MCP process.
current: AppControl | None = None
