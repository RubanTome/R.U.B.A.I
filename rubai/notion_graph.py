"""The Brain: a map of every Notion page R.U.B.A.I can see, for the 3D view.

Reads the workspace straight from the Notion API with an internal
integration token (RUBAI_NOTION_TOKEN), so it costs no Claude tokens.
Pages are linked when one is inside another, when one mentions or links to
another, and through database relations.

A sync is slow (Notion allows about 3 requests per second), so the result is
kept in a local cache (~/.rubai/notion_brain.json). The next sync only
re-reads the pages edited since the last one.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger(__name__)

NOTION_API = "https://api.notion.com/v1"
# 2026-03-11 still returns every page property in search results (relations
# included); 2026-12-01 only returns the title.
NOTION_VERSION = "2026-03-11"
CACHE_VERSION = 1

# Notion's documented average limit is 3 requests per second.
MIN_INTERVAL = 0.34
# Block requests per page at most: enough for the text and mentions of a
# normal note, without spending minutes on a huge one.
MAX_BLOCK_REQUESTS = 6
EXCERPT_CHARS = 420
# The view shows at most this many lobes; smaller groups are merged into "Other".
MAX_LOBES = 8

TEXT_BLOCKS = {
    "paragraph",
    "heading_1",
    "heading_2",
    "heading_3",
    "bulleted_list_item",
    "numbered_list_item",
    "to_do",
    "toggle",
    "quote",
    "callout",
}
# Blocks whose children are another page's content, not this page's.
FOREIGN_CHILDREN = {"child_page", "child_database", "synced_block", "link_to_page"}
NOTION_LINK = re.compile(
    r"notion\.(?:so|site)/(?:[^?#\s]*?)([0-9a-f]{32}|[0-9a-f-]{36})", re.IGNORECASE
)


class NotionError(Exception):
    """A Notion request failed, with a message that can be shown as is."""


def plain_id(value: str | None) -> str:
    """Notion ids come with and without dashes: keep 32 lowercase hex digits."""
    return (value or "").replace("-", "").lower()


class NotionClient:
    def __init__(
        self,
        token: str,
        http: httpx.Client | None = None,
        min_interval: float = MIN_INTERVAL,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.http = http or httpx.Client(base_url=NOTION_API, timeout=30)
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
        }
        self.min_interval = min_interval
        self.sleep = sleep
        self.last_call = 0.0
        self.calls = 0

    def request(
        self, method: str, path: str, *, json: dict | None = None, params=None
    ) -> dict[str, Any]:
        for attempt in range(6):
            wait = self.min_interval - (time.monotonic() - self.last_call)
            if wait > 0:
                self.sleep(wait)
            self.last_call = time.monotonic()
            self.calls += 1
            try:
                res = self.http.request(
                    method, path, json=json, params=params, headers=self.headers
                )
            except httpx.HTTPError as e:
                raise NotionError(f"Notion could not be reached ({e}).") from e
            if res.status_code == 429 or res.status_code >= 500:
                retry = res.headers.get("Retry-After")
                self.sleep(float(retry) if retry else 1.5 * (attempt + 1))
                continue
            if res.status_code == 401:
                raise NotionError(
                    "Notion refused the token. Copy the API token of your "
                    "connection (Configuration tab) into RUBAI_NOTION_TOKEN in "
                    ".env, then restart R.U.B.A.I."
                )
            if res.status_code == 403:
                raise NotionError(
                    "Notion says the connection may not read content. In its "
                    "Configuration tab, turn on Read content, then sync again."
                )
            if res.status_code >= 400:
                try:
                    detail = res.json().get("message", "")
                except ValueError:
                    detail = res.text[:200]
                raise NotionError(f"Notion answered {res.status_code}: {detail}")
            return res.json()
        raise NotionError("Notion is busy (too many requests). Try again later.")

    def me(self) -> dict[str, str]:
        """The connection's name and workspace, to show who is reading."""
        data = self.request("GET", "/users/me")
        bot = data.get("bot") or {}
        return {
            "connection": data.get("name") or "",
            "workspace": bot.get("workspace_name") or "",
        }

    def search_all(self) -> Iterator[dict[str, Any]]:
        """Every page and database shared with the integration."""
        body: dict[str, Any] = {"page_size": 100}
        while True:
            data = self.request("POST", "/search", json=body)
            yield from data.get("results", [])
            if not data.get("has_more") or not data.get("next_cursor"):
                return
            body["start_cursor"] = data["next_cursor"]

    def block_children(self, block_id: str, budget: list[int]) -> list[dict]:
        """The blocks inside a page (or block), within a request budget."""
        blocks: list[dict] = []
        params: dict[str, Any] = {"page_size": 100}
        while budget[0] > 0:
            budget[0] -= 1
            data = self.request("GET", f"/blocks/{block_id}/children", params=params)
            blocks.extend(data.get("results", []))
            if not data.get("has_more") or not data.get("next_cursor"):
                break
            params["start_cursor"] = data["next_cursor"]
        return blocks


