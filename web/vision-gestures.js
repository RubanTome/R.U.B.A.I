/* Hand gestures for the Vision page, read from MediaPipe hand landmarks.

   Pure logic: no camera, no DOM, so it can be tested with made-up hands.
   Everything runs in the browser, frame by frame: no model call, no token.

   Landmarks (21 per hand, see MediaPipe Hands):
     0 wrist · thumb 1-4 · index 5-8 · middle 9-12 · ring 13-16 · pinky 17-20
     (for each finger: base joint, middle joints, tip)

   Two gestures:
   - Frame: both hands make an "L" (thumb and index out, other fingers
     folded), like a film director framing a shot. Held still for a moment,
     the rectangle between the four fingertips becomes a chat window.
   - Point: one index finger out moves a cursor. Rest it on a button or a
     link for a moment to click it; rest it on a window to grab it, then the
     window follows the finger like on a touch screen. Open or close the hand
     to let it go. */
(function (root) {
  "use strict";

  const WRIST = 0, THUMB_MCP = 2, THUMB_TIP = 4;
  const INDEX_MCP = 5, INDEX_TIP = 8;
  const MIDDLE_MCP = 9;
  const FINGERS = { index: [6, 8], middle: [10, 12], ring: [14, 16], pinky: [18, 20] };

  const DEFAULTS = {
    frameHoldMs: 650, // keep the frame still this long to open a window
    frameGraceMs: 180, // a frame lost for less than this still counts
    frameDrift: 0.07, // the frame may move this much (share of the diagonal) while held
    frameMinWidth: 0.14, // smallest frame, share of the stage width
    frameMinHeight: 0.12, // and of its height
    rearmMs: 450, // after a window opens, drop the frame this long to make another
    grabDwellMs: 380, // rest the finger on a window this long to grab it
    clickDwellMs: 750, // and on a button or a link this long to click it
    frames: true, // false: no frame gesture (pages without chat windows)
    releaseMs: 220, // a pointing hand lost this long lets the window go
    smoothing: 0.45, // 0..1, how much of the new finger position is taken each frame
  };

  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  function angle(a1, a2, b1, b2) {
    const ax = a2.x - a1.x, ay = a2.y - a1.y;
    const bx = b2.x - b1.x, by = b2.y - b1.y;
    const n = Math.hypot(ax, ay) * Math.hypot(bx, by);
    if (!n) return 0;
    const cos = Math.max(-1, Math.min(1, (ax * bx + ay * by) / n));
    return (Math.acos(cos) * 180) / Math.PI;
  }

  // What one hand is doing. points: 21 {x, y} in screen pixels.
  function handPose(points) {
    const wrist = points[WRIST];
    const palm = dist(wrist, points[MIDDLE_MCP]) || 1;
    const fingers = {};
    for (const [name, [pip, tip]] of Object.entries(FINGERS)) {
      // A finger is out when its tip is clearly farther from the wrist
      // than its middle joint; folded when it comes back toward the palm.
      const ratio = dist(wrist, points[tip]) / (dist(wrist, points[pip]) || 1);
      fingers[name] = ratio > 1.12 ? "out" : ratio < 1.0 ? "folded" : "half";
    }
    const thumbOut =
      dist(points[THUMB_TIP], points[INDEX_MCP]) > 0.55 * palm &&
      dist(points[THUMB_TIP], points[MIDDLE_MCP]) > 0.7 * palm;
    const thumbIndexAngle = angle(points[THUMB_MCP], points[THUMB_TIP], points[INDEX_MCP], points[INDEX_TIP]);
    const othersFolded = ["middle", "ring", "pinky"].every((f) => fingers[f] !== "out");
    const indexOut = fingers.index === "out";
    return {
      palm,
      fingers,
      thumbOut,
      // "L": thumb and index out and apart (about a right angle).
      lShape: indexOut && thumbOut && othersFolded && thumbIndexAngle > 45,
      pointing: indexOut && othersFolded,
      tip: points[INDEX_TIP],
      thumb: points[THUMB_TIP],
    };
  }

  // The rectangle framed by two L hands, or null.
  function frameBox(a, b, size, o = DEFAULTS) {
    if (!a.lShape || !b.lShape) return null;
    const xs = [a.tip.x, a.thumb.x, b.tip.x, b.thumb.x];
    const ys = [a.tip.y, a.thumb.y, b.tip.y, b.thumb.y];
    const box = {
      x: Math.min(...xs),
      y: Math.min(...ys),
      width: Math.max(...xs) - Math.min(...xs),
      height: Math.max(...ys) - Math.min(...ys),
    };
    if (box.width < o.frameMinWidth * size.width) return null;
    if (box.height < o.frameMinHeight * size.height) return null;
    // The two hands sit at opposite corners, not on top of each other.
    if (Math.abs(a.tip.x - b.tip.x) < 0.4 * box.width) return null;
    return box;
  }

  function boxDrift(a, b) {
    return Math.max(
      Math.abs(a.x - b.x),
      Math.abs(a.y - b.y),
      Math.abs(a.x + a.width - b.x - b.width),
      Math.abs(a.y + a.height - b.y - b.height),
    );
  }

  // Follows the hands frame after frame and says what happens.
  //   hitTest(x, y): what is under that point: {id, kind: "grab" | "click"},
  //   or just an id (a window to grab), or null.
  // update(hands, now, size) returns a list of events:
  //   {type: "frame", box}            open a chat window in this box
  //   {type: "grab", id, x, y}        a window is grabbed at the finger
  //   {type: "move", id, x, y}        the finger moved, the window follows
  //   {type: "release", id}           the window is let go
  //   {type: "click", id, x, y}       click what the finger rested on
  // and `state` says what to draw: the finger cursor, the frame being held.
  class GestureTracker {
    constructor({ hitTest = () => null, options = {} } = {}) {
      this.hitTest = hitTest;
      this.o = { ...DEFAULTS, ...options };
      this.reset();
    }

    reset() {
      this.frame = null; // {box, anchor, since, seen}
      this.armed = true;
      this.lastBoxAt = -Infinity;
      this.cursor = null; // smoothed finger {x, y}
      this.pointSeen = 0;
      this.hover = null; // {id, since}
      this.grabbed = null; // window id
      this.clicked = null; // clicked target: no second click before leaving it
      this.state = { hands: 0, cursor: null, dwell: 0, grabbed: null, frame: null, progress: 0 };
    }

    update(hands, now, size) {
      const events = [];
      const poses = hands.map((h) => handPose(h.points || h));
      this.state.hands = poses.length;

      // Frame (two hands): takes over pointing while it is made.
      const box = this.o.frames && poses.length >= 2 ? frameBox(poses[0], poses[1], size, this.o) : null;
      this.trackFrame(box, now, size, events);

      // Point (one index finger). Two L hands never point.
      let pointer = null;
      if (!box && !this.frame && !(poses.length >= 2 && poses.every((p) => p.lShape))) {
        pointer = poses.find((p) => p.pointing && !p.lShape) || poses.find((p) => p.pointing) || null;
      }
      this.trackPointer(pointer, now, events);
      return events;
    }

    trackFrame(box, now, size, events) {
      const o = this.o;
      if (!box) {
        if (this.frame && now - this.frame.seen > o.frameGraceMs) this.frame = null;
        // A new window needs the hands to drop the frame for a moment.
        if (!this.armed && now - this.lastBoxAt >= o.rearmMs) this.armed = true;
        this.state.frame = this.frame ? this.frame.box : null;
        this.state.progress = this.frame && this.armed ? Math.min(1, (now - this.frame.since) / o.frameHoldMs) : 0;
        return;
      }
      this.lastBoxAt = now;
      const diagonal = Math.hypot(size.width, size.height);
      if (!this.frame || boxDrift(box, this.frame.anchor) > o.frameDrift * diagonal) {
        this.frame = { box, anchor: box, since: now, seen: now };
      } else {
        // Soften the jitter of the fingertips.
        const k = 0.35, f = this.frame.box;
        this.frame.box = {
          x: f.x + (box.x - f.x) * k,
          y: f.y + (box.y - f.y) * k,
          width: f.width + (box.width - f.width) * k,
          height: f.height + (box.height - f.height) * k,
        };
        this.frame.seen = now;
      }
      if (!this.armed) this.frame.since = now; // held on after a window opened: wait
      const progress = Math.min(1, (now - this.frame.since) / o.frameHoldMs);
      this.state.frame = this.frame.box;
      this.state.progress = this.armed ? progress : 0;
      if (this.armed && progress >= 1) {
        events.push({ type: "frame", box: { ...this.frame.box } });
        this.armed = false;
        this.frame = null;
        this.state.frame = null;
        this.state.progress = 0;
      }
    }

    trackPointer(pose, now, events) {
      const o = this.o;
      if (pose) {
        const t = pose.tip;
        this.cursor = this.cursor
          ? { x: this.cursor.x + (t.x - this.cursor.x) * o.smoothing, y: this.cursor.y + (t.y - this.cursor.y) * o.smoothing }
          : { x: t.x, y: t.y };
        this.pointSeen = now;
      } else if (this.cursor && now - this.pointSeen > o.releaseMs) {
        this.cursor = null;
      }

      if (!this.cursor) {
        if (this.grabbed !== null) events.push({ type: "release", id: this.grabbed });
        this.grabbed = null;
        this.hover = null;
        this.clicked = null;
        Object.assign(this.state, { cursor: null, dwell: 0, grabbed: null });
        return;
      }

      const { x, y } = this.cursor;
      if (this.grabbed !== null) {
        if (pose) events.push({ type: "move", id: this.grabbed, x, y });
      } else if (pose) {
        let target = this.hitTest(x, y);
        if (target !== null && target !== undefined && typeof target !== "object") target = { id: target, kind: "grab" };
        const id = target ? target.id : null;
        if (id !== this.clicked) this.clicked = null;
        if (id === null || id === undefined || id === this.clicked) this.hover = null;
        else if (!this.hover || this.hover.id !== id) this.hover = { id, kind: target.kind, since: now };
        else if (now - this.hover.since >= this.dwellFor(this.hover.kind)) {
          this.hover = null;
          if (target.kind === "click") {
            this.clicked = id;
            events.push({ type: "click", id, x, y });
          } else {
            this.grabbed = id;
            events.push({ type: "grab", id, x, y });
          }
        }
      }
      this.state.cursor = { x, y };
      this.state.grabbed = this.grabbed;
      this.state.dwell = this.grabbed !== null ? 1 : this.hover ? Math.min(1, (now - this.hover.since) / this.dwellFor(this.hover.kind)) : 0;
      this.state.kind = this.grabbed !== null ? "grab" : this.hover ? this.hover.kind : null;
    }

    dwellFor(kind) {
      return kind === "click" ? this.o.clickDwellMs : this.o.grabDwellMs;
    }

    // A window was closed: forget it if the finger holds it.
    forget(id) {
      if (this.grabbed === id) this.grabbed = null;
      if (this.hover && this.hover.id === id) this.hover = null;
    }
  }

  const api = { handPose, frameBox, GestureTracker, DEFAULTS };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RubaiGestures = api;
})(typeof window !== "undefined" ? window : globalThis);
