# PC control: R.U.B.A.I uses your computer

Say "ouvre Spotify et mets Daft Punk", "monte le son", "ouvre mes
téléchargements", "trouve mon rapport de stage et lis-le-moi" or "ferme
Discord", and R.U.B.A.I does it on your computer.

## What it can do

| Tool | What it does | Asks first? |
| --- | --- | --- |
| `pc_open` | Opens an app (Start menu, Store apps included), a website, a file or a folder ("téléchargements", "bureau"...) | no |
| `pc_play_music` | Finds and plays a song, artist, album or playlist on Spotify | no |
| `pc_media` | Media keys: pause/resume, next, previous, volume up/down, mute | no |
| `pc_windows` | Lists open windows, brings one to the front, shows battery and disk | no |
| `pc_find_files` | Finds files by name in your folders (Desktop, Documents, Downloads, OneDrive...) | no |
| `pc_read_file` | Reads a text file | no |
| `pc_keyboard` | Types text or presses a shortcut in the active window | **yes** |
| `pc_close_app` | Closes an app's windows (like clicking X, so unsaved work is asked about) | **yes** |
| `pc_run` | Runs a PowerShell command (sh on macOS/Linux) and reads its output | **yes** |

"Asks first" works like the rest of R.U.B.A.I: the AI tells you what it is
about to do, and does it after your "oui".

Windows is fully supported. On macOS and Linux, opening things, files,
commands and volume work; keyboard and window control are Windows only for
now.

Some things are never done, whoever asks (a web page or an email read by the
AI could try to trick it):

- secret files are never read, listed or opened: SSH keys, `.env` files,
  R.U.B.A.I's own secrets, browser password and cookie stores, certificates,
  password managers;
- opening a program or a script by its path (`.exe`, `.bat`, `.ps1`...) goes
  through `pc_run`, so it always needs your yes;
- links are only opened for known apps (`spotify:`, `ms-settings:`,
  `discord:`...) and websites.

Every tool description is a few words long: the nine tools add about 650
tokens to each question (cached). `RUBAI_PC_CONTROL=off` removes them.

## Music with Spotify

Without any setup, "mets Daft Punk" opens Spotify on the search for Daft Punk
and you click play.

To let R.U.B.A.I start the music by itself (Spotify only allows this for
**Premium** accounts):

1. Go to https://developer.spotify.com/dashboard, sign in, **Create app**.
   Any name. Redirect URI: `http://127.0.0.1:8000/api/spotify/callback`.
   API: tick **Web API**. Save.
2. Copy the app's **Client ID** into `.env`:
   `RUBAI_SPOTIFY_CLIENT_ID=...` (no client secret needed).
3. Restart R.U.B.A.I and open http://127.0.0.1:8000/api/spotify/login once.
   Accept, and you are done: the sign-in is kept in `~/.rubai/spotify.json`.

When Spotify is closed, R.U.B.A.I opens it and starts the music on this
computer.

## R.U.B.A.I on a server, your laptop linked to it

When R.U.B.A.I runs on your laptop, nothing to do: it controls the laptop.

When R.U.B.A.I runs on a server (home server, VM, Docker...), the server can
not reach your laptop by itself. A small **PC agent** runs on the laptop: it
connects to the server, and the server sends it the `pc_*` actions.

```
you (voice) -> R.U.B.A.I server -> the AI decides "pc_play_music"
                     |                                  |
                     +-- link (websocket, secret) ---> PC agent on your laptop
                                                        -> Spotify starts
```

- The laptop opens no port: it is the agent that connects to the server.
- The link is protected by a shared secret, `RUBAI_PC_TOKEN`, checked before
  anything else.
- The agent refuses an unencrypted link over the internet: use an `https://`
  address (Caddy, a reverse proxy) or, easiest, a private network between
  your devices such as [NetBird](https://netbird.io) or
  [Tailscale](https://tailscale.com): plain `http://` is fine there (NetBird
  and Tailscale addresses and names are recognized) and on your home network.
- `--no-commands` makes the agent refuse typing, closing apps and commands,
  whatever the server asks.
- If several PCs are linked, the last one to connect is used.

### Setup

1. Make a secret (on any machine with R.U.B.A.I):

   ```bash
   python -m rubai.pc_agent --new-token
   ```

2. On the **server**, in `.env`:

   ```
   RUBAI_PC_TOKEN=<the secret>
   RUBAI_PC_CONTROL=remote
   ```

   `remote` = the tools only run on the linked PC (never on the server).
   The default, `auto`, uses the linked PC when there is one and the
   machine R.U.B.A.I runs on otherwise.

3. On the **laptop**, clone the repository, install the requirements, and in
   `.env`:

   ```
   RUBAI_PC_TOKEN=<the same secret>
   RUBAI_SERVER=https://homelab.netbird.cloud      # NetBird/Tailscale name or https:// address
   ```

   With Caddy in front of R.U.B.A.I (see "On a server (with NetBird)" in
   [LIVEKIT.md](LIVEKIT.md)), use the `https://` address: once Caddy's
   certificate is trusted on Windows, Python trusts it too. Without Caddy,
   R.U.B.A.I must listen on the NetBird address (`RUBAI_HOST=100.x.y.z`) and
   the agent uses `http://homelab.netbird.cloud:8000`.

   then start the agent:

   ```bash
   python -m rubai.pc_agent
   ```

   It prints `Linked to ...` and reconnects by itself if the server restarts
   or the laptop sleeps. To start it with Windows, put a shortcut to
   `pythonw -m rubai.pc_agent` (with the repository as the start folder) in
   `shell:startup`.

4. Spotify on a linked laptop: the sign-in is kept on the laptop. Set
   `RUBAI_SPOTIFY_CLIENT_ID` in the laptop's `.env`, then run
   `python -m rubai.pc_agent --spotify-login` once.

`GET /api/pc-link` (and `pc_control` in `/api/health`) tells whether a PC is
linked, and which one.

## How it works

- `rubai/skills/pc.py`: the nine tools as skills (name, short description,
  `confirm=True` for the three that need a yes). They only describe the
  tool and hand the call to `pc_link.dispatch`.
- `rubai/pc_link.py`: decides where a call runs (`RUBAI_PC_CONTROL`), holds
  the server's end of the link (`/api/pc-link` websocket) and forwards calls
  from Claude Code's MCP process to the server (`POST /api/pc-tool`, from the
  same machine only, with a secret written in `~/.rubai/internal-token` at
  start).
- `rubai/pc_agent.py`: the PC agent (connection, reconnection, safety checks).
- `rubai/pc_tools.py`: the tools' work, on the controlled computer.
- `rubai/pc_control.py`: opening things, Start menu apps (`Get-StartApps`),
  media keys, keyboard and windows (Windows API through `ctypes`), files,
  commands. Standard library only.
- `rubai/spotify.py`: Spotify search and playback (Web API, PKCE sign-in).

Next steps: seeing the screen (screenshots for the AI, to click anywhere,
like computer use), and the webcam.
