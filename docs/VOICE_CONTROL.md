# Driving the app by voice

You can control the whole app by talking to it, on the Voice page and on the
Brain page (hold **Space** or click **Talk**). Typing the same sentence in the
text field works too.

| Say (French or English)                                   | What happens                                   |
|-----------------------------------------------------------|------------------------------------------------|
| "Va dans le brain et trouve la page Labo 7 DNS"           | opens the Brain and flies to that note         |
| "Où est la note cours de réseau ?"                         | same                                           |
| "Synchronise le brain" / "Sync Notion"                    | reads your Notion pages again                  |
| "Va dans le brain" / "Retourne à l'accueil"               | switches section                               |
| "Ouvre les réglages" / "Ferme les réglages"               | opens or closes a panel (settings, conversations, exchanges) |
| "Mets une voix d'homme" / "Prends la voix de Henri" / "Change de voix" | changes the voice                 |
| "Passe sur Haiku" / "Reprends le modèle par défaut"       | changes the model                              |
| "Utilise Ollama" / "Passe sur Claude Code"                | changes the brain (provider)                   |
| "Nouvelle conversation" / "Ouvre la conversation sur les vacances" | conversations                         |
| "Sauvegarde cette conversation" / "Efface la conversation" / "Mode privé" | saving, clearing, off the record |

## Why it costs (almost) no tokens

Commands are handled in three layers, cheapest first (`rubai/app_control.py`):

1. **Local intent router.** Simple French/English patterns recognise a
   command and run it at once: no AI call, **0 token**, instant answer. The
   token meter in the bottom-left corner shows `0 · local`.
2. **A short hint for the AI.** When a sentence mentions the app (brain,
   voice, model, conversation...) but no pattern matched, about 100 tokens
   listing the actions are added to the question. The AI answers with one
   plain line, such as `ACT find lab 7 dns`, and the app runs it. No tool
   definitions and no extra round trip, so it works with every brain,
   including small local models (Ollama) without tool support. Other
   questions do not get the hint.
3. **The actions never need the AI either.** Finding a note searches the
   local copy of your Notion notes (`~/.rubai/notion_brain.json`), tolerant to
   spoken numbers ("labo sept") and small recognition mistakes.

Before this, such a sentence went to Claude (a full call with its context,
several thousand tokens with Claude Code) and Claude answered that it had no
tool for it. Now the same sentence costs 0 token.

Nothing here writes outside the app. Anything that would (sending a mail,
editing Notion) stays with the AI and still waits for your "yes".

## The token meter

A discreet line in the bottom-left corner of every page shows the tokens of
the answer being written (live, in light blue), then of the whole
conversation. `0 · local` means R.U.B.A.I did it on its own.

## Adding a command

1. Add the action to `AppControl.actions` and its short spoken replies to
   `TEXTS` (French and English).
2. Add a pattern in `route()`, and the action to `HINT` (keep it short).
3. If the browser must do something, return a UI command (`{"do": ...}`) and
   handle it in `web/app.js` (`uiHandlers`) or `web/brain-voice.js`. A command
   a page doesn't know is passed to the page that does (`web/common.js`).
4. Add a test in `tests/test_app_control.py`.

You can also run an action directly: `POST /api/command` with
`{"action": "find", "argument": "labo 7"}`.
