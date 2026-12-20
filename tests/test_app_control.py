import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from rubai import app_control, skills
from rubai.app_control import AppControl, query_words, rank_notes
from rubai.brain import SYSTEM_PROMPT, ApiBrain
from rubai.routing import needed_connectors
from rubai.server import create_app
from tests.conftest import response, text_block, tool_use_block

GRAPH = {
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
        {"id": "trip", "title": "Summer trip", "parent": None, "degree": 1},
    ],
    "links": [],
    "lobes": [{"id": "net", "title": "Réseaux"}, {"id": "trip", "title": "Summer trip"}],
}  # fmt: skip

APP_TOOLS = [
    "app_find_notes", "app_open_note", "app_go", "app_brain", "app_settings",
    "app_conversations", "app_delete_conversation", "app_picture",
]  # fmt: skip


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
    switched, synced = [], []
    values = {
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
            {
                "id": "claude-code",
                "label": "Claude Code (your Claude plan)",
                "ready": True,
            },
            {"id": "ollama", "label": "Ollama (local, free)", "ready": False},
        ],
        "switch_provider": switched.append,
        "store": FakeStore(),
    }
    values.update(overrides)
    control = AppControl(**values)
    control.begin()
    return control, switched, synced


# ------------------------------------------------------------ search


def test_query_cleanup():
    assert query_words("le labo set D N S") == ["labo", "7", "dns"]
    assert query_words("Labo 7 - D.N.S.") == ["labo", "7", "dns"]


def test_rank_notes():
    assert rank_notes(["labo", "7", "dns"], GRAPH["nodes"])[0][2]["id"] == "l7"
    # A word only in the first lines counts less.
    ranked = rank_notes(["resolver"], GRAPH["nodes"])
    assert ranked[0][2]["id"] == "ex" and ranked[0][0] == 0.5


def test_find_notes_lists_candidates_for_the_ai():
    control, _, _ = make_control()
    text = control.call("app_find_notes", {"query": "labo 7"})
    lines = text.splitlines()
    assert "l7 | Labo 7 - DNS (in Réseaux)" in lines
    assert len(lines) <= app_control.MAX_RESULTS
    # Not on the Brain page: nothing moves until the AI opens a note.
    assert control.finish() == []


def test_find_notes_lights_candidates_on_the_brain_page():
    control, _, _ = make_control()
    control.begin(screen="page=brain")
    control.call("app_find_notes", {"query": "labo 7"})
    ui = control.finish()
    assert ui[0]["do"] == "brain" and "l7" in ui[0]["candidates"]


def test_find_notes_with_a_misheard_name():
    control, _, _ = make_control()
    text = control.call("app_find_notes", {"query": "laboratoire sept des haines"})
    assert "Labo 7 - DNS" in text


def test_find_notes_empty_brain():
    control, _, _ = make_control(graph=lambda: None)
    assert "empty" in control.call("app_find_notes", {"query": "x"})


def test_open_note():
    control, _, _ = make_control()
    assert "Labo 7 - DNS" in control.call("app_open_note", {"id": "l7"})
    assert control.finish() == [{"do": "brain", "focus": "l7", "query": "Labo 7 - DNS"}]
    assert "Unknown" in control.call("app_open_note", {"id": "nope"})


# ------------------------------------------------------------ other tools


def test_pages_and_brain_views():
    control, _, synced = make_control()
    control.call("app_go", {"to": "brain"})
    control.call("app_go", {"to": "settings"})
    control.call("app_brain", {"action": "labels_off"})
    control.call("app_brain", {"action": "whole_brain"})
    control.call("app_brain", {"action": "lobe", "lobe": "reseaux"})
    control.call("app_brain", {"action": "sync"})
    assert control.finish() == [
        {"do": "navigate", "to": "/brain"},
        {"do": "panel", "name": "settings"},
        {"do": "brain_view", "tool": "labels", "on": False},
        {"do": "brain_view", "tool": "home"},
        {"do": "brain_lobe", "id": "net"},
        {"do": "brain_sync"},
    ]
    assert synced == [True]
    assert "Lobes:" in control.call("app_brain", {"action": "lobe", "lobe": "zzz"})


