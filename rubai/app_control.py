"""Drive the whole app by voice, spending as few tokens as possible.

"Go to the brain and find the Lab 7 DNS page", "switch to Haiku", "use a male
voice", "new conversation", "sync Notion"... are commands for the app, not
questions for the AI. They are handled in three layers, cheapest first:

1. **Local intent router** (`route`): simple French/English patterns. When a
   sentence clearly is a command, it runs at once: no model call, 0 token,
   instant answer. This covers almost every command.
2. **Small hint for the model** (`hint`): when a sentence looks like it is
   about the app but no pattern matched, about a hundred tokens describing the
   actions are added to the question. The model answers with one plain line
   such as "ACT find lab 7 dns". No tool definitions, no extra round trip, and
   it works with every brain, even small local models without tool support.
3. **The action itself** (`AppControl.run`) never needs the model either:
   searching the Brain reads the local Notion cache, picking a voice or a
   model reads the app's own lists.

An action returns a short spoken reply and "UI commands" for the browser
(open the Brain on a note, change the voice...). Nothing here writes outside
the app: anything that would (send a mail, edit Notion) stays with the brain
and its confirmation rule.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from .routing import normalize

# Sentences longer than this are questions, not commands.
MAX_COMMAND_WORDS = 30

# Spoken number words -> digits, so "labo sept" finds "Labo 7".
NUMBER_WORDS = {
    "zero": "0", "un": "1", "une": "1", "deux": "2", "trois": "3", "quatre": "4",
    "cinq": "5", "six": "6", "sept": "7", "huit": "8", "neuf": "9", "dix": "10",
    "onze": "11", "douze": "12", "treize": "13", "quatorze": "14",
    "quinze": "15", "seize": "16", "vingt": "20",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12", "twenty": "20",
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
    afficher dedans liste svp quoi est-ce estce
    an and called can could find for go in is it look me my named of on open
    please search show take the titled to where which you
    """.split()
)

# Words that make a sentence look like it is about the app itself (layer 2).
APP_WORDS = (
    "brain", "cerveau", "section", "voix", "voice", "modele", "model", "haiku",
    "sonnet", "opus", "ollama", "provider", "fournisseur", "conversation",
    "discussion", "reglage", "parametre", "settings", "synchro", "sync",
    "appli", "application", "interface", "accueil", "zoom",
)  # fmt: skip

# The actions, as the model sees them in the hint. Keep it short: every
# character is paid at each question that gets the hint. Avoid words that
# load a connector by themselves (see routing.py: "note", "page", "task"...).
HINT = (
    "\n\n[App control] If the user wants to control the R.U.B.A.I app, reply "
    "with one line only: ACT <action> <argument>. Actions: open "
    "<voice|brain|settings|chats|exchanges>; find <title in the Brain map>; "
    "sync; voice <man|woman|next|name>; model <haiku|sonnet|opus|default>; "
    "provider <claude-code|anthropic|ollama|openai>; new_chat; open_chat "
    "<title>; off_record; save_chat; clear_chat. Otherwise answer normally."
)

ACT_LINE = re.compile(r"^[\s`*\"']*ACT[:\s]+([a-z_-]+)\s*(.*?)[\s`*\"'.]*$", re.I)


@dataclass
class Outcome:
    """What an action did: a short sentence to say, and commands for the browser."""

    reply: str
    ui: list[dict[str, Any]] = field(default_factory=list)


# ------------------------------------------------------------------ texts

