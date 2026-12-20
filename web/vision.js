// The Vision page: R.U.B.A.I watches your hands through the webcam.
//
// MediaPipe Hands finds 21 points on each hand, right here in the browser
// (hands.js). The camera image never leaves the computer and the gestures
// cost no token: only the chat messages reach the AI.
//   - frame a rectangle with both hands: a chat window opens there
//   - point at a window and rest a moment: it follows your finger
//   - throw a held window hard to the left or the right: it closes
//   - pinch the two top corners of a window (thumb and index together, one
//     hand on each corner): spread or close the hands to resize it
//   - point at a button or a link and rest a moment: it is clicked
//   - clap twice: the voice assistant listens (a spinning logo in a corner),
//     answer after answer, until you clap twice again; while it is on, make
//     a circle with both hands and ask for a picture ("find me the Tesla
//     logo"): it shows up inside the circle; "close it", "another one"
// Hand control then follows you on the other pages, the camera in a corner.

const Hands = window.RubaiHands;
const MIN_W = 280;
const MIN_H = 220;

const $ = (id) => document.getElementById(id);
const stage = $("stage");
const canvas = $("overlay");
const ctx = canvas.getContext("2d");
const layer = $("windows");
const banner = $("banner");
const startBtn = $("start");
const introStatus = $("intro-status");
const miniBtn = $("toggle-mini");

let frames = 0;
let fpsSince = performance.now();
let handsShown = -1;

// ------------------------------------------------------------ helpers
function showError(text) {
  banner.textContent = text;
  banner.hidden = !text;
}

function stageSize() {
  return { width: stage.clientWidth, height: stage.clientHeight };
}

function resizeCanvas() {
  const { width, height } = stageSize();
  const ratio = 1; // soft glowing lines: no need for the full pixel density
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  for (const win of windows.values()) if (!win.flung) win.place(win.x, win.y);
}

// ------------------------------------------------------------ camera
async function start() {
  showError("");
  startBtn.disabled = true;
  introStatus.textContent = "Starting the camera and hand tracking…";
  try {
    await Hands.start();
  } catch (e) {
    const denied = e && (e.name === "NotAllowedError" || e.name === "SecurityError");
    showError(
      denied
        ? "The camera is blocked. Allow it for this site in the browser (the camera icon in the address bar), then try again."
        : !navigator.mediaDevices
          ? "No camera access here: open R.U.B.A.I at http://localhost:8000 (or over HTTPS)."
          : `Hand tracking could not start: ${e && e.message ? e.message : e}. It needs the Internet once to download MediaPipe.`,
    );
    startBtn.disabled = false;
    introStatus.textContent = "";
    return;
  }
  introStatus.textContent = "";
  startBtn.disabled = false;
  stage.classList.add("live");
  $("hud").hidden = false;
  resizeCanvas();
  startClap();
}

function stopped() {
  stage.classList.remove("live");
  $("hud").hidden = true;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  markWindows();
  stopClap();
  circleMark.hidden = true;
}

// The camera fills the page, or sits in a corner like on the other pages.
function setMini(on) {
  localStorage.setItem("rubai.vision.mini", on ? "1" : "");
  stage.classList.toggle("mini", on);
  Hands.layout(on ? "corner" : "full", stage);
  miniBtn.setAttribute("aria-pressed", String(on));
  miniBtn.textContent = on ? "Big camera" : "Mini camera";
  ctx.clearRect(0, 0, canvas.width, canvas.height);
}

// ------------------------------------------------------------ each frame
// A button or a link under the finger is clicked; a window is grabbed.
function resolve(x, y) {
  const click = Hands.defaultResolve(x, y);
  if (click && !click.id.closest(".cw-head")) return click;
  const id = windowAt(x, y);
  return id === null ? click : { id, kind: "grab" };
}