def test_settings_list_then_set():
    control, switched, _ = make_control()
    assert "Henri (male)" in control.call("app_settings", {"setting": "voice"})
    control.call("app_settings", {"setting": "voice", "value": "man"})
    control.call("app_settings", {"setting": "model", "value": "haiku"})
    control.call("app_settings", {"setting": "speech", "value": "whisper"})
    control.call("app_settings", {"setting": "read_aloud", "value": "off"})
    assert "ollama (not set up)" in control.call(
        "app_settings", {"setting": "provider"}
    )
    control.call("app_settings", {"setting": "provider", "value": "Ollama"})
    assert switched == []  # only once the answer is done
    ui = control.finish()
    assert switched == ["ollama"]
    assert ui == [
        {"do": "voice", "id": "fr-FR-HenriNeural"},
        {"do": "model", "id": "haiku"},
        {"do": "stt", "value": "local"},
        {"do": "read_aloud", "on": False},
        {"do": "provider"},
    ]


def test_conversations():
    control, _, _ = make_control()
    assert "Vacances en Italie" in control.call("app_conversations", {"action": "list"})
    control.call("app_conversations", {"action": "open", "value": "italie"})
    assert control.finish() == [{"do": "open_chat", "id": 4}]
    control.begin(conversation_id=4)
    control.call("app_conversations", {"action": "rename", "value": "Voyage"})
    control.call("app_conversations", {"action": "move", "value": "ecole"})
    control.call("app_conversations", {"action": "new_folder", "value": "Projets"})
    store = control._store
    assert store.chats[0] == {"id": 4, "title": "Voyage", "folder_id": 1}
    assert store.folder_list[-1]["name"] == "Projets"
    control.begin()
    reply = control.call("app_conversations", {"action": "rename", "value": "x"})
    assert "off the record" in reply


def test_unknown_tool_and_bad_arguments():
    control, _, _ = make_control()
    assert "unknown" in control.call("nope", {})
    assert "wrong arguments" in control.call("app_go", {"where": "x"})


# ------------------------------------------------------------ as skills


def test_app_tools_are_skills_for_every_brain():
    names = [s.name for s in skills.all_skills()]
    for name in APP_TOOLS:
        assert name in names
    assert skills.get_skill("app_delete_conversation").confirm is True
    assert not skills.get_skill("app_open_note").confirm
    # Short on purpose: sent with every question.
    for name in APP_TOOLS:
        assert len(skills.get_skill(name).description) < 80
    assert "app_find_notes" in SYSTEM_PROMPT


def test_mcp_server_exposes_the_app_tools():
    from rubai.skills.mcp_server import build_server

    tools = asyncio.run(build_server().list_tools())
    by_name = {t.name: t for t in tools}
    assert set(APP_TOOLS) <= set(by_name)
    assert "brain" in str(by_name["app_go"].input_schema)
    # The skill's own short schema, without titles built from the signature.
    schema = by_name["app_brain"].input_schema
    assert "title" not in json.dumps(schema)
    assert schema["required"] == ["action"]


def test_skill_forwards_to_the_server_from_the_mcp_process(monkeypatch):
    app = create_app(
        ApiBrain(client=object()), transcriber=object(), notion=FakeNotion()
    )
    client = TestClient(app)
    monkeypatch.setattr(app_control, "current", None)  # as in the MCP process

    def post(url, json, timeout):
        res = client.post("/api/app-tool", json=json)
        return httpx.Response(
            res.status_code, json=res.json(), request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx, "post", post)
    assert "l7 | Labo 7 - DNS" in skills.run_skill(
        "app_find_notes", {"query": "labo 7 dns"}
    )


def test_screen_line_does_not_load_connectors():
    text = "ouvre-la\n\n[App screen] page=brain; note=Notes de cours"
    assert needed_connectors(text) == set()


# ------------------------------------------------------------ full loop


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


def test_the_ai_searches_then_opens_the_note(fake_client):
    client, brain = make_client(
        fake_client,
        response(
            [tool_use_block("app_find_notes", {"query": "labo 7 dns"}, id="t1")],
            stop_reason="tool_use",
        ),
        response(
            [tool_use_block("app_open_note", {"id": "l7"}, id="t2")],
            stop_reason="tool_use",
        ),
        response([text_block("Voilà, le labo 7 DNS est ouvert.")]),
    )
    res = client.post(
        "/api/chat",
        json={
            "text": "va chercher dans brain le labo set D N S",
            "screen": "page=voice; conversation=off the record",
        },
    )
    data = res.json()
    assert res.status_code == 200
    assert data["reply"] == "Voilà, le labo 7 DNS est ouvert."
    assert data["ui"] == [{"do": "brain", "focus": "l7", "query": "Labo 7 - DNS"}]
    assert data["steps"] == 3
    calls = brain._client.calls
    assert "[App screen] page=voice" in str(calls[0]["messages"][0]["content"])
    # The AI saw the candidates returned by the search.
    assert "l7 | Labo 7 - DNS" in str(calls[1]["messages"])
    assert set(APP_TOOLS) <= {t["name"] for t in calls[0]["tools"]}


