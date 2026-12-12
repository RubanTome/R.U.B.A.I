// R.U.B.A.I: user interface logic.
//
// Loop: hold Space (or press Enter / click the reactor)
//   -> the browser transcribes your voice (Web Speech API)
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

  // --------------------------------------------------------------- state
  let state = "idle"; // idle | listening | thinking | speaking

  function setState(next, message) {
    state = next;
    core.dataset.state = next;
    const labels = {
      idle: IDLE_HINT,
      listening: "Listening… (release Space or press Enter to send)",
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
    const sentences = text.match(/[^.!?…]+[.!?…]*\s*/g) || [text];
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
      speak(data.reply);
    } catch (err) {
      addMessage("error", err.message);
      setState("idle");
    }
  }

  // ------------------------------------------ speech recognition (mic)
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let wantListening = false; // does the user still want to talk?
  let finalText = "";
  let interimText = "";

  if (!SpeechRecognition) {
    showBanner(
      "Your browser does not support speech recognition. Use <b>Chrome</b> or <b>Edge</b>, " +
        "or type your question below."
    );
  } else {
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
        showBanner(
          "Microphone access denied. Allow the microphone for this site (icon left of the address bar). " +
            "Note: the microphone only works on <b>localhost</b> or over <b>HTTPS</b>."
        );
      } else if (event.error === "network") {
        wantListening = false;
        showBanner("Speech recognition needs an Internet connection (it uses your browser's speech service).");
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

  function startListening() {
    if (!recognition || state === "listening" || state === "thinking") return;
    stopSpeaking(); // talking to R.U.B.A.I interrupts its voice
    finalText = "";
    interimText = "";
    liveEl.textContent = "";
    wantListening = true;
    recognition.lang = language;
    setState("listening");
    try {
      recognition.start();
    } catch (_) {
      /* already started */
    }
  }

  function stopListening() {
    if (!recognition || state !== "listening") return;
    wantListening = false;
    recognition.stop(); // triggers onend -> send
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
    if (state !== "thinking") send(text);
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
      if (!h.api_key) {
        showBanner(
          "No Claude API key found. Copy <code>.env.example</code> to <code>.env</code>, " +
            "paste your key into <code>ANTHROPIC_API_KEY</code>, then restart the app."
        );
      }
    })
    .catch(() => showBanner("The R.U.B.A.I server is not responding."));

  setState("idle");
})();
