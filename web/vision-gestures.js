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
     to let it go.
   - Fling: while holding a window, throw it hard to the left or the right
     and it flies off and closes, like swiping away a card.
   - Resize: frame a rectangle over a window that is already open (the
     middle of the frame on it). Held a moment, the window snaps to the
     frame, then stretches or shrinks with the hands until they let go.
   - Circle (only while the voice assistant listens, option `circles`): both
     hands make a ring, index tips touching on top and thumb tips touching
     below. Held a moment, it marks the spot where a picture will show. */
(function (root) {
  "use strict";

  const WRIST = 0, THUMB_MCP = 2, THUMB_TIP = 4;
  const INDEX_MCP = 5, INDEX_TIP = 8;
  const MIDDLE_MCP = 9;
  const FINGERS = { index: [6, 8], middle: [10, 12], ring: [14, 16], pinky: [18, 20] };

  const DEFAULTS = {
    frameHoldMs: 650, // keep the frame still this long to open a window
    resizeHoldMs: 300, // and this long over an open window to start resizing it
    resizeGraceMs: 300, // resizing ends when the frame is lost this long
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
    flingWindowMs: 120, // the finger speed is measured over this last stretch (or one frame)
    flingSpeed: 1.2, // a held window thrown faster than this (stage widths per second) is flung
    flingLostSpeed: 0.7, // lower bar when the hand vanished mid-throw (motion blur)
    flingMinDistance: 0.1, // and it must travel at least this (share of the stage width)
    flingStraightness: 1.8, // horizontal travel at least this many times the vertical one
    circles: false, // true: the two-hand circle gesture (Vision, while the assistant listens)
    circleHoldMs: 450, // keep the circle still this long to mark the spot
    circleTouch: 0.6, // index tips (and thumb tips) closer than this many palms
    circleHole: 0.5, // and an opening of at least this many palms between them
    circleMinSize: 0.08, // smallest circle, share of the stage width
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
      points,
    };
  }

  const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });

  // The ring made by two hands (index tips touching, thumb tips touching,
  // an opening between them), as a square box around it, or null.
  function circleBox(a, b, size, o = DEFAULTS) {
    const palm = (a.palm + b.palm) / 2;
    if (dist(a.tip, b.tip) > o.circleTouch * palm) return null;
    if (dist(a.thumb, b.thumb) > o.circleTouch * palm) return null;
    // Index and thumb of the same hand apart: there is a hole in the middle.
    const top = mid(a.tip, b.tip), bottom = mid(a.thumb, b.thumb);
    if (dist(top, bottom) < o.circleHole * palm) return null;
    // Two hands side by side, not one on top of the other.
    const sideA = a.points[INDEX_MCP], sideB = b.points[INDEX_MCP];
    if (dist(sideA, sideB) < o.circleHole * palm) return null;
    const ring = [2, 3, 4, 5, 6, 7, 8].flatMap((i) => [a.points[i], b.points[i]]);
    const xs = ring.map((p) => p.x), ys = ring.map((p) => p.y);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
    const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
    // The hole, not the hands around it: a bit smaller than the ring.
    const d = 0.9 * Math.max(dist(top, bottom), dist(sideA, sideB));
    if (d < o.circleMinSize * size.width) return null;
    return { x: cx - d / 2, y: cy - d / 2, width: d, height: d };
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
  //   {type: "fling", id, direction}  the held window was thrown "left" or "right":
  //                                   close it (it is let go, no "release" follows)
  //   {type: "circle", box}           the hands held a circle there (option circles)
  //   {type: "resize", id, box}       a frame made over a window: give it this box
  //   {type: "resize-end", id}        the hands let the frame go: the size stays
  // and `state` says what to draw: the finger cursor, the frame being held.
  class GestureTracker {
    constructor({ hitTest = () => null, windowAt = () => null, options = {} } = {}) {
      this.hitTest = hitTest;
      this.windowAt = windowAt; // (x, y) => id of the window there, or null
      this.o = { ...DEFAULTS, ...options };
      this.reset();
    }

    reset() {
      this.frame = null; // {box, anchor, since, seen, target}
      this.resizing = null; // {id, box, seen}: a window follows the frame
      this.circle = null; // {box, anchor, since, seen, sent}
      this.armed = true;
      this.lastBoxAt = -Infinity;
      this.cursor = null; // smoothed finger {x, y}
      this.pointSeen = 0;
      this.hover = null; // {id, since}
      this.grabbed = null; // window id
      this.clicked = null; // clicked target: no second click before leaving it
      this.trail = []; // recent finger positions {x, y, t} while a window is held
      this.swipe = null; // the last throw measured: {direction, speed, distance}
      this.state = { hands: 0, cursor: null, dwell: 0, grabbed: null, frame: null, progress: 0, resizing: null, circle: null, circleProgress: 0 };
    }

    update(hands, now, size) {
      const events = [];
      const poses = hands.map((h) => handPose(h.points || h));
      this.state.hands = poses.length;

      // Circle (two hands in a ring): takes over the other gestures.
      const ring = this.o.circles && poses.length >= 2 ? circleBox(poses[0], poses[1], size, this.o) : null;
      this.trackCircle(ring, now, size, events);

      // Frame (two hands): takes over pointing while it is made.
      const box = !ring && this.o.frames && poses.length >= 2 ? frameBox(poses[0], poses[1], size, this.o) : null;
      if (this.resizing) this.trackResize(box, now, events);
      else this.trackFrame(box, now, size, events);
      this.state.resizing = this.resizing ? this.resizing.id : null;

      // Point (one index finger). Two L hands never point.
      let pointer = null;
      if (!ring && !this.circle && !box && !this.frame && !this.resizing && !(poses.length >= 2 && poses.every((p) => p.lShape))) {
        pointer = poses.find((p) => p.pointing && !p.lShape) || poses.find((p) => p.pointing) || null;
      }
      this.trackPointer(pointer, now, events, size);
      return events;
    }

    // Like the frame: held still for circleHoldMs, then one "circle" event.
    // Moved and held again elsewhere, it sends another one.
    trackCircle(box, now, size, events) {
      const o = this.o;
      if (!box) {
        if (this.circle && now - this.circle.seen > o.frameGraceMs) this.circle = null;
      } else {
        const diagonal = Math.hypot(size.width, size.height);
        if (!this.circle || boxDrift(box, this.circle.anchor) > o.frameDrift * diagonal) {
          this.circle = { box, anchor: box, since: now, seen: now, sent: false };
        } else {
          const k = 0.35, c = this.circle.box;
          this.circle.box = {
            x: c.x + (box.x - c.x) * k,
            y: c.y + (box.y - c.y) * k,
            width: c.width + (box.width - c.width) * k,
            height: c.height + (box.height - c.height) * k,
          };
          this.circle.seen = now;
        }
        const progress = Math.min(1, (now - this.circle.since) / o.circleHoldMs);
        if (progress >= 1 && !this.circle.sent) {
          this.circle.sent = true;
          events.push({ type: "circle", box: { ...this.circle.box } });
        }
      }
      this.state.circle = this.circle ? this.circle.box : null;
      this.state.circleProgress = this.circle ? Math.min(1, (now - this.circle.since) / o.circleHoldMs) : 0;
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
        // Made over an open window: it resizes that window instead.
        const target = this.windowAt(box.x + box.width / 2, box.y + box.height / 2);
        this.frame = { box, anchor: box, since: now, seen: now, target: target ?? null };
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
      const target = this.frame.target;
      const hold = target !== null ? o.resizeHoldMs : o.frameHoldMs;
      const progress = Math.min(1, (now - this.frame.since) / hold);
      this.state.frame = this.frame.box;
      this.state.progress = this.armed ? progress : 0;
      if (this.armed && progress >= 1 && target !== null) {
        this.resizing = { id: target, box: { ...this.frame.box }, seen: now };
        events.push({ type: "resize", id: target, box: { ...this.frame.box } });
        this.frame = null;
        this.state.frame = null;
        this.state.progress = 0;
      } else if (this.armed && progress >= 1) {
        events.push({ type: "frame", box: { ...this.frame.box } });
        this.armed = false;
        this.frame = null;
        this.state.frame = null;
        this.state.progress = 0;
      }
    }

    // A window follows the frame, however far it goes, until it is dropped.
    trackResize(box, now, events) {
      const r = this.resizing;
      if (box) {
        const k = 0.5, f = r.box;
        r.box = {
          x: f.x + (box.x - f.x) * k,
          y: f.y + (box.y - f.y) * k,
          width: f.width + (box.width - f.width) * k,
          height: f.height + (box.height - f.height) * k,
        };
        r.seen = now;
        this.lastBoxAt = now;
        events.push({ type: "resize", id: r.id, box: { ...r.box } });
      } else if (now - r.seen > this.o.resizeGraceMs) {
        events.push({ type: "resize-end", id: r.id });
        this.resizing = null;
        this.armed = false; // no new window from the same hands
      }
      this.state.frame = null;
      this.state.progress = 0;
    }

    trackPointer(pose, now, events, size = { width: 1, height: 1 }) {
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
        // A fast throw often loses the hand (motion blur): still a fling.
        if (this.grabbed !== null) events.push(this.endGrab(this.isFling(this.o.flingLostSpeed, size)));
        this.grabbed = null;
        this.hover = null;
        this.clicked = null;
        Object.assign(this.state, { cursor: null, dwell: 0, grabbed: null });
        return;
      }

      const { x, y } = this.cursor;
      if (this.grabbed !== null && pose) {
        this.measureSwipe(pose.tip, now);
        if (this.isFling(this.o.flingSpeed, size)) {
          events.push(this.endGrab(true));
          this.grabbed = null;
          this.hover = null;
          this.clicked = this.cursor ? this.hitId(x, y) : null; // no grab of what lies behind
        } else {
          events.push({ type: "move", id: this.grabbed, x, y });
        }
      } else if (pose && this.grabbed === null) {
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
            this.trail = [{ x: pose.tip.x, y: pose.tip.y, t: now }];
            this.swipe = null;
            events.push({ type: "grab", id, x, y });
          }
        }
      }
      this.state.cursor = { x, y };
      this.state.grabbed = this.grabbed;
      this.state.dwell = this.grabbed !== null ? 1 : this.hover ? Math.min(1, (now - this.hover.since) / this.dwellFor(this.hover.kind)) : 0;
      this.state.kind = this.grabbed !== null ? "grab" : this.hover ? this.hover.kind : null;
    }

    // Speed and travel of the finger over the last flingWindowMs.
    measureSwipe(tip, now) {
      this.trail.push({ x: tip.x, y: tip.y, t: now });
      // Keep the samples of the window, and at least the frame before.
      while (this.trail.length > 2 && now - this.trail[0].t > this.o.flingWindowMs) this.trail.shift();
      const first = this.trail[0];
      const dt = now - first.t;
      if (this.trail.length < 2 || dt < 30) {
        this.swipe = null;
        return;
      }
      const dx = tip.x - first.x, dy = tip.y - first.y;
      this.swipe = {
        direction: dx < 0 ? "left" : "right",
        speed: (Math.abs(dx) * 1000) / dt,
        distance: Math.abs(dx),
        straight: Math.abs(dx) >= this.o.flingStraightness * Math.abs(dy),
      };
    }

    isFling(minSpeed, size) {
      const s = this.swipe;
      if (!s || !s.straight) return false;
      return s.speed >= minSpeed * size.width && s.distance >= this.o.flingMinDistance * size.width;
    }

    endGrab(flung) {
      const event = flung
        ? { type: "fling", id: this.grabbed, direction: this.swipe.direction }
        : { type: "release", id: this.grabbed };
      this.trail = [];
      this.swipe = null;
      return event;
    }

    hitId(x, y) {
      const target = this.hitTest(x, y);
      return target && typeof target === "object" ? target.id : target ?? null;
    }

    dwellFor(kind) {
      return kind === "click" ? this.o.clickDwellMs : this.o.grabDwellMs;
    }

    // A window was closed: forget it if the finger holds it.
    forget(id) {
      if (this.grabbed === id) this.grabbed = null;
      if (this.hover && this.hover.id === id) this.hover = null;
      if (this.resizing && this.resizing.id === id) this.resizing = null;
      if (this.frame && this.frame.target === id) this.frame.target = null;
    }
  }

  const api = { handPose, frameBox, circleBox, GestureTracker, DEFAULTS };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RubaiGestures = api;
})(typeof window !== "undefined" ? window : globalThis);
