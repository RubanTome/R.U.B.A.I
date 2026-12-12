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

```bash
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I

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
- R.U.B.A.I gives Whisper a short example sentence so it knows the assistant's
  name and punctuates properly. Add your own words (names, projects) with
  `RUBAI_WHISPER_PROMPT`.

The **Voice** menu picks the voice that reads answers. Voices come from your
browser and system: Edge has natural Microsoft voices, Chrome has Google voices,
while Brave and Firefox only have your system's voices, which sound more robotic.
For the most natural voice, use Edge or Chrome.

## Which Claude model answers?

Pick it with the **Model** menu at the top of the app: Default, Opus (the
smartest), Sonnet (balanced) or Haiku (the fastest). Your choice is remembered,
and the exact model that answered is shown next to the R.U.B.A.I title.

- **Default** in subscription mode is your Claude Code default model (type
  `/model` inside `claude` to see or change it). In API mode it is
  `claude-opus-5-5`. `RUBAI_MODEL` in `.env` changes the default.
- On a Pro plan, Opus uses your usage limits faster than Sonnet or Haiku.

## Two ways to reach Claude

| `RUBAI_BACKEND` | How it works | Cost | Where it runs |
|---|---|---|---|
| `subscription` (default) | Runs `claude -p` (Claude Code) on your computer | Included in your Claude plan, within its usage limits | Any computer where Claude Code is installed and signed in |
| `api` | Calls the Claude API with `ANTHROPIC_API_KEY` | Billed per request ([console.anthropic.com](https://console.anthropic.com/settings/keys)) | Anywhere, including Docker on a server |

Good to know about the subscription mode:

- Every question uses your plan's usage, like chatting on claude.ai. On Pro,
  heavy use can hit the usage limit; R.U.B.A.I then shows the message and you
  wait for the limit to reset.
- Each answer starts a Claude Code process, which adds a few seconds of delay.
- Claude Code's own tools (files, terminal, web) are turned off. Claude only
  gets R.U.B.A.I skills, served through MCP.
- Your subscription is personal: use it for yourself, don't expose R.U.B.A.I
  to other people.

## Usage

| Action | Effect |
|---|---|
| Hold **Space** | Talk (release to send) |
| **Enter** | Start / stop listening (hands-free) |
| Click the reactor | Same as Enter |
| **Esc** | Stop R.U.B.A.I's voice |
| Text field at the bottom | Type instead of talking |

Reactor colors: blue = waiting, red = listening, purple = thinking,
orange = speaking.

## Run it on a home server (Docker)

The Docker image uses the `api` backend, because the subscription mode needs
Claude Code signed in on the same machine.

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

then open http://localhost:8000. (Later: HTTPS with Tailscale or Caddy.)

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
