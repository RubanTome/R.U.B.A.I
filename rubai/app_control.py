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
import time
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
    # Frequent mishearings of "sept".
    "set": "7", "sete": "7",
}  # fmt: skip

# Ordinals, to answer "which one?": "le deuxième", "number 3", "the first".
ORDINALS = {
    "premier": 1, "premiere": 1, "1er": 1, "first": 1,
    "deuxieme": 2, "second": 2, "seconde": 2, "2e": 2, "2eme": 2,
    "troisieme": 3, "third": 3, "3e": 3, "3eme": 3,
    "quatrieme": 4, "fourth": 4, "cinquieme": 5, "fifth": 5,
    "dernier": -1, "derniere": -1, "last": -1,
}  # fmt: skip
YES = (
    r"(oui|ouais|yes|yep|confirme|je confirme|vas ?y|ok|okay|d'accord|daccord|go|sure)"
)
NO = r"(non|no|nope|annule|cancel|laisse tomber|pas maintenant|stop)"
# A question ("which one?", "are you sure?") waits this long for its answer.
PENDING_SECONDS = 120
# Notes shown to the AI when the local search hesitates.
AI_CANDIDATES = 10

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

# Words that make a sentence look like it is about the app itself (layer 2).
APP_WORDS = (
    "brain", "cerveau", "section", "voix", "voice", "modele", "model", "haiku",
    "sonnet", "opus", "ollama", "provider", "fournisseur", "conversation",
    "discussion", "reglage", "parametre", "settings", "synchro", "sync",
    "appli", "application", "interface", "accueil", "zoom", "dossier", "folder",
    "lobe", "whisper", "transcription", "labels", "etiquette", "rotation",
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
    "<title>; off_record; save_chat; clear_chat; rename_chat <title>; "
    "move_chat <folder>; new_folder <name>; delete_chat; stt <browser|local|auto>; "
    "read_aloud <on|off>; view <labels|glow|spin|home|close> <on|off>; lobe "
    "<name>; open_notion. Otherwise answer normally."
)

ACT_LINE = re.compile(r"^[\s`*\"']*ACT[:\s]+([a-z_-]+)\s*(.*?)[\s`*\"'.]*$", re.I)


@dataclass
class Outcome:
    """What an action did: a short sentence to say, and commands for the browser.

    ask_ai: when the app hesitates (several notes could match), a short note
    for the AI listing the candidates; it answers "ACT pick <n>". If no AI
    can answer, the reply and ui of this outcome are used as they are
    (R.U.B.A.I asks "which one?" aloud).
    """

    reply: str
    ui: list[dict[str, Any]] = field(default_factory=list)
    ask_ai: str | None = None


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
        "which": "J'hésite entre {options}. Lequel ?",
        "pick_none": "Aucune de ces notes ? Je laisse la recherche ouverte.",
        "or": " ou ",
        "no_chat": "Aucune conversation enregistrée n'est ouverte.",
        "renamed": "C'est renommé en « {title} ».",
        "moved": "Rangée dans « {folder} ».",
        "no_folder": "Je ne trouve pas de dossier « {query} ».",
        "folder_made": "Dossier « {name} » créé.",
        "confirm_delete": "Tu veux vraiment supprimer « {title} » ? Dis oui pour confirmer.",
        "deleted": "C'est supprimé.",
        "cancelled": "D'accord, j'annule.",
        "stt": "La reconnaissance vocale passe en mode {mode}.",
        "read_on": "Je lis à nouveau les réponses à voix haute.",
        "read_off": "D'accord, je ne lis plus les réponses.",
        "view": "C'est fait.",
        "lobe": "Voilà le lobe « {title} ».",
        "no_lobe": "Je ne trouve pas de lobe « {query} ».",
        "notion": "J'ouvre la note dans Notion.",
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
        "which": "I'm not sure between {options}. Which one?",
        "pick_none": "None of them? I'll leave the search open.",
        "or": " or ",
        "no_chat": "No saved conversation is open.",
        "renamed": 'Renamed to "{title}".',
        "moved": 'Moved to "{folder}".',
        "no_folder": 'I can\'t find a folder called "{query}".',
        "folder_made": 'Folder "{name}" created.',
        "confirm_delete": 'Do you really want to delete "{title}"? Say yes to confirm.',
        "deleted": "Deleted.",
        "cancelled": "OK, cancelled.",
        "stt": "Speech recognition now uses {mode}.",
        "read_on": "I'll read the answers aloud again.",
        "read_off": "OK, I won't read the answers aloud.",
        "view": "Done.",
        "lobe": 'Here is the "{title}" lobe.',
        "no_lobe": 'I can\'t find a lobe called "{query}".',
        "notion": "Opening the note in Notion.",
    },
}


