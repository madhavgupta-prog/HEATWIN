"""Pure gesture classification from hand landmarks. No camera, no I/O.

THE landmark format (a plain list, exactly what hand_tracker.py produces):

    landmarks: list[Point] | None
        None                       -> no hand visible this frame
        list of exactly 21 points, each a sequence of >= 2 numbers
        (x, y, z) floats in image-normalised coords, x/y in [0, 1],
        in MediaPipe hand order (0 = wrist, 4 = thumb tip, 8 = index tip,
        20 = pinky tip). z may be omitted by callers (2-tuples are valid).

Functions validate the structure and return neutral results (None / False)
for malformed input instead of raising.
"""

from __future__ import annotations

from typing import Optional, Sequence

Point = Sequence[float]  # (x, y[, z]) in image-normalised coords
Landmarks = Optional[list[Point]]  # 21 points, or None when no hand is seen
HAND_LANDMARK_COUNT = 21

# --- pinch hysteresis thresholds (tune to your hand) -----------------------
# ratio = dist(thumb_tip, index_tip) / hand_size.
# Measured on a real hand: deliberate pinch 0.13-0.19, transitional
# 0.23-0.29, fist 0.38, open hand 0.5-1.0.
PINCH_ON_RATIO = 0.20  # pinch STARTS when ratio < PINCH_ON_RATIO
PINCH_OFF_RATIO = 0.30  # pinch ENDS (already on) when ratio > PINCH_OFF_RATIO

# --- thumbs-up vs fist discrimination (hand_size-normalised) ---------------
# thumb tip must be clearly ABOVE (smaller y than) thumb MCP/IP and index MCP
THUMB_UP_MIN = 0.35  # tip above index-MCP by >= 0.35 * hand_size
THUMB_EXT_MIN = 0.60  # tip-to-index-MCP distance >= 0.60 * hand_size

WRIST = 0
THUMB_TIP = 4
THUMB_IP = 3
THUMB_MCP = 2
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20

_FINGERS = (
    (INDEX_MCP, INDEX_PIP, INDEX_TIP),
    (MIDDLE_MCP, MIDDLE_PIP, MIDDLE_TIP),
    (RING_MCP, RING_PIP, RING_TIP),
    (PINKY_MCP, PINKY_PIP, PINKY_TIP),
)
FINGER_NAMES = ("index", "middle", "ring", "pinky")


def _pts(landmarks: Landmarks) -> Optional[list[Point]]:
    """Validated point list, or None when the input is malformed."""
    if (
        not isinstance(landmarks, (list, tuple))
        or len(landmarks) != HAND_LANDMARK_COUNT
    ):
        return None
    for point in landmarks:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            return None
        for value in point:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return None
    return list(landmarks)


