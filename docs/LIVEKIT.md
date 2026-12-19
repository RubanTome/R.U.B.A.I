# Call mode: talk to R.U.B.A.I from anywhere (LiveKit)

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
6. Open http://localhost:8000: a **Call** button appears next to Exchanges.
   Click it, allow the microphone and just talk. **Hang up** or Esc ends the
   call.

## On a server

- **Do not expose R.U.B.A.I to the Internet.** It has no login yet: anyone
  reaching it could use your Claude account and your connectors. Reach the
  server through a private network such as [Tailscale](https://tailscale.com)
  (free for personal use): the server and your laptop see each other, nobody
  else does.
- Browsers only give the microphone to `localhost` or `https` pages. With
  Tailscale, `tailscale serve` gives R.U.B.A.I an `https://` address on your
  private network. The LiveKit signal address must then be `wss://` too
  (`tailscale serve` can forward it as well), set it in
  `RUBAI_LIVEKIT_PUBLIC_URL`.
- Generate real keys instead of `devkey` / `secret`:
  `livekit-server generate-keys`, then start it with them
  (`livekit-server --keys "<key>: <secret>"` or a config file) and put the
  same pair in `.env`.
- LiveKit needs TCP 7880 (signal), TCP 7881 and UDP 7882 (audio) reachable
  from your laptop, which is the case on a Tailscale network.
- Speech to text runs on the server with Whisper (`RUBAI_WHISPER_MODEL`):
  the browser's own recognition can't be used inside a call. A server with
  an NVIDIA GPU makes it near instant; on a CPU, `small` or `base` keep it
  fast.

Settings, in `.env`:

| Variable | Meaning |
|---|---|
| `LIVEKIT_URL` | Where the agent and R.U.B.A.I reach LiveKit, e.g. `ws://127.0.0.1:7880`. |
| `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | The LiveKit key pair. The secret never leaves the server: R.U.B.A.I gives the browser a 10 minute token for one new room. |
| `RUBAI_LIVEKIT_PUBLIC_URL` | The LiveKit address as seen by your browser (e.g. `wss://my-server.tailnet.ts.net:7880`). Empty = `LIVEKIT_URL`. |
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
