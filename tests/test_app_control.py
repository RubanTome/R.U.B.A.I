import pytest
from fastapi.testclient import TestClient

from rubai import app_control
from rubai.app_control import HINT, best_matches, hint, parse_act, query_words, route
from rubai.brain import ApiBrain
from rubai.routing import needed_connectors
from rubai.server import create_app
from tests.conftest import response, text_block

GRAPH = {
    "nodes": [
        {"id": "net", "title": "Networks", "parent": None, "degree": 9},
        {"id": "l6", "title": "Labo 6 - DHCP", "parent": "net", "degree": 2},
        {"id": "l7", "title": "Labo 7 - DNS", "parent": "net", "degree": 3},
        {"id": "l70", "title": "Labo 70 notes", "parent": "net", "degree": 1},
        {"id": "trip", "title": "Summer trip", "parent": None, "degree": 1},
    ],
    "links": [],
    "lobes": [],
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Va dans la section brain et cherche dans le brain où est la page "
            "labo 7 par exemple DNS",
            ("find", "labo 7 dns"),
        ),
        ("trouve labo sept DNS dans le cerveau", ("find", "labo 7 dns")),
        ("Go to the brain and find lab 7 DNS", ("find", "lab 7 dns")),
        ("où est la note cours de réseau ?", ("find", "cours reseau")),
        ("va dans le brain", ("open", "brain")),
        ("retourne à l'accueil", ("open", "voice")),
        ("ouvre les réglages", ("open", "settings")),
        ("ferme les réglages", ("open", "close")),
        ("synchronise le brain", ("sync", "")),
        ("mets à jour mes notes Notion", ("sync", "")),
        ("mets une voix d'homme", ("voice", "man")),
        ("prends une voix féminine", ("voice", "woman")),
        ("change de voix", ("voice", "next")),
        ("prends la voix de Henri", ("voice", "henri")),
        ("passe sur Haiku", ("model", "haiku")),
        ("switch to sonnet", ("model", "sonnet")),
        ("reprends le modèle par défaut", ("model", "default")),
        ("utilise Ollama", ("provider", "ollama")),
        ("nouvelle conversation", ("new_chat", "")),
        ("ouvre la conversation sur les vacances", ("open_chat", "vacances")),
        ("sauvegarde cette conversation", ("save_chat", "")),
        ("efface la conversation", ("clear_chat", "")),
        ("repasse en mode privé", ("off_record", "")),
    ],
)
def test_route_commands(text, expected):
    assert route(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "quel temps fait-il demain ?",
        "envoie un mail à Paul",
        "résume ma page Notion labo 7",
        "c'est quoi un modèle de langage ?",
        "raconte-moi une blague",
        "qu'est-ce que j'ai à l'agenda lundi",
    ],
)
def test_questions_are_not_commands(text):
    assert route(text) is None


def test_long_sentences_go_to_the_brain():
    assert route("va dans le brain " + "et puis " * 20) is None


def test_hint_only_for_app_sentences():
    assert hint("raconte-moi une blague") is None
    assert hint("tu peux zoomer sur le cerveau ?") == HINT
    # The hint must not load a connector by itself (see routing.py).
    assert needed_connectors(HINT) == set()
    # About a hundred tokens (a token is about four characters).
    assert len(HINT) < 600


def test_parse_act():
    assert parse_act("ACT find labo 7 dns") == ("find", "labo 7 dns")
    assert parse_act("`ACT: new_chat`") == ("new_chat", "")
    assert parse_act("act open-chat vacances.") == ("open_chat", "vacances")
    assert parse_act("Bonjour, je vais bien.") is None
    assert parse_act("") is None


def test_best_matches_handles_spoken_numbers_and_typos():
    nodes = GRAPH["nodes"]
    assert best_matches(query_words("labo sept dns"), nodes)[0]["id"] == "l7"
    assert best_matches(query_words("labot 7 DNS"), nodes)[0]["id"] == "l7"
    # "7" never matches "70".
    assert [n["id"] for n in best_matches(["labo", "70"], nodes)] == ["l70"]
    assert best_matches(query_words("piscine"), nodes) == []


