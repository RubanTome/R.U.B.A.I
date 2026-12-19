// Shared by every page (Voice and Brain): the token meter in the corner, the
// voice commands that move from one page to another, and a small voice helper.
//
// The AI drives the app with its tools (rubai/app_control.py): with its
// answer, the server sends "UI commands" such as {"do": "brain", "focus": id}.
// Each page runs the commands it knows; the others are handed to the page
// that knows them: they are kept in sessionStorage, the browser goes there,
// and that page runs them (and says the sentence) as soon as it is loaded.

(() => {
  "use strict";

  const STASH = "rubai.pending";
  const KEEP = "rubai.keep";
  const SESSION = "rubai.sessionTokens";
  const ANSWER = "rubai.answerTokens";
  const fmt = (n) => Number(n || 0).toLocaleString();

  // --------------------------------------------------------- token meter
  // A discreet line in the bottom-left corner: tokens of the answer being
  // written (live), then of the whole conversation.
  const meter = document.createElement("div");
  meter.className = "token-meter";
  meter.setAttribute("role", "status");
  meter.title = "Tokens used by the AI: this answer (live) · this conversation.";
  meter.innerHTML = '<span class="tm-dot" aria-hidden="true"></span><span class="tm-answer">0 tok</span><span class="tm-sep">·</span><span class="tm-session"></span>';
  const answerEl = meter.querySelector(".tm-answer");
  // Response time of the last spoken answer (Voice page).
  const timeEl = document.createElement("span");
  timeEl.className = "tm-time";
  timeEl.hidden = true;
  meter.append(timeEl);
  const sessionEl = meter.querySelector(".tm-session");

  function showMeter({ usage, session, live = false } = {}) {
    if (usage) sessionStorage.setItem(ANSWER, String(usage.total || 0));
    answerEl.textContent = `${fmt(sessionStorage.getItem(ANSWER))} tok`;
    if (session) sessionStorage.setItem(SESSION, String(session.total || 0));
    const total = Number(sessionStorage.getItem(SESSION) || 0);
    sessionEl.textContent = `session ${fmt(total)}`;
    meter.classList.toggle("live", !!live);
  }

  // {total, transcription, brain, voice} in seconds: from the end of your
  // sentence to the first word heard.
  function showTiming(t) {
    const f = (x) => x.toFixed(1);
    timeEl.hidden = false;
    timeEl.textContent = `⏱ ${f(t.total)} s (stt ${f(t.transcription)} · brain ${f(t.brain)} · voice ${f(t.voice)})`;
    timeEl.title =
      `Last answer: ${f(t.total)} s from the end of your sentence to the first word.\n` +
      `Transcription ${f(t.transcription)} s · brain (first word) ${f(t.brain)} s · ` +
      `voice (first sentence + audio) ${f(t.voice)} s`;
  }

  function resetMeter() {
    sessionStorage.setItem(SESSION, "0");
    sessionStorage.setItem(ANSWER, "0");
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

  // follow: the number of events of the answer in progress already read;
  // the next page reads the rest of it (see followAnswer).
  function goTo(url, reply, commands, follow) {
    sessionStorage.setItem(STASH, JSON.stringify({ reply, commands, follow }));
    sessionStorage.setItem(KEEP, "1");
    location.href = url;
  }

  // Runs UI commands with this page's handlers. Returns true when the page is
  // left (the next page will say the reply).
  //   handlers: { brain: (cmd) => ..., voice: (cmd) => ..., ... }
  //   home: the page that knows the commands this page doesn't.
  function run(commands, reply, handlers, home, follow) {
    const list = Array.isArray(commands) ? commands : [];
    for (let i = 0; i < list.length; i++) {
      const cmd = list[i];
      if (cmd.do === "navigate") {
        if (cmd.to === location.pathname) continue;
        goTo(cmd.to, reply, list.slice(i + 1), follow);
        return true;
      }
      const handler = handlers[cmd.do];
      if (handler) {
        handler(cmd);
        continue;
      }
      const brainCommand = cmd.do.startsWith("brain") || cmd.do === "open_notion";
      goTo(brainCommand ? "/brain" : home, reply, list.slice(i), follow);
      return true;
    }
    return false;
  }

  // On page load: the commands and the reply left by the previous page.
  //   say(reply): show and say a finished reply.
  //   show(reply): show a reply that was already said while it came in.
  function resume(handlers, home, say, show) {
    const raw = sessionStorage.getItem(STASH);
    sessionStorage.removeItem(STASH);
    if (!raw) return;
    let stash;
    try {
      stash = JSON.parse(raw);
    } catch {
      return; /* a broken stash is just ignored */
    }
    const { reply, commands, follow } = stash;
    if (run(commands, reply, handlers, home, follow)) return;
    if (Number.isInteger(follow)) {
      followAnswer(follow, handlers, home).then((done) => {
        if (done.type === "done" && done.reply && show) show(done.reply);
      });
    } else if (reply) say(reply);
  }

  // The rest of the answer that sent us to this page: said as it comes,
  // its app commands run at once.
  async function followAnswer(from, handlers, home) {
    const speaker = readAloud() ? liveSay() : null;
    const res = await fetch(`/api/chat/live?from=${from}`).catch(() => null);
    if (!res || !res.ok) return { type: "error" };
    let count = from;
    let left = false;
    const done = await readEvents(res, (event) => {
      count += 1;
      if (left) return;
      left = onAnswerEvent(event, count, { speaker, handlers, home });
    });
    if (speaker && !left) speaker.finish();
    if (done.type === "done") showMeter({ usage: done.usage, session: done.session_usage });
    return done;
  }

  // One event of a streamed answer. Returns true when it left the page.
  function onAnswerEvent(event, count, { speaker, handlers, home }) {
    if (event.type === "usage") showMeter({ usage: event.usage, live: true });
    else if (event.type === "text" && speaker) speaker.feed(event.text);
    else if (event.type === "ui") {
      // Acting now, while the answer is still being said. Another page
      // follows the rest of the answer from this event on.
      if (run([event.command], "", handlers, home, count)) {
        if (speaker) speaker.stop();
        return true;
      }
    }
    return false;
  }

  // Off in the settings, or the question was typed (typed = written answer).
  function readAloud() {
    if (sessionStorage.getItem("rubai.typed") === "1") return false;
    return localStorage.getItem("rubai.readAloud") !== "off";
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
  //   live: {speaker, handlers, home} to say the answer while it is written
  //   and run its app commands at once ("left" is then true if one of them
  //   took us to another page).
  async function chat(text, extra = {}, live = null) {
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
    let count = 0;
    let left = false;
    const done = await readEvents(res, (event) => {
      count += 1;
      if (left) return;
      if (live) left = onAnswerEvent(event, count, live);
      else if (event.type === "usage") showMeter({ usage: event.usage, live: true });
    });
    if (done.type === "done") showMeter({ usage: done.usage, session: done.session_usage });
    else showMeter();
    return { ...done, left };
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

  // Says an answer sentence by sentence while it is written, with the voice
  // picked in the settings. feed(text) as it comes, finish() at the end.
  const SENTENCE_END = /[.!?…;:](?=\s)|\n/;
  let current = null;

  function liveSay() {
    stopSpeaking();
    const choice = localStorage.getItem("rubai.voice") || "";
    const browserVoice = choice.startsWith("browser:");
    const voiceId = choice.startsWith("neural:") ? choice.slice(7) : "";
    const queue = [];
    let buffer = "";
    let playing = null;
    let stopped = false;
    let finished = false;
    let started = false;
    let resolveDone;
    const ended = new Promise((resolve) => (resolveDone = resolve));

    function next() {
      if (stopped) return;
      playing = queue.shift() || null;
      if (!playing) {
        if (finished) resolveDone();
        return;
      }
      playing.onended = next;
      playing.onerror = next;
      playing.play().catch(next);
    }

    function say(sentence) {
      sentence = sentence.replace(/[*_`#>|]+/g, " ").replace(/\s+/g, " ").trim();
      if (!sentence || stopped) return;
      started = true;
      if (browserVoice) {
        browserSay(sentence, choice.slice(8));
        return;
      }
      const params = new URLSearchParams({ text: sentence.slice(0, 1000) });
      if (voiceId) params.set("voice", voiceId);
      const audio = new Audio();
      audio.preload = "auto";
      audio.src = `/api/speak/stream?${params}`;
      queue.push(audio);
      if (!playing) next();
    }

    const speaker = {
      get started() {
        return started;
      },
      feed(text) {
        buffer += text;
        let m;
        while ((m = SENTENCE_END.exec(buffer))) {
          const end = m.index + m[0].length;
          say(buffer.slice(0, end));
          buffer = buffer.slice(end);
        }
      },
      finish() {
        say(buffer);
        buffer = "";
        finished = true;
        if (!playing) resolveDone();
        return ended;
      },
      stop() {
        stopped = true;
        if (playing) playing.pause();
        queue.length = 0;
        resolveDone();
      },
    };
    current = speaker;
    return speaker;
  }

  // Names a voice would spell letter by letter, written as words (same as
  // speakable() in rubai/tts.py). "Rubaï" is read like "Dubaï".
  function speakable(text) {
    return String(text)
      .replace(/\bR\.?U\.?B\.?A\.?[IÏ]\b/gi, "Rubaï")
      .replace(/\bJ\.?A\.?R\.?V\.?I\.?S\b/gi, "Jarvis");
  }

  function browserSay(text, name) {
    if (!window.speechSynthesis) return;
    const utterance = new SpeechSynthesisUtterance(speakable(text));
    const voice = speechSynthesis.getVoices().find((v) => v.name === name);
    if (voice) utterance.voice = voice;
    utterance.lang = document.documentElement.dataset.lang || "fr-FR";
    speechSynthesis.speak(utterance);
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
    const utterance = new SpeechSynthesisUtterance(speakable(text));
    const name = choice.startsWith("browser:") ? choice.slice(8) : "";
    const voice = speechSynthesis.getVoices().find((v) => v.name === name);
    if (voice) utterance.voice = voice;
    utterance.lang = document.documentElement.dataset.lang || "fr-FR";
    speechSynthesis.speak(utterance);
  }

  function stopSpeaking() {
    if (current) current.stop();
    current = null;
    if (audio) audio.pause();
    audio = null;
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  window.Rubai = {
    showMeter,
    showTiming,
    resetMeter,
    run,
    resume,
    cameFromApp,
    chat,
    readEvents,
    speak,
    stopSpeaking,
    liveSay,
    readAloud,
    speakable,
    onAnswerEvent,
  };
})();
