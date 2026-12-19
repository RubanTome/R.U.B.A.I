// The Vision page: R.U.B.A.I watches your hands through the webcam.
//
// MediaPipe Hands (Google) finds 21 points on each hand, right here in the
// browser (WebAssembly + GPU). The camera image never leaves the computer
// and the gestures cost no token: only the chat messages reach the AI.
//   - frame a rectangle with both hands: a chat window opens there
//   - point at a window and rest a moment: it follows your finger
// The gesture rules live in vision-gestures.js.

const MEDIAPIPE = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0";
const MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";
const FINGERTIPS = new Set([4, 8, 12, 16, 20]);
const MIN_W = 280;
const MIN_H = 220;

const $ = (id) => document.getElementById(id);
const stage = $("stage");
const video = $("video");
const canvas = $("overlay");
const ctx = canvas.getContext("2d");
const layer = $("windows");
const banner = $("banner");
const startBtn = $("start");
const introStatus = $("intro-status");

let landmarker = null;
let connections = [];
let stream = null;
let running = false;
let lastVideoTime = -1;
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

// MediaPipe gives points in 0..1 of the camera image. The video is shown
// mirrored and cropped to fill the stage (object-fit: cover): map the same way.
function toScreen(points) {
  const { width, height } = stageSize();
  const vw = video.videoWidth || width;
  const vh = video.videoHeight || height;
  const scale = Math.max(width / vw, height / vh);
  const w = vw * scale, h = vh * scale;
  const ox = (width - w) / 2, oy = (height - h) / 2;
  return points.map((p) => ({ x: ox + (1 - p.x) * w, y: oy + p.y * h }));
}

function resizeCanvas() {
  const { width, height } = stageSize();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  for (const win of windows.values()) win.place(win.x, win.y);
}

// ------------------------------------------------------------ MediaPipe
async function loadLandmarker() {
  if (landmarker) return landmarker;
  introStatus.textContent = "Loading hand tracking…";
  const { FilesetResolver, HandLandmarker } = await import(`${MEDIAPIPE}/vision_bundle.mjs`);
  const files = await FilesetResolver.forVisionTasks(`${MEDIAPIPE}/wasm`);
  const options = (delegate) => ({
    baseOptions: { modelAssetPath: MODEL, delegate },
    runningMode: "VIDEO",
    numHands: 2,
    minHandDetectionConfidence: 0.6,
    minHandPresenceConfidence: 0.6,
    minTrackingConfidence: 0.5,
  });
  try {
    landmarker = await HandLandmarker.createFromOptions(files, options("GPU"));
  } catch {
    landmarker = await HandLandmarker.createFromOptions(files, options("CPU"));
  }
  connections = HandLandmarker.HAND_CONNECTIONS;
  return landmarker;
}

async function start() {
  showError("");
  startBtn.disabled = true;
  try {
    introStatus.textContent = "Asking for the camera…";
    stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" },
      audio: false,
    });
    video.srcObject = stream;
    await video.play();
    await loadLandmarker();
  } catch (e) {
    stop();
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
  running = true;
  stage.classList.add("live");
  $("hud").hidden = false;
  resizeCanvas();
  requestAnimationFrame(loop);
}

function stop() {
  running = false;
  if (stream) for (const track of stream.getTracks()) track.stop();
  stream = null;
  video.srcObject = null;
  lastVideoTime = -1;
  tracker.reset();
  markWindows();
  stage.classList.remove("live");
  $("hud").hidden = true;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
}

// ------------------------------------------------------------ the loop
const tracker = new RubaiGestures.GestureTracker({ hitTest: windowAt });

function loop() {
  if (!running) return;
  const now = performance.now();
  if (video.readyState >= 2 && video.currentTime !== lastVideoTime) {
    lastVideoTime = video.currentTime;
    let result = null;
    try {
      result = landmarker.detectForVideo(video, now);
    } catch (e) {
      console.warn("Hand tracking frame skipped:", e);
    }
    track((result?.landmarks || []).map(toScreen), now);
  }
  requestAnimationFrame(loop);
}

// hands: 21 screen points per hand.
function track(hands, now) {
  for (const event of tracker.update(hands, now, stageSize())) onGesture(event);
  markWindows();
  draw(hands, tracker.state);
  showHud(hands.length, now);
}

function showHud(count, now) {
  frames += 1;
  if (now - fpsSince >= 1000) {
    $("hud-fps").textContent = String(Math.round((frames * 1000) / (now - fpsSince)));
    frames = 0;
    fpsSince = now;
  }
  $("hud-hands").textContent = count === 0 ? "No hands" : count === 1 ? "1 hand" : "2 hands";
  $("hud-dot").classList.toggle("on", count > 0);
}

