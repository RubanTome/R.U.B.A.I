from fastapi.testclient import TestClient

from rubai.brain import ApiBrain
from rubai.conversations import (
    EPHEMERAL,
    BrainContexts,
    ConversationStore,
    title_from,
)
from rubai.server import create_app
from tests.conftest import response, text_block
from tests.test_server import FakeTranscriber


def make_client(fake_client, *answers):
    brain = ApiBrain(client=fake_client(*[response([text_block(a)]) for a in answers]))
    app = create_app(brain, FakeTranscriber(), ConversationStore(":memory:"))
    return TestClient(app), brain


class SessionBrain:
    """Mimics the Claude Code brain: one session id per conversation."""

    backend = "subscription"

    def __init__(self):
        self.session_id = None
        self.asked = []

    def reset(self):
        self.session_id = None

    def ask(self, text, model=None, on_event=None):
        self.asked.append((self.session_id, text))
        self.session_id = self.session_id or f"s{len(self.asked)}"
        return f"answer to {text}"


# ------------------------------------------------------------------ store
def test_title_from_first_question():
    assert title_from("  what's   the weather? ") == "what's the weather?"
    long = title_from("word " * 40)
    assert len(long) <= 60 and long.endswith("…")
    assert title_from("") == "New conversation"


def test_folders_and_conversations():
    store = ConversationStore(":memory:")
    work = store.create_folder("  Work ")
    assert work["name"] == "Work"
    conv = store.create_conversation(
        folder_id=work["id"],
        messages=[
            {"role": "user", "text": "Plan my week"},
            {"role": "assistant", "text": "Sure."},
            {"role": "system", "text": "ignored"},
        ],
    )
    assert conv["title"] == "Plan my week"
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert store.conversations()[0]["message_count"] == 2

    store.update_conversation(conv["id"], {"title": "Week", "folder_id": None})
    assert store.conversation(conv["id"])["folder_id"] is None
    store.update_conversation(conv["id"], {"folder_id": work["id"]})

    # Deleting a folder keeps its conversations.
    store.delete_folder(work["id"])
    assert store.folders() == []
    assert store.conversation(conv["id"])["folder_id"] is None


def test_store_file_is_created_on_first_use(tmp_path):
    path = tmp_path / "data" / "rubai.db"
    store = ConversationStore(path)
    assert not path.exists()
    store.create_folder("Ideas")
    assert ConversationStore(path).folders()[0]["name"] == "Ideas"


# ---------------------------------------------------------- brain context
def test_each_conversation_keeps_its_own_session():
    store = ConversationStore(":memory:")
    brain = SessionBrain()
    contexts = BrainContexts(store)
    a = store.create_conversation("A")["id"]
    b = store.create_conversation("B")["id"]

    brain.ask("ephemeral question")
    contexts.switch(brain, a)
    assert brain.session_id is None
    brain.ask("question in A")
    session_a = brain.session_id

    contexts.switch(brain, b)
    assert brain.session_id is None
    brain.ask("question in B")

    contexts.switch(brain, a)
    assert brain.session_id == session_a
    contexts.switch(brain, EPHEMERAL)
    assert brain.session_id == "s1"


def test_saved_session_is_restored_after_a_restart():
    store = ConversationStore(":memory:")
    conv = store.create_conversation("A")["id"]
    store.save_brain_state(conv, {"session_id": "abc", "backend": "subscription"})
    brain = SessionBrain()
    BrainContexts(store).switch(brain, conv)
    assert brain.session_id == "abc"

    # A state made by another brain is not used.
    store.save_brain_state(conv, {"session_id": "abc", "backend": "ollama"})
    brain = SessionBrain()
    BrainContexts(store).switch(brain, conv)
    assert brain.session_id is None


def test_history_is_rebuilt_from_saved_messages(fake_client):
    store = ConversationStore(":memory:")
    conv = store.create_conversation(
        messages=[{"role": "user", "text": "Hi"}, {"role": "assistant", "text": "Hello"}]
    )["id"]
    brain = ApiBrain(client=fake_client())
    BrainContexts(store).switch(brain, conv)
    assert brain.history == [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello"},
    ]


