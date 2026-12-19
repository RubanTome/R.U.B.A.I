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

## See it: the response time

After each spoken answer, the counter in the bottom-left corner shows
`⏱ 2.4 s (stt 0.3 · brain 1.6 · voice 0.5)`: from the end of your sentence
(Space released) to the first word heard, and where it went:

- **stt**: the transcription. In Edge or Chrome, the browser's own recognition
  is near instant; R.U.B.A.I sends what it heard at most 0.35 s after you
  press Space again instead of waiting for the browser to confirm the last word.
  In Brave or Firefox, Whisper runs on your CPU and takes 1 s or more: use Edge.
- **brain**: until the first word of the answer. That is the model's own
  reaction time: Haiku answers much sooner than Sonnet or Opus.
- **voice**: the first sentence being written, then its audio. The audio of
  each sentence is streamed (`GET /api/speak/stream`): it starts playing
  while the rest of the sentence is still being generated, and the first
  sentence is cut at a comma when it gets long.

## Quick acknowledgment

Off by default. When it is on (Settings → Voice → **Quick acknowledgment**)
and the first words of the answer aren't ready 0.45 s after you spoke,
R.U.B.A.I says a short "D'accord." / "Je regarde." in its own voice, then the
answer follows. The few cue sentences are generated once per voice when the
page opens and kept in memory: no tokens, no wait. The `⏱` timer still measures the
first word of the real answer.

## Claude Code kept running

Before each answer, `claude -p` had to start: Node.js, settings, MCP servers.
Measured here: about 1.9 s per question before Claude even sees it (often
more on Windows). R.U.B.A.I now keeps Claude Code open between questions in
stream-json mode (`rubai/warm_claude.py`) and starts it in advance when the
server starts, after a reset or when you open a conversation. Measured: that
wait drops to about 0.05 s. A new process is only started when the command
line must change: another model, or a connector this conversation didn't use
yet (Notion, Gmail...). `RUBAI_WARM_CLAUDE=0` goes back to one process per
question.

## Calendar questions

A calendar question used to cost about 8 s of "brain" time: Claude Code
restarted to load the Notion connector (~4 s on a laptop), then took three
model calls (ToolSearch, read the agenda, answer). Now:

- **A second process is kept ready with Notion** (`RUBAI_PREWARM_CONNECTORS`,
  default `Notion`, `none` = off). The first calendar question of a
  conversation uses it at once instead of restarting Claude Code. It is
  started again after each answer, in the background.
- **Calendar tools are sent at once** (`RUBAI_CALENDAR_FAST`, default on).
  When the question is only about the calendar, every other Notion tool is
  hidden and tool search is turned off for that process, so Claude reads the
  agenda in its first call: one round trip less. A question about Notion
  pages (note, page, task, project...) still loads every Notion tool through
  ToolSearch.

## LiveKit

[LiveKit](https://livekit.io) is an open source WebRTC server plus an
"Agents" framework that runs the STT → LLM → TTS pipeline with streaming,
voice activity detection and interruptions. It is what ChatGPT's voice mode
uses to carry audio between your phone and OpenAI's servers.

On one laptop it would not make answers faster: its speed comes from
streaming, done above without it, and WebRTC only helps when the audio
crosses the Internet. It is now available as the optional **call mode**, for
a R.U.B.A.I running on a server: see [LIVEKIT.md](LIVEKIT.md). Tokens are the
same in both modes: they depend on the brain and the prompt, not on how audio
travels.

## The voice

The default French voice is **Eloise** (`fr-FR-EloiseNeural`), read at her
natural pace: Ruben picked it for sounding human and conversational, after
listening to the free French and multilingual voices. "Jarvis style"
(`rubai-jarvis-fr`) is still offered: Microsoft's Yves (formerly Henri),
slightly lower. It is **not** a copy of the films' actor or his French dub:
cloning a real person's voice without their consent is not something this
project does. Any other voice can be picked in Settings → Voice.

## Next steps

- Stream the answers of the other brains too.
- Stream each sentence's audio (play the MP3 while it is generated).
