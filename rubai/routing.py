"""Pick the connectors a question needs, before asking Claude.

Every connector Claude Code loads adds its instructions and the names of its
tools to the context, re-read at every step. Most questions only need one
connector, or none ("who are you?", "tell me a joke"). R.U.B.A.I looks for
simple keywords in the question (no extra AI call) and only loads the
connectors it talks about; the others are turned off for that answer.

Within a conversation, a connector stays loaded once it was needed, so a
follow-up like "and on Tuesday?" still reaches the calendar.
"""

from __future__ import annotations

import re
import unicodedata

# Notion words split in two: calendar questions only need the calendar tools
# of the Notion connector (loaded at once, see claude_code.py); the others
# need its pages, databases... (searched with ToolSearch).
CALENDAR_WORDS: tuple[str, ...] = (
    "agenda", "calendar", "calendrier", "planning", "horaire",
    "emploi du temps", "rendez", "rdv", "reunion", "meeting", "evenement",
    "event", "cours", "examen", "lundi", "mardi", "mercredi", "jeudi",
    "vendredi", "samedi", "dimanche", "demain", "hier", "aujourd",
    "ce soir", "cette semaine", "semaine prochaine", "weekend", "week-end",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "tomorrow", "today", "yesterday", "schedule",
)  # fmt: skip
NOTION_PAGE_WORDS: tuple[str, ...] = (
    "notion", "note", "page", "tache", "task", "todo", "projet", "project",
    "base de donnees", "database", "wiki",
)  # fmt: skip

# Connector name (as `claude mcp list` shows it, without "claude.ai ") ->
# words that mean the question needs it. Words are matched at the start of a
# word, without accents and case: "agenda" also matches "agendas".
ROUTES: dict[str, tuple[str, ...]] = {
    "Notion": NOTION_PAGE_WORDS + CALENDAR_WORDS,
    "Gmail": (
        "gmail", "mail", "e-mail", "courriel", "message", "inbox",
        "boite de reception", "boite mail", "expediteur", "destinataire",
        "brouillon", "draft", "spam", "piece jointe", "attachment", "newsletter",
    ),
    "onenote": ("onenote", "one note", "carnet", "bloc-notes", "bloc notes"),
}  # fmt: skip


def normalize(text: str) -> str:
    """Lowercase, without accents, with single spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("’", "'")
    return " ".join(text.lower().split())


# Notes the app adds after the question (see app_control.py) start with this:
# their words (note titles...) must not load a connector.
APP_NOTE_MARKER = "\n\n[App "


def needed_connectors(text: str) -> set[str]:
    """Names of the connectors the question talks about."""
    return {name for name, words in ROUTES.items() if _mentions(words, text)}


def needs_notion_pages(text: str) -> bool:
    """True if the question is about Notion pages, not only the calendar."""
    return _mentions(NOTION_PAGE_WORDS, text)


def _mentions(words: tuple[str, ...], text: str) -> bool:
    clean = normalize(text.split(APP_NOTE_MARKER)[0])
    return any(re.search(r"(?<![a-z])" + re.escape(w), clean) for w in words)