function onHands(hands) {
  if (!stage.classList.contains("mini")) {
    const { width, height } = stageSize();
    ctx.clearRect(0, 0, width, height);
    for (const points of hands) Hands.drawHand(ctx, points);
  }
  markWindows();
  drawCircle(Hands.tracker.state);
  const now = performance.now();
  frames += 1;
  if (now - fpsSince >= 1000) {
    $("hud-fps").textContent = String(Math.round((frames * 1000) / (now - fpsSince)));
    $("hud-engine").textContent = `${Hands.delegate || "…"} · ${Math.round(Hands.detectMs)} ms`;
    frames = 0;
    fpsSince = now;
  }
  // Touch the page only when something changed: every change costs a layout.
  const count = hands.length;
  if (count !== handsShown) {
    handsShown = count;
    $("hud-hands").textContent = count === 0 ? "No hands" : count === 1 ? "1 hand" : "2 hands";
    $("hud-dot").classList.toggle("on", count > 0);
  }
}

// ------------------------------------------------------------ chat windows
const windows = new Map();
let nextId = 1;
let topZ = 1;

// Sizes are kept in the window objects: reading them from the page each
// frame would make the browser lay it out again and again.
function windowAt(x, y) {
  let best = null;
  for (const win of windows.values()) {
    if (win.flung) continue;
    if (x >= win.x && x <= win.x + win.w && y >= win.y && y <= win.y + win.h && (!best || win.z > best.z)) best = win;
  }
  return best ? best.id : null;
}

// The open windows for the pinch on their corners, the top one last.
function windowRects() {
  return [...windows.values()]
    .filter((win) => !win.flung)
    .sort((a, b) => a.z - b.z)
    .map((win) => ({ id: win.id, x: win.x, y: win.y, width: win.w, height: win.h }));
}

function markWindows() {
  const { grabbed, cursor, resizing } = Hands.tracker.state;
  const hover = cursor && grabbed === null ? windowAt(cursor.x, cursor.y) : null;
  for (const win of windows.values()) {
    win.el.classList.toggle("grabbed", win.id === grabbed);
    win.el.classList.toggle("resizing", win.id === resizing);
    win.el.classList.toggle("hover", win.id === hover);
  }
}

function onGesture(event) {
  if (event.type === "frame") openWindow(event.box);
  if (event.type === "circle") onCircle(event.box);
  if (event.type === "click" || event.type === "circle") return;
  const win = windows.get(event.id);
  if (event.type === "grab" && win) {
    win.raise();
    win.offset = { x: win.x - event.x, y: win.y - event.y };
  } else if (event.type === "move" && win) {
    win.place(event.x + win.offset.x, event.y + win.offset.y);
  } else if (event.type === "fling" && win) {
    win.fling(event.direction);
  } else if (event.type === "resize" && win) {
    if (!win.base) win.raise();
    win.stretch(event.box, event.scale);
  } else if (event.type === "resize-end" && win) {
    win.settle();
  }
}

function openWindow(box) {
  const { width, height } = stageSize();
  const w = Math.min(Math.max(box.width, MIN_W), width - 16);
  const h = Math.min(Math.max(box.height, MIN_H), height - 16);
  // Keep the window centred on the frame when it had to grow.
  return new ChatWindow(box.x + (box.width - w) / 2, box.y + (box.height - h) / 2, w, h);
}

// Something that floats over the camera: grabbed, moved and thrown away by
// the hand (or dragged with the mouse). Chat windows and pictures.
class FloatWindow {
  constructor(el, x, y, w, h, handle) {
    this.id = nextId++;
    this.offset = { x: 0, y: 0 };
    this.el = el;
    this.w = Math.round(w); // its size on screen (kept here, see windowAt)
    this.h = Math.round(h);
    this.base = null; // its size when the pinch caught it, while resizing
    this.el.style.width = `${this.w}px`;
    this.el.style.height = `${this.h}px`;
    this.el.querySelector(".cw-close").addEventListener("click", () => this.close());
    this.el.addEventListener("pointerdown", () => this.raise());
    this.dragWithMouse(handle || this.el);
    layer.append(this.el);
    this.raise();
    this.place(x, y);
    windows.set(this.id, this);
  }

