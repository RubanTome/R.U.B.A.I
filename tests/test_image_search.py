import html
import json

import httpx

from rubai import image_search


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_bing_first():
    meta = {
        "murl": "https://cdn.example/anthropic.svg",
        "t": "Anthropic logo",
        "purl": "https://a.example",
    }
    page = '<a class="iusc" m="' + html.escape(json.dumps(meta)) + '" href="#">x</a>'

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.bing.com"
        assert request.url.params["q"] == "logo Anthropic"
        return httpx.Response(200, text=page)

    found = image_search.search_images(" logo  Anthropic ", client_for(handler))
    assert found == [
        {
            "url": "https://cdn.example/anthropic.svg",
            "title": "Anthropic logo",
            "source": "https://a.example",
        }
    ]


def test_wikipedia_article_picture():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "en.wikipedia.org":
            return httpx.Response(429)
        assert request.url.params["gsrsearch"] == "Anthropic"
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "index": 1,
                            "title": "Anthropic",
                            "original": {"source": "https://upload.example/a.svg"},
                        }
                    }
                }
            },
        )

    found = image_search.search_images("le logo d'Anthropic", client_for(handler))
    assert found[0]["url"] == "https://upload.example/a.svg"
    assert found[0]["source"] == "https://en.wikipedia.org/wiki/Anthropic"


def test_duckduckgo_when_bing_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.bing.com":
            return httpx.Response(200, text="<html>nothing</html>")
        if request.url.path == "/":
            return httpx.Response(200, text="<script>vqd='4-1234567890'</script>")
        assert request.url.path == "/i.js"
        assert request.url.params["vqd"] == "4-1234567890"
        assert request.url.params["q"] == "tesla logo"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"image": "http://insecure.example/a.png", "title": "skip"},
                    {
                        "image": "https://cdn.example/tesla.png",
                        "title": "Tesla",
                        "url": "https://t.example",
                    },
                ]
            },
        )

    found = image_search.search_images("tesla logo", client_for(handler))
    assert found == [
        {
            "url": "https://cdn.example/tesla.png",
            "title": "Tesla",
            "source": "https://t.example",
        }
    ]


def test_wikimedia_when_the_others_fail():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "commons.wikimedia.org":
            return httpx.Response(403)
        assert "RUBAI" in request.headers["user-agent"]
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "2": {
                            "index": 2,
                            "title": "File:Second.svg",
                            "imageinfo": [{"thumburl": "https://up.example/2.png"}],
                        },
                        "1": {
                            "index": 1,
                            "title": "File:Tesla logo.svg",
                            "imageinfo": [{"thumburl": "https://up.example/1.png"}],
                        },
                    }
                }
            },
        )

    found = image_search.search_images("tesla logo", client_for(handler))
    assert [p["url"] for p in found] == [
        "https://up.example/1.png",
        "https://up.example/2.png",
    ]
    assert found[0]["title"] == "Tesla logo"


def test_nothing_found():
    assert image_search.search_images("  ") == []
    found = image_search.search_images("x", client_for(lambda r: httpx.Response(500)))
    assert found == []
