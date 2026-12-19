/* Hand control, on every page of R.U.B.A.I.

   Started from the Vision page, it follows you from page to page (for this
   browser tab): the camera shrinks to a small window in a corner, your index
   finger moves a cursor over the app, and resting it on a button or a link
   clicks it.

   MediaPipe Hands runs here in the browser: the camera image never leaves
   the computer and no gesture reaches the AI (0 token). The gesture rules
   live in vision-gestures.js.

   window.RubaiHands:
     start() / stop()          the camera and the tracking (remembered for the tab)
     layout(mode, stage)       "corner" (default) or "full": the video fills `stage`
     resolve = (x, y) => ...   what the finger points at (see defaultResolve)
     onHands(hands, state)     called each frame with the hands in screen pixels
     onGesture(event)          frame / grab / move / release / click
     fullscreen()              toggle the browser's full screen */
(function () {
  "use strict";

  const MEDIAPIPE = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0";
  const MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";
  const KEY = "rubai.hands";
  const CLICKABLE = 'a[href], button, input, select, textarea, summary, label[for], [role="button"], [role="tab"], [role="link"], [role="option"], [role="switch"]';

  let landmarker = null;
  let connections = [];
  let stream = null;
  let running = false;
  let lastVideoTime = -1;
  let mode = "corner";
  let stage = null;
  let tracker = null;

  // ---------------------------------------------------------- elements
  const video = document.createElement("video");
  video.className = "hands-video";
  video.muted = true;
  video.playsInline = true;

  // The corner window: the camera, small, with the hands drawn on it.
  const corner = document.createElement("aside");
  corner.className = "hands-corner";
  corner.hidden = true;
  corner.setAttribute("aria-label", "Hand control camera");
  corner.innerHTML =
    '<canvas class="hands-mini" aria-hidden="true"></canvas>' +
    '<div class="hands-tools">' +
    '<button type="button" data-hands="corner" title="Move to another corner" aria-label="Move to another corner">⇲</button>' +
    '<button type="button" data-hands="fullscreen" title="Full screen" aria-label="Full screen">⛶</button>' +
    '<button type="button" data-hands="stop" title="Stop hand control" aria-label="Stop hand control">✕</button>' +
    "</div>";
  const CORNERS = ["br", "bl", "tl", "tr"];
  corner.dataset.at = CORNERS.includes(localStorage.getItem("rubai.hands.corner")) ? localStorage.getItem("rubai.hands.corner") : "br";
  const mini = corner.querySelector("canvas");
  const miniCtx = mini.getContext("2d");

  // The cursor, above everything, never in the way of the mouse.
  const overlay = document.createElement("canvas");
  overlay.className = "hands-cursor";
  overlay.setAttribute("aria-hidden", "true");
  const ctx = overlay.getContext("2d");

  const toast = document.createElement("div");
  toast.className = "hands-toast";
  toast.setAttribute("role", "status");
  toast.hidden = true;
  let toastTimer = 0;

  function say(text) {
    toast.textContent = text;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast.hidden = true), 4000);
  }

  const css = document.createElement("style");
  css.textContent = `
    .hands-cursor { position: fixed; inset: 0; width: 100vw; height: 100vh; z-index: 2147483000; pointer-events: none; }
    .hands-corner {
      position: fixed; z-index: 2147482000;
      width: clamp(180px, 20vw, 280px); aspect-ratio: 16 / 9;
      border-radius: 18px; overflow: hidden;
      background: rgba(5, 11, 26, 0.6);
      border: 1px solid rgba(255, 255, 255, 0.16);
      box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3), 0 14px 40px -12px rgba(0, 4, 20, 0.8), 0 0 24px rgba(47, 168, 255, 0.25);
    }
    .hands-corner[data-at="br"] { right: 16px; bottom: 16px; }
    .hands-corner[data-at="bl"] { left: 16px; bottom: 40px; }
    .hands-corner[data-at="tl"] { left: 16px; top: 84px; }
    .hands-corner[data-at="tr"] { right: 16px; top: 84px; }
    .hands-corner .hands-video, .hands-corner .hands-mini { position: absolute; inset: 0; width: 100%; height: 100%; }
    .hands-video { object-fit: cover; transform: scaleX(-1); }
    .hands-corner .hands-video { filter: saturate(0.8) brightness(0.85); }
    .hands-tools { position: absolute; top: 6px; right: 6px; display: flex; gap: 4px; }
    .hands-tools button {
      width: 26px; height: 26px; border: 0; border-radius: 50%;
      background: rgba(5, 11, 26, 0.55); color: #e8f2ff; font: 14px/1 system-ui, sans-serif; cursor: pointer;
    }
    .hands-tools button:hover { background: rgba(47, 168, 255, 0.45); }
    .hands-toast {
      position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); z-index: 2147483001;
      padding: 8px 16px; border-radius: 999px; color: #e8f2ff; font: 14px/1.4 system-ui, sans-serif;
      background: rgba(10, 20, 46, 0.85); border: 1px solid rgba(255, 255, 255, 0.16);
    }
    .hands-hit { outline: 2px solid #5cf2c0 !important; outline-offset: 2px; }
  `;

  function mountChrome() {
    if (!css.isConnected) document.head.append(css);
    for (const el of [corner, overlay, toast]) if (!el.isConnected) document.body.append(el);
  }

  // ---------------------------------------------------------- layout
  function layout(next, stageEl) {
    mode = next === "full" ? "full" : "corner";
    if (stageEl) stage = stageEl;
    if (mode === "full" && stage) stage.prepend(video);
    else corner.prepend(video);
    corner.hidden = !running || mode === "full";
    if (!corner.hidden) sizeMini();
  }

  function sizeMini() {
    const ratio = window.devicePixelRatio || 1;
    mini.width = Math.round(corner.clientWidth * ratio);
    mini.height = Math.round(corner.clientHeight * ratio);
    miniCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
  }

  function sizeOverlay() {
    const ratio = window.devicePixelRatio || 1;
    overlay.width = Math.round(innerWidth * ratio);
    overlay.height = Math.round(innerHeight * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    if (!corner.hidden) sizeMini();
  }

  // MediaPipe gives points in 0..1 of the camera image. Map them like a
  // mirrored video filling a box (object-fit: cover).
  function mapper(width, height) {
    const vw = video.videoWidth || width;
    const vh = video.videoHeight || height;
    const scale = Math.max(width / vw, height / vh);
    const w = vw * scale, h = vh * scale;
    const ox = (width - w) / 2, oy = (height - h) / 2;
    return (points) => points.map((p) => ({ x: ox + (1 - p.x) * w, y: oy + p.y * h }));
  }

  // ---------------------------------------------------------- MediaPipe
  async function loadLandmarker() {
    if (landmarker) return landmarker;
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
    if (running) return;
    mountChrome();
    stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" },
      audio: false,
    });
    try {
      video.srcObject = stream;
      await video.play();
      await loadLandmarker();
    } catch (e) {
      stop();
      throw e;
    }
    running = true;
    sessionStorage.setItem(KEY, "on");
    layout(mode);
    sizeOverlay();
    requestAnimationFrame(loop);
  }

  function stop() {
    running = false;
    sessionStorage.removeItem(KEY);
    if (stream) for (const track of stream.getTracks()) track.stop();
    stream = null;
    video.srcObject = null;
    lastVideoTime = -1;
    if (tracker) tracker.reset();
    corner.hidden = true;
    ctx.clearRect(0, 0, overlay.width, overlay.height);
    markHit(null);
    api.onStop();
  }

  // ---------------------------------------------------------- the loop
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
      track(result?.landmarks || [], now);
    }
    requestAnimationFrame(loop);
  }

  // raw: MediaPipe hands (0..1). Also used by tests with made-up hands.
  function track(raw, now) {
    const hands = raw.map(mapper(innerWidth, innerHeight));
    for (const event of tracker.update(hands, now, { width: innerWidth, height: innerHeight })) {
      if (event.type === "click") click(event);
      api.onGesture(event);
    }
    const state = tracker.state;
    markHit(state.kind === "click" && state.cursor ? state.cursor : null);
    drawCursor(state);
    if (!corner.hidden) drawMini(raw);
    api.onHands(hands, state, raw);
  }

  // ---------------------------------------------------------- clicking
  function defaultResolve(x, y) {
    const el = document.elementFromPoint(x, y);
    const target = el && el.closest(CLICKABLE);
    if (!target || target.disabled) return null;
    return { id: target, kind: "click" };
  }

  let hit = null;
  function markHit(cursor) {
    const target = cursor ? api.resolve(cursor.x, cursor.y) : null;
    const el = target && target.kind === "click" ? target.id : null;
    if (el === hit) return;
    if (hit) hit.classList.remove("hands-hit");
    hit = el instanceof Element ? el : null;
    if (hit) hit.classList.add("hands-hit");
  }

  function click({ id: el }) {
    if (!(el instanceof Element) || !el.isConnected) return;
    if (el.matches("input:not([type=button]):not([type=submit]):not([type=checkbox]):not([type=radio]), textarea, select")) {
      el.focus();
      return;
    }
    el.click();
  }

  // ---------------------------------------------------------- drawing
  function drawCursor(state) {
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    if (state.frame) drawFrame(state.frame, state.progress);
    if (!state.cursor) return;
    const { x, y } = state.cursor;
    const grabbing = state.grabbed !== null && state.grabbed !== undefined;
    ctx.lineWidth = 2;
    ctx.strokeStyle = grabbing ? "#5cf2c0" : "rgba(232, 242, 255, 0.9)";
    ctx.shadowColor = "rgba(47, 168, 255, 0.9)";
    ctx.shadowBlur = 10;
    ctx.beginPath();
    ctx.arc(x, y, 14, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = "#e8f7ff";
    ctx.beginPath();
    ctx.arc(x, y, 3, 0, Math.PI * 2);
    ctx.fill();
    if (state.dwell > 0) {
      ctx.lineWidth = 4;
      ctx.strokeStyle = state.kind === "click" ? "#9fe1ff" : "#5cf2c0";
      ctx.beginPath();
      ctx.arc(x, y, 14, -Math.PI / 2, -Math.PI / 2 + state.dwell * Math.PI * 2);
      ctx.stroke();
    }
    ctx.shadowBlur = 0;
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

  // The hand skeleton, glowing. points: screen points of one hand.
  function drawHand(c, points, scale = 1) {
    c.lineWidth = 2 * scale;
    c.strokeStyle = "rgba(159, 225, 255, 0.6)";
    c.shadowColor = "rgba(47, 168, 255, 0.9)";
    c.shadowBlur = 8 * scale;
    c.beginPath();
    for (const { start, end } of connections) {
      c.moveTo(points[start].x, points[start].y);
      c.lineTo(points[end].x, points[end].y);
    }
    c.stroke();
    points.forEach((p, i) => {
      const tip = i % 4 === 0 && i > 0;
      c.beginPath();
      c.arc(p.x, p.y, (tip ? 6 : 3) * scale, 0, Math.PI * 2);
      c.fillStyle = tip ? "#e8f7ff" : "rgba(47, 168, 255, 0.95)";
      c.shadowBlur = (tip ? 16 : 6) * scale;
      c.fill();
    });
    c.shadowBlur = 0;
  }

  function drawMini(raw) {
    const w = corner.clientWidth, h = corner.clientHeight;
    miniCtx.clearRect(0, 0, w, h);
    const map = mapper(w, h);
    for (const hand of raw) drawHand(miniCtx, map(hand), 0.5);
  }

  // ---------------------------------------------------------- full screen
  async function fullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen({ navigationUI: "hide" });
    } catch {
      // The browser allows it only from a real click or key press.
      say("Full screen needs a real click: use the mouse, or press F11.");
    }
  }

  corner.addEventListener("click", (e) => {
    const action = e.target.closest("[data-hands]")?.dataset.hands;
    if (action === "stop") stop();
    else if (action === "fullscreen") fullscreen();
    else if (action === "corner") {
      // The next corner, so the camera never hides what you need.
      const next = CORNERS[(CORNERS.indexOf(corner.dataset.at) + 1) % CORNERS.length];
      corner.dataset.at = next;
      localStorage.setItem("rubai.hands.corner", next);
    }
  });
  window.addEventListener("resize", () => running && sizeOverlay());
  window.addEventListener("pagehide", () => {
    // Leaving the page: free the camera, but stay on for the next page.
    if (stream) for (const track of stream.getTracks()) track.stop();
  });

  const api = {
    start,
    stop,
    layout,
    fullscreen,
    track,
    drawHand,
    defaultResolve,
    get running() {
      return running;
    },
    get connections() {
      return connections;
    },
    get tracker() {
      return tracker;
    },
    remembered: () => sessionStorage.getItem(KEY) === "on",
    resolve: defaultResolve,
    onHands: () => {},
    onGesture: () => {},
    onStop: () => {},
    // frames: true on pages that open chat windows with the frame gesture.
    configure({ frames = false } = {}) {
      tracker = new RubaiGestures.GestureTracker({
        hitTest: (x, y) => api.resolve(x, y),
        options: { frames },
      });
    },
  };
  api.configure();
  window.RubaiHands = api;

  // Turned on in this tab: carry on with the camera in the corner. The
  // Vision page starts it itself, in its own layout.
  document.addEventListener("DOMContentLoaded", () => {
    if (api.remembered() && !document.body.hasAttribute("data-hands-manual")) {
      start().catch(() => {
        sessionStorage.removeItem(KEY);
      });
    }
  });
})();
