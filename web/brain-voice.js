// Talk to R.U.B.A.I from the Brain page: press Space (or click "Talk"), then
// Space again to send. Say "find Lab 7 DNS", "sync Notion", "back to the voice page"... The AI acts
// with the app tools (rubai/app_control.py), told what this page shows; its
// answer is read aloud with the voice picked in the settings.

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const button = $("talk");
  const label = $("talk-label");
  const line = $("voice-line");
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  // Same choice as the Voice page's "Speech" setting; Brave blocks the browser's.
  const sttChoice = localStorage.getItem("rubai.stt") || "auto";
  const useBrowser = !!SpeechRecognition && !navigator.brave && sttChoice !== "local";
  let language = "fr-FR";
  let state = "idle"; // idle | listening | thinking
  let recognition = null;
  let heard = "";
  let recorder = null;
  let chunks = [];
  let hideTimer = 0;

  fetch("/api/health")
    .then((r) => r.json())
    .then((h) => {
      if (h.language) language = h.language;
      document.documentElement.dataset.lang = language;
    })
    .catch(() => {});

  function setState(next) {
    state = next;
    button.dataset.state = next;
    label.textContent = { idle: "Talk", listening: "Listening…", thinking: "Thinking…" }[next];
  }

  function show(text, note = "", stay = false) {
    clearTimeout(hideTimer);
    line.replaceChildren(document.createTextNode(text));
    if (note) {
      const small = document.createElement("small");
      small.textContent = note;
      line.append(small);
    }
    line.hidden = !text;
    if (!stay) hideTimer = setTimeout(() => (line.hidden = true), 7000);
  }

  // ------------------------------------------------------------ listening
  async function start() {
    if (state !== "idle") return;
    Rubai.stopSpeaking();
    heard = "";
    setState("listening");
    show("…", "Press Space again when you are done", true);
    if (useBrowser) {
      recognition = new SpeechRecognition();
      recognition.lang = language;
      recognition.interimResults = true;
      recognition.continuous = true;
      recognition.onresult = (e) => {
        heard = [...e.results].map((r) => r[0].transcript).join(" ").trim();
        show(heard || "…", "Press Space again when you are done", true);
      };
      recognition.onerror = () => {};
      recognition.onend = () => send(heard);
      recognition.start();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      recorder = new MediaRecorder(stream);
      recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        transcribe(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
      };
      recorder.start();
    } catch {
      setState("idle");
      show("The microphone is not available.");
    }
  }

  function stop() {
    if (state !== "listening") return;
    setState("thinking");
    if (recognition) recognition.stop();
    else if (recorder && recorder.state !== "inactive") recorder.stop();
    recognition = null;
  }

  async function transcribe(blob) {
    try {
      const form = new FormData();
      form.append("audio", blob, "recording.webm");
      const res = await fetch("/api/transcribe", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Transcription failed.");
      send(data.text);
    } catch (err) {
      setState("idle");
      show(err.message);
    }
  }

  // ------------------------------------------------------------ answering
  const brain = () => window.rubaiBrain || {};
  const handlers = {
    brain: (cmd) => brain().show?.(cmd),
    brain_sync: () => brain().sync?.(),
    brain_view: (cmd) => brain().view?.(cmd.tool, cmd.on),
    brain_lobe: (cmd) => brain().lobe?.(cmd.id),
    open_notion: () => {
      if (!brain().openNotion?.()) show("Select a note first, or allow pop-ups for this page.");
    },
    model: (cmd) => localStorage.setItem("rubai.model", cmd.id),
    voice: (cmd) => cmd.id && localStorage.setItem("rubai.voice", `neural:${cmd.id}`),
    stt: (cmd) => localStorage.setItem("rubai.stt", cmd.value),
    read_aloud: (cmd) => localStorage.setItem("rubai.readAloud", cmd.on ? "on" : "off"),
    provider: () => {},
  };

  async function send(text) {
    text = (text || "").trim();
    if (!text) {
      setState("idle");
      show("I didn't hear anything.");
      return;
    }
    setState("thinking");
    show(text, "Thinking…", true);
    sessionStorage.removeItem("rubai.typed"); // spoken question, spoken answer
    const screen = window.rubaiBrain?.state?.() || "page=brain";
    // Said while it is written, and the app commands run at once (the note
    // shows up while R.U.B.A.I talks).
    const speaker = Rubai.readAloud() ? Rubai.liveSay() : null;
    const done = await Rubai.chat(text, { screen }, { speaker, handlers, home: "/" }).catch((err) => ({
      type: "error",
      detail: err.message,
    }));
    setState("idle");
    if (done.left) return;
    if (done.type !== "done") {
      if (speaker) speaker.stop();
      show(done.detail || "Something went wrong.");
      return;
    }
    show(done.reply, text);
    if (!speaker) return;
    if (speaker.started) speaker.finish();
    else {
      speaker.stop();
      Rubai.speak(done.reply); // a brain that doesn't stream its text
    }
  }

  // ------------------------------------------------------------ keys
  const typing = (e) => e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement;
  document.addEventListener("keydown", (e) => {
    if (e.code !== "Space" || typing(e) || e.repeat) return;
    e.preventDefault();
    // Space = start, Space again = send.
    if (state === "listening") stop();
    else start();
  });
  button.addEventListener("click", () => (state === "listening" ? stop() : start()));
  // Space must not "click" the button again when it has the focus.
  button.addEventListener("keyup", (e) => e.code === "Space" && e.preventDefault());

  // A command started on the Voice page that lands here ("find Lab 7").
  // brain.js (a module) has run by DOMContentLoaded.
  document.addEventListener("DOMContentLoaded", () =>
    Rubai.resume(
      handlers,
      "/",
      (reply) => {
        show(reply);
        if (Rubai.readAloud()) Rubai.speak(reply);
      },
      (reply) => show(reply),
    ),
  );
})();
