import json
import time

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer

from rubai import permissions, plugins, tools
from rubai.plugins import PluginError, PluginManager, guess_writes
from rubai.secrets_store import FileBackend, SecretStore


def fake_notion(seen_env):
    """An in-process MCP server standing in for Notion."""

    def target(plugin, env, errlog):
        seen_env.update(env)
        server = MCPServer(name="notes")

        @server.tool(name="API-post-search")
        def search_pages(query: str) -> str:
            """Search the user's pages."""
            return f"Found: {query} (Labo 7)"

        @server.tool(name="API-post-page")
        def create_page(title: str) -> str:
            """Create a page."""
            return f"Created {title}"

        @server.tool(name="API-delete-a-block")
        def delete_block(block_id: str) -> str:
            """Delete a block."""
            return "Deleted"

        return server

    return target


@pytest.fixture
def manager(tmp_path):
    seen = {}
    store = SecretStore(tmp_path, backend=FileBackend(tmp_path / "secrets.json"))
    m = PluginManager(tmp_path, secrets=store, target=fake_notion(seen), environ={})
    m.seen_env = seen
    plugins.current = m
    yield m
    m.close()
    plugins.current = None


def wait_ready(m, plugin_id):
    for _ in range(100):
        if m.status(plugin_id) in ("ready", "error"):
            return m.status(plugin_id)
        time.sleep(0.05)
    return m.status(plugin_id)


def test_preset_plugin_connects_and_hides_its_secret(manager, tmp_path):
    added = manager.add({"preset": "notion"}, {"NOTION_TOKEN": "ntn_secret123"})
    assert added["secrets"] == [
        {"name": "NOTION_TOKEN", "label": "Integration secret", "set": True}
    ]
    assert wait_ready(manager, "notion") == "ready"
    assert manager.seen_env == {"NOTION_TOKEN": "ntn_secret123"}
    described = json.dumps(manager.describe())
    assert "ntn_secret123" not in described
    # Nothing secret in the plugin list on disk either.
    assert "ntn_secret123" not in (tmp_path / "plugins.json").read_text()
    names = [t["function"]["name"] for t in tools.openai_tool_definitions()]
    assert "notion__API-post-search" in names


def test_reading_runs_at_once_writing_waits_for_yes(manager, tmp_path):
    manager.add({"preset": "notion"}, {"NOTION_TOKEN": "x"})
    wait_ready(manager, "notion")
    text, error = tools.run_tool("notion__API-post-search", {"query": "labo"}, tmp_path)
    assert (text, error) == ("Found: labo (Labo 7)", False)

    text, error = tools.run_tool("notion__API-post-page", {"title": "Idea"}, tmp_path)
    assert error and "confirmation" in text

    permissions.start_turn("oui", tmp_path)
    text, error = tools.run_tool("notion__API-post-page", {"title": "Idea"}, tmp_path)
    assert (text, error) == ("Created Idea", False)
    permissions.end_turn(tmp_path)


def test_preset_starts_with_its_main_tools_only(manager):
    manager.add({"preset": "notion"}, {"NOTION_TOKEN": "x"})
    wait_ready(manager, "notion")
    names = {t.name for t in manager.tools()}
    assert names == {"API-post-search", "API-post-page"}
    tools_shown = manager.describe()["plugins"][0]["tools"]
    assert {t["name"]: t["enabled"] for t in tools_shown}["API-delete-a-block"] is False
    # Turned on by the user, it stays on after a restart.
    manager.update("notion", {"disabled_tools": []})
    manager.connect("notion", wait=5)
    assert len(manager.tools()) == 3


def test_schemas_keep_only_the_definitions_they_use():
    schema = {
        "$defs": {
            "a": {"type": "string"},
            "b": {"$ref": "#/$defs/c"},
            "c": {"type": "number"},
            "unused": {"type": "object"},
        },
        "type": "object",
        "properties": {"x": {"$ref": "#/$defs/a"}, "y": {"$ref": "#/$defs/b"}},
    }
    assert set(plugins.compact_schema(schema)["$defs"]) == {"a", "b", "c"}
    assert "$defs" not in plugins.compact_schema({"$defs": {"u": {}}, "type": "object"})


def test_a_tool_can_be_turned_off_or_trusted(manager, tmp_path):
    manager.add({"preset": "notion"}, {"NOTION_TOKEN": "x"})
    wait_ready(manager, "notion")
    manager.update("notion", {"disabled_tools": ["API-post-search"]})
    assert manager.find("notion__API-post-search") is None
    manager.update("notion", {"free_tools": ["API-post-page"]})
    text, error = tools.run_tool("notion__API-post-page", {"title": "A"}, tmp_path)
    assert not error


