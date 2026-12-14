"""OpenCV capture + MediaPipe HandLandmarker wrapper (one hand, mirrored view)."""

from __future__ import annotations

from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks.python.core.base_options import BaseOptions
from mediapipe.tasks.python.vision import (
    HandLandmarker,
    HandLandmarkerOptions,
    RunningMode,
)

MODEL_PATH = Path(__file__).parent / "models" / "hand_landmarker.task"

# MediaPipe hand landmark indices.
WRIST = 0
THUMB_TIP = 4
INDEX_MCP = 5
INDEX_PIP = 6
INDEX_TIP = 8
MIDDLE_MCP = 9
MIDDLE_PIP = 10
RING_MCP = 13
RING_PIP = 14
PINKY_MCP = 17
PINKY_PIP = 18


class HandTracker:
    """Yield (frame, landmarks|None) per captured frame; landmarks already mirrored."""

    def __init__(self, camera_index: int = 0):
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"model missing: {MODEL_PATH} — run 'python -m gesture.download_model'"
            )
        options = HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=0.6,
            min_tracking_confidence=0.6,
        )
        self._landmarker = HandLandmarker.create_from_options(options)
        self._cap = cv2.VideoCapture(camera_index)
        if not self._cap.isOpened():
            self._landmarker.close()
            raise RuntimeError(f"cannot open camera index {camera_index}")
        self._ts = 0

    def read(self):
        """Return (ok, frame_mirrored, landmarks_or_None).

        landmarks is the format defined in classifier.py: None when no hand,
        else a list of exactly 21 (x, y, z) float tuples, image-normalised.
        """
        ok, frame = self._cap.read()
        if not ok:
            return False, None, None
        frame = cv2.flip(frame, 1)  # mirror so movement feels natural
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self._ts += 1
        result = self._landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), self._ts
        )
        landmarks = None
        if result.hand_landmarks:
            landmarks = [
                (float(p.x), float(p.y), float(p.z)) for p in result.hand_landmarks[0]
            ]
        return True, frame, landmarks

    def release(self) -> None:
        self._cap.release()
        self._landmarker.close()
        cv2.destroyAllWindows()