class FakeStore:
    def __init__(self):
        self.chats = [{"id": 4, "title": "Vacances en Italie", "folder_id": None}]
        self.folder_list = [{"id": 1, "name": "École"}]

    def conversations(self):
        return self.chats

    def folders(self):
        return self.folder_list

    def update_conversation(self, cid, changes):
        chat = next(c for c in self.chats if c["id"] == cid)
        chat.update(changes)
        return chat

    def create_folder(self, name):
        folder = {"id": len(self.folder_list) + 1, "name": name or "New folder"}
        self.folder_list.append(folder)
        return folder

    def delete_conversation(self, cid):
        self.chats = [c for c in self.chats if c["id"] != cid]


def make_control(**overrides):
    switched = []
    synced = []
    values = {
        "language": "fr-FR",
        "graph": lambda: GRAPH,
        "sync": lambda: synced.append(True),
        "voices": lambda: [
            {"id": "fr-FR-DeniseNeural", "name": "Denise", "gender": "female"},
            {"id": "fr-FR-HenriNeural", "name": "Henri", "gender": "male"},
        ],
        "models": lambda: [
            {"id": "", "label": "Default"},
            {"id": "haiku", "label": "Haiku"},
        ],
        "providers": lambda: [
            {"id": "claude-code", "label": "Claude Code (your Claude plan)"},
            {"id": "ollama", "label": "Ollama (local, free)"},
        ],
        "switch_provider": switched.append,
        "store": FakeStore(),
    }
    values.update(overrides)
    return app_control.AppControl(**values), switched, synced


def test_find_note_opens_the_brain_on_it():
    control, _, _ = make_control()
    out = control.run("find", "labo 7 dns")
    assert out.ui == [{"do": "brain", "focus": "l7", "query": "labo 7 dns"}]
    assert "Labo 7 - DNS" in out.reply and "Networks" in out.reply


def test_find_note_not_found_or_empty_brain():
    control, _, _ = make_control()
    out = control.run("find", "piscine")
    assert out.ui == [{"do": "brain", "query": "piscine"}]
    assert "piscine" in out.reply
    empty, _, _ = make_control(graph=lambda: None)
    assert empty.run("find", "labo").ui == [{"do": "navigate", "to": "/brain"}]


def test_settings_actions():
    control, switched, synced = make_control()
    assert control.run("voice", "man").ui[0]["id"] == "fr-FR-HenriNeural"
    assert control.run("voice", "denise").ui[0]["id"] == "fr-FR-DeniseNeural"
    assert control.run("voice", "next").ui == [{"do": "voice", "next": True}]
    assert control.run("voice", "zorglub").ui == []
    assert control.run("model", "haiku").ui == [{"do": "model", "id": "haiku"}]
    assert control.run("model", "default").ui == [{"do": "model", "id": ""}]
    assert control.run("model", "opus").ui == []
    assert control.run("provider", "ollama").ui == [{"do": "provider"}]
    assert switched == ["ollama"]
    assert control.run("provider", "nope").ui == []
    assert control.run("sync").ui == [{"do": "brain_sync"}]
    assert synced == [True]
    assert control.run("open_chat", "italie").ui == [{"do": "open_chat", "id": 4}]
    assert control.run("unknown") is None


def test_sync_without_notion_explains():
    def fail():
        raise RuntimeError("no token")

    control, _, _ = make_control(sync=fail)
    out = control.run("sync")
    assert out.ui == [] and "RUBAI_NOTION_TOKEN" in out.reply


class FakeNotion:
    def graph(self):
        return GRAPH

    def status(self):
        return {"state": "idle", "configured": True}

    def refresh(self):
        return self.status()


def make_client(fake_client, *responses):
    brain = ApiBrain(client=fake_client(*responses))
    app = create_app(brain, transcriber=object(), notion=FakeNotion())
    return TestClient(app), brain


def test_chat_runs_commands_without_the_brain(fake_client):
    client, brain = make_client(fake_client)  # no scripted answer: no call allowed
    res = client.post("/api/chat", json={"text": "trouve labo 7 DNS dans le brain"})
    data = res.json()
    assert res.status_code == 200
    assert data["local"] is True
    assert data["steps"] == 0 and data["usage"]["total"] == 0
    assert data["ui"][0]["focus"] == "l7"
    assert brain.history == []