// ------------------------------------------------------------ drawing
function draw(hands, state) {
  const { width, height } = stageSize();
  ctx.clearRect(0, 0, width, height);

  // The skeleton: thin light lines, joints, bright fingertips.
  for (const points of hands) {
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(159, 225, 255, 0.55)";
    ctx.shadowColor = "rgba(47, 168, 255, 0.9)";
    ctx.shadowBlur = 8;
    ctx.beginPath();
    for (const { start, end } of connections) {
      ctx.moveTo(points[start].x, points[start].y);
      ctx.lineTo(points[end].x, points[end].y);
    }
    ctx.stroke();
    points.forEach((p, i) => {
      const tip = FINGERTIPS.has(i);
      ctx.beginPath();
      ctx.arc(p.x, p.y, tip ? 6 : 3, 0, Math.PI * 2);
      ctx.fillStyle = tip ? "#e8f7ff" : "rgba(47, 168, 255, 0.95)";
      ctx.shadowBlur = tip ? 16 : 6;
      ctx.fill();
    });
  }
  ctx.shadowBlur = 0;

  // The frame being held: corners that close in, and a fill as it charges.
  if (state.frame) drawFrame(state.frame, state.progress);

  // The finger cursor: a ring that fills while resting on a window.
  if (state.cursor) {
    const { x, y } = state.cursor;
    ctx.lineWidth = 2;
    ctx.strokeStyle = state.grabbed !== null ? "#5cf2c0" : "rgba(232, 242, 255, 0.85)";
    ctx.beginPath();
    ctx.arc(x, y, 14, 0, Math.PI * 2);
    ctx.stroke();
    if (state.dwell > 0) {
      ctx.lineWidth = 4;
      ctx.strokeStyle = "#5cf2c0";
      ctx.beginPath();
      ctx.arc(x, y, 14, -Math.PI / 2, -Math.PI / 2 + state.dwell * Math.PI * 2);
      ctx.stroke();
    }
  }
}

function drawFrame(box, progress) {
  const { x, y, width: w, height: h } = box;
  const len = Math.min(w, h) * 0.22;
  ctx.fillStyle = `rgba(47, 168, 255, ${0.05 + progress * 0.18})`;
  ctx.fillRect(x, y, w, h);
  ctx.lineWidth = 3;
  ctx.strokeStyle = progress > 0 ? "#9fe1ff" : "rgba(159, 225, 255, 0.4)";
  ctx.shadowColor = "rgba(47, 168, 255, 0.9)";
  ctx.shadowBlur = 12;
  ctx.beginPath();
  for (const [cx, cy, dx, dy] of [[x, y, 1, 1], [x + w, y, -1, 1], [x, y + h, 1, -1], [x + w, y + h, -1, -1]]) {
    ctx.moveTo(cx + dx * len, cy);
    ctx.lineTo(cx, cy);
    ctx.lineTo(cx, cy + dy * len);
  }
  ctx.stroke();
  if (progress > 0) {
    ctx.beginPath();
    ctx.moveTo(x, y + h + 10);
    ctx.lineTo(x + w * progress, y + h + 10);
    ctx.stroke();
  }
  ctx.shadowBlur = 0;
}

// ------------------------------------------------------------ chat windows
const windows = new Map();
let nextId = 1;
let topZ = 1;

function windowAt(x, y) {
  let best = null;
  for (const win of windows.values()) {
    const { x: wx, y: wy } = win;
    const { offsetWidth: w, offsetHeight: h } = win.el;
    if (x >= wx && x <= wx + w && y >= wy && y <= wy + h && (!best || win.z > best.z)) best = win;
  }
  return best ? best.id : null;
}

function markWindows() {
  const { grabbed, cursor } = tracker.state;
  const hover = cursor && grabbed === null ? windowAt(cursor.x, cursor.y) : null;
  for (const win of windows.values()) {
    win.el.classList.toggle("grabbed", win.id === grabbed);
    win.el.classList.toggle("hover", win.id === hover);
  }
}

function onGesture(event) {
  if (event.type === "frame") openWindow(event.box);
  const win = windows.get(event.id);
  if (event.type === "grab" && win) {
    win.raise();
    win.offset = { x: win.x - event.x, y: win.y - event.y };
  } else if (event.type === "move" && win) {
    win.place(event.x + win.offset.x, event.y + win.offset.y);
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

  close() {
    tracker.forget(this.id);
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
    // Shown as it is written, and said aloud if the voice is on.
    let written = "";
    const voice = Rubai.readAloud() ? Rubai.liveSay() : null;
    const speaker = {
      feed: (chunk) => {
        written += chunk;
        bubble.textContent = written;
        this.log.scrollTop = this.log.scrollHeight;
        if (voice) voice.feed(chunk);
      },
      stop: () => voice && voice.stop(),
    };
    const done = await Rubai.chat(
      text,
      { conversation_id: this.conversationId, screen: `page=vision; windows=${windows.size}` },
      { speaker, handlers: {}, home: "/" },
    );
    if (done.left) return;
    if (voice) voice.finish();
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
startBtn.addEventListener("click", start);
$("stop").addEventListener("click", stop);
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
window.addEventListener("pagehide", stop);

// Sent here by a voice command: say the rest of the answer.
Rubai.resume({}, "/", (reply) => Rubai.speak(reply), () => {});

// For tests and the console.
window.rubaiVision = { tracker, windows, openWindow, track };
