# Architecture de R.U.B.A.I

## Ce qu'on a retenu des autres projets « Jarvis »

En regardant les assistants open source les plus suivis sur GitHub, on retrouve
toujours le même schéma, et c'est celui qu'on suit :

```
 micro ──► transcription (STT) ──► cerveau (LLM + outils) ──► synthèse vocale (TTS) ──► haut-parleur
                                         │
                                         └──► compétences : notes, mails, caméra, web...
```

- **AlexandreSajus/JARVIS** : voix → texte (Deepgram) → LLM → voix (ElevenLabs),
  affiché dans une interface web. Simple et efficace, mais deux services payants
  en plus du LLM.
- **isair/jarvis** : tout en local (Whisper + Ollama), avec mémoire, outils et
  serveurs **MCP** pour brancher de nouvelles capacités. Très complet, plus lourd.
- **ethanplusai/jarvis** : une voix posée sur Claude Code, avec une interface web
  qui montre ce que fait l'IA.

Les points communs à garder : une **interface web** (marche partout, rien à
installer), un **cerveau unique** qui garde le fil de la conversation, et des
**compétences branchables** (tool use / MCP) plutôt qu'un gros bloc de code.

## Les choix pour la V1

| Brique | Choix | Pourquoi |
|---|---|---|
| Langage serveur | **Python 3.11+ / FastAPI** | Le plus simple pour débuter, et l'écosystème IA (Whisper, OpenCV, MediaPipe, SDK Claude) est d'abord en Python. |
| Interface | **Page web** HTML/CSS/JS sans framework | Rien à compiler. S'ouvre sur le laptop, le téléphone ou depuis le serveur maison. |
| Transcription | **Web Speech API** du navigateur (Chrome / Edge) | Gratuite, instantanée, zéro installation. |
| Voix | **speechSynthesis** du navigateur | Idem. |
| Cerveau | **Claude Opus 5.5** via le SDK `anthropic` | Clé API dans `.env`, jamais dans le code ni dans le navigateur. |
| Déploiement | `python -m rubai` en local, ou **Docker** sur le serveur | Même code dans les deux cas. |

Pourquoi pas Rust ? C'est excellent pour la performance, mais ici le temps est
passé à attendre Claude, pas à calculer. Python permet d'avancer bien plus vite.

## Organisation du code

```
rubai/
  config.py        variables d'environnement (.env)
  brain.py         conversation avec Claude + boucle d'outils
  server.py        API HTTP + sert l'interface
  skills/          les compétences que Claude peut utiliser
    __init__.py    le registre (@skill)
    horloge.py     exemple : date et heure
web/               l'interface (index.html, style.css, app.js)
tests/             tests automatiques (pytest), sans clé API
```

Le flux d'une question :

1. `app.js` : Espace maintenu → le navigateur transcrit la voix en direct.
2. Espace relâché → `POST /api/chat {"text": "..."}`.
3. `brain.py` envoie l'historique à Claude avec la liste des compétences.
4. Si Claude demande une compétence, `brain.py` l'exécute et lui renvoie le résultat, puis recommence.
5. La réponse finale revient au navigateur, s'affiche et est lue à voix haute.

## Comment brancher la suite

Chaque nouvelle capacité est une **compétence** dans `rubai/skills/`. Exemple de squelette :

```python
from . import skill

@skill(
    name="chercher_notes",
    description="Cherche dans les notes Notion de Ruben et renvoie les passages utiles.",
    input_schema={
        "type": "object",
        "properties": {"requete": {"type": "string"}},
        "required": ["requete"],
    },
)
def chercher_notes(requete: str) -> str:
    ...  # appel à l'API Notion
```

Puis on ajoute `from . import notion` en bas de `skills/__init__.py`.

| Prochaine étape | Comment |
|---|---|
| **Notes Notion** | Compétence `notion.py` avec l'API officielle Notion (clé d'intégration dans `.env`), ou le serveur MCP Notion. |
| **Mails** | Compétence `mails.py` via l'API Gmail (OAuth) ou IMAP. Commencer en lecture seule ; envoyer un mail demandera toujours une confirmation. |
| **Webcam / gestes** | Côté navigateur : `getUserMedia` + MediaPipe (détection des mains et du visage) directement dans `app.js`, et on envoie à Claude seulement les événements (« main levée ») ou une image quand on lui pose une question visuelle. |
| **Mot d'activation** (« Rubai ? ») | Remplacer le push-to-talk par une détection de mot-clé (openWakeWord / Porcupine). |
| **Transcription locale** | Envoyer l'audio au serveur et le transcrire avec `faster-whisper` : marche dans tous les navigateurs et rien ne sort de chez toi. |
| **Mémoire** | Sauvegarder les conversations et des « souvenirs » dans SQLite pour que R.U.B.A.I se rappelle de toi d'une session à l'autre. |
| **Réponses plus rapides** | Streaming de la réponse de Claude et lecture phrase par phrase. |
