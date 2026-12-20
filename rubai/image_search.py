"""Find a picture on the web, for the Vision page.

"Find me the Tesla logo" while your hands make a circle: the AI calls
app_show_image, this module finds a few pictures, and the page shows the
first one that loads inside the circle.

No API key. Several free sources, tried in turn until one answers:
Bing images and DuckDuckGo images (the requests their own pages make), then
Wikipedia (the main picture of the best article: a company's article shows
its logo) and Wikimedia Commons. A source that fails is written to the log
and skipped. Only picture addresses are returned: the browser loads the
picture itself, nothing is downloaded by the server.

Try it in a browser: http://localhost:8000/api/image-search?q=anthropic+logo
"""

from __future__ import annotations

import html
import json
import logging
import re
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)

TIMEOUT = 5.0
MAX_RESULTS = 6
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BROWSER = {
    "User-Agent": BROWSER_UA,
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}
# Wikimedia asks API clients to say who they are.
WIKIMEDIA_UA = "RUBAI/0.5 (https://github.com/RubanTome/R.U.B.A.I) httpx"
VQD = re.compile(r"""vqd=["']?([\d-]+)""")
BING_META = re.compile(r'\bm="(\{[^"]*\})"')
# Words that only blur an article search ("logo d'Anthropic" -> "Anthropic").
NOISE = re.compile(
    r"\b(logo|logos|image|images|photo|photos|picture|icon|icone|icône"
    r"|de|du|des|le|la|les|un|une|the|of|a)\b|\b[dl]'",
    re.IGNORECASE,
)


def _picture(url: str, title: str = "", source: str = "") -> dict[str, str]:
    return {"url": url, "title": (title or "").strip()[:120], "source": source or ""}


def _usable(url: Any) -> bool:
    return isinstance(url, str) and url.startswith("https://") and len(url) < 2000


def bing(query: str, client: httpx.Client) -> list[dict[str, str]]:
    """Bing images: each result carries a small JSON with the picture URL."""
    res = client.get(
        "https://www.bing.com/images/async",
        params={"q": query, "first": "0", "count": "20", "mmasync": "1"},
        headers=BROWSER,
    )
    res.raise_for_status()
    found = []
    for raw in BING_META.findall(res.text):
        try:
            meta = json.loads(html.unescape(raw))
        except ValueError:
            continue
        if _usable(meta.get("murl")):
            found.append(
                _picture(meta["murl"], meta.get("t", ""), meta.get("purl", ""))
            )
        if len(found) >= MAX_RESULTS:
            break
    return found


def duckduckgo(query: str, client: httpx.Client) -> list[dict[str, str]]:
    """DuckDuckGo images: a token from the search page, then the results."""
    headers = {**BROWSER, "Referer": "https://duckduckgo.com/"}
    page = client.get(
        "https://duckduckgo.com/",
        params={"q": query, "iax": "images", "ia": "images"},
        headers=headers,
    )
    page.raise_for_status()
    match = VQD.search(page.text)
    if not match:
        return []
    res = client.get(
        "https://duckduckgo.com/i.js",
        params={
            "q": query,
            "o": "json",
            "vqd": match.group(1),
            "l": "fr-fr",
            "p": "1",
            "f": ",,,,,",
        },
        headers={**headers, "Accept": "application/json"},
    )
    res.raise_for_status()
    found = []
    for item in res.json().get("results") or []:
        if _usable(item.get("image")):
            found.append(
                _picture(item["image"], item.get("title", ""), item.get("url", ""))
            )
        if len(found) >= MAX_RESULTS:
            break
    return found


def wikipedia(query: str, client: httpx.Client) -> list[dict[str, str]]:
    """The main picture of the best Wikipedia articles (a logo for a brand)."""
    words = " ".join(NOISE.sub(" ", query).split()) or query
    res = client.get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": words,
            "gsrlimit": "4",
            "prop": "pageimages",
            "piprop": "original",
            "pilicense": "any",
        },
        headers={"User-Agent": WIKIMEDIA_UA},
    )
    res.raise_for_status()
    pages = (res.json().get("query") or {}).get("pages") or {}
    found = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        url = (page.get("original") or {}).get("source")
        if _usable(url):
            title = page.get("title", "")
            link = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
            found.append(_picture(url, title, link))
    return found


def wikimedia(query: str, client: httpx.Client) -> list[dict[str, str]]:
    """Wikimedia Commons: free pictures, logos included."""
    res = client.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query,
            "gsrnamespace": "6",
            "gsrlimit": str(MAX_RESULTS),
            "prop": "imageinfo",
            "iiprop": "url",
            "iiurlwidth": "800",
        },
        headers={"User-Agent": WIKIMEDIA_UA},
    )
    res.raise_for_status()
    pages = (res.json().get("query") or {}).get("pages") or {}
    found = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if _usable(url):
            title = re.sub(r"^File:|\.\w+$", "", page.get("title") or "")
            found.append(_picture(url, title, info.get("descriptionurl", "")))
    return found


SEARCHES: tuple[Callable[[str, httpx.Client], list[dict[str, str]]], ...] = (
    bing,
    duckduckgo,
    wikipedia,
    wikimedia,
)


def search_images(
    query: str, client: httpx.Client | None = None
) -> list[dict[str, str]]:
    """A few pictures for the query, best first; [] when nothing is found."""
    query = " ".join(query.split())
    if not query:
        return []
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT, follow_redirects=True)
    try:
        for search in SEARCHES:
            name = search.__name__
            try:
                found = search(query, client)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                log.warning("Picture search: %s failed for %r: %s", name, query, e)
                continue
            if found:
                log.info("Picture search: %s found %d for %r", name, len(found), query)
                return found
            log.info("Picture search: %s found nothing for %r", name, query)
        return []
    finally:
        if own:
            client.close()