# ------------------------------------------------------------------ reading


def item_title(obj: dict[str, Any]) -> str:
    rich = obj.get("title")
    if not isinstance(rich, list):
        rich = next(
            (
                p.get("title", [])
                for p in (obj.get("properties") or {}).values()
                if isinstance(p, dict) and p.get("type") == "title"
            ),
            [],
        )
    title = "".join(part.get("plain_text", "") for part in rich).strip()
    return title or "Untitled"


def item_icon(obj: dict[str, Any]) -> str | None:
    icon = obj.get("icon") or {}
    return icon.get("emoji") if icon.get("type") == "emoji" else None


def item_parent(obj: dict[str, Any]) -> str | None:
    """The page or database this item sits in (None at the top of the workspace)."""
    if obj.get("object") == "data_source":
        # A data source sits in a database, which sits in a page.
        outer = obj.get("database_parent") or {}
        return plain_id(outer.get("page_id")) or None
    parent = obj.get("parent") or {}
    kind = parent.get("type")
    if kind in ("page_id", "data_source_id", "database_id"):
        return plain_id(parent.get(kind)) or None
    return None


def relation_ids(obj: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for prop in (obj.get("properties") or {}).values():
        if isinstance(prop, dict) and prop.get("type") == "relation":
            for rel in prop.get("relation") or []:
                if rel.get("id"):
                    found.add(plain_id(rel["id"]))
    return found


def rich_text_links(rich: list[dict[str, Any]]) -> set[str]:
    found: set[str] = set()
    for part in rich:
        mention = part.get("mention") or {}
        for kind in ("page", "database", "data_source"):
            target = (mention.get(kind) or {}).get("id")
            if target:
                found.add(plain_id(target))
        href = part.get("href") or ((part.get("text") or {}).get("link") or {}).get(
            "url"
        )
        if href:
            match = NOTION_LINK.search(href)
            if match:
                found.add(plain_id(match.group(1)))
    return found


def read_blocks(blocks: list[dict[str, Any]]) -> tuple[set[str], list[str]]:
    """The pages these blocks point to, and their text lines."""
    links: set[str] = set()
    lines: list[str] = []
    for block in blocks:
        kind = block.get("type", "")
        body = block.get(kind) or {}
        if kind == "link_to_page":
            target = body.get(body.get("type", ""))
            if target:
                links.add(plain_id(target))
            continue
        rich = body.get("rich_text") or []
        links |= rich_text_links(rich)
        links |= rich_text_links(body.get("caption") or [])
        if kind in TEXT_BLOCKS:
            text = "".join(part.get("plain_text", "") for part in rich).strip()
            if text:
                lines.append(text)
    return links, lines


def read_page(client: NotionClient, page_id: str) -> dict[str, Any]:
    """Mentions and a short excerpt of a page, from its blocks."""
    budget = [MAX_BLOCK_REQUESTS]
    blocks = client.block_children(page_id, budget)
    links, lines = read_blocks(blocks)
    # One level deeper for toggles, columns and the like: mentions often hide there.
    for block in blocks:
        if budget[0] <= 0:
            break
        if block.get("has_children") and block.get("type") not in FOREIGN_CHILDREN:
            more_links, more_lines = read_blocks(
                client.block_children(block["id"], budget)
            )
            links |= more_links
            lines.extend(more_lines)
    excerpt = ""
    for line in lines:
        if len(excerpt) >= EXCERPT_CHARS:
            break
        excerpt = f"{excerpt}\n{line}" if excerpt else line
    if len(excerpt) > EXCERPT_CHARS:
        excerpt = excerpt[: EXCERPT_CHARS - 1].rstrip() + "…"
    return {"links": sorted(links), "excerpt": excerpt}


# ------------------------------------------------------------------ graph


def summarize(obj: dict[str, Any]) -> dict[str, Any]:
    """The part of a Notion page or database the Brain keeps."""
    kind = "database" if obj.get("object") in ("database", "data_source") else "page"
    return {
        "id": plain_id(obj.get("id")),
        "title": item_title(obj),
        "icon": item_icon(obj),
        "url": obj.get("url") or "",
        "kind": kind,
        "parent": item_parent(obj),
        "edited": obj.get("last_edited_time") or "",
        "relations": sorted(relation_ids(obj)),
        "aliases": [plain_id((obj.get("parent") or {}).get("database_id"))]
        if obj.get("object") == "data_source"
        else [],
    }


def build_graph(
    items: dict[str, dict[str, Any]], details: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Nodes, links and lobes (top-level groups) for the 3D view."""
    alias = {a: i for i, item in items.items() for a in item.get("aliases", []) if a}

    def resolve(target: str | None) -> str | None:
        if not target:
            return None
        target = alias.get(target, target)
        return target if target in items else None

    parents = {i: resolve(item["parent"]) for i, item in items.items()}

    def root_and_depth(node: str) -> tuple[str, int]:
        seen = {node}
        depth = 0
        while parents.get(node) and parents[node] not in seen:
            node = parents[node]
            seen.add(node)
            depth += 1
        return node, depth

    roots = {i: root_and_depth(i) for i in items}
    sizes = Counter(root for root, _ in roots.values())
    floor = max(3, round(len(items) * 0.02))
    big = [r for r, n in sizes.most_common() if n >= floor]
    # Every group fits: one lobe each. Otherwise the biggest ones plus "Other".
    fits = len(big) == len(sizes) and len(big) <= MAX_LOBES
    keep = big if fits else big[: MAX_LOBES - 1]
    lobes = [
        {
            "id": r,
            "title": items[r]["title"],
            "icon": items[r]["icon"],
            "count": sizes[r],
        }
        for r in keep
    ]
    other = len(items) - sum(lobe["count"] for lobe in lobes)
    if other:
        lobes.append(
            {"id": "other", "title": "Loose notes", "icon": None, "count": other}
        )
    kept = set(keep)

    links: dict[tuple[str, str], str] = {}

    def add(a: str, b: str | None, kind: str) -> None:
        if not b or a == b:
            return
        key = (a, b) if a < b else (b, a)
        # A page inside another is the strongest tie: keep that label.
        if key not in links or kind == "child":
            links[key] = kind

    for i, item in items.items():
        add(i, parents[i], "child")
        for target in details.get(i, {}).get("links", []):
            add(i, resolve(target), "mention")
        for target in item.get("relations", []):
            add(i, resolve(target), "relation")

    degree: Counter[str] = Counter()
    for a, b in links:
        degree[a] += 1
        degree[b] += 1

    nodes = []
    for i, item in items.items():
        root, depth = roots[i]
        nodes.append(
            {
                "id": i,
                "title": item["title"],
                "icon": item["icon"],
                "url": item["url"],
                "kind": item["kind"],
                "parent": parents[i],
                "lobe": root if root in kept else "other",
                "depth": depth,
                "degree": degree[i],
                "edited": item["edited"],
                "excerpt": details.get(i, {}).get("excerpt", ""),
            }
        )
    nodes.sort(key=lambda n: (n["lobe"], n["depth"], n["title"].lower()))
    return {
        "nodes": nodes,
        "links": [{"source": a, "target": b, "kind": k} for (a, b), k in links.items()],
        "lobes": lobes,
    }


# ------------------------------------------------------------------ sync


class BrainSync:
    """Keeps the Notion graph cached on disk and refreshes it in the background."""

    def __init__(
        self,
        token: str | None,
        cache_path: Path,
        client_factory: Callable[[str], NotionClient] = NotionClient,
    ) -> None:
        self.token = (token or "").strip()
        self.cache_path = cache_path
        self.client_factory = client_factory
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.cache = self._load()
        self.state: dict[str, Any] = {
            "state": "idle",
            "done": 0,
            "total": 0,
            "message": "",
            "connection": "",
            "workspace": "",
        }

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if data.get("version") == CACHE_VERSION:
                return data
        except (OSError, ValueError):
            pass
        return {"version": CACHE_VERSION, "items": {}, "details": {}, "graph": None}

    def _save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.cache_path)

    def status(self) -> dict[str, Any]:
        with self.lock:
            return {
                **self.state,
                "configured": self.configured,
                "synced_at": self.cache.get("synced_at"),
            }

    def graph(self) -> dict[str, Any] | None:
        return self.cache.get("graph")

    def refresh(self, wait: bool = False) -> dict[str, Any]:
        """Start a sync (unless one is running) and return the status."""
        if not self.configured:
            raise NotionError("Add RUBAI_NOTION_TOKEN to .env to show your notes.")
        with self.lock:
            running = self.thread is not None and self.thread.is_alive()
            if not running:
                self.state.update(
                    state="syncing", done=0, total=0, message="Listing your pages"
                )
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
        if wait and self.thread:
            self.thread.join()
        return self.status()

    def _progress(self, **changes: Any) -> None:
        with self.lock:
            self.state.update(changes)

    def _run(self) -> None:
        try:
            self._sync()
        except NotionError as e:
            self._progress(state="error", message=str(e))
        except Exception as e:  # shown to the user, then logged
            log.exception("Notion sync failed")
            self._progress(state="error", message=f"The sync stopped: {e}")

    def _sync(self) -> None:
        client = self.client_factory(self.token)
        # Checks the token first, so a wrong one gets a clear message.
        who = client.me()
        self._progress(**who)
        items: dict[str, dict[str, Any]] = {}
        trashed = 0
        for obj in client.search_all():
            if obj.get("in_trash") or obj.get("archived"):
                trashed += 1
                continue
            if obj.get("object") not in ("page", "database", "data_source"):
                continue
            item = summarize(obj)
            if item["id"]:
                items[item["id"]] = item
            self._progress(total=len(items))

        if not items:
            name = who["connection"] or "R.U.B.A.I"
            where = f" in {who['workspace']}" if who["workspace"] else ""
            self._progress(
                state="empty",
                done=0,
                total=0,
                message=(
                    f"Notion accepted the token, but the connection {name}{where} "
                    "cannot read any page yet"
                    + (f" ({trashed} found, all in the trash)" if trashed else "")
                    + f". In Notion, open a top-level page, click ••• then "
                    f"Connections and add {name} (or use the Content access tab "
                    "of the connection), then sync again."
                ),
            )
            return

        old_items = self.cache.get("items", {})
        old_details = self.cache.get("details", {})
        details: dict[str, dict[str, Any]] = {}
        stale = []
        for i, item in items.items():
            known = old_items.get(i)
            if known and known.get("edited") == item["edited"] and i in old_details:
                details[i] = old_details[i]
            elif item["kind"] == "page":
                stale.append(i)
        self._progress(
            done=len(items) - len(stale),
            message=f"Reading {len(stale)} changed pages" if stale else "Linking",
        )
        for count, i in enumerate(stale, 1):
            try:
                details[i] = read_page(client, i)
            except NotionError as e:
                log.warning("Skipped Notion page %s: %s", i, e)
                details[i] = {"links": [], "excerpt": ""}
            self._progress(done=len(items) - len(stale) + count)
            if count % 25 == 0:
                # Save along the way: a long first sync can resume where it stopped.
                self.cache.update(
                    items={**old_items, **items}, details={**old_details, **details}
                )
                self._save()

        graph = build_graph(items, details)
        synced_at = datetime.now(UTC).isoformat(timespec="seconds")
        self.cache = {
            "version": CACHE_VERSION,
            "synced_at": synced_at,
            "items": items,
            "details": details,
            "graph": {**graph, "synced_at": synced_at},
        }
        self._save()
        self._progress(
            state="idle",
            done=len(items),
            total=len(items),
            message=f"{len(items)} pages, {len(graph['links'])} links",
        )
