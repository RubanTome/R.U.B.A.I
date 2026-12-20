"""Find a picture on the web, for the Vision page.

"Find me the Tesla logo" while your hands make a circle: the AI calls
app_show_image, this module finds a few pictures, and the page shows the
first one that loads inside the circle.

No API key: DuckDuckGo's image search first (the same request its web page
makes), then Wikimedia Commons (an open API) when DuckDuckGo says no. Only
the picture addresses are returned: the browser loads the picture itself,
nothing is downloaded by the server.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

TIMEOUT = 8.0
MAX_RESULTS = 6
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
# Wikimedia asks API clients to say who they are.
WIKIMEDIA_UA = "RUBAI/0.4 (https://github.com/RubanTome/R.U.B.A.I) httpx"
VQD = re.compile(r"""vqd=["']?([\d-]+)""")


def _picture(url: str, title: str = "", source: str = "") -> dict[str, str]:
    return {"url": url, "title": title.strip()[:120], "source": source}


def _usable(url: Any) -> bool:
    return isinstance(url, str) and url.startswith("https://")


def duckduckgo(query: str, client: httpx.Client) -> list[dict[str, str]]:
    """DuckDuckGo images: a token from the search page, then the results."""
    headers = {"User-Agent": BROWSER_UA, "Referer": "https://duckduckgo.com/"}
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
        headers=headers,
    )
    res.raise_for_status()
    found = []
    for item in res.json().get("results") or []:
        if _usable(item.get("image")):
            found.append(
                _picture(item["image"], item.get("title") or "", item.get("url") or "")
            )
        if len(found) >= MAX_RESULTS:
            break
    return found


def wikimedia(query: str, client: httpx.Client) -> list[dict[str, str]]:
    """Wikimedia Commons: free pictures, logos included."""
    res = client.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap|drawing {query}",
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
            found.append(_picture(url, title, info.get("descriptionurl") or ""))
    return found


SEARCHES = (duckduckgo, wikimedia)


def search_images(
    query: str, client: httpx.Client | None = None
) -> list[dict[str, str]]:
    """A few pictures for the query, best first; [] when nothing is found."""
    query = query.strip()
    if not query:
        return []
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT, follow_redirects=True)
    try:
        for search in SEARCHES:
            try:
                found = search(query, client)
            except (httpx.HTTPError, ValueError):
                continue
            if found:
                return found
        return []
    finally:
        if own:
            client.close()
