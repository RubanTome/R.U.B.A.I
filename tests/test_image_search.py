import html
import json

import httpx

from rubai import image_search


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def bing_page(*metas):
    return "".join(
        f'<a class="iusc" m="{html.escape(json.dumps(m))}" href="#">x</a>'
        for m in metas
    )


BING = [
    {
        "murl": f"https://cdn.example/{i}.png",
        "t": f"Pic {i}",
        "purl": "https://a.example",
    }
    for i in range(5)
]


def test_bing_first_and_enough_pictures():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.bing.com"
        assert request.url.params["q"] == "red car"
        assert "qft" not in request.url.params
        return httpx.Response(200, text=bing_page(*BING))

    found = image_search.search_images(" red  car ", client_for(handler))
    assert [p["url"] for p in found] == [m["murl"] for m in BING]
    assert found[0] == {
        "url": "https://cdn.example/0.png",
        "title": "Pic 0",
        "source": "https://a.example",
    }


def test_a_logo_comes_from_the_wikipedia_infobox_first():
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        if request.url.host == "en.wikipedia.org":
            assert request.url.params["gsrsearch"] == "Anthropic"
            content = "{{Infobox company\n| name = Anthropic\n| logo = [[File:Anthropic logo.svg|200px]]\n| image = Offices.jpg\n}}"
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": [
                            {
                                "index": 1,
                                "title": "Anthropic",
                                "revisions": [
                                    {"slots": {"main": {"content": content}}}
                                ],
                            }
                        ]
                    }
                },
            )
        # Then transparent pictures only from Bing, for alternatives.
        assert request.url.params["qft"] == "+filterui:photo-transparent"
        return httpx.Response(200, text=bing_page(*BING))

    found = image_search.search_images("le logo d'Anthropic", client_for(handler))
    assert asked == ["en.wikipedia.org", "www.bing.com"]
    assert (
        found[0]["url"]
        == "https://en.wikipedia.org/wiki/Special:FilePath/Anthropic_logo.svg?width=600"
    )
    assert found[0]["title"] == "Anthropic logo"
    assert len(found) == 6


def test_wikipedia_article_picture():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "en.wikipedia.org":
            return httpx.Response(429)
        assert request.url.params["gsrsearch"] == "Eiffel Tower"
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "index": 1,
                            "title": "Eiffel Tower",
                            "original": {"source": "https://upload.example/e.jpg"},
                        }
                    }
                }
            },
        )

    found = image_search.search_images(
        "une photo de la Eiffel Tower", client_for(handler)
    )
    assert found[0]["url"] == "https://upload.example/e.jpg"
    assert found[0]["source"] == "https://en.wikipedia.org/wiki/Eiffel_Tower"


def test_duckduckgo_when_bing_finds_nothing():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.bing.com":
            return httpx.Response(200, text="<html>nothing</html>")
        if request.url.host != "duckduckgo.com":
            return httpx.Response(500)
        if request.url.path == "/":
            return httpx.Response(200, text="<script>vqd='4-1234567890'</script>")
        assert request.url.path == "/i.js"
        assert request.url.params["vqd"] == "4-1234567890"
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

    found = image_search.search_images("tesla car", client_for(handler))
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
