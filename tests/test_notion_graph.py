"""The Brain's Notion sync, against a fake Notion API."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from rubai.notion_graph import (
    BrainSync,
    NotionClient,
    NotionError,
    build_graph,
    plain_id,
    read_blocks,
    summarize,
)
from rubai.server import create_app
from tests.test_server import FakeTranscriber

PROJECTS = "11111111-1111-1111-1111-111111111111"
LAUNCH = "22222222-2222-2222-2222-222222222222"
IDEAS = "33333333-3333-3333-3333-333333333333"
TASKS_DS = "44444444-4444-4444-4444-444444444444"
TASKS_DB = "55555555-5555-5555-5555-555555555555"
TASK = "66666666-6666-6666-6666-666666666666"
TOGGLE = "77777777-7777-7777-7777-777777777777"


def text(value, **extra):
    return {"type": "text", "plain_text": value, "text": {"content": value}, **extra}


def page(id, title, parent, edited="2026-12-01T10:00:00.000Z", **props):
    return {
        "object": "page",
        "id": id,
        "url": f"https://www.notion.so/{plain_id(id)}",
        "icon": {"type": "emoji", "emoji": "🧠"} if title == "Projects" else None,
        "last_edited_time": edited,
        "in_trash": False,
        "parent": parent,
        "properties": {"Name": {"type": "title", "title": [text(title)]}, **props},
    }


def workspace():
    return {"type": "workspace", "workspace": True}


def under(id):
    return {"type": "page_id", "page_id": id}


WORKSPACE = [
    page(PROJECTS, "Projects", workspace()),
    page(LAUNCH, "Launch", under(PROJECTS)),
    page(IDEAS, "Ideas", workspace()),
    {
        "object": "data_source",
        "id": TASKS_DS,
        "title": [text("Tasks")],
        "url": "https://www.notion.so/tasks",
        "last_edited_time": "2026-12-01T10:00:00.000Z",
        "parent": {"type": "database_id", "database_id": TASKS_DB},
        "database_parent": {"type": "page_id", "page_id": PROJECTS},
    },
    page(
        TASK,
        "Write the plan",
        {"type": "data_source_id", "data_source_id": TASKS_DS, "database_id": TASKS_DB},
        Idea={"type": "relation", "relation": [{"id": IDEAS}]},
    ),
    {
        **page("88888888-8888-8888-8888-888888888888", "Old", workspace()),
        "in_trash": True,
    },
]

BLOCKS = {
    plain_id(LAUNCH): [
        {
            "id": "b1",
            "type": "paragraph",
            "has_children": False,
            "paragraph": {
                "rich_text": [
                    text("See "),
                    {
                        "type": "mention",
                        "plain_text": "Ideas",
                        "mention": {"type": "page", "page": {"id": IDEAS}},
                    },
                ]
            },
        },
        {
            "id": TOGGLE,
            "type": "toggle",
            "has_children": True,
            "toggle": {"rich_text": [text("More")]},
        },
    ],
    plain_id(TOGGLE): [
        {
            "id": "b3",
            "type": "bulleted_list_item",
            "has_children": False,
            "bulleted_list_item": {
                "rich_text": [
                    text(
                        "tasks",
                        href=f"https://www.notion.so/Tasks-{plain_id(TASKS_DB)}?v=1",
                    )
                ]
            },
        }
    ],
}


class FakeNotion:
    def __init__(self, workspace=None, fail_with=None, blocks=None, tables=None):
        self.workspace = list(workspace or WORKSPACE)
        self.blocks = blocks or BLOCKS
        self.tables = tables or {plain_id(TASKS_DS): {"rows": [WORKSPACE[4]]}}
        self.fail_with = fail_with
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_with:
            return httpx.Response(self.fail_with, json={"message": "nope"})
        assert request.headers["Authorization"] == "Bearer secret"
        if request.url.path == "/v1/users/me":
            return httpx.Response(
                200,
                json={
                    "object": "user",
                    "type": "bot",
                    "name": "R.U.B.A.I",
                    "bot": {"workspace_name": "Home"},
                },
            )
        if request.url.path == "/v1/search":
            body = json.loads(request.content)
            start = int(body.get("start_cursor") or 0)
            chunk = self.workspace[start : start + 3]
            more = start + 3 < len(self.workspace)
            return httpx.Response(
                200,
                json={
                    "results": chunk,
                    "has_more": more,
                    "next_cursor": str(start + 3) if more else None,
                },
            )
        parts = request.url.path.split("/")
        if parts[2] == "databases":
            return httpx.Response(200, json=self.tables[parts[3]]["database"])
        if parts[2] == "data_sources":
            rows = self.tables[parts[3]]["rows"]
            body = json.loads(request.content)
            start = int(body.get("start_cursor") or 0)
            more = start + 2 < len(rows)
            return httpx.Response(
                200,
                json={
                    "results": rows[start : start + 2],
                    "has_more": more,
                    "next_cursor": str(start + 2) if more else None,
                },
            )
        found = self.blocks.get(plain_id(parts[3]), [])
        return httpx.Response(200, json={"results": found, "has_more": False})


def make_sync(tmp_path, fake, token="secret"):
    def factory(tok):
        http = httpx.Client(
            transport=httpx.MockTransport(fake), base_url="https://api.notion.com/v1"
        )
        return NotionClient(tok, http=http, min_interval=0, sleep=lambda s: None)

    return BrainSync(token, tmp_path / "brain.json", client_factory=factory)


def test_read_blocks_finds_mentions_links_and_text():
    links, lines = read_blocks(BLOCKS[plain_id(LAUNCH)] + BLOCKS[plain_id(TOGGLE)])
    assert links == {plain_id(IDEAS), plain_id(TASKS_DB)}
    assert lines == ["See Ideas", "More", "tasks"]


def test_sync_builds_the_graph(tmp_path):
    fake = FakeNotion()
    sync = make_sync(tmp_path, fake)
    status = sync.refresh(wait=True)
    assert status["state"] == "idle", status
    graph = sync.graph()

    nodes = {n["id"]: n for n in graph["nodes"]}
    assert set(nodes) == {
        plain_id(i) for i in (PROJECTS, LAUNCH, IDEAS, TASKS_DS, TASK)
    }  # the trashed page is left out
    assert nodes[plain_id(LAUNCH)]["excerpt"] == "See Ideas\nMore\ntasks"
    assert nodes[plain_id(TASKS_DS)]["kind"] == "database"
    assert nodes[plain_id(TASK)]["depth"] == 2
    assert nodes[plain_id(TASK)]["lobe"] == plain_id(PROJECTS)

    links = {(link["source"], link["target"]): link["kind"] for link in graph["links"]}

    def kind(a, b):
        a, b = plain_id(a), plain_id(b)
        return links.get((a, b)) or links.get((b, a))

    assert kind(PROJECTS, LAUNCH) == "child"
    assert kind(TASKS_DS, PROJECTS) == "child"  # database inside a page
    assert kind(TASK, TASKS_DS) == "child"
    assert kind(LAUNCH, IDEAS) == "mention"
    assert kind(LAUNCH, TASKS_DS) == "mention"  # link to the database, via alias
    assert kind(TASK, IDEAS) == "relation"
    assert (tmp_path / "brain.json").exists()


def test_second_sync_only_reads_edited_pages(tmp_path):
    fake = FakeNotion()
    make_sync(tmp_path, fake).refresh(wait=True)
    first = len([r for r in fake.requests if "/blocks/" in r.url.path])
    assert first > 0

    fake.requests.clear()
    fake.workspace[1] = page(
        LAUNCH, "Launch v2", under(PROJECTS), edited="2026-12-02T10:00:00.000Z"
    )
    sync = make_sync(tmp_path, fake)  # a new start reads the cache from disk
    assert sync.graph() is not None
    sync.refresh(wait=True)
    read = {
        plain_id(r.url.path.split("/")[3])
        for r in fake.requests
        if "/blocks/" in r.url.path
    }
    assert read == {plain_id(LAUNCH), plain_id(TOGGLE)}
    titles = {n["title"] for n in sync.graph()["nodes"]}
    assert "Launch v2" in titles


def block(id, kind, children=False, **body):
    return {
        "id": id,
        "type": kind,
        "has_children": children,
        "last_edited_time": "2026-12-01T10:00:00.000Z",
        kind: body,
    }


def test_sub_pages_and_rows_missing_from_search_are_found(tmp_path):
    root = "a1" * 16
    sub = "b2" * 16
    deep = "c3" * 16
    db = "d4" * 16
    source = "e5" * 16
    blocks = {
        root: [
            block("f6" * 16, "column_list", children=True),
            block(sub, "child_page", title="Sub page"),
        ],
        "f6" * 16: [block("f7" * 16, "column", children=True)],
        "f7" * 16: [block(db, "child_database", title="Reading list")],
        sub: [block(deep, "child_page", title="Deep page")],
    }
    rows = [
        page(
            f"{n:032x}",
            f"Book {n}",
            {"type": "data_source_id", "data_source_id": source},
        )
        for n in range(1, 6)
    ]
    tables = {
        db: {
            "database": {
                "object": "database",
                "id": db,
                "url": "https://www.notion.so/reading",
                "title": [text("Reading list")],
                "data_sources": [{"id": source, "name": "Books"}],
            },
            "rows": rows,
        },
        source: {"rows": rows},
    }
    # Search only returns the top-level page.
    fake = FakeNotion(
        workspace=[page(root, "Home", workspace())], blocks=blocks, tables=tables
    )
    sync = make_sync(tmp_path, fake)
    status = sync.refresh(wait=True)
    assert status["state"] == "idle", status
    nodes = {n["id"]: n for n in sync.graph()["nodes"]}
    assert nodes[sub]["parent"] == root
    assert nodes[deep]["parent"] == sub
    assert nodes[deep]["depth"] == 2
    assert nodes[source]["title"] == "Books"
    assert nodes[source]["parent"] == root  # the database sits in a column of Home
    assert nodes[source]["kind"] == "database"
    assert db not in nodes  # shown once, as its table
    assert {nodes[f"{n:032x}"]["parent"] for n in range(1, 6)} == {source}
    assert len(nodes) == 9


def test_nothing_shared_is_explained(tmp_path):
    old = page("88888888-8888-8888-8888-888888888888", "Old", workspace())
    sync = make_sync(tmp_path, FakeNotion(workspace=[{**old, "in_trash": True}]))
    status = sync.refresh(wait=True)
    assert status["state"] == "empty"
    assert status["workspace"] == "Home"
    assert "Connections and add R.U.B.A.I" in status["message"]
    assert "1 found, all in the trash" in status["message"]
    assert sync.graph() is None


def test_sync_shows_who_reads(tmp_path):
    status = make_sync(tmp_path, FakeNotion()).refresh(wait=True)
    assert (status["connection"], status["workspace"]) == ("R.U.B.A.I", "Home")


def test_bad_token_is_explained(tmp_path):
    sync = make_sync(tmp_path, FakeNotion(fail_with=401))
    status = sync.refresh(wait=True)
    assert status["state"] == "error"
    assert "RUBAI_NOTION_TOKEN" in status["message"]


def test_rate_limit_is_retried():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"results": [], "has_more": False})

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x")
    client = NotionClient("t", http=http, min_interval=0, sleep=lambda s: None)
    assert list(client.search_all()) == []
    assert len(calls) == 2


def test_small_groups_are_merged_into_loose_notes():
    items = {}
    for n in range(10):
        items[f"a{n}"] = summarize(
            page(f"a{n}", f"A{n}", under("a0") if n else workspace())
        )
    for n in range(3):
        items[f"solo{n}"] = summarize(page(f"solo{n}", f"Solo {n}", workspace()))
    graph = build_graph(items, {})
    assert [lobe["title"] for lobe in graph["lobes"]] == ["A0", "Loose notes"]
    assert graph["lobes"][1]["count"] == 3


def test_not_configured(tmp_path):
    sync = BrainSync("", tmp_path / "brain.json")
    assert sync.status()["configured"] is False
    with pytest.raises(NotionError):
        sync.refresh()


def test_brain_routes(tmp_path):
    sync = make_sync(tmp_path, FakeNotion())
    client = TestClient(create_app(object(), FakeTranscriber(), notion=sync))
    page_res = client.get("/brain")
    assert page_res.status_code == 200
    assert "brain.js" in page_res.text

    data = client.get("/api/brain").json()
    assert data["graph"] is None
    assert data["status"]["configured"] is True

    assert client.post("/api/brain/refresh").status_code == 200
    sync.thread.join()
    assert client.get("/api/brain/status").json()["state"] == "idle"
    assert len(client.get("/api/brain").json()["graph"]["nodes"]) == 5


def test_refresh_without_token(tmp_path):
    client = TestClient(
        create_app(object(), FakeTranscriber(), notion=BrainSync("", tmp_path / "b"))
    )
    res = client.post("/api/brain/refresh")
    assert res.status_code == 400
    assert "RUBAI_NOTION_TOKEN" in res.json()["detail"]
