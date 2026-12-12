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
        "conversations": lambda: [{"id": 4, "title": "Vacances en Italie"}],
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
    with client.stream("POST", "/api/chat/stream", json={"text": "passe sur haiku"}) as res:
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