def test_disabled_plugin_gives_no_tools(manager):
    manager.add({"preset": "notion"}, {"NOTION_TOKEN": "x"})
    wait_ready(manager, "notion")
    manager.update("notion", {"enabled": False})
    assert manager.tools() == []
    assert manager.describe()["plugins"][0]["status"] == "off"


def test_remove_deletes_the_secret(manager, tmp_path):
    manager.add({"preset": "notion"}, {"NOTION_TOKEN": "ntn_gone"})
    manager.remove("notion")
    assert "ntn_gone" not in (tmp_path / "secrets.json").read_text()
    with pytest.raises(PluginError):
        manager.plugin("notion")


def test_notion_preset_reuses_the_brain_token(tmp_path):
    seen = {}
    m = PluginManager(
        tmp_path,
        secrets=SecretStore(tmp_path, backend=FileBackend(tmp_path / "s.json")),
        target=fake_notion(seen),
        environ={"RUBAI_NOTION_TOKEN": "ntn_brain"},
    )
    added = m.add({"preset": "notion"})
    assert added["secrets"][0]["set"] is True
    wait_ready(m, "notion")
    assert seen == {"NOTION_TOKEN": "ntn_brain"}
    m.close()


def test_custom_plugin_is_validated(manager):
    with pytest.raises(PluginError):
        manager.add({"id": "Bad Id!", "transport": "stdio", "command": "x"})
    with pytest.raises(PluginError):
        manager.add({"id": "web", "transport": "http", "url": "file:///etc/passwd"})
    with pytest.raises(PluginError):
        manager.add({"id": "cmd", "transport": "stdio", "command": "a\nb"})
    with pytest.raises(PluginError):
        manager.add({"preset": "notion"}, {"OTHER": "x"})


def test_import_from_claude_code(manager, tmp_path):
    config = tmp_path / ".claude.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "onenote": {
                        "type": "stdio",
                        "command": "npx",
                        "args": ["-y", "onenote-mcp", "--api-key", "abc"],
                        "env": {"CLIENT_SECRET": "very-secret"},
                    },
                    "remote": {
                        "type": "http",
                        "url": "https://mcp.example.com/mcp",
                        "headers": {"Authorization": "Bearer tok_1"},
                    },
                    "rubai": {"command": "python"},
                }
            }
        )
    )
    found = manager.claude_code_servers(config)
    assert [s["name"] for s in found] == ["onenote", "remote"]
    assert found[0]["command"] == "npx -y onenote-mcp --api-key ••••"
    assert found[0]["secrets"] == ["CLIENT_SECRET"]
    assert "very-secret" not in json.dumps(found)

    manager.import_claude_code(["onenote"], config)
    wait_ready(manager, "onenote")
    assert manager.seen_env == {"CLIENT_SECRET": "very-secret"}
    assert manager.claude_code_servers(config)[0]["imported"] is True


@pytest.mark.parametrize(
    ("name", "writes"),
    [
        ("search_emails", False),
        ("API-post-search", False),
        ("API-retrieve-a-page", False),
        ("API-patch-page", True),
        ("send_email", True),
        ("delete_page", True),
        ("mystery", True),
    ],
)
def test_guess_writes(name, writes):
    assert guess_writes(name) is writes


def test_read_only_annotation_is_trusted_unless_the_name_writes():
    class Hint:
        read_only_hint = True

    assert guess_writes("mystery", Hint()) is False
    assert guess_writes("delete_all", Hint()) is True


def test_plugin_endpoints_never_return_secrets(tmp_path):
    from rubai.brain import ApiBrain
    from rubai.server import create_app
    from tests.test_server import FakeTranscriber

    seen = {}
    m = PluginManager(
        tmp_path,
        secrets=SecretStore(tmp_path, backend=FileBackend(tmp_path / "s.json")),
        target=fake_notion(seen),
        environ={},
    )
    app = create_app(ApiBrain(client=object()), FakeTranscriber(), plugin_manager=m)
    client = TestClient(app)
    r = client.post(
        "/api/plugins", json={"preset": "notion", "secrets": {"NOTION_TOKEN": "ntn_x9"}}
    )
    assert r.status_code == 200
    assert "ntn_x9" not in r.text
    assert "ntn_x9" not in client.get("/api/plugins").text
    r = client.put("/api/plugins/notion/secrets", json={"values": {"NOTION_TOKEN": ""}})
    assert r.json()["secrets"][0]["set"] is False
    evil = client.get("/api/plugins", headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    m.close()
