# R.U.B.A.I

A personal voice assistant in the spirit of J.A.R.V.I.S, powered by **Claude**.

Hold **Space**, talk, release: R.U.B.A.I transcribes your voice, asks Claude,
shows the answer and reads it aloud.

> Version 0.1: voice conversation. Notion notes, email and webcam come next
> (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

## Requirements

- **Python 3.11 or newer** ([python.org](https://www.python.org/downloads/))
- **Google Chrome** or **Microsoft Edge** (for speech recognition)
- A **Claude API key**: create one at [console.anthropic.com](https://console.anthropic.com/settings/keys)
  (the API is billed per use, separately from a claude.ai subscription)

## Run it on your computer

```bash
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I

# 1. Isolated Python environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 2. Dependencies
pip install -r requirements.txt

# 3. Your API key
cp .env.example .env             # Windows: copy .env.example .env
#    then open .env and paste your key after ANTHROPIC_API_KEY=

# 4. Go
python -m rubai
```

Then open **http://localhost:8000** in Chrome and allow the microphone.

The assistant listens in French by default. Set `RUBAI_LANGUAGE` in `.env`
(for example `en-US`) to use another language.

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

```bash
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I
cp .env.example .env    # and put your key in it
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
pytest          # tests don't need an API key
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
