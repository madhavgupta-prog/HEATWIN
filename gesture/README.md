# HEATWIN gesture server

Webcam hand-gesture control for the HEATWIN simulation. Standalone Python
service that tracks one hand with MediaPipe and broadcasts JSON events over a
local WebSocket. The frontend (Stage B) connects and maps the events to the UI.

## Install

```powershell
python -m venv .venv-gesture
.\.venv-gesture\Scripts\Activate.ps1
pip install -r gesture/requirements.txt
python -m gesture.download_model   # one-time: fetches hand_landmarker.task (~7.5 MB)
```

## Run

```powershell
.\.venv-gesture\Scripts\Activate.ps1
python -m gesture.server              # camera + preview window + WebSocket
python -m gesture.server --no-camera  # scripted fake events (frontend testing)
```

WebSocket: `ws://127.0.0.1:8765`. Only `Origin: http://localhost:5173` /
`http://127.0.0.1:5173` (or no Origin) is accepted; others are closed with
code 1008. Press **q** or **Esc** in the preview window (or Ctrl+C) to quit;
the camera is always released on exit.

## Message protocol (stable)

| message | meaning |
|---|---|
| `{"type":"status","hand":true,"gesture":"pinch","fps":24.0,"hold":0.4}` | ~5 Hz heartbeat |
| `{"type":"controller","value":"P"\|"PI"\|"PID"}` | 1/2/3 fingers held |
| `{"type":"setpoint","value":58.5,"commit":false}` | RELATIVE: base (57.0, `--initial-setpoint`) + hand movement; up = higher, 0.25 frame = 15 °C; clamp 35–70, snap 0.5; commit only on pinch release |
| `{"type":"apply"}` | thumbs-up held → Apply & Restart |
| `{"type":"playpause"}` | open palm held |
| `{"type":"reset"}` | fist held |

## Gestures

| gesture | action |
|---|---|
| 1 / 2 / 3 fingers (hold 0.8 s) | controller P / PI / PID |
| pinch (thumb+index), then move hand up/down | RELATIVE setpoint: anchored at the confirmed pinch position, ±60 °C per frame height; ends on release with one commit event that becomes the new base |
| pinch held still | nothing emitted (dead-zone 1.0 °C + EMA smoothing) |
| thumbs-up (hold 0.8 s) | apply |
| open palm (hold 0.8 s) | play/pause |
| fist (hold 0.8 s) | reset |

All discrete events use a 0.8 s hold, are LATCHED (the same event fires once
until the gesture changes or the hand leaves the frame for 0.5 s), and have a
1.0 s cooldown between *different* events. Pinch uses hysteresis: tracking
starts below ratio 0.20 and ends above 0.30 (transitional 0.20–0.30 keeps the
state). Pinch tracking is ignored for 0.5 s after any discrete event and
starts only after the pinch is stable for 0.25 s. The preview window shows landmarks, the current gesture, a hold
progress bar, FPS and the connected-client count.

## Tests

```powershell
.\.venv-gesture\Scripts\Activate.ps1
python -m pytest gesture -q    # 17 synthetic tests, no webcam needed
```

## Troubleshooting

- **`model missing: ...hand_landmarker.task`** — run `python -m gesture.download_model`.
- **`cannot open camera index 0`** — another app holds the webcam, or the
  index differs; close other camera apps and retry.
- **Low FPS** — close other tabs/apps; ensure good lighting (see checklist).
- **Events fire randomly** — increase `min_hand_detection_confidence` in
  `gesture/hand_tracker.py`, or improve lighting.
