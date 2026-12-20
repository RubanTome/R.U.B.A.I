/* Hand control, on every page of R.U.B.A.I.

   Started from the Vision page, it follows you from page to page (for this
   browser tab): the camera shrinks to a small window in a corner, your index
   finger moves a cursor over the app, and resting it on a button or a link
   clicks it.

   MediaPipe Hands runs here in the browser: the camera image never leaves
   the computer and no gesture reaches the AI (0 token). The gesture rules
   live in vision-gestures.js.

   The tracking itself runs in a Web Worker (its own thread): the page keeps
   drawing, moving windows and laying out text while the next image is
   read, so the frame rate stays steady. Where a worker cannot run
   MediaPipe, it runs on the page as before.

   window.RubaiHands:
     start() / stop()          the camera and the tracking (remembered for the tab)
     layout(mode, stage)       "corner" (default) or "full": the video fills `stage`
     resolve = (x, y) => ...   what the finger points at (see defaultResolve)
     onHands(hands, state)     called each frame with the hands in screen pixels
     windows = () => [...]     the open windows {id, x, y, width, height} (pinch = resize)
     onGesture(event)          frame / grab / move / release / fling / click / resize
     fullscreen()              toggle the browser's full screen */
(function () {
  "use strict";

  const MEDIAPIPE = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0";
  const MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";
  const KEY = "rubai.hands";
  const CLICKABLE = 'a[href], button, input, select, textarea, summary, label[for], [role="button"], [role="tab"], [role="link"], [role="option"], [role="switch"]';

  let landmarker = null; // on the page (when the worker could not start)
  let worker = null; // or in a Web Worker
  let busy = false; // an image is in the worker, waiting for its hands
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

  // The cursor and the frame being held: two light DOM elements moved with
  // transforms (much cheaper than redrawing a full-screen canvas each frame),
  // above everything and never in the way of the mouse.
  const RING = 2 * Math.PI * 14;
  const cursor = document.createElement("div");
  cursor.className = "hands-cursor";
  cursor.hidden = true;
  cursor.setAttribute("aria-hidden", "true");
  cursor.innerHTML =
    '<svg viewBox="-20 -20 40 40" width="40" height="40"><circle class="hc-ring" r="14"/>' +
    `<circle class="hc-dwell" r="14" stroke-dasharray="0 ${RING}" transform="rotate(-90)"/><circle class="hc-dot" r="3"/></svg>`;
  const dwellArc = cursor.querySelector(".hc-dwell");
  const framer = document.createElement("div");
  framer.className = "hands-frame";
  framer.hidden = true;
  framer.setAttribute("aria-hidden", "true");
  framer.innerHTML = "<i></i><i></i><i></i><i></i><b></b>";
  const framerBar = framer.querySelector("b");
  // A ring on each pinching hand (thumb and index together): blue while it
  // looks for a window, green once a window is caught.
  const pinchDots = [0, 1].map(() => {
    const dot = document.createElement("div");
    dot.className = "hands-pinch";
    dot.hidden = true;
    dot.setAttribute("aria-hidden", "true");
    return dot;
  });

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
    .hands-cursor { position: fixed; left: -20px; top: -20px; width: 40px; height: 40px; z-index: 2147483000; pointer-events: none; will-change: transform; }
    .hands-cursor svg { display: block; overflow: visible; filter: drop-shadow(0 0 4px rgba(47, 168, 255, 0.9)); }
    .hands-cursor circle { fill: none; stroke-width: 2; }
    .hc-ring { stroke: rgba(232, 242, 255, 0.9); }
    .hc-dwell { stroke: #9fe1ff; stroke-width: 4; }
    .hc-dot { fill: #e8f7ff !important; stroke: none; }
    .hands-cursor.grab .hc-ring, .hands-cursor.grab .hc-dwell, .hands-cursor.kind-grab .hc-dwell { stroke: #5cf2c0; }
    .hands-pinch { position: fixed; left: -14px; top: -14px; width: 28px; height: 28px; z-index: 2147483000; pointer-events: none; will-change: transform;
      border-radius: 50%; border: 3px solid #9fe1ff; background: rgba(47, 168, 255, 0.25); box-shadow: 0 0 10px rgba(47, 168, 255, 0.9); }
    .hands-pinch.caught { border-color: #5cf2c0; background: rgba(92, 242, 192, 0.3); box-shadow: 0 0 14px rgba(92, 242, 192, 0.9); }
    .hands-frame { position: fixed; left: 0; top: 0; z-index: 2147482500; pointer-events: none; will-change: transform, width, height;
      background: rgba(47, 168, 255, var(--fill, 0.05)); }
    .hands-frame i { position: absolute; width: 22%; height: 22%; border: 0 solid #9fe1ff; box-shadow: 0 0 8px rgba(47, 168, 255, 0.8); opacity: var(--edge, 0.4); }
    .hands-frame i:nth-child(1) { left: 0; top: 0; border-width: 3px 0 0 3px; }
    .hands-frame i:nth-child(2) { right: 0; top: 0; border-width: 3px 3px 0 0; }
    .hands-frame i:nth-child(3) { left: 0; bottom: 0; border-width: 0 0 3px 3px; }
    .hands-frame i:nth-child(4) { right: 0; bottom: 0; border-width: 0 3px 3px 0; }
    .hands-frame b { position: absolute; left: 0; bottom: -12px; height: 3px; width: 100%; background: #9fe1ff; transform-origin: left; transform: scaleX(var(--progress, 0)); }
    /* While the camera runs, drop the decor that costs frames. */
    body.hands-live .ambient { display: none; }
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
    for (const el of [corner, cursor, framer, toast, ...pinchDots]) if (!el.isConnected) document.body.append(el);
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
    const ratio = 1; // a small preview: full resolution is not worth the cost
    mini.width = Math.round(corner.clientWidth * ratio);
    mini.height = Math.round(corner.clientHeight * ratio);
    miniCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
  }

  function sizeOverlay() {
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
  const OPTIONS = {
    runningMode: "VIDEO",
    numHands: 2,
    // Keep following a moving hand instead of searching for it again
    // (searching is slower and loses the hand for a few frames).
    minHandDetectionConfidence: 0.5,
    minHandPresenceConfidence: 0.5,
    minTrackingConfidence: 0.4,
  };

  // The worker: loads MediaPipe, then gets one camera image at a time (an
  // ImageBitmap, handed over without a copy) and sends back the hands.
  const WORKER = `
    let landmarker = null;
    self.onmessage = async ({ data: m }) => {
      if (m.type === "init") {
        try {
          const { FilesetResolver, HandLandmarker } = await import(m.mediapipe + "/vision_bundle.mjs");
          // The "module" build: a worker of type module cannot importScripts.
          const files = await FilesetResolver.forVisionTasks(m.mediapipe + "/wasm", true);
          const options = (delegate) => ({ ...m.options, baseOptions: { modelAssetPath: m.model, delegate } });
          let delegate = "GPU";
          try {
            landmarker = await HandLandmarker.createFromOptions(files, options("GPU"));
          } catch {
            delegate = "CPU";
            landmarker = await HandLandmarker.createFromOptions(files, options("CPU"));
          }
          self.postMessage({ type: "ready", delegate, connections: HandLandmarker.HAND_CONNECTIONS });
        } catch (e) {
          self.postMessage({ type: "error", message: String((e && e.message) || e) });
        }
        return;
      }
      const started = performance.now();
      let hands = { landmarks: [], handedness: [] };
      try {
        const r = landmarker.detectForVideo(m.image, m.time);
        hands = {
          landmarks: r.landmarks.map((h) => h.map((p) => ({ x: p.x, y: p.y }))),
          handedness: r.handedness.map((h) => [{ categoryName: h[0] ? h[0].categoryName : "" }]),
        };
      } catch (e) {
        console.warn("Hand tracking frame skipped:", e);
      }
      m.image.close();
      self.postMessage({ type: "hands", time: m.time, ms: performance.now() - started, ...hands });
    };`;

  function startWorker() {
    return new Promise((resolve, reject) => {
      let w;
      try {
        const url = URL.createObjectURL(new Blob([WORKER], { type: "text/javascript" }));
        w = new Worker(url, { type: "module" });
        URL.revokeObjectURL(url);
      } catch (e) {
        reject(e);
        return;
      }
      w.onerror = (e) => {
        w.terminate();
        reject(new Error(e.message || "worker failed"));
      };
      w.onmessage = ({ data }) => {
        if (data.type === "error") {
          w.terminate();
          reject(new Error(data.message));
        } else if (data.type === "ready") {
          api.delegate = `${data.delegate} · worker`;
          connections = data.connections;
          w.onmessage = ({ data: m }) => gotHands(m);
          w.onerror = null;
          resolve(w);
        }
      };
      w.postMessage({ type: "init", mediapipe: MEDIAPIPE, model: MODEL, options: OPTIONS });
    });
  }

  async function loadEngine() {
    if (worker || landmarker) return;
    if (typeof Worker === "function" && typeof createImageBitmap === "function" && !api.noWorker) {
      try {
        worker = await startWorker();
        return;
      } catch (e) {
        console.warn("Hand tracking runs on the page (no worker):", e);
      }
    }
    await loadLandmarker();
  }

  async function loadLandmarker() {
    if (landmarker) return landmarker;
    const { FilesetResolver, HandLandmarker } = await import(`${MEDIAPIPE}/vision_bundle.mjs`);
    const files = await FilesetResolver.forVisionTasks(`${MEDIAPIPE}/wasm`);
    const options = (delegate) => ({ ...OPTIONS, baseOptions: { modelAssetPath: MODEL, delegate } });
    try {
      landmarker = await HandLandmarker.createFromOptions(files, options("GPU"));
      api.delegate = "GPU";
    } catch {
      landmarker = await HandLandmarker.createFromOptions(files, options("CPU"));
      api.delegate = "CPU";
    }
    connections = HandLandmarker.HAND_CONNECTIONS;
    return landmarker;
  }

  async function start() {
    if (running) return;
    mountChrome();
    stream = await navigator.mediaDevices.getUserMedia({
      // MediaPipe works on a small image anyway (192-224 px): a lighter
      // camera image saves the copy to the GPU on every frame.
      video: { width: { ideal: 640 }, height: { ideal: 360 }, frameRate: { ideal: 30 }, facingMode: "user" },
      audio: false,
    });
    try {
      video.srcObject = stream;
      await video.play();
      await loadEngine();
    } catch (e) {
      stop();
      throw e;
    }
    running = true;
    document.body.classList.add("hands-live");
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
    busy = false;
    if (tracker) tracker.reset();
    corner.hidden = true;
    cursor.hidden = true;
    framer.hidden = true;
    for (const dot of pinchDots) dot.hidden = true;
    smooth.clear();
    document.body.classList.remove("hands-live");
    markHit(null);
    api.onStop();
  }

  // ---------------------------------------------------------- the loop
  // Each new camera image is read once. With the worker, one image at a time
  // is on its way: the next one leaves as soon as its hands come back.
  function loop() {
    if (!running) return;
    nextImage();
    requestAnimationFrame(loop);
  }

  function nextImage() {
    if (busy || video.readyState < 2 || video.currentTime === lastVideoTime) return;
    lastVideoTime = video.currentTime;
    const now = performance.now();
    if (worker) {
      busy = true;
      createImageBitmap(video)
        .then((image) => {
          if (!running) {
            image.close();
            busy = false;
            return;
          }
          worker.postMessage({ type: "frame", image, time: now }, [image]);
        })
        .catch(() => (busy = false));
      return;
    }
    let result = null;
    try {
      result = landmarker.detectForVideo(video, now);
    } catch (e) {
      console.warn("Hand tracking frame skipped:", e);
    }
    api.detectMs = api.detectMs * 0.9 + (performance.now() - now) * 0.1;
    track(filterHands(result, now), now);
  }

  function gotHands(m) {
    busy = false;
    if (!running || m.type !== "hands") return;
    api.detectMs = api.detectMs * 0.9 + m.ms * 0.1;
    track(filterHands(m, m.time), m.time);
    nextImage(); // a newer image may be waiting already
  }

  // ---------------------------------------------------------- smoothing
  // One Euro filter (Casiez et al.): strong smoothing when the hand is still
  // (no jitter), almost none when it moves fast (no lag). One per hand
  // (left/right), per point, per axis.
  const ONE_EURO = { minCutoff: 1.5, beta: 6, dCutoff: 1 };
  const smooth = new Map();

  function lowPass(prev, x, alpha) {
    return prev + alpha * (x - prev);
  }
  function alphaFor(cutoff, dt) {
    const tau = 1 / (2 * Math.PI * cutoff);
    return 1 / (1 + tau / dt);
  }
  function oneEuro(state, x, dt) {
    if (!state.has) {
      Object.assign(state, { has: true, x, dx: 0 });
      return x;
    }
    const dx = (x - state.x) / dt;
    state.dx = lowPass(state.dx, dx, alphaFor(ONE_EURO.dCutoff, dt));
    const cutoff = ONE_EURO.minCutoff + ONE_EURO.beta * Math.abs(state.dx);
    state.x = lowPass(state.x, x, alphaFor(cutoff, dt));
    return state.x;
  }

  function filterHands(result, now) {
    const hands = result?.landmarks || [];
    const seen = new Set();
    const out = hands.map((points, i) => {
      let key = result.handedness?.[i]?.[0]?.categoryName || String(i);
      if (seen.has(key)) key += i;
      seen.add(key);
      let f = smooth.get(key);
      if (!f || now - f.at > 300) f = { at: now, points: points.map(() => ({ x: {}, y: {} })) };
      const dt = Math.max(0.001, (now - f.at) / 1000) || 1 / 30;
      f.at = now;
      smooth.set(key, f);
      return points.map((p, j) => ({ x: oneEuro(f.points[j].x, p.x, dt), y: oneEuro(f.points[j].y, p.y, dt) }));
    });
    for (const key of smooth.keys()) if (!seen.has(key) && now - smooth.get(key).at > 300) smooth.delete(key);
    return out;
  }

  // What lies under a point, asked several times per image (the gestures,
  // the highlight): looked up once. Each lookup can make the browser lay
  // out the page again, the costliest part of a frame after the tracking.
  let resolved = new Map();
  function resolveOnce(x, y) {
    const key = `${Math.round(x)},${Math.round(y)}`;
    if (!resolved.has(key)) resolved.set(key, api.resolve(x, y));
    return resolved.get(key);
  }

  // raw: MediaPipe hands (0..1). Also used by tests with made-up hands.
  function track(raw, now) {
    resolved = new Map();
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
    const target = cursor ? resolveOnce(cursor.x, cursor.y) : null;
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
    const pinches = state.pinches || [];
    pinchDots.forEach((dot, i) => {
      const at = pinches[i];
      dot.hidden = !at;
      if (!at) return;
      dot.style.transform = `translate(${at.x}px, ${at.y}px)`;
      dot.classList.toggle("caught", !!state.pinchCaught);
    });
    if (state.frame) {
      const { x, y, width, height } = state.frame;
      framer.hidden = false;
      framer.style.transform = `translate(${x}px, ${y}px)`;
      framer.style.width = `${width}px`;
      framer.style.height = `${height}px`;
      framer.style.setProperty("--progress", state.progress.toFixed(3));
      framer.style.setProperty("--fill", (0.05 + state.progress * 0.18).toFixed(3));
      framer.style.setProperty("--edge", state.progress > 0 ? "1" : "0.4");
    } else framer.hidden = true;
    if (!state.cursor) {
      cursor.hidden = true;
      return;
    }
    cursor.hidden = false;
    cursor.style.transform = `translate(${state.cursor.x}px, ${state.cursor.y}px)`;
    const grabbing = state.grabbed !== null && state.grabbed !== undefined;
    cursor.classList.toggle("grab", grabbing);
    cursor.classList.toggle("kind-grab", state.kind === "grab");
    dwellArc.setAttribute("stroke-dasharray", `${(state.dwell * RING).toFixed(1)} ${RING}`);
  }

  // The hand skeleton, glowing. points: screen points of one hand. The glow
  // is a wide faint line under a thin bright one: canvas shadows look the
  // same but cost several milliseconds per frame.
  function drawHand(c, points, scale = 1) {
    c.lineCap = "round";
    c.beginPath();
    for (const { start, end } of connections) {
      c.moveTo(points[start].x, points[start].y);
      c.lineTo(points[end].x, points[end].y);
    }
    c.lineWidth = 7 * scale;
    c.strokeStyle = "rgba(47, 168, 255, 0.22)";
    c.stroke();
    c.lineWidth = 2 * scale;
    c.strokeStyle = "rgba(159, 225, 255, 0.75)";
    c.stroke();
    c.fillStyle = "rgba(47, 168, 255, 0.95)";
    c.beginPath();
    points.forEach((p, i) => {
      if (i % 4 === 0 && i > 0) return;
      c.moveTo(p.x + 3 * scale, p.y);
      c.arc(p.x, p.y, 3 * scale, 0, Math.PI * 2);
    });
    c.fill();
    c.fillStyle = "rgba(159, 225, 255, 0.3)";
    c.beginPath();
    for (let i = 4; i <= 20; i += 4) {
      c.moveTo(points[i].x + 11 * scale, points[i].y);
      c.arc(points[i].x, points[i].y, 11 * scale, 0, Math.PI * 2);
    }
    c.fill();
    c.fillStyle = "#e8f7ff";
    c.beginPath();
    for (let i = 4; i <= 20; i += 4) {
      c.moveTo(points[i].x + 5 * scale, points[i].y);
      c.arc(points[i].x, points[i].y, 5 * scale, 0, Math.PI * 2);
    }
    c.fill();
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
    delegate: "",
    detectMs: 0,
    get connections() {
      return connections;
    },
    get tracker() {
      return tracker;
    },
    remembered: () => sessionStorage.getItem(KEY) === "on",
    resolve: defaultResolve,
    windows: () => [], // the open windows {id, x, y, width, height}, for the pinch resize
    onHands: () => {},
    onGesture: () => {},
    onStop: () => {},
    // frames: true on pages that open chat windows with the frame gesture.
    configure({ frames = false } = {}) {
      tracker = new RubaiGestures.GestureTracker({
        hitTest: (x, y) => resolveOnce(x, y),
        windows: () => api.windows(),
        // The points are already smoothed (One Euro): follow them closely.
        options: { frames, smoothing: 0.85 },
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
