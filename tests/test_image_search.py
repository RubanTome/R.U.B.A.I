import httpx

from rubai import image_search


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_duckduckgo_first():
    def handler(request: httpx.Request) -> httpx.Response:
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


def test_wikimedia_when_duckduckgo_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "duckduckgo.com":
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
