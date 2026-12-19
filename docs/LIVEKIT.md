# Call mode: talk to R.U.B.A.I from anywhere (LiveKit)

> **The Call button was removed from the Voice page.** On the computer that
> runs R.U.B.A.I, the Voice page (Space to talk, Space to send, the
> browser's own speech recognition) is as fast or faster: LiveKit only
> carries the audio, and the voice agent transcribes with Whisper, which
> takes seconds on a CPU. The voice agent below is kept for a R.U.B.A.I
> running on a server; the page will use LiveKit again with that setup.

The Voice page works best when R.U.B.A.I runs on the same computer as your
browser. Once R.U.B.A.I runs on a **server** and you talk to it from your
laptop or phone, your voice has to travel over the Internet. The optional
**call mode** does that with [LiveKit](https://livekit.io), the open source
real-time audio server also used by ChatGPT's voice mode:

- like a phone call: no key to hold, R.U.B.A.I hears when you stop talking,
  and you can **interrupt** it by talking over it;
- WebRTC audio: low delay, echo and noise removal, survives a weak network;
- everything is **self-hosted and free**: no LiveKit Cloud account, no paid
  speech service.

Same brain, same conversation, same voices and **same tokens** as the Voice
page: the call only changes how the audio travels.

```
 browser (Call) ──WebRTC──► LiveKit server ◄──► voice agent ──HTTP──► R.U.B.A.I server
                                                  │                    /api/transcribe (Whisper)
                                                  │                    /api/chat/stream (brain)
                                                  │                    /api/speak (voice)
                                                  └ Silero VAD: when you start / stop talking
```

Three programs run on the server:

| Program | What it does |
|---|---|
| `livekit-server` | Carries the audio between your browser and the agent. |
| `python -m rubai` | The R.U.B.A.I server you already know. |
| `python -m rubai.voice_agent start` | Joins each call, sends your sentences to R.U.B.A.I, speaks the answer sentence by sentence. |

## Try it on your computer first

1. Install the LiveKit server (one file):
   - Windows: download `livekit_<version>_windows_amd64.zip` from the
     [LiveKit releases](https://github.com/livekit/livekit/releases), unzip
     `livekit-server.exe`.
   - macOS: `brew install livekit`
   - Linux: `curl -sSL https://get.livekit.io | bash`
2. Start it in development mode (keys `devkey` / `secret`):
   ```bash
   livekit-server --dev
   ```
3. Install the call mode packages, in R.U.B.A.I's virtual environment:
   ```bash
   pip install -r requirements-livekit.txt
   ```
4. Add to `.env`:
   ```
   LIVEKIT_URL=ws://127.0.0.1:7880
   LIVEKIT_API_KEY=devkey
   LIVEKIT_API_SECRET=secret
   ```
5. Start R.U.B.A.I (`python -m rubai`) and, in a second terminal, the agent:
   ```bash
   python -m rubai.voice_agent start
   ```
6. Join the room from a LiveKit client (for example the
   [Agents Playground](https://agents-playground.livekit.io)) with a token
   from `POST /api/livekit/token`.

## On a server (with NetBird)

Only the server needs LiveKit: `livekit-server`, the voice agent and
R.U.B.A.I all run there. The laptop only needs Edge or Chrome, the call
library is in the page.

- **Do not expose R.U.B.A.I to the Internet.** It has no login yet: anyone
  reaching it could use your Claude account and your connectors. Reach the
  server through a private network between your devices such as
  [NetBird](https://netbird.io) (or Tailscale): the server and your laptop
  see each other, nobody else does.
- **Browsers only give the microphone to `localhost` or `https://` pages.**
  On NetBird, the server has a private address (`100.x.y.z`) and a name such
  as `homelab.netbird.cloud` (`.netbird.selfhosted` on a self-hosted NetBird),
  but no certificate. Put [Caddy](https://caddyserver.com) in front of
  R.U.B.A.I and LiveKit to serve them over HTTPS (steps below).
- **Speech to text runs on the server** with Whisper (`RUBAI_WHISPER_MODEL`):
  the browser's own recognition can't be used inside a call. A server with
  an NVIDIA GPU makes it near instant; on a CPU, `small` or `base` keep it
  fast.

### Steps

Below, `homelab.netbird.cloud` is your server's NetBird name and
`100.92.14.3` its NetBird address (`netbird status` shows both).

1. **LiveKit keys.** Make a real key pair (instead of `devkey` / `secret`):

   ```bash
   livekit-server generate-keys
   ```

2. **LiveKit server**, reachable only on NetBird, telling the browsers to
   send the audio to the NetBird address:

   ```bash
   livekit-server --keys "<key>: <secret>" --bind 127.0.0.1 --bind 100.92.14.3 --node-ip 100.92.14.3
   ```

   The audio uses TCP 7881 and UDP 7882 on the NetBird address; nothing to
   open on your router.

3. **Caddy** (`apt install caddy` on Debian/Ubuntu). In `/etc/caddy/Caddyfile`:

   ```
   # R.U.B.A.I
   https://homelab.netbird.cloud {
       tls internal
       reverse_proxy 127.0.0.1:8000
   }

   # LiveKit signal (websocket)
   https://homelab.netbird.cloud:7443 {
       tls internal
       reverse_proxy 127.0.0.1:7880
   }
   ```

   then `sudo systemctl reload caddy`. `tls internal` makes Caddy its own
   small certificate authority: nothing is asked from the Internet, which
   doesn't know your NetBird name anyway.

4. **Trust Caddy's certificate on the laptop, once.** Copy
   `/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt` from
   the server to the laptop, then in PowerShell **as administrator**:

   ```powershell
   certutil -addstore -f ROOT root.crt
   ```

   Edge and Chrome then trust `https://homelab.netbird.cloud`. (Instead, if
   you own a domain name, Caddy can get a real Let's Encrypt certificate with
   a DNS challenge, and nothing has to be installed on the laptop.)

5. **R.U.B.A.I's `.env`** on the server:

   ```
   LIVEKIT_URL=ws://127.0.0.1:7880
   LIVEKIT_API_KEY=<key>
   LIVEKIT_API_SECRET=<secret>
   RUBAI_LIVEKIT_PUBLIC_URL=wss://homelab.netbird.cloud:7443
   ```

   Keep `RUBAI_HOST=127.0.0.1` (the default): only Caddy reaches R.U.B.A.I.

6. Start `python -m rubai` and `python -m rubai.voice_agent start` on the
   server, then join the room from the laptop with a LiveKit client and a
   token from `POST /api/livekit/token`.

Settings, in `.env`:

| Variable | Meaning |
|---|---|
| `LIVEKIT_URL` | Where the agent and R.U.B.A.I reach LiveKit, e.g. `ws://127.0.0.1:7880`. |
| `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | The LiveKit key pair. The secret never leaves the server: R.U.B.A.I gives the browser a 10 minute token for one new room. |
| `RUBAI_LIVEKIT_PUBLIC_URL` | The LiveKit address as seen by your browser (e.g. `wss://homelab.netbird.cloud:7443`). Empty = `LIVEKIT_URL`. |
| `RUBAI_URL` | Where the agent reaches R.U.B.A.I. Default `http://127.0.0.1:8000`. |

## Good to know

- The call uses the voice picked in Settings → Voice.
- What you said and what R.U.B.A.I answered appear in Exchanges.
- App commands ("open my note on...") still run on the server, but the page
  doesn't move during a call yet. The token counter is not updated live
  during a call.
- How it was checked: a real LiveKit server (1.14), the agent, and a browser
  with a recorded French sentence as microphone. The first words of the
  answer were heard about one second after the end of the sentence (with an
  instant fake brain).