def _dist(a: Sequence[float], b: Sequence[float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _hand_size(landmarks: Landmarks) -> float:
    """Reference length: wrist -> middle-finger MCP (robust to distance)."""
    p = _pts(landmarks)
    if p is None:
        return 0.0
    return max(_dist(p[WRIST], p[MIDDLE_MCP]), 1e-6)


def _finger_extended(landmarks: Landmarks, mcp: int, pip: int, tip: int) -> bool:
    """Finger is extended if tip is farther from wrist than the PIP joint."""
    p = _pts(landmarks)
    if p is None:
        return False
    wrist = p[WRIST]
    return _dist(p[tip], wrist) > _dist(p[pip], wrist) * 1.05


def finger_count(landmarks: Landmarks) -> int:
    """Number of extended fingers (0..5), thumb counted by sideways span."""
    p = _pts(landmarks)
    if p is None:
        return 0
    count = sum(
        _finger_extended(landmarks, mcp, pip, tip) for mcp, pip, tip in _FINGERS
    )
    # Thumb: distance from thumb tip to pinky MCP relative to index MCP to pinky MCP.
    span_tip = _dist(p[THUMB_TIP], p[PINKY_MCP])
    span_mcp = _dist(p[INDEX_MCP], p[PINKY_MCP])
    if span_tip > span_mcp * 1.15:
        count += 1
    return count


def extended_fingers(landmarks: Landmarks) -> tuple[bool, bool, bool, bool]:
    """Which of index/middle/ring/pinky are extended."""
    return tuple(
        _finger_extended(landmarks, mcp, pip, tip) for mcp, pip, tip in _FINGERS
    )  # type: ignore[return-value]


def pinch_ratio(landmarks: Landmarks) -> Optional[float]:
    """dist(thumb_tip, index_tip) / hand_size, or None on bad input."""
    p = _pts(landmarks)
    size = _hand_size(landmarks)
    if p is None or size <= 0:
        return None
    return _dist(p[THUMB_TIP], p[INDEX_TIP]) / size


def is_pinch(landmarks: Landmarks) -> bool:
    """True when pinch_ratio is below the ON threshold (no hysteresis here)."""
    ratio = pinch_ratio(landmarks)
    return ratio is not None and ratio < PINCH_ON_RATIO


def is_open_palm(landmarks: Landmarks) -> bool:
    return finger_count(landmarks) >= 4


def is_fist(landmarks: Landmarks) -> bool:
    """All four fingers folded and thumb tucked across."""
    p = _pts(landmarks)
    if p is None:
        return False
    folded = all(
        not _finger_extended(landmarks, mcp, pip, tip) for mcp, pip, tip in _FINGERS
    )
    tucked = _dist(p[THUMB_TIP], p[INDEX_MCP]) < _hand_size(landmarks) * 0.75
    return bool(folded and tucked)


def thumb_up_amount(landmarks: Landmarks) -> Optional[float]:
    """Thumb-tip height above index MCP, / hand_size (negative = below)."""
    p = _pts(landmarks)
    size = _hand_size(landmarks)
    if p is None or size <= 0:
        return None
    return (p[INDEX_MCP][1] - p[THUMB_TIP][1]) / size


def thumb_extension(landmarks: Landmarks) -> Optional[float]:
    """Thumb-tip to index-MCP distance, / hand_size."""
    p = _pts(landmarks)
    size = _hand_size(landmarks)
    if p is None or size <= 0:
        return None
    return _dist(p[THUMB_TIP], p[INDEX_MCP]) / size


def is_thumbs_up(landmarks: Landmarks) -> bool:
    """Thumb clearly extended UPWARD, other four fingers curled.

    Requires ALL of: tip above thumb MCP/IP and above index MCP by
    >= THUMB_UP_MIN * hand_size, tip-to-index-MCP >= THUMB_EXT_MIN * hand_size.
    """
    p = _pts(landmarks)
    if p is None:
        return False
    folded = all(
        not _finger_extended(landmarks, mcp, pip, tip) for mcp, pip, tip in _FINGERS
    )
    if not folded:
        return False
    above_mcp = p[THUMB_TIP][1] < p[THUMB_MCP][1] and p[THUMB_TIP][1] < p[THUMB_IP][1]
    up_amount = thumb_up_amount(landmarks)
    ext_amount = thumb_extension(landmarks)
    return bool(
        above_mcp
        and up_amount is not None
        and up_amount >= THUMB_UP_MIN
        and ext_amount is not None
        and ext_amount >= THUMB_EXT_MIN
    )


def index_tip_y(landmarks: Landmarks) -> Optional[float]:
    """Normalised y of index tip (0 = top of frame, 1 = bottom)."""
    p = _pts(landmarks)
    return float(p[INDEX_TIP][1]) if p is not None else None


def pinch_height(landmarks: Landmarks) -> Optional[float]:
    """Normalised y of the pinch midpoint (thumb tip + index tip), 0..1."""
    p = _pts(landmarks)
    if p is None:
        return None
    return float((p[THUMB_TIP][1] + p[INDEX_TIP][1]) / 2)


def current_gesture(landmarks: Landmarks) -> Optional[str]:
    """Best-effort single label for the current frame (None on bad/no input)."""
    if _pts(landmarks) is None:
        return None
    if is_pinch(landmarks):
        return "pinch"
    if is_thumbs_up(landmarks):
        return "thumbs_up"
    if is_fist(landmarks):
        return "fist"
    if is_open_palm(landmarks):
        return "open_palm"
    n = finger_count(landmarks)
    if n in (1, 2, 3):
        return str(n)
    return None
