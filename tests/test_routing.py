import pytest

from rubai.routing import needed_connectors, normalize


def test_normalize():
    assert normalize("  Qu’ai-je   à 8h30 ? ") == "qu'ai-je a 8h30 ?"


@pytest.mark.parametrize(
    ("question", "connectors"),
    [
        ("Qu'est-ce que j'ai à 8h30 lundi dans mon Notion Calendar ?", {"Notion"}),
        ("J'ai cours demain ?", {"Notion"}),
        ("Quel est mon prochain rendez-vous ?", {"Notion"}),
        ("Ajoute une tâche à mon projet", {"Notion"}),
        ("Est-ce que j'ai reçu des mails de Paul ?", {"Gmail"}),
        ("Lis mes derniers e-mails", {"Gmail"}),
        ("Cherche dans mon carnet OneNote", {"onenote"}),
        ("Envoie un mail pour décaler la réunion de lundi", {"Notion", "Gmail"}),
        ("Bonjour, qui es-tu ?", set()),
        ("Raconte-moi une blague", set()),
        ("Combien font 12 fois 7 ?", set()),
    ],
)
def test_needed_connectors(question, connectors):
    assert needed_connectors(question) == connectors


def test_words_match_at_the_start_of_a_word_only():
    # "cours" (a class) is not found inside "secours".
    assert needed_connectors("Appelle les secours") == set()
