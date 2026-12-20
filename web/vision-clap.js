/* Two hand claps wake the voice assistant (Vision page).

   The microphone level is read right here in the browser, many times a
   second: no sound is recorded or sent anywhere, no token is spent until
   you actually talk to R.U.B.A.I.

   A clap is a loud, very short sound that starts at once and dies within a
   blink. Two of them, a short moment apart, with quiet in between: a double
   clap. Speech, music or a door slam do not look like that (too long, or
   alone).

   ClapDetector is pure logic (no microphone): feed it the level of each
   slice of sound, it says when a double clap happened. RubaiClap.listen()
   plugs it on the microphone. */
(function (root) {
  "use strict";

  const DEFAULTS = {
    minPeak: 0.22, // a clap reaches at least this (0..1 sample value)
    loudness: 7, // and this many times the room's usual level
    maxClapMs: 170, // it is over (back to quiet) within this
    minGapMs: 110, // the second clap comes at least this long after the first
    maxGapMs: 750, // and at most this long
    cooldownMs: 1200, // after a double clap, wait this long before the next
    floorFollow: 0.04, // how fast the room level is followed (0..1 per slice)
    attack: 3, // it starts at once: this many times louder than the slice before
  };

  class ClapDetector {
    constructor(options = {}) {
      this.o = { ...DEFAULTS, ...options };
      this.reset();
    }

    reset() {
      this.floor = 0.01; // the room's usual level (RMS)
      this.loud = null; // {since} while a loud sound lasts
      this.last = null; // time of the last clap that counted
      this.quietUntil = 0;
      this.prevPeak = 0;
    }

    // One slice of sound: its highest sample (0..1), its RMS, its time (ms).
    // Returns true when this slice ends a double clap.
    feed(peak, rms, now) {
      const o = this.o;
      const before = this.prevPeak;
      this.prevPeak = peak;
      const quiet = Math.max(this.floor * 3, o.minPeak * 0.25);
      if (this.loud) {
        if (rms < quiet && peak < o.minPeak) {
          // The sound is over: short enough to be a clap?
          const since = this.loud.since;
          const clap = now - since <= o.maxClapMs;
          this.loud = null;
          if (clap) return this.clap(since, now);
        } else if (now - this.loud.since > o.maxClapMs) {
          this.last = null; // a long sound: not a clap, and it breaks a pair
        }
        return false;
      }
      if (peak >= o.minPeak && peak >= o.loudness * this.floor && peak >= o.attack * before) {
        this.loud = { since: now };
        return false;
      }
      this.floor += (Math.min(rms, 0.2) - this.floor) * o.floorFollow;
      this.floor = Math.max(this.floor, 0.002);
      return false;
    }

    clap(at, now) {
      const o = this.o;
      if (now < this.quietUntil) return false;
      const gap = this.last === null ? Infinity : at - this.last;
      if (gap >= o.minGapMs && gap <= o.maxGapMs) {
        this.last = null;
        this.quietUntil = now + o.cooldownMs;
        return true;
      }
      this.last = at;
      return false;
    }
  }

  // The microphone, read about 60 times a second. onDouble() on each double
  // clap; paused while `paused()` says so (R.U.B.A.I listening or talking).
  // Resolves with {stream, stop(), resume()}: resume() wakes the audio up
  // after a click when the browser kept it asleep.
  async function listen(onDouble, { paused = () => false, options = {} } = {}) {
    const stream = await navigator.mediaDevices.getUserMedia({
      // Raw sound: noise suppression takes the claps away.
      audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: false },
    });
    const audio = new (window.AudioContext || window.webkitAudioContext)();
    const source = audio.createMediaStreamSource(stream);
    const analyser = audio.createAnalyser();
    analyser.fftSize = 1024; // ~21 ms of sound per look
    source.connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const detector = new ClapDetector(options);
    let timer = setInterval(() => {
      if (audio.state !== "running") return;
      analyser.getFloatTimeDomainData(samples);
      let peak = 0, sum = 0;
      for (const v of samples) {
        const a = Math.abs(v);
        if (a > peak) peak = a;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / samples.length);
      const now = performance.now();
      if (paused()) {
        detector.reset();
        return;
      }
      if (detector.feed(peak, rms, now)) onDouble();
    }, 15);
    return {
      stream,
      detector,
      get asleep() {
        return audio.state !== "running";
      },
      resume: () => audio.resume().catch(() => {}),
      stop() {
        clearInterval(timer);
        timer = 0;
        stream.getTracks().forEach((t) => t.stop());
        audio.close().catch(() => {});
      },
    };
  }

  const api = { ClapDetector, DEFAULTS, listen };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RubaiClap = api;
})(typeof window !== "undefined" ? window : globalThis);
