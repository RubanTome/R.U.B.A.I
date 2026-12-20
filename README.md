<p align="center">
  <img src="web/logo.svg" alt="R.U.B.A.I emblem: a neon R inside a broken ring, crossed by an orbit" width="180">
</p>

# R.U.B.A.I

A personal voice assistant in the spirit of J.A.R.V.I.S, powered by **Claude**.

Hold **Space**, talk, release: R.U.B.A.I transcribes your voice, asks Claude,
shows the answer and reads it aloud.

> Version 0.x: voice conversation. Notion notes, email and webcam come next
> (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

## Requirements

- **Python 3.11 or newer** ([python.org](https://www.python.org/downloads/))
- **Any modern browser**: Chrome, Edge, Firefox, Brave, Safari... (Edge or Chrome give the best recognition and voices)
- **Claude Code**, signed in with your Claude subscription (Pro, Max...):
  [install it](https://code.claude.com/docs/en/setup), run `claude` once in a
  terminal and sign in with your Claude account.

No API key is needed: by default R.U.B.A.I talks to Claude through Claude Code,
so your questions count against your plan's usage limits and nothing is billed
per request.

## Run it on your computer

### The quick way: one command

Install once, from the folder you cloned:

```powershell
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I

# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\install.ps1

# Linux / macOS
sh scripts/install.sh
```

The installer creates the Python environment (`.venv`), installs the
dependencies and adds the `rubai` command to your terminal. Open a **new**
terminal, then from any folder:

```
rubai start
```

R.U.B.A.I shows its logo and settings, starts everything, waits until the app
answers and opens it in your browser. Ctrl+C stops it.

| Command | What it does |
|---|---|
| `rubai start` (or just `rubai`) | Starts R.U.B.A.I and opens it. Options: `--no-browser`, `--app` (a window without tabs, Edge or Chrome), `--port 8001`, `--verbose` |
| `rubai doctor` | Checks Python, Claude Code, Ollama, your settings and the port |
| `rubai update` | Downloads the latest version (`git pull`) and its dependencies |
| `rubai pc ...` | Runs the PC agent (same options as `python -m rubai.pc_agent`) |
| `rubai version` | Prints the version |

### By hand

```bash
# 1. Isolated Python environment
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1

# 2. Dependencies
pip install -r requirements.txt

# 3. Go
python -m rubai
```

Then open **http://localhost:8000** in your browser and allow the microphone.

On Windows, if PowerShell refuses to run `Activate.ps1`, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.

The assistant listens in French by default. To change settings, copy
`.env.example` to `.env` (`Copy-Item .env.example .env` in PowerShell) and edit
it, for example `RUBAI_LANGUAGE=en-US`.

## Speech recognition and voice

Pick how your voice is turned into text with the **Speech** menu at the top
of the app (your choice is remembered):

| Choice | How it works | Browsers |
|---|---|---|
| **Auto** (default) | Browser recognition when it works, Whisper otherwise | All |
| **Browser** | The browser's own recognition (Google in Chrome, Microsoft in Edge): very accurate, words appear live, audio goes to their servers | Chrome, Edge |
| **Whisper (local)** | The browser records, R.U.B.A.I transcribes on your computer with [Whisper](https://github.com/SYSTRAN/faster-whisper): audio never leaves your machine | All, including Brave and Firefox |

Brave blocks the browser recognition service, so Auto uses Whisper there.

About Whisper:

- On the first use, R.U.B.A.I downloads the model and keeps it in a cache. With
  an NVIDIA GPU it picks `turbo` (the most accurate, about 1.6 GB); on a CPU it
  picks `small` (about 500 MB).
- Set `RUBAI_WHISPER_MODEL` to choose: `base` or `tiny` are faster but less
  accurate, `medium` or `turbo` are more accurate but slower on a CPU.
- Accuracy mostly depends on the model size, so on the hardware: projects with
  excellent Whisper results (like OpenJarvis) run a large model on an NVIDIA GPU.
  With a GPU, R.U.B.A.I does the same automatically (`turbo` in float16). On a
  CPU, `small` is the best trade-off; `RUBAI_WHISPER_MODEL=turbo` works too but
  takes several seconds per sentence.
- On a CPU, R.U.B.A.I makes Whisper as fast as possible: the model is loaded
  and warmed up when the server starts, it decodes greedily (beam size 1,
  about twice as fast as beam size 5) and skips timestamps and silences.
  `RUBAI_WHISPER_BEAM_SIZE=5` trades some speed for a little more accuracy.
- While you talk, the words appear live: the audio recorded so far is sent to
  Whisper about every 0.7 s. Previews are skipped when Whisper is busy, so they
  never delay the final text.
- For the fastest and most accurate recognition, open R.U.B.A.I in Edge or
  Chrome: their own recognition is instant and words appear live.
- R.U.B.A.I gives Whisper a short example sentence so it knows the assistant's
  name and punctuates properly. Add your own words (names, projects) with
  `RUBAI_WHISPER_PROMPT`.

The **Voice** menu picks the voice that reads answers:

- **Natural voices (online)**, the default: neural voices, men and women
  (R.U.B.A.I's calm "Jarvis style" voice by default, then Denise, Henri,
  Vivienne, Rémy... in French), generated by R.U.B.A.I with
  [edge-tts](https://github.com/rany2/edge-tts). They sound the same in every
  browser. They need an Internet connection: the text of each answer is sent
  to Microsoft's speech service (the one behind Edge's "Read aloud"). It is free
  but unofficial, so if it is unreachable R.U.B.A.I switches to a browser voice.
- **Browser voices (offline)**: the voices of your browser and system. Edge and
  Chrome have good ones; Brave and Firefox only have more robotic system voices.

`RUBAI_TTS_VOICE` in `.env` sets the default natural voice, for example
`RUBAI_TTS_VOICE=fr-FR-YvesNeural` for a male voice (default: Eloise).

R.U.B.A.I starts speaking as soon as the first sentence of the answer is
written, while Claude writes the rest, and keeps Claude Code running between
questions: see [docs/VOICE_LATENCY.md](docs/VOICE_LATENCY.md).

## Talk to it from anywhere (call mode)

When R.U.B.A.I runs on a server, the optional **call mode** lets you talk to
it like on a phone call, through a self-hosted [LiveKit](https://livekit.io)
server: no key to hold, and you can interrupt it. See
[docs/LIVEKIT.md](docs/LIVEKIT.md).

## Which Claude model answers?

Pick it with the **Model** menu in the settings (gear icon, top right):
Default, Opus (the smartest), Sonnet (balanced) or Haiku (the fastest). Your
choice is remembered, and the exact model that answered is shown under it.

- **Default** in subscription mode is your Claude Code default model (type
  `/model` inside `claude` to see or change it). In API mode it is
  `claude-opus-5-5`. `RUBAI_MODEL` in `.env` changes the default.
- On a Pro plan, Opus uses your usage limits faster than Sonnet or Haiku.

## Choose the brain: Claude Code, Claude API, Ollama...

R.U.B.A.I is a harness, in the spirit of Hermes Agent: the voice, the skills
and the confirmation before any change stay the same, and you pick the model
that thinks. Choose it in the app (the choice is remembered in
`~/.rubai/preferences.json`), or set the default with `RUBAI_PROVIDER` in `.env`.

| Provider | How it works | Cost | Setup |
|---|---|---|---|
| `claude-code` (default) | Runs `claude -p` (Claude Code) on your computer, with your claude.ai connectors | Included in your Claude plan, within its usage limits | Claude Code installed and signed in |
| `anthropic` | Calls the Claude API | Billed per request | `ANTHROPIC_API_KEY` ([console.anthropic.com](https://console.anthropic.com/settings/keys)) |
| `ollama` | An open model running on your computer with [Ollama](https://ollama.com) | Free, works offline | Install Ollama, then download a model from the **Agent** page (or `ollama pull ministral-3:3b`) |
| `openai` | Any OpenAI-compatible server: OpenRouter, LM Studio, llama.cpp, vLLM, OpenAI... | Depends on the server | `RUBAI_OPENAI_URL` (+ `RUBAI_OPENAI_API_KEY` online) |

The **Agent** page (`/agent`) shows every brain and its models side by side:
Ollama models with their size and what they can do (tools, thinking, vision),
downloads with a progress bar, and the context window given to local models.
The model you pick is remembered for each brain.

Good to know:

- Switching brain starts a new conversation.
- The **Model** menu lists the models of the current brain: Claude's models,
  the models installed in Ollama (`ollama list`), or the ones you list in
  `RUBAI_OPENAI_MODEL` (comma-separated, for OpenRouter's long list).
- The apps connected to your Claude account (Notion, Gmail...) only work with
  `claude-code`. The other brains get R.U.B.A.I's own skills, plus the
  **plugins** (MCP servers) you connect in the Agent page: Notion, Gmail,
  OneNote, the servers you added to Claude Code, or any MCP server. See
  [docs/LOCAL_AGENT.md](docs/LOCAL_AGENT.md).
- A small local model is fast but less clever than Claude, and some can't use
  tools: R.U.B.A.I then simply talks with them without tools.
- `RUBAI_BACKEND` (`subscription` / `api`) still works as the older name of
  `claude-code` / `anthropic`.

Good to know about the subscription mode:

- Every question uses your plan's usage, like chatting on claude.ai. On Pro,
  heavy use can hit the usage limit; R.U.B.A.I then shows the message and you
  wait for the limit to reset.
- Each answer starts a Claude Code process, which adds a few seconds of delay.
- Claude Code's own tools (files, terminal, web) are turned off. Claude gets
  R.U.B.A.I skills and your connected apps (see below).
- Your subscription is personal: use it for yourself, don't expose R.U.B.A.I
  to other people.

## Token counter

In the settings (gear icon), **Usage** shows the tokens the brain uses, live
while it answers (in amber), then the final count:

- **Answer**: all the tokens of the last answer, added up over its steps;
- **new**: tokens read for the first time or written, which count fully
  against your plan's limits;
- **cache**: tokens re-read from the prompt cache (the instructions and the
  earlier conversation), much lighter on your limits;
- **steps**: calls to Claude for this answer. Each tool round (search your
  calendar, then open an event...) is one more step, and each step re-reads
  the whole context, so the totals grow quickly with the number of steps;
- **This conversation**: the total since the conversation started.

To keep answers light, R.U.B.A.I:

- lets Claude Code load the tools of your connectors only when needed (tool
  search) instead of sending all their definitions with every step, and asks
  Claude to load only the exact tool it needs (a keyword search would load
  five tools, with their long definitions, re-read at every step);
- leaves out your CLAUDE.md files, memory, skills and slash commands, which are
  meant for coding sessions;
- gives Claude the local date and time with each question, so "what do I
  have on Monday?" needs no extra step to look up today's date;
- hides the connector tools a voice assistant never needs (Notion admin,
  skills, files and views, Gmail labels and spam...), whose names would
  otherwise be re-read at every step (`RUBAI_HIDDEN_TOOLS` to change the list);
- only loads the connectors your question talks about, found with simple
  keywords (agenda, Monday, Notion... for Notion; mail, message... for Gmail;
  OneNote...). "Who are you?" loads none; a follow-up question keeps the ones
  already used in the conversation (`RUBAI_ROUTING=false` loads them all);
- turns off the Claude Docs connector, whose instructions and tools would cost
  about 1,500 tokens at every step (`RUBAI_DISABLED_CONNECTORS` to choose
  which connectors to turn off);
- ends the answer right after an action that needs no reply (open a site,
  play music, show a page...): Claude writes its short sentence, then calls
  the tool in the same step, and R.U.B.A.I stops there instead of asking
  Claude one more time only to say "done". An action costs one step instead
  of two (`RUBAI_END_AFTER_ACTION=false` to turn it off, see
  `rubai/turn_end.py`);
- keeps its own instructions and tool definitions short, and only adds the
  paragraph about connectors when a connector is loaded;
- turns off Claude's extended thinking, which short spoken answers rarely need
  (`RUBAI_THINKING=true` turns it back on);
- allows at most 8 steps per answer;
- starts a new conversation after 30 minutes without a question
  (`RUBAI_SESSION_IDLE_MINUTES`, 0 = never), so an old history is not re-read;
- starts a new conversation when the history reaches 25,000 tokens
  (`RUBAI_SESSION_MAX_TOKENS`, 0 = never), except to receive your "yes" to an
  action Claude proposed.

## Your connected apps (Notion, Gmail, Calendar...)

In subscription mode, R.U.B.A.I can use the same apps as your Claude Code:

- **Connectors of your Claude account**: the ones you added at
  [claude.ai/customize/connectors](https://claude.ai/customize/connectors)
  (Notion, Gmail, Google Calendar...). Claude Code loads them by itself when it
  is signed in with your Claude subscription (not with an API key).
- **Your own MCP servers** added to Claude Code with `--scope user`.

To check what R.U.B.A.I will see, run `claude mcp list` in a terminal, or `/mcp`
inside `claude`. A connector marked as needing authentication must be signed in
again on claude.ai (or from `/mcp`).

Safety: R.U.B.A.I lets Claude **read** freely (search, list, get...). Anything
that **changes** your data (create, send, update, delete...) is blocked until
you confirm: Claude tells you what it is about to do, you answer "yes" ("oui",
"vas-y"...), and the action is allowed for that answer only. Claude Code's
file and terminal tools stay off.

Good to know:

- MCP servers added to the **Claude desktop app** (its `claude_desktop_config.json`)
  are not shared with Claude Code. Add them to Claude Code with
  `claude mcp add --scope user ...`, or add the app as a connector on claude.ai.
- A server added to Claude Code without `--scope user` only exists in the
  folder where you added it, so R.U.B.A.I does not see it.

## The Brain: your Notion notes in 3D

The **Brain** section (top left, next to **Voice**, or `http://localhost:8000/brain`)
shows every Notion page R.U.B.A.I can read as a neuron inside a 3D brain. Each
top-level page of your workspace becomes a lobe with its own colour; pages are
linked when one is inside another, when one mentions or links to another, and
through database relations.

- Drag to turn it, scroll to zoom, click a note to read its first lines and
  open it in Notion. **/** searches, **Esc** closes, **L** names, **G** glow,
  **S** slow spin, **0** whole brain. Click a lobe in the legend to show only it.
- It reads Notion directly with a read-only connection, so it costs no Claude
  tokens. Until you connect it, a sample brain is shown.
- Setup (two minutes) and how syncing works: [docs/BRAIN.md](docs/BRAIN.md).

## Vision: control it with your hands

The **Vision** page (`http://localhost:8000/vision`) turns on the webcam and
tracks your hands with [MediaPipe Hands](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker):
glowing points on every finger, right in the browser.

- **Frame** a rectangle with both hands (thumbs and index fingers in an L) and
  hold still: a chat window with R.U.B.A.I opens right there.
- **Point** at a window with one finger and rest a moment: it follows your
  finger like on a touch screen. Open or close your hand to let it go, or
  throw it hard to the left or the right to close it.
- **Click** any button or link of the app the same way: point and rest. Hand
  control then follows you on every page, the camera in a corner, and a
  button puts the app in full screen.
- The camera image never leaves your computer and the gestures cost no token:
  only the messages you type reach the AI. Details: [docs/VISION.md](docs/VISION.md).

## The AI drives the app

R.U.B.A.I is an agent: say "va chercher dans le brain le labo 7 DNS", "passe
sur Haiku", "mets une voix d'homme" or "range cette conversation dans le
dossier École", and the AI understands, uses the app's tools step by step
(search your notes, pick the right one, open it...) and tells you what it did.
Deleting waits for your "yes". The token meter in the bottom-left corner of
every page shows what each answer costs. How it works and the list of tools:
[docs/VOICE_CONTROL.md](docs/VOICE_CONTROL.md).

## R.U.B.A.I uses your computer

"Ouvre Spotify et mets Daft Punk", "monte le son", "ouvre mes
téléchargements", "trouve mon CV et lis-le-moi": R.U.B.A.I opens apps,
websites, files and folders, plays music, uses the media keys, switches
windows and finds and reads your files. Typing, closing apps and shell
commands wait for your "yes"; secret files (keys, `.env`, passwords) are never
read. When R.U.B.A.I runs on a server, a small PC agent on your laptop links
it to the server securely. Setup, Spotify and the list of tools:
[docs/PC_CONTROL.md](docs/PC_CONTROL.md).

## Usage

The home page is only the voice assistant: the emblem in the middle. Everything
else slides in when you ask for it:

- **Exchanges** (bottom right, or **T**): what you said and what R.U.B.A.I
  answered;
- **Conversations** (top left): saved conversations and folders;
- **Settings** (top right): brain, model, speech, voice and token usage.

| Action | Effect |
|---|---|
| Hold **Space** | Talk (release to send) |
| **Enter** | Start / stop listening (hands-free) |
| Click the emblem | Same as Enter |
| **Esc** | Stop R.U.B.A.I's voice, or close a panel |
| **T** | Show / hide the exchanges |
| **/** or the text field at the bottom | Type instead of talking |

The emblem in the middle is R.U.B.A.I itself: calm blue while it waits,
bright cyan following your voice while it listens, indigo with racing rings
while it thinks, pulsing with its own voice while it speaks.

### Off the record or saved conversations

By default you are **off the record**: you talk, it answers, and nothing is
saved. The exchanges stay on screen until you clear them or close the page.

To keep conversations, open **Conversations** and turn on **Save
conversations**. Then you can:

- start a **New conversation**, or **Save as a conversation** what you just
  said off the record (from the Exchanges panel);
- switch between conversations: each one keeps its own context with the
  brain, so you can pick one up days later;
- create **folders**, rename, move (menu or drag and drop) and delete
  conversations. Deleting a folder keeps its conversations.

Everything is stored on your computer, in `~/.rubai/rubai.db` (SQLite). A
conversation continues best with the brain that started it: with another
brain, R.U.B.A.I replays its text instead (Claude Code starts fresh).

Typed commands: `/new` (new saved conversation), `/off` (back off the
record), `/save` (save the off-the-record exchanges), `/clear` (forget them).

## Run it on a home server (Docker)

The Docker image uses the `anthropic` brain, because Claude Code must be signed
in on the same machine. An Ollama running on the server works too: set
`RUBAI_PROVIDER=ollama` and `RUBAI_OLLAMA_URL=http://<host>:11434/v1`.

```bash
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I
cp .env.example .env    # set ANTHROPIC_API_KEY in it
docker compose up -d --build
```

Important: for security reasons, browsers only allow the microphone on
`localhost` or over `https`. From your laptop, the easiest way is an SSH tunnel:

```bash
ssh -L 8000:localhost:8000 user@server-ip
```

then open http://localhost:8000. To reach it over a private network such as
NetBird with HTTPS (Caddy), see [docs/LIVEKIT.md](docs/LIVEKIT.md#on-a-server-with-netbird).

## Development

```bash
pip install -r requirements-dev.txt
pytest          # tests need neither Claude Code nor an API key
```

Git workflow:

- `main` always holds a working version.
- **One branch per feature**, with a clear name (`feature/voice-assistant`,
  `feature/notion-notes`, `fix/...`), and **one commit per change** using
  Conventional Commits (`feat: ...`, `fix: ...`, `docs: ...`).
- Test on the branch, open a **pull request**, and merge into `main` once it is
  reviewed and approved.

To add a capability (Notion, email...), create a skill in `rubai/skills/`:
see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
