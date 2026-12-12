// R.U.B.A.I: user interface logic.
//
// Loop: hold Space (or press Enter / click the reactor)
//   -> your voice is turned into text, either
//        * "local" (default): the browser records the mic and the server
//          transcribes it with Whisper (works in every browser), or
//        * "browser": the browser's own Web Speech API (Chrome / Edge only)
//   -> the text is sent to the server, which asks Claude
//   -> the answer is shown and read aloud (browser speech synthesis).

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const core = $("core");
  const statusEl = $("status");
  const liveEl = $("live");
  const logEl = $("log");
  const banner = $("banner");
  const voiceToggle = $("voice-toggle");
  const textForm = $("text-form");
  const textInput = $("text-input");

  const IDLE_HINT = "Hold <kbd>Space</kbd> or press <kbd>Enter</kbd> to talk";

  // Language for speech recognition and the voice; the server sends the
  // configured value (RUBAI_LANGUAGE) on startup.
  let language = "fr-FR";
  // "local" (Whisper on the server) or "browser" (Web Speech API).
  let sttMode = "local";

  // --------------------------------------------------------------- state
  let state = "idle"; // idle | listening | transcribing | thinking | speaking

  function setState(next, message) {
    state = next;
    core.dataset.state = next;
    const labels = {
      idle: IDLE_HINT,
      listening: "Listening… (release Space or press Enter to send)",
      transcribing: "Transcribing…",
      thinking: "Thinking…",
      speaking: "Speaking… (Esc to stop)",
    };
    statusEl.innerHTML = message || labels[next];
  }

  function showBanner(html) {
    banner.innerHTML = html;
    banner.hidden = false;
  }

  function addMessage(role, text) {
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "user" ? "YOU" : role === "assistant" ? "R.U.B.A.I" : "ERROR";
    div.append(who, document.createTextNode(text));
    logEl.append(div);
    logEl.scrollTop = logEl.scrollHeight;
  }

  // ---------------------------------------------------- speech synthesis
  let voice = null;

  function pickVoice() {
    const voices = window.speechSynthesis ? speechSynthesis.getVoices() : [];
    const prefix = language.slice(0, 2).toLowerCase();
    const matching = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith(prefix));
    // "Google", "Natural" or "Online" voices usually sound the most natural.
    voice = matching.find((v) => /natural|online|google/i.test(v.name)) || matching[0] || null;
  }

  if (window.speechSynthesis) {
    pickVoice();
    speechSynthesis.onvoiceschanged = pickVoice;
  }

  function stopSpeaking() {
    if (window.speechSynthesis) speechSynthesis.cancel();
    if (state === "speaking") setState("idle");
  }

  function speak(text) {
    if (!voiceToggle.checked || !window.speechSynthesis || !text) {
      setState("idle");
      return;
    }
    speechSynthesis.cancel();
    // Split into sentences: Chrome sometimes cuts off long texts.
    // Split after . ! ? … followed by a space, so "1.5" or "10:47" stay whole.
    const sentences = text.split(/(?<=[.!?…])\s+/).filter((t) => t.trim());
    sentences.forEach((sentence, i) => {
      const u = new SpeechSynthesisUtterance(sentence.trim());
      u.lang = language;
      if (voice) u.voice = voice;
      u.rate = 1.05;
      if (i === 0) u.onstart = () => setState("speaking");
      if (i === sentences.length - 1) {
        u.onend = () => state === "speaking" && setState("idle");
        u.onerror = () => state === "speaking" && setState("idle");
      }
      speechSynthesis.speak(u);
    });
  }

  // ---------------------------------------------------- server request
  async function send(text) {
    text = text.trim();
    if (!text) {
      setState("idle", "I didn't hear anything. " + IDLE_HINT);
      return;
    }
    addMessage("user", text);
    setState("thinking");
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Server error (${res.status})`);
      addMessage("assistant", data.reply);
      if (data.model) $("model").textContent = data.model;
      speak(data.reply);
    } catch (err) {
      addMessage("error", err.message);
      setState("idle");
    }
  }

  // ------------------------------- mode 1: local recording + Whisper
  let mediaStream = null;
  let recorder = null;
  let chunks = [];
  let recordStart = 0;

  function pickMimeType() {
    const types = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm", "audio/mp4"];
    return types.find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || "";
  }

  async function startRecording() {
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      showBanner(
        "Microphone recording is not available. Open R.U.B.A.I on <b>localhost</b> or over <b>HTTPS</b> " +
          "in a recent browser."
      );
      setState("idle");
      return;
    }
    try {
      // The mic stream stays open between questions: no new prompt each time.
      if (!mediaStream) {
        mediaStream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true },
        });
      }
    } catch (err) {
      wantListening = false;
      showBanner(
        "Microphone access denied. Allow the microphone for this site (icon left of the address bar). " +
          "Note: the microphone only works on <b>localhost</b> or over <b>HTTPS</b>."
      );
      setState("idle");
      return;
    }
    if (!wantListening) {
      // Space was released while the browser was asking for permission.
      setState("idle");
      return;
    }
    const mimeType = pickMimeType();
    recorder = new MediaRecorder(mediaStream, mimeType ? { mimeType } : undefined);
    chunks = [];
    recorder.ondataavailable = (e) => e.data && e.data.size && chunks.push(e.data);
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
      const tooShort = performance.now() - recordStart < 300;
      if (tooShort || blob.size === 0) {
        setState("idle", "Too short, hold Space while you talk. " + IDLE_HINT);
        return;
      }
      transcribeAndSend(blob);
    };
    recordStart = performance.now();
    recorder.start();
  }

  async function transcribeAndSend(blob) {
    setState("transcribing");
    liveEl.textContent = "";
    try {
      const form = new FormData();
      form.append("audio", blob, "recording.webm");
      const res = await fetch("/api/transcribe", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Transcription error (${res.status})`);
      send(data.text || "");
    } catch (err) {
      addMessage("error", err.message);
      setState("idle");
    }
  }

  // ------------------------------- mode 2: browser Web Speech API
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let wantListening = false; // does the user still want to talk?
  let finalText = "";
  let interimText = "";

  function setupRecognition() {
    recognition = new SpeechRecognition();
    recognition.lang = language;
    recognition.continuous = true;
    recognition.interimResults = true;

    recognition.onresult = (event) => {
      interimText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const r = event.results[i];
        if (r.isFinal) finalText += r[0].transcript + " ";
        else interimText += r[0].transcript;
      }
      liveEl.textContent = (finalText + interimText).trim();
    };

    recognition.onerror = (event) => {
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        wantListening = false;
        showBanner("Microphone access denied. Allow the microphone for this site.");
      } else if (event.error === "network") {
        // Brave and some browsers block the speech service: switch to Whisper.
        wantListening = false;
        sttMode = "local";
        showBanner(
          "This browser blocks its speech service, so R.U.B.A.I switched to local transcription " +
            "(Whisper). Try again."
        );
      }
      // "no-speech" and "aborted" are harmless: onend handles them.
    };

    recognition.onend = () => {
      if (wantListening) {
        // The browser stopped on its own (silence) while we're still talking: restart.
        try { recognition.start(); } catch (_) { /* already restarted */ }
        return;
      }
      const text = (finalText + " " + interimText).trim();
      finalText = "";
      interimText = "";
      liveEl.textContent = "";
      if (state === "listening") send(text);
    };
  }

  // ------------------------------------------------ start / stop talking
  function startListening() {
    if (state !== "idle" && state !== "speaking") return;
    stopSpeaking(); // talking to R.U.B.A.I interrupts its voice
    wantListening = true;
    setState("listening");
    if (sttMode === "browser" && recognition) {
      finalText = "";
      interimText = "";
      liveEl.textContent = "";
      recognition.lang = language;
      try {
        recognition.start();
      } catch (_) {
        /* already started */
      }
    } else {
      startRecording();
    }
  }

  function stopListening() {
    if (state !== "listening") return;
    wantListening = false;
    if (sttMode === "browser" && recognition) {
      recognition.stop(); // triggers onend -> send
    } else if (recorder && recorder.state === "recording") {
      recorder.stop(); // triggers onstop -> transcribe -> send
    }
  }

  function toggleListening() {
    if (state === "listening") stopListening();
    else startListening();
  }

  // ------------------------------------------------------------ keyboard
  function typingInField(e) {
    const t = e.target;
    return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
  }

  document.addEventListener("keydown", (e) => {
    if (typingInField(e)) return;
    if (e.code === "Space") {
      e.preventDefault();
      if (!e.repeat) startListening(); // hold Space = talk
    } else if (e.code === "Enter" || e.code === "NumpadEnter") {
      e.preventDefault();
      if (!e.repeat) toggleListening(); // Enter = start / stop
    } else if (e.code === "Escape") {
      stopSpeaking();
    }
  });

  document.addEventListener("keyup", (e) => {
    if (typingInField(e)) return;
    if (e.code === "Space") {
      e.preventDefault();
      stopListening();
    }
  });

  core.addEventListener("click", toggleListening);
  // Prevent Space/Enter from also "clicking" the button when it has focus.
  core.addEventListener("keydown", (e) => e.preventDefault());
  core.addEventListener("keyup", (e) => e.preventDefault());

  textForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = textInput.value;
    textInput.value = "";
    textInput.blur();
    if (state === "idle" || state === "speaking") send(text);
  });

  $("reset-btn").addEventListener("click", async () => {
    stopSpeaking();
    await fetch("/api/reset", { method: "POST" });
    logEl.innerHTML = "";
    setState("idle");
  });

  // ------------------------------------------------------------ startup
  fetch("/api/health")
    .then((r) => r.json())
    .then((h) => {
      if (h.language) {
        language = h.language;
        pickVoice();
      }
      if (h.model) $("model").textContent = h.model;
      if (h.stt === "browser" && SpeechRecognition) {
        sttMode = "browser";
        setupRecognition();
      } else {
        sttMode = "local";
      }
      if (!h.ready && h.setup_hint) {
        showBanner(h.setup_hint);
      }
    })
    .catch(() => showBanner("The R.U.B.A.I server is not responding."));

  setState("idle");
})();