# -------------------------------------------------------------------- API
def test_ephemeral_chat_saves_nothing(fake_client):
    client, _ = make_client(fake_client, "Hello")
    assert client.post("/api/chat", json={"text": "Hi"}).json()["reply"] == "Hello"
    assert client.get("/api/conversations").json() == {
        "folders": [],
        "conversations": [],
    }


def test_chat_in_a_saved_conversation(fake_client):
    client, brain = make_client(fake_client, "One", "Two", "Three")
    conv = client.post("/api/conversations", json={}).json()
    assert conv["title"] == "New conversation"

    client.post("/api/chat", json={"text": "First", "conversation_id": conv["id"]})
    client.post("/api/chat", json={"text": "Aside"})  # ephemeral
    assert brain.history[0]["content"] == "Aside"
    client.post("/api/chat", json={"text": "Second", "conversation_id": conv["id"]})

    saved = client.get(f"/api/conversations/{conv['id']}").json()
    assert [m["text"] for m in saved["messages"]] == ["First", "One", "Second", "Three"]
    # The conversation's context came back: "Aside" is not in it.
    assert [m["content"] for m in brain.history if isinstance(m["content"], str)] == [
        "First",
        "Second",
    ]


def test_save_the_ephemeral_exchange(fake_client):
    client, brain = make_client(fake_client, "Hello", "Again")
    client.post("/api/chat", json={"text": "Hi"})
    conv = client.post(
        "/api/conversations",
        json={
            "from_ephemeral": True,
            "messages": [
                {"role": "user", "text": "Hi"},
                {"role": "assistant", "text": "Hello"},
            ],
        },
    ).json()
    assert conv["title"] == "Hi"
    client.post("/api/chat", json={"text": "More", "conversation_id": conv["id"]})
    # Same context as before saving.
    assert len(brain.history) == 4


def test_rename_move_and_delete(fake_client):
    client, _ = make_client(fake_client)
    folder = client.post("/api/folders", json={"name": "Projects"}).json()
    conv = client.post("/api/conversations", json={"title": "Notes"}).json()

    moved = client.patch(
        f"/api/conversations/{conv['id']}", json={"folder_id": folder["id"]}
    ).json()
    assert moved["folder_id"] == folder["id"] and moved["title"] == "Notes"
    renamed = client.patch(f"/api/conversations/{conv['id']}", json={"title": "N2"})
    assert renamed.json()["folder_id"] == folder["id"]
    out = client.patch(f"/api/conversations/{conv['id']}", json={"folder_id": None})
    assert out.json()["folder_id"] is None

    assert client.patch(f"/api/folders/{folder['id']}", json={"name": "P"}).json() == {
        "id": folder["id"],
        "name": "P",
    }
    assert client.delete(f"/api/folders/{folder['id']}").status_code == 200
    assert client.delete(f"/api/conversations/{conv['id']}").status_code == 200
    assert client.get(f"/api/conversations/{conv['id']}").status_code == 404
    assert client.delete("/api/folders/999").status_code == 404


def test_errors(fake_client):
    client, _ = make_client(fake_client)
    assert client.post("/api/conversations", json={"folder_id": 5}).status_code == 404
    res = client.post("/api/chat", json={"text": "Hi", "conversation_id": 42})
    assert res.status_code == 400
    bad = {"messages": [{"role": "system", "text": "x"}]}
    assert client.post("/api/conversations", json=bad).status_code == 422


def test_a_new_brain_starts_fresh():
    store = ConversationStore(":memory:")
    conv = store.create_conversation("A")["id"]
    contexts = BrainContexts(store)
    old = SessionBrain()
    contexts.switch(old, conv)
    old.ask("hi")
    contexts.new_brain()
    assert contexts.active == EPHEMERAL
    new = SessionBrain()
    contexts.switch(new, conv)
    # Restored from the saved state only (none here), not from the old brain.
    assert new.session_id is None