TEXTS = {
    "fr": {
        "open_brain": "J'ouvre le brain.",
        "open_voice": "Retour à l'accueil.",
        "open_panel": "C'est ouvert.",
        "close_panel": "C'est fermé.",
        "found": "Voilà « {title} », dans {where}.",
        "found_top": "Voilà « {title} ».",
        "not_found": "Je ne trouve aucune note « {query} » dans le brain.",
        "no_brain": "Le brain est vide. Connecte Notion puis lance une synchro.",
        "what_find": "Quelle note dois-je chercher dans le brain ?",
        "sync": "Je relis tes notes Notion, sans utiliser de token.",
        "sync_off": "Notion n'est pas connecté : ajoute RUBAI_NOTION_TOKEN dans .env.",
        "voice": "Voilà, c'est la voix de {name}.",
        "voice_next": "Je change de voix.",
        "voice_unknown": "Je ne connais pas cette voix.",
        "model": "C'est noté, je passe sur {name}.",
        "model_default": "Je reprends le modèle par défaut.",
        "model_unknown": "Ce modèle n'est pas disponible ici.",
        "provider": "Je passe sur {name}.",
        "provider_unknown": "Je ne connais pas ce cerveau.",
        "new_chat": "Nouvelle conversation.",
        "open_chat": "J'ouvre « {title} ».",
        "chat_not_found": "Je ne trouve pas de conversation « {query} ».",
        "off_record": "On repasse en mode confidentiel, rien n'est enregistré.",
        "save_chat": "J'enregistre cette conversation.",
        "clear_chat": "C'est oublié.",
    },
    "en": {
        "open_brain": "Opening the brain.",
        "open_voice": "Back to the home screen.",
        "open_panel": "Here it is.",
        "close_panel": "Closed.",
        "found": 'Here is "{title}", in {where}.',
        "found_top": 'Here is "{title}".',
        "not_found": 'I can\'t find any note called "{query}" in the brain.',
        "no_brain": "The brain is empty. Connect Notion, then sync it.",
        "what_find": "Which note should I look for in the brain?",
        "sync": "Reading your Notion notes again, without any token.",
        "sync_off": "Notion is not connected: add RUBAI_NOTION_TOKEN to .env.",
        "voice": "Done, this is {name}'s voice.",
        "voice_next": "Switching voice.",
        "voice_unknown": "I don't know that voice.",
        "model": "Got it, switching to {name}.",
        "model_default": "Back to the default model.",
        "model_unknown": "That model is not available here.",
        "provider": "Switching to {name}.",
        "provider_unknown": "I don't know that brain.",
        "new_chat": "New conversation.",
        "open_chat": 'Opening "{title}".',
        "chat_not_found": 'I can\'t find a conversation called "{query}".',
        "off_record": "Back off the record, nothing is saved.",
        "save_chat": "Saving this conversation.",
        "clear_chat": "Forgotten.",
    },
}


# ------------------------------------------------------------------ matching


def words(text: str) -> list[str]:
    """Normalized words of a text, with spoken numbers turned into digits."""
    clean = re.sub(r"[^a-z0-9]+", " ", normalize(text))
    return [NUMBER_WORDS.get(w, w) for w in clean.split()]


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


# ------------------------------------------------------------------ router

VERB_GO = r"(va|vas|aller|allons|ouvre|ouvrir|affiche|afficher|montre|montrer|retourne|reviens|revenir|passe|emmene|go|open|show|back|take|switch)"
VERB_FIND = r"(cherche|chercher|trouve|trouver|retrouve|localise|zoome?|ou est|ou se trouve|find|search|look|locate|where)"
VERB_SET = r"(change|changer|mets|met|mettre|prends|prendre|utilise|utiliser|passe|passer|choisis|bascule|active|switch|use|set|pick|try|essaie)"
BRAIN = r"(brain|cerveau)"
HOME = r"(accueil|vocal|voice|home|ecran principal|page principale|orbe)"


def _has(pattern: str, text: str) -> bool:
    return re.search(r"(?<![a-z])" + pattern + r"(?![a-z])", text) is not None