def test_chat_stream_sends_ui_commands(fake_client):
    client, _ = make_client(fake_client)
    with client.stream(
        "POST", "/api/chat/stream", json={"text": "passe sur haiku"}
    ) as res:
        body = "".join(res.iter_text())
    assert '"do": "model"' in body and '"local": true' in body


def test_brain_answers_with_an_action(fake_client):
    client, brain = make_client(
        fake_client, response([text_block("ACT find labo 7 dns")])
    )
    res = client.post("/api/chat", json={"text": "tu peux me zoomer le cerveau ?"})
    data = res.json()
    assert data["ui"][0]["focus"] == "l7"
    assert "Labo 7 - DNS" in data["reply"]
    # The hint went to the model with the question.
    sent = brain._client.calls[0]["messages"][0]["content"]
    assert "[App control]" in str(sent)


def test_plain_questions_get_no_hint(fake_client):
    client, brain = make_client(fake_client, response([text_block("Une blague !")]))
    data = client.post("/api/chat", json={"text": "raconte une blague"}).json()
    assert data["reply"] == "Une blague !" and data["ui"] == []
    assert "[App control]" not in str(brain._client.calls[0]["messages"])


def test_command_endpoint(fake_client):
    client, _ = make_client(fake_client)
    data = client.post("/api/command", json={"action": "open", "argument": "brain"})
    assert data.json()["ui"] == [{"do": "navigate", "to": "/brain"}]
    bad = client.post("/api/command", json={"action": "format_disk"})
    assert bad.status_code == 400


# ---------------------------------------------------------- smarter search

BIG = {
    "nodes": [
        {"id": "net", "title": "Réseaux", "parent": None, "degree": 9},
        *[
            {"id": f"l{i}", "title": f"Labo {i} - Topic {i}", "parent": "net", "degree": 1}
            for i in range(1, 12)
            if i != 7
        ],
        {"id": "l7", "title": "Labo 7 - DNS", "parent": "net", "degree": 3},
        {"id": "l7b", "title": "Labo 7 notes", "parent": "net", "degree": 1},
        {"id": "ex", "title": "Exam prep", "parent": "net", "degree": 1,
         "excerpt": "Revise the DNS resolver and DHCP leases"},
    ],
    "links": [],
    "lobes": [{"id": "net", "title": "Réseaux"}, {"id": "other", "title": "Loose notes"}],
}  # fmt: skip


def test_spelled_letters_and_misheard_numbers():
    assert query_words("va chercher dans brain le labo set D N S") == [
        "labo",
        "7",
        "dns",
    ]
    assert query_words("Labo 7 - D.N.S.") == ["labo", "7", "dns"]


def test_clear_winner_opens_directly():
    control, _, _ = make_control(graph=lambda: BIG)
    out = control.run("find", "va chercher dans brain le labo 7 D N S")
    assert out.ui[0]["focus"] == "l7" and out.ask_ai is None


def test_parent_and_excerpt_count_for_less():
    ranked = app_control.rank_notes(["resolver"], BIG["nodes"])
    assert ranked[0][2]["id"] == "ex" and ranked[0][0] == 0.5


def test_ambiguous_search_asks_the_ai_with_a_short_list():
    control, _, _ = make_control(graph=lambda: BIG)
    out = control.run("find", "labo 7")
    assert out.ask_ai and out.ask_ai.startswith("\n\n[App search]")
    assert "1) Labo 7" in out.ask_ai and "ACT pick" in out.ask_ai
    assert len(out.ask_ai) < 1200  # a few hundred tokens at most
    assert set(out.ui[0]["candidates"][:2]) == {"l7", "l7b"}
    assert "Lequel" in out.reply
    # The note's words must not load the Notion connector (routing.py).
    assert needed_connectors("labo 7" + out.ask_ai) == set()
    # The AI (or the user) answers with a number.
    picked = control.run("pick", "2")
    assert picked.ui[0]["focus"] in {"l7", "l7b"}
    assert control.pending is None


def test_user_answers_which_one_without_ai():
    control, _, _ = make_control(graph=lambda: BIG)
    control.run("find", "labo 7")
    assert control.follow_up("le deuxième") == ("pick", "2")
    assert control.follow_up("le dernier") == ("pick", "-1")
    assert control.follow_up("aucun") == ("pick", "0")
    assert control.follow_up("celui avec DNS") == ("pick", "celui avec dns")
    assert control.run("pick", "celui avec dns").ui[0]["focus"] == "l7"
    assert control.follow_up("le deuxième") is None  # nothing pending anymore


