"""Compétence d'exemple : donner la date et l'heure locales.

Claude ne connaît pas l'heure actuelle ; cette petite compétence montre
comment brancher un outil. Les futures intégrations suivront le même modèle.
"""

from datetime import datetime

from . import skill

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]


@skill(
    name="date_et_heure",
    description=(
        "Renvoie la date et l'heure locales actuelles de l'utilisateur. "
        "À utiliser dès qu'une question dépend du jour ou de l'heure."
    ),
)
def date_et_heure() -> str:
    now = datetime.now().astimezone()
    return (
        f"Nous sommes le {JOURS[now.weekday()]} {now.day} {MOIS[now.month - 1]} "
        f"{now.year}, il est {now:%H:%M} (fuseau {now.tzname()})."
    )
