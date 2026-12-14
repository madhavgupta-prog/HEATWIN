"""Self-contained hand-skeleton drawing (no mediapipe imports needed)."""

from __future__ import annotations

import cv2

# Standard 21-landmark hand skeleton as (start, end) index pairs.
HAND_CONNECTIONS = (
    (0, 1),
    (1, 2),
    (2, 3),
    (3, 4),  # thumb
    (0, 5),
    (5, 6),
    (6, 7),
    (7, 8),  # index
    (5, 9),
    (9, 10),
    (10, 11),
    (11, 12),  # middle
    (9, 13),
    (13, 14),
    (14, 15),
    (15, 16),  # ring
    (13, 17),
    (0, 17),
    (17, 18),
    (18, 19),
    (19, 20),  # pinky + palm base
)

POINT_COUNT = 21


def draw_hand(frame, landmarks) -> None:
    """Draw the hand skeleton on a BGR frame. Never raises.

    landmarks: the flat list of 21 normalised (x, y[, z]) points produced by
    hand_tracker.py, or None/malformed input (drawing is skipped silently).
    """
    try:
        if not isinstance(landmarks, (list, tuple)) or len(landmarks) != POINT_COUNT:
            return
        h, w = frame.shape[:2]
        pts = []
        for point in landmarks:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                return
            x, y = point[0], point[1]
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return
            pts.append((int(x * w), int(y * h)))
        for a, b in HAND_CONNECTIONS:
            cv2.line(frame, pts[a], pts[b], (0, 255, 0), 2)
        for p in pts:
            cv2.circle(frame, p, 4, (0, 0, 255), -1)
    except Exception:
        # A drawing error must never kill the capture loop.
        pass
