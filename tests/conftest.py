"""Faux client Claude pour tester sans clé API ni réseau."""

from types import SimpleNamespace

import pytest


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_use_block(name, input=None, id="toolu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=input or {}, id=id)


def response(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason)


class FakeClient:
    """Imite client.beta.messages.create en renvoyant des réponses prévues."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        # On copie l'historique : la liste est modifiée après l'appel.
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