def test_deleting_waits_for_yes(fake_client, tmp_path):
    client, brain = make_client(
        fake_client,
        response(
            [tool_use_block("app_delete_conversation", {"title": ""}, id="t1")],
            stop_reason="tool_use",
        ),
        response([text_block("Tu confirmes la suppression ?")]),
    )
    brain.workdir = tmp_path
    conv = client.post("/api/conversations", json={"title": "A supprimer"}).json()
    data = client.post(
        "/api/chat",
        json={"text": "supprime cette conversation", "conversation_id": conv["id"]},
    ).json()
    assert data["ui"] == []
    assert client.get(f"/api/conversations/{conv['id']}").status_code == 200
    # The tool was refused: the AI has to ask first.
    assert "confirmation" in str(brain._client.calls[1]["messages"])


def test_chat_stream_sends_ui_commands(fake_client):
    client, _ = make_client(
        fake_client,
        response(
            [tool_use_block("app_settings", {"setting": "model", "value": "haiku"})],
            stop_reason="tool_use",
        ),
        response([text_block("C'est fait.")]),
    )
    with client.stream(
        "POST", "/api/chat/stream", json={"text": "passe sur haiku"}
    ) as res:
        body = "".join(res.iter_text())
    assert '"do": "model"' in body and '"id": "haiku"' in body


@pytest.mark.parametrize("bad", [{"tool": "x" * 100}, {"arguments": {}}])
def test_app_tool_endpoint_validates(fake_client, bad):
    client, _ = make_client(fake_client)
    assert client.post("/api/app-tool", json=bad).status_code == 422


# ------------------------------------------------------------ Vision pictures

PICTURES = [{"url": "https://example.com/logo.png", "title": "Tesla logo", "source": ""}]


def test_picture_shows_on_vision():
    searched = []
    control, _, _ = make_control(find_images=lambda q: searched.append(q) or PICTURES)
    control.begin(screen="page=vision; hands circle=yes")
    text = control.call("app_picture", {"action": "show", "query": "logo Tesla"})
    assert text == "Shown on Vision: Tesla logo."
    assert searched == ["logo Tesla"]
    assert control.finish() == [
        {"do": "vision_image", "query": "logo Tesla", "pictures": PICTURES}
    ]


def test_picture_goes_to_vision_first():
    control, _, _ = make_control(find_images=lambda q: PICTURES)
    control.begin(screen="page=brain")
    control.call("app_picture", {"action": "show", "query": "cat"})
    assert [c["do"] for c in control.finish()] == ["navigate", "vision_image"]


def test_picture_replace_another_and_close():
    control, _, _ = make_control(find_images=lambda q: PICTURES)
    control.begin(screen="page=vision; pictures=1")
    control.call("app_picture", {"action": "replace", "query": "Google logo"})
    control.call("app_picture", {"action": "replace", "query": ""})
    control.call("app_picture", {"action": "another"})
    assert control.call("app_picture", {"action": "close"}) == "Closed."
    control.call("app_picture", {"action": "close_all"})
    assert control.finish() == [
        {"do": "vision_image", "query": "Google logo", "pictures": PICTURES, "replace": True},
        {"do": "vision_picture", "action": "another"},
        {"do": "vision_picture", "action": "another"},
        {"do": "vision_picture", "action": "close"},
        {"do": "vision_picture", "action": "close_all"},
    ]


def test_picture_says_when_nothing_is_found():
    control, _, _ = make_control(find_images=lambda q: [])
    assert "No picture" in control.call("app_picture", {"action": "show", "query": "zz"})
    assert "Give" in control.call("app_picture", {"action": "show", "query": " "})
    assert "Actions" in control.call("app_picture", {"action": "zoom"})
    assert control.finish() == []


def test_image_search_endpoint():
    app = create_app(
        ApiBrain(client=object()), transcriber=object(), notion=FakeNotion()
    )
    app.state.control.find_images = lambda q: PICTURES if q else []
    data = TestClient(app).get("/api/image-search", params={"q": "tesla"}).json()
    assert data == {"query": "tesla", "pictures": PICTURES}
