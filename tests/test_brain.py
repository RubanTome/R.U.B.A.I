import anthropic
import httpx
import pytest

from rubai.brain import Brain, BrainError
from tests.conftest import response, text_block, tool_use_block


def test_reponse_simple(fake_client):
    client = fake_client(response([text_block("Salut Ruben !")]))
    brain = Brain(client=client)

    assert brain.ask("Bonjour") == "Salut Ruben !"
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["messages"] == [{"role": "user", "content": "Bonjour"}]
    assert call["fallbacks"] == "default"
    assert "date_et_heure" in [t["name"] for t in call["tools"]]


def test_historique_conserve(fake_client):
    client = fake_client(response([text_block("Un")]), response([text_block("Deux")]))
    brain = Brain(client=client)
    brain.ask("premier")
    brain.ask("second")

    roles = [m["role"] for m in client.calls[1]["messages"]]
    assert roles == ["user", "assistant", "user"]


def test_utilise_une_competence(fake_client):
    client = fake_client(
        response([tool_use_block("date_et_heure")], stop_reason="tool_use"),
        response([text_block("Il est midi.")]),
    )
    brain = Brain(client=client)

    assert brain.ask("Quelle heure est-il ?") == "Il est midi."
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "toolu_1"
    assert "il est" in tool_result["content"]


def test_competence_inconnue_renvoie_une_erreur_a_claude(fake_client):
    client = fake_client(
        response([tool_use_block("n_existe_pas")], stop_reason="tool_use"),
        response([text_block("Oups.")]),
    )
    Brain(client=client).ask("test")
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["is_error"] is True


def test_texte_vide_refuse(fake_client):
    with pytest.raises(BrainError):
        Brain(client=fake_client()).ask("   ")


def test_refus(fake_client):
    brain = Brain(client=fake_client(response([], stop_reason="refusal")))
    with pytest.raises(BrainError):
        brain.ask("demande refusée")
    assert brain.history == []


def test_erreur_api_annule_le_message(fake_client):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.AuthenticationError(
        "bad key", response=httpx.Response(401, request=req), body=None
    )
    brain = Brain(client=fake_client(err))
    with pytest.raises(BrainError, match="Clé API"):
        brain.ask("Bonjour")
    assert brain.history == []


def test_reset(fake_client):
    brain = Brain(client=fake_client(response([text_block("ok")])))
    brain.ask("Bonjour")
    brain.reset()
    assert brain.history == []