def route(text: str) -> tuple[str, str] | None:
    """(action, argument) when the sentence clearly is an app command."""
    clean = normalize(text).strip(" .!?")
    if not clean or len(clean.split()) > MAX_COMMAND_WORDS:
        return None

    # Sync the Brain with Notion.
    if _has(
        r"(synchronise|synchroniser|synchro|sync|resync|mets a jour|mettre a jour|actualise|rafraichis|refresh|update|relis)",
        clean,
    ) and _has(r"(brain|cerveau|notion|notes)", clean):
        return ("sync", "")

    # Find a note in the Brain.
    if _has(VERB_FIND, clean) and (
        _has(BRAIN, clean)
        or _has(r"(ou est|ou se trouve|where is)", clean)
        and _has(r"(page|note)s?", clean)
    ):
        return ("find", " ".join(query_words(clean)))

    # Voice of the assistant.
    if _has(r"(voix|voice)", clean) and (
        _has(VERB_SET, clean) or _has(r"(autre|another|different)", clean)
    ):
        if _has(r"(homme|masculine?|male|man|garcon|grave)", clean):
            return ("voice", "man")
        if _has(r"(femme|feminine?|female|woman|fille)", clean):
            return ("voice", "woman")
        rest = [
            w
            for w in query_words(clean)
            if w
            not in {
                "voix",
                "voice",
                "change",
                "changer",
                "mets",
                "met",
                "prends",
                "utilise",
                "passe",
                "autre",
                "another",
                "different",
                "use",
                "set",
                "switch",
                "plus",
                "nouvelle",
                "new",
            }
        ]
        return ("voice", " ".join(rest) or "next")

    # Model.
    model = re.search(r"(?<![a-z])(haiku|sonnet|opus)(?![a-z])", clean)
    if model and (_has(VERB_SET, clean) or _has(r"(modele|model)", clean)):
        return ("model", model.group(1))
    if (
        _has(r"(modele|model)", clean)
        and _has(r"(par defaut|default|normal)", clean)
        and _has(VERB_SET + "|reprends|remets|back", clean)
    ):
        return ("model", "default")

    # Provider (the brain that thinks).
    provider = None
    if _has(r"ollama", clean):
        provider = "ollama"
    elif _has(r"(openai|open ai|openrouter|lm studio)", clean):
        provider = "openai"
    elif _has(r"(api claude|claude api|api anthropic|anthropic)", clean):
        provider = "anthropic"
    elif _has(r"claude code", clean):
        provider = "claude-code"
    if provider and _has(VERB_SET, clean):
        return ("provider", provider)

    # Conversations.
    if _has(r"(nouvelle|nouveau|new|autre) (conversation|discussion|chat)", clean):
        return ("new_chat", "")
    if _has(
        r"(off the record|hors registre|hors du registre|mode (prive|ephemere|confidentiel)|(ferme|quitte) (la|cette) (conversation|discussion)|leave (the|this) (conversation|chat))",
        clean,
    ):
        return ("off_record", "")
    if _has(
        r"(sauvegarde|sauvegarder|enregistre|enregistrer|garde|save|keep)", clean
    ) and _has(r"(conversation|discussion|echanges?|chat|ca|this)", clean):
        return ("save_chat", "")
    if _has(
        r"(efface|effacer|oublie|oublier|vide|vider|reinitialise|clear|forget|reset)",
        clean,
    ) and _has(r"(conversation|discussion|echanges?|chat|tout|everything)", clean):
        return ("clear_chat", "")
    found = re.search(
        r"(?<![a-z])(?:ouvre|ouvrir|reprends|reprendre|retourne dans|va dans|open|resume|go to)\s+(?:la |ma |the |my )?(?:conversation|discussion|chat)\s+(.+)$",
        clean,
    )
    if found:
        query = [
            w
            for w in words(found.group(1))
            if w not in FILLER and w not in {"propos", "about", "nommee"}
        ]
        if query:
            return ("open_chat", " ".join(query))

    # Sections and panels.
    if _has(VERB_GO, clean) or _has(r"(ferme|fermer|close|hide|cache)", clean):
        closing = _has(r"(ferme|fermer|close|hide|cache)", clean)
        if _has(r"(reglages?|parametres?|settings|options)", clean):
            return ("open", "close" if closing else "settings")
        if _has(r"(echanges|transcription|transcript|historique|exchanges)", clean):
            return ("open", "close" if closing else "exchanges")
        if _has(r"(conversations|discussions|dossiers|chats)", clean):
            return ("open", "close" if closing else "chats")
        if closing and _has(r"(panneau|panel|menu|ca|tout)", clean):
            return ("open", "close")
        if not closing and _has(BRAIN, clean):
            query = query_words(clean)
            return (
                ("find", " ".join(query))
                if query and _has(VERB_FIND, clean)
                else ("open", "brain")
            )
        if not closing and _has(HOME, clean):
            return ("open", "voice")
    return None


