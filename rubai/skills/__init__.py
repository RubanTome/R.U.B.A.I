"""Registre des « compétences » (skills) de R.U.B.A.I.

Une compétence = un outil que Claude peut décider d'utiliser pendant une
conversation (tool use). Chaque compétence déclare :
  - un nom et une description (Claude s'en sert pour savoir quand l'utiliser),
  - un schéma JSON de ses paramètres,
  - une fonction Python qui fait le travail et renvoie du texte.

Pour ajouter une compétence (Notion, Gmail, webcam...), crée un fichier dans
ce dossier, définis une fonction décorée par @skill(...) et importe le module
en bas de ce fichier. Rien d'autre à changer : le cerveau la découvre seul.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class Skill:
    name: str
    description: str
    input_schema: dict[str, Any]
    run: Callable[..., str]

    def to_tool(self) -> dict[str, Any]:
        """Format attendu par l'API Claude dans le paramètre `tools`."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


_REGISTRY: dict[str, Skill] = {}


def skill(name: str, description: str, input_schema: dict[str, Any] | None = None):
    """Décorateur qui enregistre une fonction comme compétence."""

    def decorator(func: Callable[..., str]) -> Callable[..., str]:
        _REGISTRY[name] = Skill(
            name=name,
            description=description,
            input_schema=input_schema
            or {"type": "object", "properties": {}, "additionalProperties": False},
            run=func,
        )
        return func

    return decorator


def all_skills() -> list[Skill]:
    return list(_REGISTRY.values())


def tool_definitions() -> list[dict[str, Any]]:
    return [s.to_tool() for s in _REGISTRY.values()]


def run_skill(name: str, arguments: dict[str, Any]) -> str:
    if name not in _REGISTRY:
        raise KeyError(f"Compétence inconnue : {name}")
    return _REGISTRY[name].run(**arguments)


# --- Compétences actives -------------------------------------------------
# Importer un module suffit à enregistrer ses compétences.
from . import horloge  # noqa: E402, F401

# Prochaines étapes (pas encore construites) :
# from . import notion   # lire / chercher dans tes notes Notion
# from . import mails    # lire / résumer tes mails
# from . import webcam   # comprendre tes gestes via la caméra
