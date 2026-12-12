"""Fake Claude client for testing without an API key or network."""

from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def rubai_home(tmp_path, monkeypatch):
    """Keep R.U.B.A.I's work folder (~/.rubai) out of the user's home in tests."""
    home = tmp_path / "rubai-home"
    monkeypatch.setenv("RUBAI_HOME", str(home))
    return home


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_use_block(name, input=None, id="toolu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=input or {}, id=id)


def response(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason)


class FakeClient:
    """Mimics client.beta.messages.create by returning scripted responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        # Copy the history: the list is mutated after the call.
        kwargs = {**kwargs, "messages": list(kwargs["messages"])}
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def fake_client():
    def make(*responses):
        return FakeClient(responses)

    return make
