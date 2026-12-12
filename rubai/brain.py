"""Le « cerveau » de R.U.B.A.I : la conversation avec Claude.

Il garde l'historique de la conversation, envoie chaque message à Claude et
exécute les compétences (outils) que Claude demande, jusqu'à obtenir une
réponse finale en texte.
"""

from __future__ import annotations

import threading
from typing import Any

import anthropic

from . import skills
from .config import settings

SYSTEM_PROMPT = """Tu es R.U.B.A.I, l'assistant personnel de Ruben, inspiré de J.A.R.V.I.S.
Tu parles français, avec un ton chaleureux, vif et un brin d'humour.

Tes réponses sont lues à voix haute par une synthèse vocale :
- réponds en phrases courtes et naturelles, à l'oral (2 à 4 phrases en général) ;
- pas de Markdown, pas de listes à puces, pas d'émojis, pas de tableaux ;
- écris les nombres et les symboles comme on les dit à l'oral quand c'est plus clair.

La demande vient d'une transcription vocale : elle peut contenir des fautes de
reconnaissance. Devine l'intention la plus probable, et pose une question courte
si c'est vraiment ambigu. Utilise tes outils quand ils sont utiles."""

# Nombre maximum d'allers-retours outil -> Claude pour une seule question.
MAX_TOOL_ROUNDS = 5


class BrainError(Exception):
    """Erreur lisible à afficher à l'utilisateur."""


class Brain:
    def __init__(self, client: Any | None = None, model: str | None = None):
        self._client = client
        self.model = model or settings.model
        self.history: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    @property
    def client(self) -> Any:
        # Créé à la première utilisation : l'appli démarre même sans clé API.
        if self._client is None:
            self._client = anthropic.Anthropic()
        return self._client

    def reset(self) -> None:
        with self._lock:
            self.history.clear()

    def ask(self, text: str) -> str:
        """Envoie le texte de l'utilisateur à Claude et renvoie sa réponse."""
        text = text.strip()
        if not text:
            raise BrainError("Je n'ai rien entendu.")

        with self._lock:
            checkpoint = len(self.history)
            self.history.append({"role": "user", "content": text})
            try:
                return self._run()
            except BrainError:
                del self.history[checkpoint:]
                raise
            except anthropic.AuthenticationError as e:
                del self.history[checkpoint:]
                raise BrainError(
                    "Clé API refusée. Vérifie ANTHROPIC_API_KEY dans ton fichier .env."
                ) from e
            except anthropic.RateLimitError as e:
                del self.history[checkpoint:]
                raise BrainError(
                    "Trop de requêtes, réessaie dans quelques secondes."
                ) from e
            except anthropic.APIConnectionError as e:
                del self.history[checkpoint:]
                raise BrainError(
                    "Impossible de joindre Claude. Vérifie ta connexion."
                ) from e
            except anthropic.APIStatusError as e:
                del self.history[checkpoint:]
                raise BrainError(f"Erreur de l'API Claude ({e.status_code}).") from e
            except anthropic.AnthropicError as e:
                # Par exemple : aucune clé API configurée.
                del self.history[checkpoint:]
                raise BrainError(
                    "Claude n'est pas configuré. Ajoute ta clé dans le fichier .env "
                    "(ANTHROPIC_API_KEY=...)."
                ) from e

    def _run(self) -> str:
        tools = skills.tool_definitions()
        for _ in range(MAX_TOOL_ROUNDS):
            request: dict[str, Any] = {
                "model": self.model,
                "max_tokens": 16000,
                "system": SYSTEM_PROMPT,
                "messages": self.history,
                # Effort bas : réponses rapides, idéal pour une conversation orale.
                "output_config": {"effort": "low"},
                # Si un filtre de sécurité refuse la demande, l'API réessaie
                # automatiquement avec un modèle de repli adapté.
                "betas": ["server-side-fallback-2026-07-01"],
                "fallbacks": "default",
            }
            if tools:
                request["tools"] = tools

            response = self.client.beta.messages.create(**request)

            if response.stop_reason == "refusal":
                raise BrainError("Désolé, je ne peux pas répondre à cette demande.")

            # On renvoie le contenu tel quel (y compris les blocs de réflexion)
            # pour que Claude garde le fil de la conversation.
            self.history.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                return _extract_text(response.content) or "..."

            self.history.append(
                {"role": "user", "content": self._run_tools(response.content)}
            )

        raise BrainError("Je me suis perdu dans mes outils, peux-tu reformuler ?")

    @staticmethod
    def _run_tools(content: list[Any]) -> list[dict[str, Any]]:
        results = []
        for block in content:
            if getattr(block, "type", None) != "tool_use":
                continue
            try:
                output = skills.run_skill(block.name, dict(block.input or {}))
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": output}
                )
            except Exception as e:  # noqa: BLE001 - une compétence en panne ne doit pas tout casser
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"Erreur : {e}",
                        "is_error": True,
                    }
                )
        return results


def _extract_text(content: list[Any]) -> str:
    return "\n".join(
        block.text for block in content if getattr(block, "type", None) == "text"
    ).strip()