  // Moved with `translate`: the browser only slides the finished picture of
  // the window (no layout, no repaint), the cheapest move there is.
  place(x, y) {
    const { width, height } = stageSize();
    const w = this.w, h = this.h;
    this.x = Math.min(Math.max(x, 8 - w * 0.6), width - w * 0.4 - 8);
    this.y = Math.min(Math.max(y, 8), height - 48);
    this.el.style.transform = "";
    this.el.style.translate = `${Math.round(this.x)}px ${Math.round(this.y)}px`;
  }

  // Caught by its top corners: it grows or shrinks (same shape) to fill the
  // box between the hands, never smaller than a usable chat (a picture can
  // be smaller). While the hands move it is only zoomed, which costs
  // nothing; its real size (the text laid out again) comes when they let go.
  stretch(box, scale) {
    if (!this.base) {
      this.base = { w: this.w, h: this.h };
      this.el.style.transformOrigin = "0 0";
    }
    const { width, height } = stageSize();
    const { w, h } = this.base;
    const minW = this.log ? MIN_W : 120, minH = this.log ? MIN_H : 120;
    const s = Math.min(Math.max(scale, minW / w, minH / h), (width - 16) / w, (height - 16) / h);
    this.w = w * s;
    this.h = h * s;
    this.el.style.scale = s.toFixed(4);
    // Centred on the hands when it could not follow them all the way.
    this.place(box.x + (box.width - this.w) / 2, box.y);
  }

  // The hands let go: the window keeps its new size, for real.
  settle() {
    if (!this.base) return;
    this.base = null;
    this.w = Math.round(this.w);
    this.h = Math.round(this.h);
    this.el.style.scale = "";
    this.el.style.transformOrigin = "";
    this.el.style.width = `${this.w}px`;
    this.el.style.height = `${this.h}px`;
    if (this.log) this.log.scrollTop = this.log.scrollHeight;
  }

  raise() {
    this.z = ++topZ;
    this.el.style.zIndex = String(this.z);
  }

  // The mouse works too: drag the title bar.
  dragWithMouse(handle) {
    handle.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button, input")) return;
      e.preventDefault();
      const from = { x: e.clientX - this.x, y: e.clientY - this.y };
      handle.setPointerCapture(e.pointerId);
      const move = (ev) => this.place(ev.clientX - from.x, ev.clientY - from.y);
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", up);
        handle.removeEventListener("pointercancel", up);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up);
      handle.addEventListener("pointercancel", up);
    });
  }

  // Thrown away by the hand: it flies off that side, then closes.
  fling(direction) {
    if (this.flung) return;
    this.flung = true;
    const { width } = stageSize();
    const sign = direction === "left" ? -1 : 1;
    const away = sign > 0 ? width - this.x + 40 : this.x + this.w + 40;
    this.el.classList.remove("grabbed", "hover");
    this.el.classList.add("flung");
    this.el.style.transform = `translateX(${Math.round(sign * away)}px) rotate(${sign * 12}deg) scale(0.9)`;
    setTimeout(() => this.close(), 380);
  }

  close() {
    Hands.tracker.forget(this.id);
    windows.delete(this.id);
    this.el.remove();
  }
}

class ChatWindow extends FloatWindow {
  constructor(x, y, w, h) {
    const el = $("chat-template").content.firstElementChild.cloneNode(true);
    super(el, x, y, w, h, el.querySelector(".cw-head"));
    this.conversationId = null;
    this.log = this.el.querySelector(".cw-log");
    this.input = this.el.querySelector(".cw-input");
    this.send = this.el.querySelector(".cw-send");
    this.el.querySelector(".cw-form").addEventListener("submit", (e) => {
      e.preventDefault();
      this.ask();
    });
    this.input.focus({ preventScroll: true });
  }

  add(role, text) {
    this.log.querySelector(".cw-hint")?.remove();
    const p = document.createElement("p");
    p.className = `msg ${role}`;
    p.textContent = text;
    this.log.append(p);
    this.log.scrollTop = this.log.scrollHeight;
    return p;
  }