def hint(text: str) -> str | None:
    """The actions to add to a question that may be about the app, else None."""
    clean = normalize(text)
    if any(re.search(r"(?<![a-z])" + w, clean) for w in APP_WORDS):
        return HINT
    return None


def parse_act(reply: str) -> tuple[str, str] | None:
    """(action, argument) when the model answered with an "ACT ..." line."""
    first = (reply or "").strip().splitlines()[0:1]
    if not first:
        return None
    m = ACT_LINE.match(first[0])
    if not m:
        return None
    return m.group(1).lower().replace("-", "_"), m.group(2).strip()


# ------------------------------------------------------------------ actions


class AppControl:
    """Runs app actions with the app's own data (Notion cache, voices...)."""

    def __init__(
        self,
        *,
        language: str,
        graph: Callable[[], dict[str, Any] | None],
        sync: Callable[[], Any],
        voices: Callable[[], list[dict[str, str]]],
        models: Callable[[], list[dict[str, str]]],
        providers: Callable[[], list[dict[str, Any]]],
        switch_provider: Callable[[str], Any],
        conversations: Callable[[], list[dict[str, Any]]],
    ):
        self.texts = TEXTS["fr" if language.lower().startswith("fr") else "en"]
        self._graph = graph
        self._sync = sync
        self._voices = voices
        self._models = models
        self._providers = providers
        self._switch_provider = switch_provider
        self._conversations = conversations
        self.actions: dict[str, Callable[[str], Outcome]] = {
            "open": self.open,
            "find": self.find,
            "sync": self.sync,
            "voice": self.voice,
            "model": self.model,
            "provider": self.provider,
            "new_chat": lambda _: self._ui("new_chat"),
            "open_chat": self.open_chat,
            "off_record": lambda _: self._ui("off_record"),
            "save_chat": lambda _: self._ui("save_chat"),
            "clear_chat": lambda _: self._ui("clear_chat"),
        }

    def run(self, action: str, argument: str = "") -> Outcome | None:
        """Run an action; None when the action does not exist."""
        func = self.actions.get(action)
        return func(argument.strip()) if func else None

    def _t(self, key: str, **values: Any) -> str:
        return self.texts[key].format(**values)

    def _ui(self, action: str, **values: Any) -> Outcome:
        return Outcome(self._t(action), [{"do": action, **values}])

    # -------------------------------------------------------- sections
    def open(self, target: str) -> Outcome:
        target = normalize(target)
        if target in ("brain", "cerveau"):
            return Outcome(self._t("open_brain"), [{"do": "navigate", "to": "/brain"}])
        if target in ("voice", "home", "accueil", "vocal"):
            return Outcome(self._t("open_voice"), [{"do": "navigate", "to": "/"}])
        if target == "close":
            return Outcome(self._t("close_panel"), [{"do": "panel", "name": None}])
        panels = {"settings": "settings", "reglages": "settings", "chats": "library",
                  "conversations": "library", "exchanges": "transcript",
                  "echanges": "transcript"}  # fmt: skip
        name = panels.get(target, "settings")
        return Outcome(self._t("open_panel"), [{"do": "panel", "name": name}])

    # -------------------------------------------------------- the Brain
    def find(self, query: str) -> Outcome:
        wanted = query_words(query)
        if not wanted:
            return Outcome(self._t("what_find"), [{"do": "navigate", "to": "/brain"}])
        graph = self._graph() or {}
        nodes = graph.get("nodes") or []
        if not nodes:
            return Outcome(self._t("no_brain"), [{"do": "navigate", "to": "/brain"}])
        shown = " ".join(wanted)
        hits = best_matches(wanted, nodes)
        if not hits:
            return Outcome(
                self._t("not_found", query=shown),
                [{"do": "brain", "query": shown}],
            )
        node = hits[0]
        titles = {n["id"]: n["title"] for n in nodes}
        parent = titles.get(node.get("parent") or "")
        reply = (
            self._t("found", title=node["title"], where=parent)
            if parent
            else self._t("found_top", title=node["title"])
        )
        return Outcome(reply, [{"do": "brain", "focus": node["id"], "query": shown}])

    def sync(self, _: str = "") -> Outcome:
        try:
            self._sync()
        except Exception:  # noqa: BLE001 - not configured: say how to fix it
            return Outcome(self._t("sync_off"))
        return Outcome(self._t("sync"), [{"do": "brain_sync"}])

    # -------------------------------------------------------- settings
    def voice(self, wanted: str) -> Outcome:
        voices = self._voices()
        wanted = normalize(wanted)
        if wanted in ("", "next", "autre", "another"):
            return Outcome(self._t("voice_next"), [{"do": "voice", "next": True}])
        gender = {"man": "male", "male": "male", "homme": "male",
                  "woman": "female", "female": "female", "femme": "female"}.get(wanted)  # fmt: skip
        if gender:
            pick = next((v for v in voices if v["gender"] == gender), None)
        else:
            hits = best_matches(words(wanted), voices, key="name", limit=1)
            pick = hits[0] if hits else None
        if pick is None:
            return Outcome(self._t("voice_unknown"))
        return Outcome(
            self._t("voice", name=pick["name"]),
            [{"do": "voice", "id": pick["id"], "gender": pick["gender"]}],
        )

    def model(self, wanted: str) -> Outcome:
        wanted = normalize(wanted)
        if wanted in ("default", "defaut", "par defaut"):
            wanted = ""
        models = self._models()
        match = next((m for m in models if m["id"] == wanted), None)
        if match is None:
            match = next(
                (m for m in models if wanted and wanted in normalize(m["label"])), None
            )
        if match is None:
            return Outcome(self._t("model_unknown"))
        reply = (
            self._t("model", name=match["label"])
            if match["id"]
            else self._t("model_default")
        )
        return Outcome(reply, [{"do": "model", "id": match["id"]}])

    def provider(self, wanted: str) -> Outcome:
        wanted = normalize(wanted).replace(" ", "-")
        aliases = {"claude": "claude-code", "api": "anthropic", "claude-api": "anthropic",
                   "openrouter": "openai", "lm-studio": "openai"}  # fmt: skip
        wanted = aliases.get(wanted, wanted)
        info = next((p for p in self._providers() if p["id"] == wanted), None)
        if info is None:
            return Outcome(self._t("provider_unknown"))
        self._switch_provider(wanted)
        label = info["label"].split(" (")[0]
        return Outcome(self._t("provider", name=label), [{"do": "provider"}])

    # -------------------------------------------------------- conversations
    def open_chat(self, query: str) -> Outcome:
        hits = best_matches(query_words(query), self._conversations(), limit=1)
        if not hits:
            return Outcome(self._t("chat_not_found", query=query))
        conv = hits[0]
        return Outcome(
            self._t("open_chat", title=conv["title"]),
            [{"do": "open_chat", "id": conv["id"]}],
        )
