# Voice latency

How long R.U.B.A.I takes between the end of your sentence and the first word
it says, where that time goes, and what was done about it.

## Where the time goes

```
 you stop talking ─► text (STT) ─► brain writes the answer ─► voice (TTS) ─► first word
```

| Step | Before | Now |
|---|---|---|
| Speech to text | Browser (Web Speech): near instant. Whisper: ~0.5–2 s on a CPU. | Same. |
| Brain | `claude -p` starts, then Claude writes the **whole** answer. | Same, but its words are streamed to the page as they are written. |
| Voice | Starts only once the whole answer is written, then waits for the first sentence's audio. | The **first sentence** is sent to the voice as soon as it is complete; the next ones are generated while it plays. |

For a three sentence answer, the voice used to start after the full answer
(often 3–6 s). It now starts after the first sentence plus about half a
second of audio generation. No extra tokens: it is the same answer, only
spoken earlier.

## How it works

- `rubai/claude_code.py` reads Claude Code's `stream-json` events (already
  used for the live token meter) and sends every `text_delta` as a
  `{"type": "text", "text": "..."}` event. Text written before a tool call
  ("Let me check your calendar…") is spoken too, like a human would.
- `web/app.js` (`liveSpeaker`) cuts the stream into sentences (after
  `. ! ? … ; :` and line breaks; the opening is also cut at a comma when it is
  long), strips Markdown, asks `/api/speak` for each sentence in parallel and
  plays them in order. Pressing Space or Esc stops it as before.
- Brains that don't stream yet (Claude API, Ollama, OpenAI-compatible) work as
  before: the answer is spoken when it is complete.

## Why not LiveKit (for now)

[LiveKit](https://livekit.io) is an open source WebRTC server plus an
"Agents" framework (Python) that runs the STT → LLM → TTS pipeline with
streaming, voice activity detection and turn detection. It is what
ChatGPT's voice mode uses to carry audio between your phone and OpenAI's
servers. We looked at it closely; for R.U.B.A.I today it would not make
answers faster or cheaper:

- **Its speed comes from streaming**, which is what was added here without
  it. Its other gain, WebRTC transport over the Internet, does not help when
  the browser and the server are on the same laptop.
- **Speech to text would move off the browser.** LiveKit agents transcribe on
  the server: with no paid cloud STT, that means Whisper on the laptop's
  CPU, slower and heavier than the browser's own recognition you use today.
- **More to run on the laptop:** a LiveKit server (a separate program), an
  agent worker process, a voice activity model, and a WebRTC client in the
  page. More memory and CPU, not less.
- **Tokens do not change:** they depend on the brain and the prompt, not on
  how audio travels.

LiveKit becomes interesting if R.U.B.A.I has to be reached **remotely** (a
phone talking to a home server, or a phone call), or for hands-free
conversation with barge-in and automatic turn detection. It can then be added
as a separate mode, self-hosted (`livekit-server --dev`), reusing the same
brains and voices.

## The voice

The default voice is now "R.U.B.A.I (Jarvis style)" (`rubai-jarvis-fr`, and
`rubai-jarvis-en` in English): Microsoft's Henri (French) or Ryan (British)
neural voice, slightly lower, for a calm butler tone. It is **not** a copy of
the films' actor or his French dub: cloning a real person's voice without
their consent is not something this project does. Any other voice can still
be picked in Settings → Voice.

## Next steps

- Keep one Claude Code process running between questions
  (`--input-format stream-json`) instead of starting `claude -p` each time,
  to save its start-up time.
- Stream the answers of the other brains too.
- Stream each sentence's audio (play the MP3 while it is generated).
