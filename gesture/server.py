"""HEATWIN gesture server: OpenCV preview window + WebSocket broadcast.

Run:   python -m gesture.server           (camera + preview + WebSocket)
       python -m gesture.server --no-camera   (scripted fake events, no camera)
Quit:  press q or Esc in the preview window, or Ctrl+C in the terminal.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
import time
from typing import Optional, Set

import cv2
import websockets

from gesture.classifier import current_gesture, pinch_ratio
from gesture.controller import DEFAULT_BASE, GestureController
from gesture.drawing import draw_hand
from gesture.hand_tracker import HandTracker

WS_HOST, WS_PORT = "127.0.0.1", 8765
ALLOWED_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}
STATUS_INTERVAL = 0.2  # ~5 Hz status messages

_clients: Set["websockets.WebSocketClientProtocol"] = set()
_loop: Optional[asyncio.AbstractEventLoop] = None


async def handler(websocket) -> None:
    origin = websocket.request.headers.get("origin", "") if websocket.request else ""
    if origin and origin not in ALLOWED_ORIGINS:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    _clients.add(websocket)
    try:
        await websocket.wait_closed()
    finally:
        _clients.discard(websocket)


def broadcast(message: dict) -> None:
    """Thread-safe broadcast to all connected clients."""
    if _loop is None or not _clients:
        return
    data = json.dumps(message)
    asyncio.run_coroutine_threadsafe(_broadcast_async(data), _loop)


async def _broadcast_async(data: str) -> None:
    if _clients:
        await asyncio.gather(
            *(client.send(data) for client in list(_clients)),
            return_exceptions=True,
        )


def start_ws_server() -> threading.Thread:
    global _loop

    def run() -> None:
        global _loop
        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)

        async def serve() -> None:
            async with websockets.serve(handler, WS_HOST, WS_PORT):
                await asyncio.Future()  # run forever

        _loop.run_until_complete(serve())

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def fake_event_loop(stop: threading.Event) -> None:
    """--no-camera mode: scripted events every 3 s."""
    script = [
        {"type": "controller", "value": "PI"},
        {"type": "setpoint", "value": 60.0, "commit": False},
        {"type": "playpause"},
        {"type": "setpoint", "value": 55.0, "commit": False},
        {"type": "controller", "value": "PID"},
        {"type": "apply"},
        {"type": "reset"},
    ]
    i = 0
    while not stop.is_set():
        broadcast(script[i % len(script)])
        i += 1
        stop.wait(3.0)


def draw_hud(frame, gesture: Optional[str], hold: float, fps: float) -> None:
    h, w = frame.shape[:2]
    cv2.putText(
        frame,
        f"gesture: {gesture or '-'}",
        (10, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (0, 255, 0),
        2,
    )
    cv2.putText(
        frame,
        f"fps: {fps:.1f}",
        (10, 60),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (255, 255, 255),
        2,
    )
    cv2.putText(
        frame,
        f"clients: {len(_clients)}",
        (10, 90),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (255, 255, 255),
        2,
    )
    if hold > 0:
        cv2.rectangle(
            frame, (10, h - 40), (10 + int((w - 20) * hold), h - 20), (0, 200, 255), -1
        )
        cv2.rectangle(frame, (10, h - 40), (w - 10, h - 20), (255, 255, 255), 2)
    cv2.putText(
        frame,
        "q/Esc quit",
        (w - 160, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (200, 200, 200),
        1,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="HEATWIN gesture server")
    parser.add_argument("--no-camera", action="store_true", help="scripted fake events")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="print once per second: gesture, fingers, pinch ratio/size, fps, "
        "latched, pinch on/off, setpoint base",
    )
    parser.add_argument(
        "--initial-setpoint",
        type=float,
        default=DEFAULT_BASE,
        help="base setpoint for relative pinch control (default 57.0)",
    )
    args = parser.parse_args()

    start_ws_server()
    print(
        f"websocket: ws://{WS_HOST}:{WS_PORT} (origins: {', '.join(sorted(ALLOWED_ORIGINS))})"
    )

    if args.no_camera:
        stop = threading.Event()
        threading.Thread(target=fake_event_loop, args=(stop,), daemon=True).start()
        print("no-camera mode: sending scripted events every 3 s. Ctrl+C to quit.")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
        return

    tracker = HandTracker()
    controller = GestureController(initial_setpoint=args.initial_setpoint)
    last_status = 0.0
    last_error_log = 0.0
    last_debug_log = 0.0
    prev = time.perf_counter()
    fps = 0.0
    try:
        while True:
            ok, frame, landmarks = tracker.read()
            if not ok:
                print("camera returned no frame; retrying")
                time.sleep(0.2)
                continue

            now = time.perf_counter()
            dt = now - prev
            prev = now
            fps = 1.0 / dt if dt > 0 else fps

            # --- classification + controller: one bad frame must not kill the loop
            gesture = None
            pinch_y = None
            ratio = None
            try:
                gesture = current_gesture(landmarks)
                if landmarks:
                    ratio = pinch_ratio(landmarks)
                    # pinch midpoint y (thumb tip + index tip) / 2, always
                    pinch_y = (landmarks[4][1] + landmarks[8][1]) / 2
                events = controller.feed(gesture, pinch_y, ratio, now)
                for event in events:
                    print("event:", event)
                    broadcast(event)
            except Exception as exc:  # noqa: BLE001 - keep the loop alive
                if now - last_error_log >= 1.0:
                    last_error_log = now
                    print(f"[warn] frame classification failed ({exc!r}); continuing")

            if args.debug and landmarks and now - last_debug_log >= 1.0:
                last_debug_log = now
                from gesture.classifier import (
                    _hand_size,
                    _pts,
                    finger_count,
                )

                pts = _pts(landmarks)
                size = _hand_size(landmarks)
                if pts and size > 0:
                    from gesture.classifier import (
                        PINCH_OFF_RATIO,
                        PINCH_ON_RATIO,
                        thumb_extension,
                        thumb_up_amount,
                    )

                    pinch_state = "on" if controller.pinch_on else "off"
                    latched = controller.latched is not None
                    tu = thumb_up_amount(landmarks) or 0.0
                    te = thumb_extension(landmarks) or 0.0
                    print(
                        f"[debug] gesture={gesture} fingers={finger_count(landmarks)} "
                        f"pinch_ratio={ratio:.3f} hand_size={size:.4f} "
                        f"thumb_up={tu:.3f} thumb_ext={te:.3f} "
                        f"fps={fps:.1f} latched={latched} pinch={pinch_state} "
                        f"base={controller.base:.1f} "
                        f"(thresholds on<{PINCH_ON_RATIO} off>{PINCH_OFF_RATIO})"
                    )

            if now - last_status >= STATUS_INTERVAL:
                last_status = now
                broadcast(
                    {
                        "type": "status",
                        "hand": landmarks is not None,
                        "gesture": gesture,
                        "fps": round(fps, 1),
                        "hold": round(controller.hold_progress(now), 2),
                    }
                )

            draw_hand(frame, landmarks)  # never raises

            draw_hud(frame, gesture, controller.hold_progress(now), fps)
            cv2.imshow("HEATWIN gesture control", frame)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
    except KeyboardInterrupt:
        pass
    finally:
        tracker.release()
        print("camera released; windows closed")


if __name__ == "__main__":
    main()