# ------------------------------------------------------------------ matching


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


def is_clear_winner(ranked: list[tuple[float, float, dict[str, Any]]]) -> bool:
    """True when the best note is clearly the one the user means."""
    if not ranked or ranked[0][0] < 0.75:
        return False
    if len(ranked) == 1:
        return True
    (s1, c1, _), (s2, c2, _) = ranked[0], ranked[1]
    return s1 - s2 >= 0.15 or c1 - c2 >= 0.25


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

    # Conversations and folders, managed by voice.
    rest = _after(
        r"(?:renomme|renommer|rename|appelle|nomme)\s+(?:la |cette |the |this )?(?:conversation|discussion|chat)\s+(?:en |to |as |comme )?(.+)",
        clean,
        text,
    )
    if rest:
        return ("rename_chat", rest)
    rest = _after(
        r"(?:range|ranger|mets|met|deplace|deplacer|classe|move|put)\s+(?:la |cette |the |this )?(?:conversation|discussion|chat)\s+(?:dans|vers|into|in|to)\s+(?:le |the )?(?:dossier |folder )?(.+)",
        clean,
    )
    if rest:
        return ("move_chat", rest)
    rest = _after(
        r"(?:cree|creer|cree moi|fais|ajoute|nouveau|create|new|add)\s+(?:un |a |moi un )?(?:nouveau |new )?(?:dossier|folder)\s*(?:appele |nomme |intitule |called |named )?(.*)",
        clean,
        text,
    )
    if rest is not None:
        return ("new_folder", rest)
    if _has(
        r"(supprime|supprimer|delete|remove|efface definitivement|jette)", clean
    ) and _has(r"(conversation|discussion|chat)", clean):
        return ("delete_chat", "")

    # How the voice is heard and read.
    if _has(r"(reconnaissance|transcription|speech|stt|dictee|micro)", clean) or _has(
        r"whisper", clean
    ):
        if _has(r"whisper|local|locale|hors ligne|offline", clean):
            return ("stt", "local")
        if _has(r"(navigateur|browser|google|microsoft|edge|chrome)", clean):
            return ("stt", "browser")
        if _has(r"(auto|automatique)", clean):
            return ("stt", "auto")
    if _has(
        r"(arrete de lire|ne lis plus|lis plus|coupe (le son|la voix)|mode muet|mute|tais toi|silence|stop reading)",
        clean,
    ):
        return ("read_aloud", "off")
    if _has(
        r"(lis (les reponses |mes reponses )?a voix haute|reactive la voix|remets la voix|unmute|read aloud|lis a nouveau)",
        clean,
    ):
        return ("read_aloud", "on")

    # The Brain page: views, lobes, the open note.
    if _has(r"(ouvre|ouvrir|open|affiche).*(dans|in) notion", clean) and not _has(
        BRAIN, clean
    ):
        return ("open_notion", "")
    if _has(
        r"(vue d ensemble|vue globale|tout le (cerveau|brain)|(cerveau|brain) (entier|complet)|whole brain|dezoome|recentre|reset (the )?view)",
        clean,
    ):
        return ("view", "home")
    if _has(r"(ferme|fermer|close) (la |cette |the )?(note|fiche|page)", clean):
        return ("view", "close")
    view = None
    # Short sentences only: "affiche les noms des participants" is a question.
    short = len(clean.split()) <= 6
    if not short:
        pass
    elif _has(r"(noms|etiquettes|labels|titres|names)", clean):
        view = "labels"
    elif _has(r"(halo|lueur|glow|brillance|bloom|lumiere)", clean):
        view = "glow"
    elif _has(r"(rotation|tourner|tourne|spin|spinning|rotate)", clean):
        view = "spin"
    if view:
        off = _has(
            r"(cache|cacher|masque|masquer|enleve|retire|desactive|coupe|arrete|stop|eteins|hide|turn off|sans|plus de|ne .* plus)",
            clean,
        )
        on = _has(
            r"(affiche|afficher|montre|montrer|active|remets|rallume|allume|show|turn on|avec|fais)",
            clean,
        )
        if off or on:
            return ("view", f"{view} {'off' if off else 'on'}")
    rest = _after(r"(?:lobe|region)\s+(?:de |du |des |d |the |of )?(.+)", clean)
    if rest and (
        _has(VERB_GO, clean) or _has(r"(zoome?|focus|isole|seulement|only)", clean)
    ):
        return ("lobe", rest)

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