def test_misheard_name_still_gets_candidates():
    control, _, _ = make_control(graph=lambda: BIG)
    out = control.run("find", "laboratoire sept des haines")
    assert out.ask_ai and "Labo 7 - DNS" in out.ask_ai


def test_delete_waits_for_yes():
    control, _, _ = make_control()
    store = control._store
    assert "Aucune" in control.run("delete_chat").reply  # off the record
    out = control.run("delete_chat", conversation_id=4)
    assert "oui" in out.reply and store.chats
    assert control.follow_up("non") == ("confirm", "no")
    assert control.run("confirm", "no").reply == "D'accord, j'annule."
    assert store.chats
    control.run("delete_chat", conversation_id=4)
    assert control.follow_up("oui vas-y") == ("confirm", "yes")
    out = control.run("confirm", "yes")
    assert out.ui == [{"do": "deleted_chat", "id": 4}] and store.chats == []


def test_folders_and_renaming():
    control, _, _ = make_control()
    out = control.run("rename_chat", "Voyage Italie", conversation_id=4)
    assert "Voyage Italie" in out.reply
    assert control.run("move_chat", "ecole", conversation_id=4).ui[0]["do"] == "library"
    assert control._store.chats[0]["folder_id"] == 1
    assert "Projets" in control.run("new_folder", "Projets").reply


def test_brain_views_lobes_and_speech():
    control, _, _ = make_control(graph=lambda: BIG)
    assert control.run("view", "labels off").ui == [
        {"do": "brain_view", "tool": "labels", "on": False}
    ]
    assert control.run("view", "home").ui == [{"do": "brain_view", "tool": "home"}]
    assert control.run("lobe", "reseaux").ui == [{"do": "brain_lobe", "id": "net"}]
    assert control.run("stt", "local").ui == [{"do": "stt", "value": "local"}]
    assert control.run("read_aloud", "off").ui == [{"do": "read_aloud", "on": False}]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Renomme la conversation en Voyage Italie.", ("rename_chat", "Voyage Italie")),
        ("range cette conversation dans le dossier école", ("move_chat", "ecole")),
        ("crée un dossier appelé Projets", ("new_folder", "Projets")),
        ("supprime cette conversation", ("delete_chat", "")),
        ("utilise Whisper", ("stt", "local")),
        ("arrête de lire les réponses", ("read_aloud", "off")),
        ("ouvre-la dans Notion", ("open_notion", "")),
        ("montre tout le cerveau", ("view", "home")),
        ("cache les noms", ("view", "labels off")),
        ("arrête la rotation", ("view", "spin off")),
        ("zoome sur le lobe réseaux", ("lobe", "reseaux")),
        ("va chercher dans brain le labo 7 DNS", ("find", "labo 7 dns")),
    ],
)
def test_route_more_commands(text, expected):
    assert route(text) == expected


def test_server_lets_the_ai_pick_among_candidates(fake_client):
    brain = ApiBrain(client=fake_client(response([text_block("ACT pick 1")])))
    notion = FakeNotion()
    notion.graph = lambda: BIG
    client = TestClient(create_app(brain, transcriber=object(), notion=notion))
    data = client.post("/api/chat", json={"text": "trouve labo 7 dans le brain"}).json()
    assert data["ui"][0]["focus"] in {"l7", "l7b"}
    assert data.get("local") is not True  # the AI was asked once
    sent = str(brain._client.calls[0]["messages"][0]["content"])
    assert "[App search]" in sent and "Labo 7 notes" in sent


def test_server_asks_aloud_when_no_ai(fake_client):
    brain = ApiBrain(client=fake_client())
    brain.status = lambda: (False, "not set up")
    notion = FakeNotion()
    notion.graph = lambda: BIG
    client = TestClient(create_app(brain, transcriber=object(), notion=notion))
    data = client.post("/api/chat", json={"text": "trouve labo 7 dans le brain"}).json()
    assert data["local"] is True and "Lequel" in data["reply"]
    data = client.post("/api/chat", json={"text": "le premier"}).json()
    assert data["local"] is True and data["ui"][0]["focus"] in {"l7", "l7b"}
