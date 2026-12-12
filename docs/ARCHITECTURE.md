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
| Speech-to-text | **Auto**: the browser **Web Speech API** when it works (Chrome/Edge, most accurate), else **Whisper** on the user's computer (`faster-whisper`, audio recorded with `MediaRecorder`) | Best accuracy where available, and still works in every browser (Brave blocks and Firefox lacks the Web Speech API). |
| Voice | Browser **speechSynthesis** | Same. |
| Brain | **Claude Code** (`claude -p`) signed in with the user's Claude plan; optional **Claude API** backend (`anthropic` SDK, Claude Opus 5.5) | No per-request billing by default. The API backend is there for servers. |
| Skills | Python functions, served to Claude Code over **MCP** and passed directly as tools to the API | A skill is written once and works with both backends. |
| Deployment | `python -m rubai` locally (subscription), or **Docker** on a server (API) | Same code in both cases. |

Why not Rust? It is great for performance, but here the time is spent waiting
for Claude, not computing. Python lets us move much faster.

## Code layout

```
rubai/
  config.py        environment variables (.env)
  brain.py         API backend (conversation + tool loop) and backend selection
  claude_code.py   subscription backend (runs `claude -p`, resumes the session)
  server.py        HTTP API + serves the interface
  stt.py           local speech-to-text (Whisper)
  skills/          skills Claude can use
    __init__.py    the registry (@skill)
    clock.py       example: current date and time
    mcp_server.py  serves the skills to Claude Code over MCP
web/               the interface (index.html, style.css, app.js)
tests/             automated tests (pytest), no API key needed
```

How a question flows:

1. `app.js`: Space held → the browser transcribes live (browser mode) or
   records the microphone (Whisper mode).
2. Space released → in Whisper mode, `POST /api/transcribe` (the recording) →
   `stt.py` returns the text. Then `POST /api/chat {"text": "..."}`.
3. Subscription backend: `claude_code.py` runs `claude -p`, resuming the same
   Claude Code session so Claude remembers the conversation. Claude Code starts
   the R.U.B.A.I MCP server and calls skills when it needs them.
   API backend: `brain.py` sends the history and the skills to the Claude API,
   runs the skills Claude asks for, and loops.
4. The final answer goes back to the browser, is displayed and read aloud.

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
| **Notion notes** | A `notion.py` skill using the official Notion API (integration token in `.env`), or the official Notion MCP server added to the MCP config. |
| **Email** | A `mail.py` skill using the Gmail API (OAuth) or IMAP. Start read-only; sending will always require confirmation. |
| **Webcam / gestures** | In the browser: `getUserMedia` + MediaPipe (hand and face tracking) in `app.js`, sending Claude only events ("hand raised") or a frame when asked a visual question. |
| **Wake word** ("Rubai?") | Replace push-to-talk with keyword spotting (openWakeWord / Porcupine). |
| **Memory** | Store conversations and "memories" in SQLite so R.U.B.A.I remembers you between sessions. |
| **Faster answers** | Stream Claude's answer and speak it sentence by sentence. |