def _after(pattern: str, text: str, original: str | None = None) -> str | None:
    """What a command pattern captured ("" when it captured nothing).

    With original (the sentence as said), the same last words are taken from
    it, so a new name keeps its capitals and accents.
    """
    m = re.search(r"(?<![a-z])" + pattern + r"$", text)
    if not m:
        return None
    if original is None:
        return " ".join(words(m.group(1))).strip()
    count = len(m.group(1).split())
    tail = original.strip().strip(".!?").split()[-count:] if count else []
    return " ".join(tail).strip(" \"'«»“”")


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
    """Runs app actions with the app's own data (Notion cache, voices...).

    It also remembers one open question for a short while: "which one?" after
    a hesitant search, or "are you sure?" before deleting a conversation. The
    answer ("the second one", "yes") is then understood without any AI call
    (see `follow_up`).
    """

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
        store: Any,
    ):
        self.texts = TEXTS["fr" if language.lower().startswith("fr") else "en"]
        self._graph = graph
        self._sync = sync
        self._voices = voices
        self._models = models
        self._providers = providers
        self._switch_provider = switch_provider
        self._store = store
        # The saved conversation of the current request (None = off the record).
        self.conversation_id: int | None = None
        # {"kind": "pick", "choices": [...]} or {"kind": "delete", "id": ...}
        self.pending: dict[str, Any] | None = None
        self._pending_at = 0.0
        self.actions: dict[str, Callable[[str], Outcome]] = {
            "open": self.open,
            "find": self.find,
            "pick": self.pick,
            "sync": self.sync,
            "voice": self.voice,
            "model": self.model,
            "provider": self.provider,
            "stt": self.stt,
            "read_aloud": self.read_aloud,
            "view": self.view,
            "lobe": self.lobe,
            "open_notion": lambda _: self._ui("notion", do="open_notion"),
            "new_chat": lambda _: self._ui("new_chat"),
            "open_chat": self.open_chat,
            "off_record": lambda _: self._ui("off_record"),
            "save_chat": lambda _: self._ui("save_chat"),
            "clear_chat": lambda _: self._ui("clear_chat"),
            "rename_chat": self.rename_chat,
            "move_chat": self.move_chat,
            "new_folder": self.new_folder,
            "delete_chat": self.delete_chat,
            "confirm": self.confirm,
        }

    def run(
        self, action: str, argument: str = "", conversation_id: int | None = None
    ) -> Outcome | None:
        """Run an action; None when the action does not exist."""
        func = self.actions.get(action)
        if func is None:
            return None
        self.conversation_id = conversation_id
        if action not in ("pick", "confirm"):
            self.pending = None
        return func(argument.strip())

    def follow_up(self, text: str) -> tuple[str, str] | None:
        """The answer to the open question, if this sentence is one."""
        if not self.pending or time.monotonic() - self._pending_at > PENDING_SECONDS:
            self.pending = None
            return None
        clean = normalize(text).strip(" .!?")
        if len(clean.split()) > 8:
            return None
        if self.pending["kind"] == "delete":
            if _has(YES, clean):
                return ("confirm", "yes")
            if _has(NO, clean):
                return ("confirm", "no")
            return None
        if _has(r"(aucune?|aucun des|none|rien|ni l un ni l autre)", clean):
            return ("pick", "0")
        for w in words(clean):
            if w in ORDINALS:
                return ("pick", str(ORDINALS[w]))
        m = re.search(r"(?:numero|number|n)\s*(\d+)|^(?:le |la |the )?(\d+)$", clean)
        if m:
            return ("pick", m.group(1) or m.group(2))
        wanted = query_words(clean)
        if wanted and best_matches(wanted, self.pending["choices"], limit=1):
            return ("pick", clean)
        return None

    def _ask(self, pending: dict[str, Any]) -> None:
        self.pending = pending
        self._pending_at = time.monotonic()

    def _t(self, key: str, **values: Any) -> str:
        return self.texts[key].format(**values)

    def _ui(self, key: str, do: str | None = None, **values: Any) -> Outcome:
        return Outcome(self._t(key), [{"do": do or key, **values}])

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
    def _nodes(self) -> list[dict[str, Any]]:
        return (self._graph() or {}).get("nodes") or []

    def _focus(self, node: dict[str, Any], shown: str = "") -> Outcome:
        titles = {n["id"]: n["title"] for n in self._nodes()}
        parent = titles.get(node.get("parent") or "")
        reply = (
            self._t("found", title=node["title"], where=parent)
            if parent
            else self._t("found_top", title=node["title"])
        )
        return Outcome(reply, [{"do": "brain", "focus": node["id"], "query": shown}])

    def find(self, query: str) -> Outcome:
        """Find a note: clear winner -> open it; several -> ask the AI or the user."""
        wanted = query_words(query)
        if not wanted:
            return Outcome(self._t("what_find"), [{"do": "navigate", "to": "/brain"}])
        nodes = self._nodes()
        if not nodes:
            return Outcome(self._t("no_brain"), [{"do": "navigate", "to": "/brain"}])
        shown = " ".join(wanted)
        ranked = rank_notes(wanted, nodes)
        if is_clear_winner(ranked):
            return self._focus(ranked[0][2], shown)
        choices = [r[2] for r in ranked[:AI_CANDIDATES]]
        if len(choices) < AI_CANDIDATES:
            # A badly heard name: add the titles that look the most like it.
            said = " ".join(wanted)
            taken = {c["id"] for c in choices}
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
            choices += [n for r, n in alike[: AI_CANDIDATES - len(choices)] if r >= 0.4]
        if not choices:
            return Outcome(
                self._t("not_found", query=shown), [{"do": "brain", "query": shown}]
            )
        self._ask({"kind": "pick", "choices": choices, "query": shown})
        titles = {n["id"]: n["title"] for n in nodes}
        listing = "\n".join(
            f"{k}) {c['title']}"
            + (f" (in {titles[c['parent']]})" if c.get("parent") in titles else "")
            for k, c in enumerate(choices, 1)
        )
        top = [f"« {c['title']} »" for c in choices[:3]]
        options = (
            ", ".join(top[:-1]) + self._t("or") + top[-1] if len(top) > 1 else top[0]
        )
        return Outcome(
            self._t("which", options=options),
            [
                {
                    "do": "brain",
                    "candidates": [c["id"] for c in choices[:8]],
                    "query": shown,
                }
            ],
            ask_ai=(
                "\n\n[App search] The user wants to open one note of the Brain map "
                f"(the sentence may be misheard). Candidates:\n{listing}\nReply with "
                "one line only: ACT pick <number>, or ACT pick 0 if none fits."
            ),
        )

    def pick(self, choice: str) -> Outcome:
        """The answer to "which one?": a number (1 = first, -1 = last) or a title."""
        pending = (
            self.pending if self.pending and self.pending["kind"] == "pick" else None
        )
        self.pending = None
        if pending is None:
            return Outcome(self._t("what_find"))
        choices = pending["choices"]
        node = None
        if re.fullmatch(r"-?\d+", choice.strip()):
            n = int(choice)
            if n == 0:
                return Outcome(
                    self._t("pick_none"), [{"do": "brain", "query": pending["query"]}]
                )
            if -len(choices) <= n <= len(choices):
                node = choices[n - 1 if n > 0 else n]
        else:
            hits = best_matches(query_words(choice), choices, limit=1)
            node = hits[0] if hits else None
        if node is None:
            return Outcome(
                self._t("pick_none"), [{"do": "brain", "query": pending["query"]}]
            )
        return self._focus(node, pending["query"])

    def sync(self, _: str = "") -> Outcome:
        try:
            self._sync()
        except Exception:  # noqa: BLE001 - not configured: say how to fix it
            return Outcome(self._t("sync_off"))
        return Outcome(self._t("sync"), [{"do": "brain_sync"}])

    def view(self, wanted: str) -> Outcome:
        parts = normalize(wanted).split()
        tool = parts[0] if parts else "home"
        if tool not in ("labels", "glow", "spin", "home", "close"):
            tool = "home"
        ui: dict[str, Any] = {"do": "brain_view", "tool": tool}
        if tool in ("labels", "glow", "spin"):
            ui["on"] = not (len(parts) > 1 and parts[1] in ("off", "false", "0"))
        return Outcome(self._t("view"), [ui])

    def lobe(self, name: str) -> Outcome:
        lobes = (self._graph() or {}).get("lobes") or []
        hits = best_matches(query_words(name) or words(name), lobes, limit=1)
        if not hits:
            return Outcome(self._t("no_lobe", query=name))
        return Outcome(
            self._t("lobe", title=hits[0]["title"]),
            [{"do": "brain_lobe", "id": hits[0]["id"]}],
        )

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

    def stt(self, mode: str) -> Outcome:
        mode = normalize(mode)
        mode = mode if mode in ("browser", "local", "auto") else "auto"
        names = {"browser": "navigateur" if self.texts is TEXTS["fr"] else "the browser",
                 "local": "Whisper", "auto": "auto"}  # fmt: skip
        return Outcome(self._t("stt", mode=names[mode]), [{"do": "stt", "value": mode}])

    def read_aloud(self, value: str) -> Outcome:
        on = normalize(value) not in ("off", "non", "false", "0")
        return Outcome(
            self._t("read_on" if on else "read_off"), [{"do": "read_aloud", "on": on}]
        )

    # -------------------------------------------------------- conversations
    def open_chat(self, query: str) -> Outcome:
        hits = best_matches(query_words(query), self._store.conversations(), limit=1)
        if not hits:
            return Outcome(self._t("chat_not_found", query=query))
        conv = hits[0]
        return Outcome(
            self._t("open_chat", title=conv["title"]),
            [{"do": "open_chat", "id": conv["id"]}],
        )

    def _current(self) -> dict[str, Any] | None:
        if self.conversation_id is None:
            return None
        return next(
            (c for c in self._store.conversations() if c["id"] == self.conversation_id),
            None,
        )

    def rename_chat(self, title: str) -> Outcome:
        conv = self._current()
        if conv is None or not title:
            return Outcome(self._t("no_chat"))
        done = self._store.update_conversation(conv["id"], {"title": title})
        return Outcome(
            self._t("renamed", title=done["title"]),
            [{"do": "library", "id": conv["id"]}],
        )

    def move_chat(self, folder: str) -> Outcome:
        conv = self._current()
        if conv is None:
            return Outcome(self._t("no_chat"))
        hits = best_matches(words(folder), self._store.folders(), key="name", limit=1)
        if not hits:
            return Outcome(self._t("no_folder", query=folder))
        self._store.update_conversation(conv["id"], {"folder_id": hits[0]["id"]})
        return Outcome(
            self._t("moved", folder=hits[0]["name"]),
            [{"do": "library", "id": conv["id"]}],
        )

    def new_folder(self, name: str) -> Outcome:
        folder = self._store.create_folder(name or "")
        return Outcome(
            self._t("folder_made", name=folder["name"]), [{"do": "library", "id": None}]
        )

    def delete_chat(self, _: str = "") -> Outcome:
        """Deleting can't be undone: it waits for a spoken "yes"."""
        conv = self._current()
        if conv is None:
            return Outcome(self._t("no_chat"))
        self._ask({"kind": "delete", "id": conv["id"]})
        return Outcome(self._t("confirm_delete", title=conv["title"]))

    def confirm(self, answer: str) -> Outcome:
        pending = (
            self.pending if self.pending and self.pending["kind"] == "delete" else None
        )
        self.pending = None
        if pending is None or normalize(answer) not in ("yes", "oui"):
            return Outcome(self._t("cancelled"))
        self._store.delete_conversation(pending["id"])
        return Outcome(
            self._t("deleted"), [{"do": "deleted_chat", "id": pending["id"]}]
        )