  async ask() {
    const text = this.input.value.trim();
    if (!text || this.send.disabled) return;
    this.input.value = "";
    this.send.disabled = true;
    // Typed here: the answer is only written, never said (as on the Voice
    // page). Kept for the tab so a page the answer moves to stays silent too.
    sessionStorage.setItem("rubai.typed", "1");
    Rubai.stopSpeaking();
    this.add("user", text);
    const bubble = this.add("assistant", "");
    bubble.classList.add("thinking");
    try {
      await (queue = queue.then(() => this.answer(text, bubble)).catch(() => {}));
    } finally {
      bubble.classList.remove("thinking");
      this.send.disabled = false;
      this.input.focus({ preventScroll: true });
    }
  }

  async answer(text, bubble) {
    // Each window is its own conversation, saved in the Conversations panel.
    if (this.conversationId === null) {
      const title = text.length > 60 ? `${text.slice(0, 57)}…` : text;
      const res = await fetch("/api/conversations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });
      if (res.ok) {
        this.conversationId = (await res.json()).id;
        this.el.querySelector(".cw-title").textContent = title;
      }
    }
    // Shown as it is written. A typed question gets a written answer only.
    let written = "";
    const speaker = {
      feed: (chunk) => {
        written += chunk;
        bubble.textContent = written;
        this.log.scrollTop = this.log.scrollHeight;
      },
      stop: () => {},
    };
    const done = await Rubai.chat(
      text,
      { conversation_id: this.conversationId, screen: `page=vision; windows=${windows.size}` },
      { speaker, handlers: {}, home: "/" },
    );
    if (done.left) return;
    if (done.type === "done") {
      bubble.textContent = done.reply || written || "…";
    } else {
      bubble.remove();
      this.add("error", done.detail || "No answer.");
    }
    this.log.scrollTop = this.log.scrollHeight;
  }
}

// One question at a time: the brain answers in order.
let queue = Promise.resolve();

// ------------------------------------------------------------ pictures
// A picture found on the web by app_picture, where the hands made a circle.
// It keeps the other results of its search: "another one" shows the next.
class PictureWindow extends FloatWindow {
  constructor(x, y, size, pictures, query) {
    const el = $("picture-template").content.firstElementChild.cloneNode(true);
    super(el, x, y, size, size);
    this.img = el.querySelector("img");
    this.caption = el.querySelector("figcaption");
    // Some sites refuse pictures shown elsewhere: try the next one.
    this.img.addEventListener("error", () => this.next(true));
    this.img.addEventListener("load", () => el.classList.add("loaded"));
    this.img.addEventListener("dragstart", (e) => e.preventDefault());
    this.show(pictures, query);
  }

  // New pictures in this window (a new search, or "replace it with...").
  show(pictures, query) {
    this.pictures = pictures.slice();
    this.img.alt = query;
    this.next(true);
  }

