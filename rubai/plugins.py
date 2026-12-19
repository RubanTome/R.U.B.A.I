"""Plugins: MCP servers that give tools to the brains R.U.B.A.I runs itself.

Claude Code brings the connectors of your Claude account (Notion, Gmail...).
The other brains, above all a small model running on your computer with
Ollama, get theirs here: R.U.B.A.I starts (or reaches) MCP servers, lists
their tools and hands them to the model, which can then search your Notion,
read your mails or your OneNote like Claude does.

Safety rules, the same as everywhere else in R.U.B.A.I:
- secrets (tokens, keys) are kept by secrets_store.py, outside the
  repository; the browser only ever learns whether a secret is set;
- a tool that changes something (send, create, delete...) waits for your
  "yes" (permissions.py). Whether a tool changes something is guessed from
  the tool's own annotations and its name; you can tell R.U.B.A.I that a
  tool is harmless in the Agent page;
- a local server gets only the environment it needs: the default variables
  of the MCP SDK (PATH, HOME...) and its own secrets, not R.U.B.A.I's;
- the plugin endpoints answer only to the app on this computer.

The list of plugins lives in ~/.rubai/plugins.json (no secret in it).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from . import permissions
from .secrets_store import SecretStore

log = logging.getLogger(__name__)

PLUGINS_FILE = "plugins.json"
# Seconds to wait for a server to start (npx may download it the first time).
CONNECT_TIMEOUT = 90
# Seconds to wait for one tool call.
CALL_TIMEOUT = 90
# A tool's answer is cut after this many characters: a small local model has
# a small context window.
MAX_OUTPUT_CHARS = 6000
# Tool descriptions are cut too: some servers write whole manuals.
MAX_DESCRIPTION_CHARS = 300

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
SECRET_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
SECRETISH_RE = re.compile(r"(key|token|secret|password|passwd|auth)", re.IGNORECASE)

# Network settings a local server may need to go online behind a proxy:
# passed on as they are (they are not R.U.B.A.I's secrets).
PASSTHROUGH_ENV = (
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
    "no_proxy", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
)  # fmt: skip

# Ready-made plugins offered in the Agent page. Each runs a well-known MCP
# server; you only give it its secret.
PRESETS: list[dict[str, Any]] = [
    {
        "id": "notion",
        "name": "Notion",
        "tagline": "Search, read and write your pages and databases.",
        "glyph": "N",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@notionhq/notion-mcp-server"],
        "needs": "Node.js",
        "secrets": [
            {
                "name": "NOTION_TOKEN",
                "label": "Integration secret",
                "placeholder": "ntn_...",
                "help": (
                    "Create an internal integration, copy its secret, then "
                    "share your pages with it (... > Connections)."
                ),
                "link": "https://www.notion.so/profile/integrations",
                # The Brain page's Notion secret works too.
                "fallback_env": ["RUBAI_NOTION_TOKEN", "NOTION_TOKEN"],
            }
        ],
        "docs": "https://github.com/makenotion/notion-mcp-server",
        # Given to the model at first; the others can be turned on in the
        # Agent page. All 24 tools cost ~5,700 tokens per question.
        "starter_tools": [
            "API-post-search",
            "API-retrieve-page-markdown",
            "API-retrieve-a-page",
            "API-query-data-source",
            "API-post-page",
            "API-create-a-comment",
        ],
    },
    {
        "id": "gmail",
        "name": "Gmail",
        "tagline": "Search, read and draft your mails.",
        "glyph": "M",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@gongrzhe/server-gmail-autoauth-mcp"],
        "needs": "Node.js and a Google OAuth client",
        "secrets": [],
        "setup": (
            "Put your Google OAuth client file gcp-oauth.keys.json in "
            "~/.gmail-mcp, then sign in once with: "
            "npx -y @gongrzhe/server-gmail-autoauth-mcp auth"
        ),
        "warning": "Community server, no longer maintained by its author.",
        "docs": "https://github.com/GongRzhe/Gmail-MCP-Server",
        "starter_tools": [
            "search_emails",
            "read_email",
            "draft_email",
            "send_email",
            "list_email_labels",
        ],
    },
    {
        "id": "onenote",
        "name": "OneNote",
        "tagline": "Bring the OneNote server you already use with Claude Code.",
        "glyph": "O",
        "transport": "import",
        "secrets": [],
    },
]


@dataclass
class PluginTool:
    plugin: str
    name: str  # the server's own name
    qualified: str  # the name the model sees: "<plugin>__<name>"
    description: str
    schema: dict[str, Any]
    writes: bool

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.qualified,
                "description": self.description,
                "parameters": self.schema,
            },
        }

    def to_anthropic(self) -> dict[str, Any]:
        return {
            "name": self.qualified,
            "description": self.description,
            "input_schema": self.schema,
        }


@dataclass
class Connection:
    """A running plugin: its MCP session lives in one task of the loop."""

    status: str = "off"  # off, connecting, ready, error
    error: str = ""
    tools: list[PluginTool] = field(default_factory=list)
    queue: asyncio.Queue | None = None
    task: asyncio.Task | None = None
    ready: threading.Event = field(default_factory=threading.Event)


class PluginError(Exception):
    """A readable error for the app."""


# Builds what mcp.Client connects to, for one plugin and its environment.
# Replaced in tests by an in-process server.
TargetFactory = Callable[[dict[str, Any], dict[str, str], TextIO], Any]


def default_target(
    plugin: dict[str, Any], secrets: dict[str, str], errlog: TextIO
) -> Any:
    """A local command (stdio) or a remote URL (streamable HTTP)."""
    if plugin["transport"] == "http":
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared._httpx_utils import create_mcp_http_client

        headers = {}
        if secrets.get("TOKEN"):
            headers["Authorization"] = f"Bearer {secrets['TOKEN']}"
        return streamable_http_client(
            plugin["url"], http_client=create_mcp_http_client(headers=headers)
        )
    from mcp.client.stdio import StdioServerParameters, stdio_client

    # Only the SDK's default variables (PATH, HOME...) and the plugin's own
    # secrets: never R.U.B.A.I's environment.
    params = StdioServerParameters(
        command=plugin["command"], args=list(plugin.get("args") or []), env=secrets
    )
    # What the server prints goes to ~/.rubai/plugins/<id>.log.
    return stdio_client(params, errlog=errlog)


class PluginManager:
    def __init__(
        self,
        home: Path,
        secrets: SecretStore | None = None,
        target: TargetFactory = default_target,
        environ: dict[str, str] | None = None,
    ) -> None:
        import os

        self.home = home
        self.secrets = secrets or SecretStore(home)
        self._target = target
        self._environ = environ if environ is not None else dict(os.environ)
        self._lock = threading.RLock()
        self._conns: dict[str, Connection] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._plugins = self._load()

    # ------------------------------------------------------------ config
    @property
    def path(self) -> Path:
        return self.home / PLUGINS_FILE

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items = data.get("plugins") if isinstance(data, dict) else None
        return [p for p in items or [] if isinstance(p, dict) and p.get("id")]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"plugins": self._plugins}, indent=2), encoding="utf-8"
        )

    def plugin(self, plugin_id: str) -> dict[str, Any]:
        for p in self._plugins:
            if p["id"] == plugin_id:
                return p
        raise PluginError(f"No plugin named {plugin_id!r}.")

    # ------------------------------------------------------------ the app
    def describe(self) -> dict[str, Any]:
        """Everything the Agent page shows. Never a secret's value."""
        with self._lock:
            plugins = [self._describe(p) for p in self._plugins]
        return {
            "plugins": plugins,
            "presets": PRESETS,
            "secrets_where": self.secrets.where,
            "tool_tokens": _token_estimate(self.tools()),
        }

    def describe_one(self, plugin_id: str) -> dict[str, Any]:
        return self._describe(self.plugin(plugin_id))

    def _describe(self, p: dict[str, Any]) -> dict[str, Any]:
        conn = self._conns.get(p["id"]) or Connection()
        disabled = set(p.get("disabled_tools") or [])
        free = set(p.get("free_tools") or [])
        preset = _preset(p.get("preset"))
        labels = {s["name"]: s for s in (preset or {}).get("secrets", [])}
        return {
            "id": p["id"],
            "name": p.get("name") or p["id"],
            "preset": p.get("preset") or "",
            "glyph": (preset or {}).get("glyph") or (p.get("name") or "?")[:1].upper(),
            "transport": p["transport"],
            "command": _display_command(p),
            "url": p.get("url") or "",
            "enabled": bool(p.get("enabled")),
            "status": conn.status if p.get("enabled") else "off",
            "error": conn.error,
            "secrets": [
                {
                    "name": name,
                    "label": labels.get(name, {}).get("label") or name,
                    "set": self._secret_value(p, name) is not None,
                }
                for name in p.get("secrets") or []
            ],
            "tools": [
                {
                    "name": t.name,
                    "description": t.description,
                    "writes": t.writes,
                    "asks": t.writes and t.name not in free,
                    "enabled": t.name not in disabled,
                    "tokens": len(json.dumps(t.to_openai())) // 4,
                }
                for t in conn.tools
            ],
        }

    def add(
        self, spec: dict[str, Any], secrets: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Add a plugin (from a preset or custom) and start it."""
        plugin = self._validate(spec)
        with self._lock:
            if any(p["id"] == plugin["id"] for p in self._plugins):
                raise PluginError(f"A plugin named {plugin['id']!r} already exists.")
            self._plugins.append(plugin)
            self._save()
        self.set_secrets(plugin["id"], secrets or {}, restart=False)
        if plugin["enabled"]:
            self.connect(plugin["id"])
        return self._describe(plugin)

    def update(self, plugin_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            p = self.plugin(plugin_id)
            names = {t.name for t in (self._conns.get(plugin_id) or Connection()).tools}
            for key in ("disabled_tools", "free_tools"):
                if key in changes:
                    value = changes[key]
                    if not isinstance(value, list):
                        raise PluginError(f"{key} must be a list.")
                    known = names | set(p.get(key) or [])
                    p[key] = sorted({str(v) for v in value if str(v) in known})
            restart = False
            if "enabled" in changes:
                p["enabled"] = bool(changes["enabled"])
                restart = True
            self._save()
        if restart:
            if p["enabled"]:
                self.connect(plugin_id)
            else:
                self.disconnect(plugin_id)
        return self._describe(p)

    def set_secrets(
        self, plugin_id: str, values: dict[str, str], restart: bool = True
    ) -> dict[str, Any]:
        """Save or remove ("" ) secrets of a plugin, then restart it."""
        p = self.plugin(plugin_id)
        allowed = set(p.get("secrets") or [])
        for name, value in values.items():
            if name not in allowed:
                raise PluginError(f"{p['name']} has no secret named {name!r}.")
            if not isinstance(value, str) or len(value) > 8000:
                raise PluginError("A secret must be a short text.")
            self.secrets.set(_secret_key(plugin_id, name), value)
        if restart and values and p.get("enabled"):
            self.connect(plugin_id)
        return self._describe(p)

    def remove(self, plugin_id: str) -> None:
        p = self.plugin(plugin_id)
        self.disconnect(plugin_id)
        for name in p.get("secrets") or []:
            self.secrets.delete(_secret_key(plugin_id, name))
        with self._lock:
            self._plugins = [x for x in self._plugins if x["id"] != plugin_id]
            self._save()

    # ---------------------------------------------------- import from Claude
    def claude_code_servers(self, config: Path | None = None) -> list[dict[str, Any]]:
        """MCP servers you added to Claude Code (`claude mcp add --scope user`)."""
        servers = _read_claude_servers(config)
        taken = {p["id"] for p in self._plugins}
        out = []
        for name, entry in servers.items():
            spec = _from_claude(name, entry)
            if spec is None:
                continue
            out.append(
                {
                    "name": name,
                    "id": spec["id"],
                    "transport": spec["transport"],
                    "command": _display_command(spec),
                    "url": spec.get("url") or "",
                    "secrets": sorted(spec["_values"]),
                    "imported": spec["id"] in taken,
                }
            )
        return out

    def import_claude_code(
        self, names: list[str], config: Path | None = None
    ) -> list[dict[str, Any]]:
        servers = _read_claude_servers(config)
        added = []
        for name in names:
            if name not in servers:
                raise PluginError(f"Claude Code has no MCP server named {name!r}.")
            spec = _from_claude(name, servers[name])
            if spec is None:
                raise PluginError(f"{name!r} can't be imported.")
            values = spec.pop("_values")
            added.append(self.add(spec, values))
        return added

    # ------------------------------------------------------- connections
    def start(self) -> None:
        """Start every enabled plugin, in the background."""
        for p in list(self._plugins):
            if p.get("enabled"):
                self.connect(p["id"])

    def connect(self, plugin_id: str, wait: float = 0) -> None:
        """(Re)start a plugin. wait > 0 waits that long for it to be ready."""
        p = self.plugin(plugin_id)
        self.disconnect(plugin_id)
        loop = self._ensure_loop()
        conn = Connection(status="connecting")
        with self._lock:
            self._conns[plugin_id] = conn
        env = self._secret_env(p)

        def start() -> None:
            conn.queue = asyncio.Queue()
            conn.task = loop.create_task(self._run(p, env, conn))

        loop.call_soon_threadsafe(start)
        if wait:
            conn.ready.wait(wait)

    def disconnect(self, plugin_id: str) -> None:
        with self._lock:
            conn = self._conns.pop(plugin_id, None)
        if conn and self._loop:
            done = threading.Event()

            def stop() -> None:
                if conn.queue is not None:
                    conn.queue.put_nowait(None)
                done.set()

            self._loop.call_soon_threadsafe(stop)
            done.wait(2)

    def close(self) -> None:
        for plugin_id in list(self._conns):
            self.disconnect(plugin_id)

    def status(self, plugin_id: str) -> str:
        conn = self._conns.get(plugin_id)
        return conn.status if conn else "off"

    async def _run(
        self, p: dict[str, Any], env: dict[str, str], conn: Connection
    ) -> None:
        from mcp import Client

        logs = self.home / "plugins" / f"{p['id']}.log"
        logs.parent.mkdir(parents=True, exist_ok=True)
        errlog = open(logs, "w", encoding="utf-8")  # noqa: SIM115 - closed below
        try:
            target = self._target(p, env, errlog)
            async with asyncio.timeout(CONNECT_TIMEOUT):
                client = Client(target, read_timeout_seconds=CALL_TIMEOUT)
                await client.__aenter__()
            try:
                conn.tools = await asyncio.wait_for(
                    _list_tools(client, p), CONNECT_TIMEOUT
                )
                self._apply_starter_tools(p, conn.tools)
                conn.status, conn.error = "ready", ""
                conn.ready.set()
                while (job := await conn.queue.get()) is not None:
                    name, arguments, future = job
                    try:
                        result = await client.call_tool(name, arguments)
                        _resolve(future, _result_text(result))
                    except Exception as e:  # noqa: BLE001 - reported to the model
                        _resolve(future, (f"Error: {e}", True))
            finally:
                await client.__aexit__(None, None, None)
            conn.status = "off"
        except TimeoutError:
            conn.status = "error"
            conn.error = "The server took too long to start." + _log_tail(logs)
        except Exception as e:  # noqa: BLE001 - shown in the app
            conn.status = "error"
            conn.error = _readable(e) + _log_tail(logs)
            log.info("Plugin %s stopped: %s", p["id"], conn.error)
        finally:
            errlog.close()
            conn.ready.set()
            # Fail the calls still waiting.
            while conn.queue is not None and not conn.queue.empty():
                job = conn.queue.get_nowait()
                if job:
                    _resolve(job[2], ("Error: the plugin stopped.", True))

    def _apply_starter_tools(self, p: dict[str, Any], tools: list[PluginTool]) -> None:
        """The first time a preset connects, give the model only its main tools."""
        starter = (_preset(p.get("preset")) or {}).get("starter_tools")
        if not p.get("starter") or not starter or not tools:
            return
        with self._lock:
            p["disabled_tools"] = sorted(t.name for t in tools if t.name not in starter)
            p["starter"] = False
            self._save()

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                loop = asyncio.new_event_loop()
                thread = threading.Thread(
                    target=loop.run_forever, name="rubai-plugins", daemon=True
                )
                thread.start()
                self._loop = loop
            return self._loop

    # ------------------------------------------------------------- tools
    def tools(self) -> list[PluginTool]:
        """Tools of the running plugins that the model may use."""
        out = []
        with self._lock:
            for p in self._plugins:
                conn = self._conns.get(p["id"])
                if not p.get("enabled") or not conn or conn.status != "ready":
                    continue
                disabled = set(p.get("disabled_tools") or [])
                out.extend(t for t in conn.tools if t.name not in disabled)
        return out

    def find(self, qualified: str) -> PluginTool | None:
        return next((t for t in self.tools() if t.qualified == qualified), None)

    def needs_confirmation(self, tool: PluginTool) -> bool:
        free = set(self.plugin(tool.plugin).get("free_tools") or [])
        return tool.writes and tool.name not in free

    def call(self, tool: PluginTool, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Run one tool call (from any thread). Returns (text, is_error)."""
        conn = self._conns.get(tool.plugin)
        if not conn or conn.status != "ready" or not self._loop:
            return f"Error: the {tool.plugin} plugin is not running.", True
        future: asyncio.Future = asyncio.run_coroutine_threadsafe(
            _enqueue(conn, tool.name, arguments), self._loop
        ).result(5)
        try:
            return asyncio.run_coroutine_threadsafe(_wait(future), self._loop).result(
                CALL_TIMEOUT + 5
            )
        except TimeoutError:
            return f"Error: {tool.name} took too long to answer.", True

    # ----------------------------------------------------------- helpers
    def _secret_value(self, p: dict[str, Any], name: str) -> str | None:
        value = self.secrets.get(_secret_key(p["id"], name))
        if value is None:
            preset = _preset(p.get("preset")) or {}
            for s in preset.get("secrets", []):
                if s["name"] == name:
                    for var in s.get("fallback_env") or []:
                        if self._environ.get(var, "").strip():
                            return self._environ[var].strip()
        return value

    def _secret_env(self, p: dict[str, Any]) -> dict[str, str]:
        env = {k: self._environ[k] for k in PASSTHROUGH_ENV if self._environ.get(k)}
        for name in p.get("secrets") or []:
            value = self._secret_value(p, name)
            if value is not None:
                env[name] = value
        return env

    def _validate(self, spec: dict[str, Any]) -> dict[str, Any]:
        preset = _preset(spec.get("preset"))
        if preset and preset["transport"] != "import":
            base = {
                "id": spec.get("id") or preset["id"],
                "name": preset["name"],
                "preset": preset["id"],
                "transport": preset["transport"],
                "command": preset.get("command") or "",
                "args": list(preset.get("args") or []),
                "url": preset.get("url") or "",
                "secrets": [s["name"] for s in preset["secrets"]],
            }
        else:
            transport = spec.get("transport")
            if transport not in ("stdio", "http"):
                raise PluginError("Pick how to reach the server: command or URL.")
            base = {
                "id": spec.get("id") or "",
                "name": str(spec.get("name") or spec.get("id") or "").strip()[:40],
                "preset": "",
                "transport": transport,
                "command": str(spec.get("command") or "").strip(),
                "args": spec.get("args") or [],
                "url": str(spec.get("url") or "").strip(),
                "secrets": spec.get("secrets") or [],
            }
        plugin_id = str(base["id"]).strip().lower()
        if not ID_RE.match(plugin_id):
            raise PluginError(
                "The plugin id must be 1 to 24 lowercase letters, digits or dashes."
            )
        base["id"] = plugin_id
        base["name"] = base["name"] or plugin_id
        if base["transport"] == "stdio":
            command = base["command"]
            if not command or len(command) > 300 or any(c in command for c in "\r\n\0"):
                raise PluginError("Give the command that starts the server.")
            args = base["args"]
            if (
                not isinstance(args, list)
                or len(args) > 40
                or not all(isinstance(a, str) and len(a) <= 500 for a in args)
                or any("\0" in a for a in args)
            ):
                raise PluginError("The arguments must be a short list of texts.")
        else:
            url = base["url"]
            if not re.match(r"^https?://[^\s]+$", url) or len(url) > 500:
                raise PluginError("Give the server's address (http:// or https://).")
            base["secrets"] = ["TOKEN"] if spec.get("token") or base["secrets"] else []
        secrets = base["secrets"]
        if not isinstance(secrets, list) or not all(
            isinstance(s, str) and SECRET_NAME_RE.match(s) for s in secrets
        ):
            raise PluginError("Secret names look like NOTION_TOKEN.")
        base["enabled"] = bool(spec.get("enabled", True))
        base["starter"] = bool(preset)
        base["disabled_tools"] = []
        base["free_tools"] = []
        return base


# ------------------------------------------------------------ coroutines
async def _list_tools(client: Any, p: dict[str, Any]) -> list[PluginTool]:
    tools, cursor = [], None
    for _ in range(20):  # pages
        result = await client.list_tools(cursor=cursor)
        tools.extend(result.tools)
        cursor = result.next_cursor
        if not cursor:
            break
    out, seen = [], set()
    for t in tools:
        qualified = _qualified(p["id"], t.name, seen)
        description = (t.description or t.title or t.name).strip()
        # Boilerplate some servers append (Notion's list of HTTP errors).
        description = re.split(r"\n\s*Error Responses?:", description)[0].strip()
        # "Notion | Search by title" -> "Search by title"
        description = re.sub(r"^[\w .-]{1,30} \| ", "", description) or t.name
        if len(description) > MAX_DESCRIPTION_CHARS:
            description = description[: MAX_DESCRIPTION_CHARS - 3].rstrip() + "..."
        schema = compact_schema(
            t.input_schema if isinstance(t.input_schema, dict) else {}
        )
        out.append(
            PluginTool(
                plugin=p["id"],
                name=t.name,
                qualified=qualified,
                description=description,
                schema=schema or {"type": "object", "properties": {}},
                writes=guess_writes(t.name, t.annotations),
            )
        )
    return out


async def _enqueue(conn: Connection, name: str, arguments: dict[str, Any]):
    future = asyncio.get_running_loop().create_future()
    await conn.queue.put((name, arguments, future))
    return future


async def _wait(future: asyncio.Future) -> tuple[str, bool]:
    return await asyncio.wait_for(future, CALL_TIMEOUT)


def _resolve(future: asyncio.Future, value: tuple[str, bool]) -> None:
    if not future.done():
        future.set_result(value)


# -------------------------------------------------------------- helpers
def guess_writes(name: str, annotations: Any = None) -> bool:
    """True when a tool may change something, so it must wait for a "yes".

    A tool marked read-only by its server is trusted, unless its name says
    it writes. Otherwise the name decides (permissions.is_read_only), with
    one exception: "post" searches (Notion's API-post-search) only read.
    """
    words = set(re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower()))
    writes = words & permissions.WRITE_WORDS
    reads = words & permissions.READ_WORDS
    if writes <= {"post"} and reads & {"search", "query", "list", "get", "retrieve"}:
        return False
    if getattr(annotations, "read_only_hint", None) is True and not writes:
        return False
    return not permissions.is_read_only(name)


def compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Keep only the shared definitions ($defs) this tool really uses.

    Some servers (Notion's) copy every definition of their API into each
    tool: ~700 tokens per tool for nothing, which a small model can't afford.
    """
    for key in ("$defs", "definitions"):
        defs = schema.get(key)
        if not isinstance(defs, dict):
            continue
        rest = {k: v for k, v in schema.items() if k != key}
        used: set[str] = set()
        todo = _refs(rest, key)
        while todo:
            name = todo.pop()
            if name in used or name not in defs:
                continue
            used.add(name)
            todo |= _refs(defs[name], key)
        schema = rest
        if used:
            schema = {key: {k: defs[k] for k in defs if k in used}, **rest}
    return schema


def _refs(node: Any, key: str) -> set[str]:
    """Names of the definitions a part of a schema points to."""
    text = json.dumps(node)
    return set(re.findall(rf'"#/{re.escape(key)}/([^"/]+)"', text))


def _qualified(plugin_id: str, name: str, seen: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]", "_", f"{plugin_id}__{name}")[:64]
    qualified, n = base, 2
    while qualified in seen:
        suffix = f"_{n}"
        qualified, n = base[: 64 - len(suffix)] + suffix, n + 1
    seen.add(qualified)
    return qualified


def _result_text(result: Any) -> tuple[str, bool]:
    parts = []
    for item in getattr(result, "content", None) or []:
        kind = getattr(item, "type", "")
        if kind == "text":
            parts.append(item.text)
        elif kind == "resource" and getattr(item.resource, "text", None):
            parts.append(item.resource.text)
        else:
            parts.append(f"[{kind or 'content'} not shown]")
    if not parts and getattr(result, "structured_content", None):
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    text = "\n".join(parts).strip() or "(no content)"
    if len(text) > MAX_OUTPUT_CHARS:
        text = text[:MAX_OUTPUT_CHARS] + "\n[... cut: ask for something narrower]"
    is_error = bool(getattr(result, "is_error", False))
    return (f"Error: {text}" if is_error else text), is_error


def _token_estimate(tools: list[PluginTool]) -> int:
    """About how many tokens the tool definitions add to each question."""
    return sum(len(json.dumps(t.to_openai())) for t in tools) // 4


def _secret_key(plugin_id: str, name: str) -> str:
    return f"{plugin_id}:{name}"


def _preset(preset_id: Any) -> dict[str, Any] | None:
    return next((p for p in PRESETS if p["id"] == preset_id), None)


def _display_command(p: dict[str, Any]) -> str:
    """The command line, with anything that looks like a secret hidden."""
    if p.get("transport") == "http":
        return p.get("url") or ""
    shown, hide_next = [], False
    for arg in p.get("args") or []:
        if hide_next or _looks_secret(arg):
            shown.append("••••")
        elif "=" in arg and SECRETISH_RE.search(arg.split("=", 1)[0]):
            shown.append(arg.split("=", 1)[0] + "=••••")
        else:
            shown.append(arg)
        hide_next = arg.startswith("-") and bool(SECRETISH_RE.search(arg))
    return " ".join([p.get("command") or "", *shown]).strip()


def _looks_secret(arg: str) -> bool:
    """A long random-looking word: probably a key pasted in the arguments."""
    if len(arg) < 24 or any(c in arg for c in "/\\.@: "):
        return False
    return bool(re.search(r"\d", arg)) and bool(re.search(r"[A-Za-z]", arg))


def _read_claude_servers(config: Path | None) -> dict[str, dict[str, Any]]:
    path = config or Path.home() / ".claude.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return {}
    return {
        str(k): v for k, v in servers.items() if isinstance(v, dict) and k != "rubai"
    }


def _from_claude(name: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    """A Claude Code MCP server entry -> a plugin spec, its secrets apart."""
    plugin_id = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:24] or "server"
    kind = entry.get("type") or ("http" if entry.get("url") else "stdio")
    values: dict[str, str] = {}
    if kind == "stdio":
        if not isinstance(entry.get("command"), str):
            return None
        env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
        # Every variable of the server's environment is kept as a secret: it
        # often holds a key, and the app never needs to show it.
        for key, value in env.items():
            if SECRET_NAME_RE.match(str(key)) and isinstance(value, str):
                values[str(key)] = value
        return {
            "id": plugin_id,
            "name": name,
            "transport": "stdio",
            "command": entry["command"],
            "args": [str(a) for a in entry.get("args") or []],
            "secrets": sorted(values),
            "_values": values,
        }
    if kind in ("http", "sse") and isinstance(entry.get("url"), str):
        headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
        auth = str(headers.get("Authorization") or headers.get("authorization") or "")
        if auth.lower().startswith("bearer "):
            values["TOKEN"] = auth[7:].strip()
        return {
            "id": plugin_id,
            "name": name,
            "transport": "http",
            "url": entry["url"],
            "token": bool(values),
            "secrets": ["TOKEN"] if values else [],
            "_values": values,
        }
    return None


def _readable(e: BaseException) -> str:
    if isinstance(e, BaseExceptionGroup) and e.exceptions:
        return _readable(e.exceptions[0])
    if isinstance(e, FileNotFoundError):
        return (
            "The command was not found. Is the program installed (for npx: "
            "Node.js from https://nodejs.org)?"
        )
    text = str(e) or type(e).__name__
    return text[:300]


def _log_tail(path: Path, lines: int = 3) -> str:
    try:
        tail = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    tail = [line for line in tail if line.strip()][-lines:]
    return (" Server said: " + " / ".join(tail))[:400] if tail else ""


# The app's manager, set by the server (tools.py reads it).
current: PluginManager | None = None
