// The Vision page: R.U.B.A.I watches your hands through the webcam.
//
// MediaPipe Hands finds 21 points on each hand, right here in the browser
// (hands.js). The camera image never leaves the computer and the gestures
// cost no token: only the chat messages reach the AI.
//   - frame a rectangle with both hands: a chat window opens there
//   - point at a window and rest a moment: it follows your finger
//   - throw a held window hard to the left or the right: it closes
//   - frame a rectangle over an open window: it stretches or shrinks with
//     your hands
//   - point at a button or a link and rest a moment: it is clicked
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
}

function stopped() {
  stage.classList.remove("live");
  $("hud").hidden = true;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  markWindows();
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
  const now = performance.now();
  frames += 1;
  if (now - fpsSince >= 1000) {
    $("hud-fps").textContent = String(Math.round((frames * 1000) / (now - fpsSince)));
    $("hud-engine").textContent = `${Hands.delegate || "…"} · ${Math.round(Hands.detectMs)} ms`;
    frames = 0;
    fpsSince = now;
  }
  const count = hands.length;
  $("hud-hands").textContent = count === 0 ? "No hands" : count === 1 ? "1 hand" : "2 hands";
  $("hud-dot").classList.toggle("on", count > 0);
}

// ------------------------------------------------------------ chat windows
const windows = new Map();
let nextId = 1;
let topZ = 1;

function windowAt(x, y) {
  let best = null;
  for (const win of windows.values()) {
    if (win.flung) continue;
    const { x: wx, y: wy } = win;
    const { offsetWidth: w, offsetHeight: h } = win.el;
    if (x >= wx && x <= wx + w && y >= wy && y <= wy + h && (!best || win.z > best.z)) best = win;
  }
  return best ? best.id : null;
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
  if (event.type === "click") return;
  const win = windows.get(event.id);
  if (event.type === "grab" && win) {
    win.raise();
    win.offset = { x: win.x - event.x, y: win.y - event.y };
  } else if (event.type === "move" && win) {
    win.place(event.x + win.offset.x, event.y + win.offset.y);
  } else if (event.type === "fling" && win) {
    win.fling(event.direction);
  } else if (event.type === "resize" && win) {
    win.raise();
    win.resize(event.box);
  }
}

function openWindow(box) {
  const { width, height } = stageSize();
  const w = Math.min(Math.max(box.width, MIN_W), width - 16);
  const h = Math.min(Math.max(box.height, MIN_H), height - 16);
  // Keep the window centred on the frame when it had to grow.
  const win = new ChatWindow(box.x + (box.width - w) / 2, box.y + (box.height - h) / 2, w, h);
  windows.set(win.id, win);
  return win;
}

class ChatWindow {
  constructor(x, y, w, h) {
    this.id = nextId++;
    this.conversationId = null;
    this.offset = { x: 0, y: 0 };
    this.el = $("chat-template").content.firstElementChild.cloneNode(true);
    this.el.style.width = `${Math.round(w)}px`;
    this.el.style.height = `${Math.round(h)}px`;
    this.log = this.el.querySelector(".cw-log");
    this.input = this.el.querySelector(".cw-input");
    this.send = this.el.querySelector(".cw-send");
    this.el.querySelector(".cw-close").addEventListener("click", () => this.close());
    this.el.querySelector(".cw-form").addEventListener("submit", (e) => {
      e.preventDefault();
      this.ask();
    });
    this.el.addEventListener("pointerdown", () => this.raise());
    this.dragWithMouse(this.el.querySelector(".cw-head"));
    layer.append(this.el);
    this.raise();
    this.place(x, y);
    this.input.focus({ preventScroll: true });
  }

  place(x, y) {
    const { width, height } = stageSize();
    const w = this.el.offsetWidth, h = this.el.offsetHeight;
    this.x = Math.min(Math.max(x, 8 - w * 0.6), width - w * 0.4 - 8);
    this.y = Math.min(Math.max(y, 8), height - 48);
    this.el.style.transform = "";
    this.el.style.left = `${Math.round(this.x)}px`;
    this.el.style.top = `${Math.round(this.y)}px`;
  }

  // Fills the box framed by the hands, never smaller than a usable chat.
  resize(box) {
    const { width, height } = stageSize();
    const w = Math.min(Math.max(box.width, MIN_W), width - 16);
    const h = Math.min(Math.max(box.height, MIN_H), height - 16);
    this.el.style.width = `${Math.round(w)}px`;
    this.el.style.height = `${Math.round(h)}px`;
    this.place(box.x + (box.width - w) / 2, box.y + (box.height - h) / 2);
    this.log.scrollTop = this.log.scrollHeight;
  }

  raise() {
    this.z = ++topZ;
    this.el.style.zIndex = String(this.z);
  }

  // The mouse works too: drag the title bar.
  dragWithMouse(handle) {
    handle.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button")) return;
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
    const away = sign > 0 ? width - this.x + 40 : this.x + this.el.offsetWidth + 40;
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

// ------------------------------------------------------------ wiring
Hands.configure({ frames: true });
Hands.resolve = resolve;
Hands.windowAt = windowAt;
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
window.addEventListener("resize", resizeCanvas);

// Hand control was on in this tab: start again without asking.
if (Hands.remembered()) start();

// Sent here by a voice command: say the rest of the answer.
Rubai.resume({}, "/", (reply) => Rubai.readAloud() && Rubai.speak(reply), () => {});

// For tests and the console.
window.rubaiVision = { windows, openWindow };