  // The next result. broken: the current one failed to load.
  next(broken = false) {
    const picture = this.pictures.shift();
    if (!picture) {
      if (broken) {
        this.close();
        tellAssistant("No picture could be loaded.", true);
      } else tellAssistant("No other picture for that.", true);
      return;
    }
    this.el.classList.remove("loaded");
    this.caption.textContent = picture.title || this.img.alt;
    this.img.src = picture.url;
    this.raise();
  }
}

// "This picture": the one on top (the last shown or touched).
function topPicture() {
  let best = null;
  for (const win of windows.values()) {
    if (win instanceof PictureWindow && !win.flung && (!best || win.z > best.z)) best = win;
  }
  return best;
}

function pictureCount() {
  let n = 0;
  for (const win of windows.values()) if (win instanceof PictureWindow && !win.flung) n += 1;
  return n;
}

function showPicture(cmd) {
  const pictures = (cmd.pictures || []).filter((p) => p && /^https:\/\//.test(p.url));
  if (!pictures.length) return;
  const target = cmd.replace ? topPicture() : null;
  if (target) {
    target.show(pictures, cmd.query || "");
    if (spot) onCircle(spot);
    return;
  }
  const { width, height } = stageSize();
  const box = spot || { x: width / 2 - 140, y: height / 2 - 140, width: 280, height: 280 };
  const size = Math.min(Math.max(box.width, 200), width - 16, height - 16);
  const x = box.x + box.width / 2 - size / 2, y = box.y + box.height / 2 - size / 2;
  new PictureWindow(x, y, size, pictures, cmd.query || "");
  spot = null;
}

// "Close it", "close them all", "show me another one".
function pictureAction(cmd) {
  const target = topPicture();
  if (cmd.action === "close_all") {
    for (const win of [...windows.values()]) if (win instanceof PictureWindow) win.close();
  } else if (!target) {
    tellAssistant("There is no picture on the screen.", true);
  } else if (cmd.action === "close") {
    target.fling(target.x + target.w / 2 < stageSize().width / 2 ? "left" : "right");
  } else if (cmd.action === "another") {
    target.next();
  }
}

// ------------------------------------------------------------ voice assistant
// Two claps (or Space): R.U.B.A.I wakes up and keeps listening, answer after
// answer, until two more claps (or Escape) put it back to sleep. A spinning
// logo in the corner says so. While it is awake, a circle made with both
// hands marks where a picture goes.
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const assistant = $("assistant");
const assistantText = $("assistant-text");
const assistantLabel = $("assistant-label");
const circleMark = $("circle-mark");
const clapBtn = $("toggle-clap");
const LABELS = { listening: "Listening…", thinking: "Thinking…", speaking: "Speaking…", idle: "" };
// Errors after which listening again would fail the same way.
const FATAL = new Set(["not-allowed", "service-not-allowed", "audio-capture", "language-not-supported"]);
let language = "fr-FR";
let awake = false; // between two double claps
let voiceState = "idle"; // idle | listening | thinking | speaking
let clap = null;
let spot = null; // the circle the hands made while the assistant was on
let recognition = null;
let recorder = null;
let speaking = null; // the voice saying the current answer
let failures = 0; // speech recognition errors in a row
let hideTimer = 0;

fetch("/api/health")
  .then((r) => r.json())
  .then((h) => {
    if (h.language) language = h.language;
    document.documentElement.dataset.lang = language;
  })
  .catch(() => {});

function setVoice(state, text) {
  voiceState = state;
  clearTimeout(hideTimer);
  assistant.dataset.state = state;
  assistantLabel.textContent = LABELS[state];
  if (text !== undefined) assistantText.textContent = text;
  if (state !== "idle") assistant.hidden = false;
  // The circle gesture is on only while R.U.B.A.I is awake.
  Hands.tracker.o.circles = state !== "idle";
  if (state === "idle") {
    spot = null;
    hideTimer = setTimeout(() => (assistant.hidden = true), assistantText.textContent ? 4000 : 0);
  }
}

function tellAssistant(text, stay) {
  assistantText.textContent = text;
  if (stay && voiceState === "idle") {
    assistant.hidden = false;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => (assistant.hidden = true), 4000);
  }
}

// Two claps: awake if asleep, asleep if awake.
function toggle() {
  if (awake) sleep();
  else wake();
}

function wake() {
  if (awake) return;
  awake = true;
  failures = 0;
  Rubai.stopSpeaking();
  listen();
}

function sleep(text = "") {
  awake = false;
  if (recognition) recognition.abort();
  recognition = null;
  if (recorder && recorder.state !== "inactive") recorder.stop();
  if (speaking) speaking.stop();
  speaking = null;
  Rubai.stopSpeaking();
  setVoice("idle", text);
}

// One sentence: Chrome and Edge use the browser's speech recognition (it
// stops by itself at the end of the sentence); Brave (or "local" in the
// settings) records, stops after a silence, and Whisper writes it down.
// Silence or nothing understood: it just listens again.
function listen() {
  if (!awake) return;
  setVoice("listening", "");
  const choice = localStorage.getItem("rubai.stt") || "auto";
  if (!SpeechRecognition || navigator.brave || choice === "local") {
    record();
    return;
  }
  let heard = "";
  let error = "";
  const rec = new SpeechRecognition();
  recognition = rec;
  rec.lang = language;
  rec.interimResults = true;
  rec.continuous = false;
  rec.onresult = (e) => {
    heard = [...e.results].map((r) => r[0].transcript).join(" ").trim();
    assistantText.textContent = heard;
  };
  rec.onerror = (e) => (error = e.error || "");
  rec.onend = () => {
    clearTimeout(giveUp);
    if (recognition !== rec) return; // put to sleep meanwhile
    recognition = null;
    if (!awake) return;
    if (heard) {
      failures = 0;
      send(heard);
      return;
    }
    // "no-speech" and "aborted" are the normal silence: listen again.
    const failed = error && error !== "no-speech" && error !== "aborted";
    failures = failed ? failures + 1 : 0;
    if (FATAL.has(error) || failures >= 3) {
      sleep(error === "network" ? "Speech recognition needs the Internet." : `The microphone stopped (${error}).`);
      return;
    }
    setTimeout(listen, failed ? 800 : 150);
  };
  // The browser stops at the end of the sentence; never one endless turn.
  const giveUp = setTimeout(() => rec.stop(), 15000);
  rec.start();
}

// Space while listening: send what was heard right away.
function finishListening() {
  if (recognition) recognition.stop();
  else if (recorder && recorder.state !== "inactive") recorder.stop();
}

async function record() {
  let stream = clap && clap.stream;
  let own = false;
  try {
    if (!stream) {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      own = true;
    }
  } catch {
    sleep("The microphone is not available.");
    return;
  }
  const chunks = [];
  const rec = new MediaRecorder(stream);
  recorder = rec;
  rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  rec.onstop = async () => {
    clearInterval(watch);
    if (own) stream.getTracks().forEach((t) => t.stop());
    if (recorder === rec) recorder = null;
    if (!awake) return;
    if (!spoke) return listen();
    try {
      const form = new FormData();
      form.append("audio", new Blob(chunks, { type: rec.mimeType || "audio/webm" }), "recording.webm");
      const res = await fetch("/api/transcribe", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Transcription failed.");
      if (!awake) return;
      if ((data.text || "").trim()) send(data.text);
      else listen();
    } catch (err) {
      sleep(err.message);
    }
  };
  // Stops 1.2 s after you stop talking (or after 15 s); 8 s of silence:
  // starts a fresh recording.
  const began = performance.now();
  let spoke = false;
  let lastLoud = began;
  const watch = setInterval(() => {
    const now = performance.now();
    if (clap && clap.level > 0.03) {
      spoke = true;
      lastLoud = now;
    }
    const done = !clap || (spoke ? now - lastLoud > 1200 : now - began > 8000) || now - began > 15000;
    if (done && rec.state !== "inactive") rec.stop();
  }, 100);
  rec.start();
}

async function send(text) {
  text = (text || "").trim();
  if (!text || !awake) return listen();
  setVoice("thinking", text);
  sessionStorage.removeItem("rubai.typed"); // spoken question, spoken answer
  // Told to the AI with the question: where a picture goes, what is shown.
  const circle = spot ? "yes (app_picture puts a web picture there)" : "no";
  const screen = `page=vision; hands circle=${circle}; pictures=${pictureCount()}; windows=${windows.size}`;
  const speaker = Rubai.readAloud() ? Rubai.liveSay() : null;
  speaking = speaker;
  const done = await Rubai.chat(text, { screen }, { speaker, handlers, home: "/" }).catch((err) => ({
    type: "error",
    detail: err.message,
  }));
  if (done.left || !awake) return;
  if (done.type !== "done") {
    if (speaker) speaker.stop();
    speaking = null;
    tellAssistant(done.detail || "Something went wrong.");
    setTimeout(listen, 1500);
    return;
  }
  setVoice("speaking", done.reply || "");
  if (speaker) await speaker.finish();
  if (speaking === speaker) speaking = null;
  // Then it listens again, until two claps put it to sleep.
  if (awake && voiceState === "speaking") listen();
}

// The circle the hands are making, then the spot it marked.
function drawCircle(state) {
  const live = Hands.tracker.o.circles ? state.circle : null;
  const box = live || spot;
  circleMark.hidden = !box;
  if (!box) return;
  circleMark.classList.toggle("set", !live || state.circleProgress >= 1);
  circleMark.style.transform = `translate(${box.x}px, ${box.y}px)`;
  circleMark.style.width = circleMark.style.height = `${box.width}px`;
  circleMark.style.setProperty("--progress", (live ? state.circleProgress : 1).toFixed(3));
}

function onCircle(box) {
  spot = box;
  // The picture on top moves to the new circle (a new one asked for will
  // go there instead, see showPicture).
  const target = topPicture();
  if (target && voiceState !== "thinking") {
    target.place(box.x + box.width / 2 - target.w / 2, box.y + box.height / 2 - target.w / 2);
    target.raise();
    spot = null;
  }
}

// ------------------------------------------------------------ claps
function clapOn() {
  return localStorage.getItem("rubai.vision.clap") !== "off";
}

function showClap() {
  const on = clapOn();
  clapBtn.setAttribute("aria-pressed", String(on));
  clapBtn.textContent = !on ? "Clap ×2: off" : clap && clap.asleep ? "Clap ×2: click to wake" : "Clap ×2: on";
}

async function startClap() {
  if (clap || !clapOn() || !window.RubaiClap) return showClap();
  try {
    // Two claps also put it back to sleep, even while it talks.
    clap = await RubaiClap.listen(toggle);
  } catch {
    clap = null;
    tellAssistant("No microphone: claps are off. Space wakes R.U.B.A.I too.", true);
  }
  showClap();
}

function stopClap() {
  if (clap) clap.stop();
  clap = null;
  showClap();
}

// The browser keeps sound asleep until a real click or key press.
for (const type of ["pointerdown", "keydown"]) {
  addEventListener(type, () => {
    if (clap && clap.asleep) clap.resume().then(showClap);
  });
}

const handlers = { vision_image: showPicture, vision_picture: pictureAction };

// ------------------------------------------------------------ wiring
Hands.configure({ frames: true });
Hands.resolve = resolve;
Hands.windows = windowRects;
Hands.onHands = onHands;
Hands.onGesture = onGesture;
Hands.onStop = stopped;
setMini(localStorage.getItem("rubai.vision.mini") === "1");

startBtn.addEventListener("click", start);
$("stop").addEventListener("click", () => Hands.stop());
$("fullscreen").addEventListener("click", () => Hands.fullscreen());
miniBtn.addEventListener("click", () => setMini(!stage.classList.contains("mini")));
$("new-chat").addEventListener("click", () => {
  const { width, height } = stageSize();
  openWindow({ x: width / 2 - 180, y: height / 2 - 150, width: 360, height: 300 });
});
$("toggle-video").addEventListener("click", (e) => {
  const hidden = stage.classList.toggle("no-video");
  e.currentTarget.setAttribute("aria-pressed", String(hidden));
  e.currentTarget.textContent = hidden ? "Show video" : "Hide video";
});
clapBtn.addEventListener("click", () => {
  localStorage.setItem("rubai.vision.clap", clapOn() ? "off" : "on");
  if (clapOn() && stage.classList.contains("live")) startClap();
  else stopClap();
});
// Space wakes R.U.B.A.I too (and, while it listens, sends what you said
// right away; while it talks, cuts it to listen). Escape puts it to sleep.
addEventListener("keydown", (e) => {
  if (e.repeat || e.target.closest("input, textarea, select, button, [contenteditable]")) return;
  if (e.code === "Escape" && awake) return sleep();
  if (e.code !== "Space") return;
  e.preventDefault();
  if (!awake) wake();
  else if (voiceState === "listening") finishListening();
  else if (voiceState === "speaking") {
    if (speaking) speaking.stop();
    speaking = null;
    listen();
  }
});
window.addEventListener("resize", resizeCanvas);

// Hand control was on in this tab: start again without asking.
if (Hands.remembered()) start();

// Sent here by a voice command: say the rest of the answer.
Rubai.resume(handlers, "/", (reply) => Rubai.readAloud() && Rubai.speak(reply), () => {});

// For tests and the console.
window.rubaiVision = {
  windows,
  openWindow,
  wake,
  sleep,
  toggle,
  send,
  pictureAction,
  showPicture,
  onCircle,
  get state() {
    return voiceState;
  },
  get clap() {
    return clap;
  },
};
