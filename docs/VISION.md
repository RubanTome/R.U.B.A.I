# Vision: hand gestures through the webcam

The **Vision** page (`/vision`) lets you drive R.U.B.A.I with your hands.

## Gestures

| Gesture | What happens |
|---|---|
| **Frame**: both hands in an L (thumb and index out, other fingers folded), at opposite corners of a rectangle, held still for about 0.6 s | A chat window opens in that rectangle |
| **Point**: one index finger out, resting on a window for about 0.4 s | The window is grabbed and follows your finger |
| **Open or close the hand** (or take it out of view) | The window is let go |

The mouse works too: drag a window by its title bar, and **+ Chat** opens a
window without the gesture. Each window is its own conversation, saved in the
Conversations panel of the Voice page. Answers are read aloud when the voice is on.

## How it works

- `web/vision.js` opens the camera and runs MediaPipe's **Hand Landmarker**
  (21 points per hand, up to two hands) on every video frame, in the browser
  (WebAssembly, on the GPU when it can).
- `web/vision-gestures.js` turns those points into gestures. It is pure logic
  (no DOM, no camera), so the thresholds are easy to tune: see `DEFAULTS` at
  the top of the file.
- No frame, no point and no gesture is sent to the server or to the AI: the
  gestures cost **0 token**. Only the chat messages go to `/api/chat/stream`.

## Requirements

- A webcam, and a browser that allows it: Chrome, Edge or Brave on
  `http://localhost:8000` (or HTTPS when R.U.B.A.I runs on a server).
- Internet the first time: the MediaPipe library (jsDelivr) and the hand
  model (Google storage, about 8 MB) are downloaded by the browser, then cached.
- Good light and your hands fully in view work best.
