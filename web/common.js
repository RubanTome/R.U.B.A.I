// Shared by every page (Voice and Brain): the token meter in the corner, the
// voice commands that move from one page to another, and a small voice helper.
//
// Voice commands ("go to the brain and find Lab 7", "switch to Haiku"...) are
// understood by the server (rubai/app_control.py). It answers with a short
// sentence and "UI commands" such as {"do": "brain", "focus": "<note id>"}.
// Each page runs the commands it knows; the others are handed to the page
// that knows them: they are kept in sessionStorage, the browser goes there,
// and that page runs them (and says the sentence) as soon as it is loaded.

(() => {
  "use strict";

  const STASH = "rubai.pending";
  const KEEP = "rubai.keep";
  const SESSION = "rubai.sessionTokens";
  const fmt = (n) => Number(n || 0).toLocaleString();

  // --------------------------------------------------------- token meter
  // A discreet line in the bottom-left corner: tokens of the answer being
  // written (live), then of the whole conversation. "local" = the app did it
  // alone, without any model: 0 token.
  const meter = document.createElement("div");
  meter.className = "token-meter";
  meter.setAttribute("role", "status");
  meter.title = "Tokens used by the AI: this answer · this conversation. 0 when R.U.B.A.I did it on its own.";
  meter.innerHTML = '<span class="tm-dot" aria-hidden="true"></span><span class="tm-answer">0 tok</span><span class="tm-sep">·</span><span class="tm-session"></span>';
  const answerEl = meter.querySelector(".tm-answer");
  const sessionEl = meter.querySelector(".tm-session");

  function showMeter({ usage, session, live = false, local = false } = {}) {
    if (usage) answerEl.textContent = local ? "0 · local" : `${fmt(usage.total)} tok`;
    if (session) sessionStorage.setItem(SESSION, String(session.total || 0));
    const total = Number(sessionStorage.getItem(SESSION) || 0);
    sessionEl.textContent = `session ${fmt(total)}`;
    meter.classList.toggle("live", !!live);
    meter.classList.toggle("local", !!local);
  }

  function resetMeter() {
    sessionStorage.setItem(SESSION, "0");
    answerEl.textContent = "0 tok";
    showMeter();
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.body.append(meter);
    showMeter();
  });

  // ---------------------------------------------------- moving between pages
  // The off-the-record talk goes on when you move inside the app.
  document.addEventListener("click", (e) => {
    if (e.target.closest(".sections a, a.brand")) sessionStorage.setItem(KEEP, "1");
  });

  function goTo(url, reply, commands) {
    sessionStorage.setItem(STASH, JSON.stringify({ reply, commands }));
    sessionStorage.setItem(KEEP, "1");
    location.href = url;
  }

  // Runs UI commands with this page's handlers. Returns true when the page is
  // left (the next page will say the reply).
  //   handlers: { brain: (cmd) => ..., voice: (cmd) => ..., ... }
  //   home: the page that knows the commands this page doesn't.
  function run(commands, reply, handlers, home) {
    const list = Array.isArray(commands) ? commands : [];
    for (let i = 0; i < list.length; i++) {
      const cmd = list[i];
      if (cmd.do === "navigate") {
        if (cmd.to === location.pathname) continue;
        goTo(cmd.to, reply, list.slice(i + 1));
        return true;
      }
      const handler = handlers[cmd.do];
      if (handler) {
        handler(cmd);
        continue;
      }
      const brainCommand = cmd.do.startsWith("brain") || cmd.do === "open_notion";
      goTo(brainCommand ? "/brain" : home, reply, list.slice(i));
      return true;
    }
    return false;
  }

  // On page load: the commands and the reply left by the previous page.
  function resume(handlers, home, say) {
    const raw = sessionStorage.getItem(STASH);
    sessionStorage.removeItem(STASH);
    if (!raw) return;
    try {
      const { reply, commands } = JSON.parse(raw);
      if (!run(commands, reply, handlers, home) && reply) say(reply);
    } catch {
      /* a broken stash is just ignored */
    }
  }

  // True once, when this page was reached from inside the app.
  function cameFromApp() {
    const keep = sessionStorage.getItem(KEEP) === "1";
    sessionStorage.removeItem(KEEP);
    return keep;
  }

  // --------------------------------------------------------- talking
  // Sends a sentence (stream) and keeps the meter live. Resolves with the
  // final event: {type: "done", reply, ui, usage, ...} or {type: "error"}.
  async function chat(text, extra = {}) {
    showMeter({ usage: { total: 0 }, live: true });
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, model: localStorage.getItem("rubai.model") || null, ...extra }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      showMeter();
      return { type: "error", detail: data.detail || `Server error (${res.status})` };
    }
    const done = await readEvents(res, (event) => {
      if (event.type === "usage") showMeter({ usage: event.usage, live: true });
    });
    if (done.type === "done") showMeter({ usage: done.usage, session: done.session_usage, local: done.local });
    else showMeter();
    return done;
  }

  // Reads "data: {...}" server-sent events; returns the last one (done/error).
  async function readEvents(res, onEvent) {
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let last = { type: "error", detail: "The answer was cut off." };
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let end;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const chunk = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        if (!chunk.startsWith("data: ")) continue;
        const event = JSON.parse(chunk.slice(6));
        if (event.type === "done" || event.type === "error") last = event;
        else onEvent(event);
      }
    }
    return last;
  }

  // Says a sentence with the voice picked in the settings (Voice page).
  let audio = null;
  async function speak(text) {
    stopSpeaking();
    const choice = localStorage.getItem("rubai.voice") || "";
    if (!choice.startsWith("browser:")) {
      try {
        const res = await fetch("/api/speak", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, voice: choice.startsWith("neural:") ? choice.slice(7) : null }),
        });
        if (res.ok) {
          audio = new Audio(URL.createObjectURL(await res.blob()));
          await audio.play();
          return;
        }
      } catch {
        /* offline: the browser's own voice below */
      }
    }
    if (!window.speechSynthesis) return;
    const utterance = new SpeechSynthesisUtterance(text);
    const name = choice.startsWith("browser:") ? choice.slice(8) : "";
    const voice = speechSynthesis.getVoices().find((v) => v.name === name);
    if (voice) utterance.voice = voice;
    utterance.lang = document.documentElement.dataset.lang || "fr-FR";
    speechSynthesis.speak(utterance);
  }

  function stopSpeaking() {
    if (audio) audio.pause();
    audio = null;
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  window.Rubai = { showMeter, resetMeter, run, resume, cameFromApp, chat, readEvents, speak, stopSpeaking };
})();
