# The AI drives the app

R.U.B.A.I is an agent harness, in the spirit of Hermes Agent: the AI does not
only answer, it **acts** in the app with tools, in a loop, until the job is
done. "Va chercher dans le brain le labo 7 DNS" is not matched against
keywords: the AI understands the request, searches your notes, reads the
candidates, picks the right one and opens it, then tells you in a few words.

```
you ──► AI ──► app_find_notes("labo 7 dns") ──► "l7 | Labo 7 - DNS (in Réseaux) ..."
         │◄────────────────────────────────────────────┘
         ├──► app_open_note("l7") ──► the Brain opens and zooms on the note
         └──► "Voilà, le labo 7 DNS est ouvert."
```

## The pieces

| Concept | Where |
|---|---|
| **Agent loop**: the model calls tools, reads the results, calls again, then answers | every brain (`brain.py`, `openai_compat.py`, Claude Code) |
| **Tool registry**: one list of tools for every brain | `rubai/skills/` (`@skill`) |
| **App tools**: what the AI can do in the app | `rubai/skills/app.py` (definitions) and `rubai/app_control.py` (the work) |
| **Screen context**: one line saying what you are looking at | sent by the page with each question (`[App screen] page=brain; note=...`) |
| **Permission gate**: changes to your data wait for your "yes" | `rubai/permissions.py` (deleting a conversation, sending a mail...) |
| **UI commands**: what the browser must do after the tools ran | returned with the answer, run by `web/app.js` and `web/brain-voice.js` |

## The app tools

| Tool | What it does |
|---|---|
| `app_find_notes(query)` | searches your Notion notes locally (titles, parent pages, first lines; tolerant to mishearings), returns `id \| title (in parent)` |
| `app_open_note(id)` | opens the Brain on that note and zooms on it |
| `app_go(to)` | Voice or Brain page, settings / conversations / exchanges panel |
| `app_brain(action, lobe)` | labels, glow, spin, whole brain, close the note, a lobe, open in Notion, sync Notion |
| `app_settings(setting, value)` | voice, model, provider, speech recognition, reading aloud; an empty value lists the choices |
| `app_conversations(action, value)` | list, new, open, save, off the record, clear, rename, move to a folder, new folder |
| `app_delete_conversation(title)` | deletes a conversation, only after your "yes" |

With Claude Code, the tools are served over MCP; the MCP server runs in its
own process and forwards each call to the R.U.B.A.I server
(`POST /api/app-tool`). The Claude API, Ollama and OpenAI-compatible models
call the same tools directly (function calling).

## Keeping it cheap

- Tool descriptions are one short line, results are a few lines of text.
- The seven app tools weigh about 600 tokens and the app paragraph of the
  system prompt about 110. They are the same at every question, so the
  model's prompt cache serves them (cache reads cost a fraction of new
  tokens). With Claude Code they are loaded directly (`alwaysLoad`), so the
  AI does not spend a ToolSearch step before acting.
- The screen line is about 20 tokens.
- Searching the Brain reads the local copy of your notes
  (`~/.rubai/notion_brain.json`): no Notion call, no token.
- The tool results never carry whole notes, only ids and titles.

A typical "find and open a note" takes three model steps (search, open,
answer). The token meter in the bottom-left corner of every page shows the
answer (live) and the conversation total.

## Adding a tool

1. Do the work in a method of `AppControl` (`rubai/app_control.py`): return
   a short text for the AI, and `self._push(do=...)` if the browser must do
   something.
2. Declare it in `rubai/skills/app.py` with a one-line description.
   `confirm=True` if it changes your data.
3. Handle its UI command in `web/app.js` (`uiHandlers`) or
   `web/brain-voice.js`.
4. Add a test in `tests/test_app_control.py`.
