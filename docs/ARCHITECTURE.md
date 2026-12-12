# R.U.B.A.I architecture

## What we learned from other "Jarvis" projects

The most followed open source assistants on GitHub all share the same pipeline,
and R.U.B.A.I follows it too:

```
 mic ──► speech-to-text (STT) ──► brain (LLM + tools) ──► text-to-speech (TTS) ──► speaker
                                        │
                                        └──► skills: notes, email, camera, web...
```

- **AlexandreSajus/JARVIS**: voice → text (Deepgram) → LLM → voice (ElevenLabs),
  shown in a web interface. Simple and effective, but two paid services on top
  of the LLM.
- **isair/jarvis**: fully local (Whisper + Ollama), with memory, tools and
  **MCP** servers to plug in new capabilities. Very complete, but heavier.
- **ethanplusai/jarvis**: a voice on top of Claude Code, with a web interface
  that shows what the AI is doing.

What we keep from them: a **web interface** (works everywhere, nothing to
install), a **single brain** that keeps track of the conversation, and
**pluggable skills** (tool use / MCP) rather than one big block of code.

## Choices for v0.1

| Piece | Choice | Why |
|---|---|---|
| Server language | **Python 3.11+ / FastAPI** | The easiest to start with, and the AI ecosystem (Whisper, OpenCV, MediaPipe, Claude SDK) is Python first. |
| Interface | Plain **web page** (HTML/CSS/JS, no framework) | Nothing to build. Opens on a laptop, a phone, or from a home server. |
| Speech-to-text | Browser **Web Speech API** (Chrome / Edge) | Free, instant, zero install. |
| Voice | Browser **speechSynthesis** | Same. |
| Brain | **Claude Opus 5.5** through the `anthropic` SDK | API key in `.env`, never in the code or the browser. |
| Deployment | `python -m rubai` locally, or **Docker** on a server | Same code in both cases. |

Why not Rust? It is great for performance, but here the time is spent waiting
for Claude, not computing. Python lets us move much faster.

## Code layout

```
rubai/
  config.py        environment variables (.env)
  brain.py         conversation with Claude + tool loop
  server.py        HTTP API + serves the interface
  skills/          skills Claude can use
    __init__.py    the registry (@skill)
    clock.py       example: current date and time
web/               the interface (index.html, style.css, app.js)
tests/             automated tests (pytest), no API key needed
```

How a question flows:

1. `app.js`: Space held → the browser transcribes the voice live.
2. Space released → `POST /api/chat {"text": "..."}`.
3. `brain.py` sends the history to Claude along with the list of skills.
4. If Claude asks for a skill, `brain.py` runs it, sends back the result, and loops.
5. The final answer goes back to the browser, is displayed and read aloud.

## Plugging in what comes next

Every new capability is a **skill** in `rubai/skills/`. Skeleton:

```python
from . import skill


@skill(
    name="search_notes",
    description="Searches the user's Notion notes and returns the relevant passages.",
    input_schema={
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    },
)
def search_notes(query: str) -> str:
    return call_notion_api(query)  # to be written
```

Then add `from . import notion` at the bottom of `skills/__init__.py`.

| Next step | How |
|---|---|
| **Notion notes** | A `notion.py` skill using the official Notion API (integration token in `.env`), or the Notion MCP server. |
| **Email** | A `mail.py` skill using the Gmail API (OAuth) or IMAP. Start read-only; sending will always require confirmation. |
| **Webcam / gestures** | In the browser: `getUserMedia` + MediaPipe (hand and face tracking) in `app.js`, sending Claude only events ("hand raised") or a frame when asked a visual question. |
| **Wake word** ("Rubai?") | Replace push-to-talk with keyword spotting (openWakeWord / Porcupine). |
| **Local transcription** | Send audio to the server and transcribe it with `faster-whisper`: works in every browser and nothing leaves your home. |
| **Memory** | Store conversations and "memories" in SQLite so R.U.B.A.I remembers you between sessions. |
| **Faster answers** | Stream Claude's answer and speak it sentence by sentence. |
