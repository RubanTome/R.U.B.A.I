# Vision: hand gestures through the webcam

The **Vision** page (`/vision`) lets you drive R.U.B.A.I with your hands.

## Gestures

| Gesture | What happens |
|---|---|
| **Frame**: both hands in an L (thumb and index out, other fingers folded), at opposite corners of a rectangle, held still for about 0.6 s | A chat window opens in that rectangle |
| **Point**: one index finger out, resting on a window for about 0.4 s | The window is grabbed and follows your finger |
| **Open or close the hand** (or take it out of view) | The window is let go |
| **Throw**: while holding a window, swing your finger hard to the left or the right | The window flies off that side and closes (its conversation stays saved) |
| **Resize**: pinch the window (thumb and index tips together) with both hands, one on its left half and one on its right half (near the top corners is best); a ring shows on each pinch, green once the window is caught | The window is caught: spread your hands to make it bigger, bring them closer to make it smaller (it keeps its shape), move them to carry it. Open your fingers to keep the size |
| **Point** at any button, link or field of the app and rest about 0.75 s (the ring fills, the target is outlined in green) | It is clicked (a text field gets the focus) |

## Voice assistant: two claps

Clap your hands twice (or press **Space**): R.U.B.A.I wakes up. A spinning
logo in the top-left corner says it is listening and shows what it hears;
it spins faster while it thinks and breathes while it talks. Talk, and it
answers like on the Voice page, then **listens again**, answer after answer,
until you clap twice again (or press **Escape**): then it goes back to
sleep. Silence does not put it to sleep. Space while it listens sends what
it heard at once; Space while it talks cuts it and listens.

While it is awake, make a **circle** with both hands: index fingertips
touching on top, thumb tips touching below, an opening in the middle. Hold
it a moment: a dashed ring marks the spot. Then ask for a picture, for
example "find me the Tesla logo": R.U.B.A.I looks for it on the web and
shows it inside the circle. The picture is a window like the others: grab
it with your finger, move it, throw it away to close it. A new circle moves
the picture on top there.

By voice: "close it", "close them all", "show me another one" (the next
result of the same search), "replace it with the Google logo".

- The **Clap ×2** button in the Vision bar turns the claps on or off
  (remembered). The browser asks for the microphone once.
- The microphone level is measured in the browser, every 10 ms, on the
  audio thread: nothing is recorded or sent until you talk to R.U.B.A.I.
  A clap is a loud, very short, sudden sound; two of them 0.1 to 0.75 s
  apart, with quiet around, make a double clap. Speech and music do not.
  The thresholds are in `DEFAULTS` at the top of `web/vision-clap.js`.
- While it is awake, every sentence heard goes to the AI: put it to sleep
  when you stop talking to it.
- If the page was reopened without a click, the browser keeps the sound
  asleep: the button says **click to wake**, any click or key does it.
- Pictures: the `app_picture` tool (`rubai/image_search.py`, actions show,
  replace, another, close, close_all) asks several sources with no API key.
  A **logo** comes first from the infobox of the company's Wikipedia
  article (the real logo), then from Bing with transparent pictures only (no
  photos of offices). Other pictures: Bing images, DuckDuckGo images, the
  main picture of the best Wikipedia article, Wikimedia Commons. A few
  picture addresses go to the page, which shows the first one that loads
  and keeps the others for "another one". Asked from another page, it opens
  Vision first. The server log says which source answered or failed, and
  `http://localhost:8000/api/image-search?q=anthropic+logo` shows what a
  search returns.

## Hand control on every page

Once started from Vision, hand control follows you on the Voice, Brain and
Agent pages (for this browser tab): the camera shrinks to a small window in a
corner, with your hands drawn on it, and your index finger moves a cursor over
the whole app. The corner window has three buttons: move it to another corner
(remembered), full screen, and stop. On Vision, **Mini camera** gives the same
small window there too.

**Full screen**: the button in the Vision bar or in the corner window. Browsers
only allow full screen from a real click or key press, so use the mouse or
press **F11**; a finger click shows that hint. Full screen also ends when you
change page (a browser rule): F11 keeps it.

The mouse works too: drag a window by its title bar, and **+ Chat** opens a
window without the gesture. Each window is its own conversation, saved in the
Conversations panel of the Voice page. Messages typed in a window get a
written answer only: the voice stays silent, as for typed messages on the
Voice page.

## How it works

- `web/hands.js`, loaded on every page, opens the camera and runs MediaPipe's
  **Hand Landmarker** (21 points per hand, up to two hands) on every video
  frame, in the browser (WebAssembly, on the GPU when it can), inside a Web
  Worker. It draws the cursor and the corner camera and clicks what the
  finger rests on.
- `web/vision.js` is the Vision page: the big camera view and the chat windows.
- `web/vision-clap.js` hears the double clap (pure `ClapDetector`, plus a
  small microphone reader).
- `web/vision-gestures.js` turns those points into gestures. It is pure logic
  (no DOM, no camera), so the thresholds are easy to tune: see `DEFAULTS` at
  the top of the file. A throw is measured on the last ~120 ms of the finger:
  faster than `flingSpeed` (1.2 screen widths per second), mostly sideways and
  over at least a tenth of the screen. A fast swing often blurs the hand out of
  view: then a lower bar (`flingLostSpeed`) is enough.
- No frame, no point and no gesture is sent to the server or to the AI: the
  gestures cost **0 token**. Only the chat messages go to `/api/chat/stream`.

## Requirements

- A webcam, and a browser that allows it: Chrome, Edge or Brave on
  `http://localhost:8000` (or HTTPS when R.U.B.A.I runs on a server).
- Internet the first time: the MediaPipe library (jsDelivr) and the hand
  model (Google storage, about 8 MB) are downloaded by the browser, then cached.
- Good light and your hands fully in view work best.

## Speed and smoothness

The Vision bar shows the tracked frames per second, where the hand model
runs (**GPU** or **CPU**, and **worker** when it has its own thread) and its
time per frame. The aim is a steady 25 to 30 fps.

- The hand model runs in a **Web Worker**, its own thread: the page keeps
  drawing, moving windows and laying out the chats while the next camera
  image is read, instead of waiting for it. Each camera image goes over as an
  `ImageBitmap` (no copy), one at a time, the next one as soon as the hands
  come back. Where a worker cannot run MediaPipe, it runs on the page.
- Windows move with the CSS `translate` property and their sizes are kept in
  JavaScript: nothing reads the page layout on each frame (each read could
  make the browser lay out every chat again, slower and slower as the
  conversations grow). While the pinch resizes a window it is only zoomed;
  its text is laid out again once, when the fingers let go.
- What lies under the finger is looked up once per frame, and the Vision bar
  is only touched when its numbers change.

- The camera is asked for 640×360 at 30 fps: MediaPipe shrinks the image to
  about 200 px anyway, so a bigger image only costs time.
- The hands, the cursor and the frame are drawn without canvas shadows, and
  the glass over the live camera is tinted instead of blurred: both used to
  take GPU time from the tracking on every frame.
- The points are smoothed with a One Euro filter: steady when the hand is
  still, no lag when it moves fast.
- If the bar says **CPU**, turn on hardware acceleration in the browser
  (Brave/Chrome/Edge: Settings, System, "Use graphics acceleration when
  available") and restart it.
- A webcam slows down in dim light (longer exposure): good light keeps 30 fps.
