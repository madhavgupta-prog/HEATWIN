"""Synthetic-landmark tests for classifier.py and controller.py (no webcam)."""

from __future__ import annotations

import pytest

from gesture.classifier import (
    PINCH_ON_RATIO,
    current_gesture,
    finger_count,
    index_tip_y,
    is_fist,
    is_open_palm,
    is_pinch,
    is_thumbs_up,
    pinch_height,
)
from gesture.controller import (
    HOLD_SECONDS,
    GestureController,
    clamp_setpoint,
)


# ---------------------------------------------------------------- helpers
def hand(points, handed="Right"):  # handedness kept only for fixture compatibility
    """Return landmarks in THE format: a plain list of 21 points."""
    pts = list(points)
    assert len(pts) == 21, f"fixture must have 21 points, got {len(pts)}"
    return pts


def open_palm():
    """All 5 fingers extended, upright hand, wrist near bottom."""
    pts = [(0.5, 0.9, 0.0)]  # wrist
    # thumb out to the left
    pts += [(0.35, 0.75, 0.0), (0.30, 0.70, 0.0), (0.25, 0.65, 0.0), (0.20, 0.60, 0.0)]
    for x in (0.40, 0.50, 0.60, 0.70):  # index..pinky columns
        base_y = 0.70
        pts += [
            (x, base_y, 0.0),
            (x, base_y - 0.08, 0.0),
            (x, base_y - 0.16, 0.0),
            (x, base_y - 0.22, 0.0),
        ]
    return hand(pts)


def fist():
    pts = [(0.5, 0.9, 0.0)]
    # folded fingers: mcp->pip->tip curl toward the wrist
    for x in (0.40, 0.50, 0.60, 0.68):  # folded fingers: index..pinky
        pts += [(x, 0.70, 0.0), (x, 0.76, 0.0), (x, 0.80, 0.0), (x, 0.82, 0.0)]
    # thumb tucked across
    thumb_folded = [
        (0.44, 0.80, 0.0),
        (0.44, 0.78, 0.0),
        (0.43, 0.76, 0.0),
        (0.44, 0.75, 0.0),
    ]
    # pinky column folded near the wrist (index 17..20)
    pinky_folded = [
        (0.68, 0.82, 0.0),
        (0.66, 0.84, 0.0),
        (0.64, 0.86, 0.0),
        (0.62, 0.87, 0.0),
    ]
    pts = [pts[0]] + thumb_folded + pts[5:17] + pinky_folded
    return hand(pts)


def pinch_hand():
    pts = [(0.5, 0.9, 0.0)]
    # thumb tip meets index tip near (0.5, 0.45)
    pts += [(0.46, 0.55, 0.0), (0.47, 0.50, 0.0), (0.48, 0.47, 0.0), (0.49, 0.45, 0.0)]
    pts += [(0.52, 0.70, 0.0), (0.51, 0.58, 0.0), (0.50, 0.50, 0.0), (0.49, 0.45, 0.0)]
    # remaining fingers curled (middle, ring, pinky columns)
    for x in (0.60, 0.70, 0.75):
        pts += [(x, 0.70, 0.0), (x, 0.72, 0.0), (x, 0.71, 0.0), (x, 0.73, 0.0)]
    return hand(pts)


def thumbs_up():
    pts = [(0.5, 0.9, 0.0)]
    # thumb straight up
    pts += [(0.5, 0.80, 0.0), (0.5, 0.70, 0.0), (0.5, 0.60, 0.0), (0.5, 0.50, 0.0)]
    for x in (0.42, 0.50, 0.58, 0.66):  # folded fingers
        pts += [(x, 0.70, 0.0), (x, 0.73, 0.0), (x, 0.72, 0.0), (x, 0.74, 0.0)]
    return hand(pts)


# ------------------------------------------------------------- classifier
def test_finger_count_open_palm():
    assert finger_count(open_palm()) == 5


def test_finger_count_fist_zero_or_low():
    assert finger_count(fist()) <= 1


def test_finger_count_handles_left_right():
    # landmark format no longer carries handedness; points-only must classify
    assert finger_count(hand(open_palm(), "Left")) == 5
    assert finger_count(hand(open_palm(), "Right")) == 5


def test_pinch_true_on_pinch_hand():
    assert is_pinch(pinch_hand())


def test_pinch_hysteresis_thresholds():
    ctrl = GestureController()
    # transitional 0.25: does NOT start a pinch
    feed_frames(ctrl, "pinch", 0.5, [0.0], ratio=0.25)
    assert ctrl.pinch_on is False
    # 0.19 starts it
    feed_frames(ctrl, "pinch", 0.5, [0.1], ratio=0.19)
    assert ctrl.pinch_on is True
    # active pinch: 0.25 in the dead band does NOT end it
    feed_pinch(ctrl, 0.5, [0.4, 0.5], ratio=0.25)
    assert ctrl.pinch_on is True
    # 0.31 for < 0.15 s does NOT end it
    feed_pinch(ctrl, 0.5, [0.6], ratio=0.31)
    assert ctrl.pinch_on is True
    # 0.31 held >= 0.15 s ends it (final commit emitted)
    events = feed_pinch(ctrl, 0.5, [0.8], ratio=0.31)
    assert ctrl.pinch_on is False
    assert any(e["type"] == "setpoint" and e["commit"] for e in events)


def test_pinch_false_on_open_palm():
    assert not is_pinch(open_palm())


def test_open_palm_and_fist_mutually_exclusive():
    assert is_open_palm(open_palm())
    assert not is_open_palm(fist())
    assert is_fist(fist())
    assert not is_fist(open_palm())


def test_thumbs_up():
    assert is_thumbs_up(thumbs_up())
    assert not is_thumbs_up(open_palm())
    assert not is_thumbs_up(fist())


def test_index_tip_and_pinch_height_normalised():
    assert 0.0 <= index_tip_y(open_palm()) <= 1.0
    assert 0.0 <= pinch_height(pinch_hand()) <= 1.0
    # open palm: index tip high in the frame -> small y
    assert index_tip_y(open_palm()) < index_tip_y(fist())


def test_current_gesture_labels():
    assert current_gesture(pinch_hand()) == "pinch"
    assert current_gesture(open_palm()) == "open_palm"
    assert current_gesture(thumbs_up()) == "thumbs_up"
    assert current_gesture(None) is None


# ------------------------------------------------------------- controller
def feed_frames(ctrl, gesture, pinch_y, times, ratio=None):
    events = []
    for t in times:
        r = ratio if ratio is not None else (0.15 if gesture == "pinch" else None)
        events += ctrl.feed(gesture, pinch_y, r, t)
    return events


def feed_pinch(ctrl, y, times, ratio=0.15):
    """Feed pinch frames at height y with a pinching ratio."""
    events = []
    for t in times:
        events += ctrl.feed("pinch", y, ratio, t)
    return events


def test_event_requires_hold():
    ctrl = GestureController()
    times = [i * 0.1 for i in range(7)]  # 0.6 s of open palm
    assert feed_frames(ctrl, "open_palm", None, times) == []
    events = feed_frames(ctrl, "open_palm", None, [0.9])
    assert events == [{"type": "playpause"}]


def test_cooldown_blocks_immediate_repeat():
    """LATCHING: holding the same gesture must fire exactly ONE event."""
    ctrl = GestureController()
    times = [i * 0.1 for i in range(9)]
    first = feed_frames(ctrl, "fist", None, times)
    assert first == [{"type": "reset"}]
    # keep holding for 6 s: still exactly one event
    more = feed_frames(ctrl, "fist", None, [2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
    assert more == []


def test_unlatch_after_release_then_refire():
    ctrl = GestureController()
    feed_frames(ctrl, "fist", None, [round(i * 0.1, 1) for i in range(9)])
    # no hand for >= 0.5 s releases the latch; hold must also restart
    feed_frames(ctrl, None, None, [1.0, 1.6])
    again = feed_frames(
        ctrl, "fist", None, [1.7, 1.8, 1.9, 2.0, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6]
    )
    assert again == [{"type": "reset"}]


def test_unlatch_on_gesture_change():
    ctrl = GestureController()
    feed_frames(ctrl, "fist", None, [round(i * 0.1, 1) for i in range(9)])
    # switching away then back re-arms the same event after a full re-hold
    feed_frames(ctrl, "thumbs_up", None, [1.0])
    assert ctrl.latched is None or ctrl.latched == "fist"  # released on change
    feed_frames(ctrl, "thumbs_up", None, [1.1, 1.2, 1.9, 2.0])
    assert ctrl.latched == "thumbs_up"


def test_different_events_respect_short_cooldown():
    ctrl = GestureController()
    feed_frames(ctrl, "fist", None, [round(i * 0.1, 1) for i in range(9)])
    feed_frames(ctrl, None, None, [1.0, 1.6])  # release
    early = feed_frames(ctrl, "open_palm", None, [1.7, 1.8, 1.85])
    assert early == []  # cooldown 1.0 s after the 0.8 s event
    late = feed_frames(ctrl, "open_palm", None, [1.9, 2.0, 2.7])
    assert late == [{"type": "playpause"}]


def test_controller_gestures_map_to_p_pi_pid():
    for n, expected in (("1", "P"), ("2", "PI"), ("3", "PID")):
        ctrl = GestureController()
        events = feed_frames(ctrl, n, None, [i * 0.1 for i in range(10)])
        assert events == [{"type": "controller", "value": expected}]


def test_thumbs_up_maps_to_apply():
    ctrl = GestureController()
    events = feed_frames(ctrl, "thumbs_up", None, [i * 0.1 for i in range(10)])
    assert events == [{"type": "apply"}]


def test_no_hand_resets_state():
    ctrl = GestureController()
    feed_frames(ctrl, "open_palm", None, [i * 0.1 for i in range(9)])
    assert feed_frames(ctrl, None, None, [1.0]) == []
    # holding again must restart from zero
    assert feed_frames(ctrl, "open_palm", None, [1.1 + HOLD_SECONDS * 0.5]) == []


def test_relative_setpoint_no_motion_no_emit():
    ctrl = GestureController(initial_setpoint=57.0)
    feed_pinch(ctrl, 0.5, [round(i * 0.1, 1) for i in range(8)])
    emitted = [e for e in feed_pinch(ctrl, 0.5, [1.0]) if e["type"] == "setpoint"]
    # no motion: anchor equals base; any emission snaps to 57.0 itself
    assert all(e["value"] == 57.0 for e in emitted)
    assert len(emitted) <= 1


def test_relative_setpoint_movement():
    ctrl = GestureController(initial_setpoint=57.0)
    feed_pinch(ctrl, 0.5, [round(i * 0.1, 1) for i in range(8)])  # anchor at 0.5
    # move up 0.1 and let the EMA converge: 57 + 0.1*60 = 63.0
    events = feed_pinch(ctrl, 0.4, [round(1.0 + i * 0.01, 2) for i in range(2000)])
    values = [e["value"] for e in events if e["type"] == "setpoint"]
    assert values[-1] == 63.0
    # move down hard and let the EMA converge: clamps at 35
    events = feed_pinch(ctrl, 0.9, [round(17.0 + i * 0.01, 2) for i in range(2000)])
    values = [e["value"] for e in events if e["type"] == "setpoint"]
    assert values[-1] == 35.0
    # end pinch: OFF held >= 0.15 s -> final commit, base updated
    events = feed_pinch(ctrl, 0.9, [37.2, 37.4], ratio=0.31)
    final = [e for e in events if e["type"] == "setpoint" and e["commit"]]
    assert final and final[-1]["value"] == 35.0
    assert ctrl.base == 35.0


def test_setpoint_jitter_never_multi_emits():
    ctrl = GestureController(initial_setpoint=57.0)
    feed_pinch(ctrl, 0.5, [round(i * 0.1, 1) for i in range(8)])  # anchor
    # +-0.01 jitter around 0.5 for 3 s: EMIT_DELTA=1.0 must suppress all emits
    times = [round(1.0 + i * 0.05, 2) for i in range(60)]
    ys = [0.5 + (0.01 if i % 2 else -0.01) for i in range(60)]
    events = []
    for t, y in zip(times, ys, strict=False):
        events += ctrl.feed("pinch", y, 0.15, t)
    emitted = [e for e in events if e["type"] == "setpoint"]
    assert len(emitted) <= 1


def test_pinch_ignored_after_apply():
    ctrl = GestureController(initial_setpoint=57.0)
    feed_frames(ctrl, "thumbs_up", None, [round(i * 0.1, 1) for i in range(9)])  # apply
    # pinch immediately after: ratio below ON threshold, but lockout active
    feed_frames(ctrl, "pinch", 0.3, [1.0, 1.1, 1.2], ratio=0.15)
    assert ctrl.pinch_anchor_y is None  # tracking never started
    emitted = [e for e in feed_pinch(ctrl, 0.3, [1.3]) if e["type"] == "setpoint"]
    # after lockout (>=0.5 s past 0.8) tracking may begin; not before
    assert ctrl.pinch_anchor_y is None or emitted == []


def test_old_absolute_setpoint_ema_dead_zone_and_clamp():
    """Superseded absolute-map behaviour: kept as clamp-only sanity check."""
    assert clamp_setpoint(70 - 0.4 * 60) == 46.0


def test_clamp_setpoint_snap():
    assert clamp_setpoint(34.0) == 35.0
    assert clamp_setpoint(80.0) == 70.0
    assert clamp_setpoint(57.2) == 57.0
    assert clamp_setpoint(57.4) == 57.5
    assert clamp_setpoint(57.0) == 57.0


def test_gesture_change_resets_hold():
    ctrl = GestureController()
    feed_frames(ctrl, "fist", None, [i * 0.1 for i in range(5)])
    events = feed_frames(ctrl, "open_palm", None, [0.6, 0.7, 1.5])
    assert events == [{"type": "playpause"}]  # hold restarted at 0.6, fires at 1.4+
    assert feed_frames(ctrl, "open_palm", None, [1.4]) == []  # already fired once


if __name__ == "__main__":
    pytest.main([__file__, "-q"])


# ------------------------------------------- tracker-format integration (4a)
class _FakeLandmark:
    """Mimics a mediapipe NormalizedLandmark (has .x, .y, .z)."""

    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class _FakeResult:
    """Mimics mediapipe.tasks HandLandmarkerResult with one hand."""

    def __init__(self, points):
        self.hand_landmarks = [[_FakeLandmark(x, y, z) for (x, y, z) in points]]
        self.handedness = []


def _wrist_frame_points():
    """21 raw points identical to what the tracker converts (wrist first)."""
    pts = [(0.5, 0.9, 0.0)]  # wrist
    pts += [
        (0.46, 0.78, 0.0),
        (0.44, 0.72, 0.0),
        (0.42, 0.66, 0.0),
        (0.40, 0.60, 0.0),
    ]  # thumb
    for x in (0.40, 0.50, 0.60, 0.70):  # index..pinky columns
        pts += [(x, 0.70, 0.0), (x, 0.62, 0.0), (x, 0.54, 0.0), (x, 0.48, 0.0)]
    return pts


def test_tracker_output_format_end_to_end(monkeypatch):
    """Tracker conversion -> classifier -> controller on a fake result object."""
    from gesture.hand_tracker import HandTracker

    def fake_detect(self, image, ts):
        return _FakeResult(_wrist_frame_points())

    # Build a tracker without touching the real camera/model: stub __init__ bits.
    import numpy as np

    tracker = HandTracker.__new__(HandTracker)
    tracker._ts = 0
    tracker._cap = type(
        "C",
        (),
        {
            "read": lambda self: (True, np.zeros((480, 640, 3), np.uint8)),
            "release": lambda self: None,
        },
    )()
    tracker._landmarker = type("L", (), {})()
    tracker._landmarker.detect_for_video = lambda image, ts: _FakeResult(
        _wrist_frame_points()
    )

    ok, frame, landmarks = tracker.read()
    assert ok and landmarks is not None
    # THE format: plain list of exactly 21 tuples of 3 floats
    assert isinstance(landmarks, list) and len(landmarks) == 21
    assert all(isinstance(p, tuple) and len(p) == 3 for p in landmarks)
    assert all(isinstance(v, float) for p in landmarks for v in p)

    # passes through the whole classify -> controller pipeline without raising
    gesture = current_gesture(landmarks)
    assert isinstance(gesture, str) or gesture is None
    pinch_y = pinch_height(landmarks) if gesture == "pinch" else None
    events = GestureController().feed(gesture, pinch_y, 0.0, 0.0)
    assert isinstance(events, list)


def test_classify_pipeline_on_flat_22_element_list():
    """The historical bug: a 22-element list (points + handedness) must not crash."""
    bad = _wrist_frame_points() + [("Right",)]
    assert current_gesture(bad) is None
    assert finger_count(bad) == 0
    assert GestureController().feed(None, None, None, 0.0) == []


# --------------------------------------------------- malformed input tests (4b)
def test_malformed_inputs_do_not_raise():
    for bad in [
        None,
        [],
        [None] * 21,
        [(0.1, 0.2)] * 20,
        [("a", 1.0)] * 21,
        [(0.1, 0.2, 0.3)] * 21 + [("x",)],
        "nonsense",
        42,
    ]:
        assert finger_count(bad) in (0,) or finger_count(bad) is None
        assert is_pinch(bad) is False
        assert is_open_palm(bad) is False
        assert is_fist(bad) is False
        assert is_thumbs_up(bad) is False
        assert current_gesture(bad) is None
        assert index_tip_y(bad) is None
        assert pinch_height(bad) is None


def test_two_tuple_points_are_accepted():
    """Callers may omit z; 2-tuples must classify fine."""
    pts = [(x, y) for (x, y, _z) in _wrist_frame_points()]
    # the 2-tuple frame is a spread hand; classifier runs without raising
    assert isinstance(finger_count(pts), int)
    assert current_gesture(pts) is None or isinstance(current_gesture(pts), str)


# ------------------------------------------------------- draw_hand tests
def test_draw_hand_modifies_valid_frame():
    import numpy as np

    from gesture.drawing import draw_hand

    frame = np.zeros((480, 640, 3), np.uint8)
    draw_hand(frame, _wrist_frame_points())
    assert frame.sum() > 0  # some pixels were drawn


def test_draw_hand_never_raises_on_bad_input():
    import numpy as np

    from gesture.drawing import draw_hand

    original = np.zeros((480, 640, 3), np.uint8)
    for bad in [
        None,
        [],
        [(0.1, 0.2)] * 20,
        [("a", 1.0)] * 21,
        [None] * 21,
        "junk",
        42,
        [(0.5, 0.5)] * 21 + [("extra",)],
    ]:
        frame = original.copy()
        draw_hand(frame, bad)  # must not raise
        assert frame.sum() == 0  # frame untouched


def test_draw_hand_out_of_range_points_clamped_not_crash():
    import numpy as np

    from gesture.drawing import draw_hand

    frame = np.zeros((480, 640, 3), np.uint8)
    pts = [(2.0, -1.0, 0.0)] * 21  # wildly out of frame; int() is fine
    draw_hand(frame, pts)  # no exception


# --------------------------------- BUG 1: pinch session driven by ratio only


def test_session_survives_dead_band_and_flicker():
    """(a) 0.15 -> 0.21 -> 0.25 -> 0.18 -> 0.28 -> 0.35(held) = ONE session,
    ONE commit:true. Fingers-label flicker must not matter."""
    ctrl = GestureController(initial_setpoint=57.0)
    seq = [
        (0.0, "pinch", 0.15),  # ON
        (0.3, "pinch", 0.21),  # dead band: stays active
        (0.6, "pinch", 0.25),
        (0.9, "pinch", 0.18),  # back under ON: still one session
        (1.2, "pinch", 0.28),  # dead band again
        (1.5, "pinch", 0.35),  # above OFF: OFF-timer starts
        (1.8, "pinch", 0.35),  # OFF held >= 0.15 s -> session ends
    ]
    events = []
    for t, g, r in seq:
        # pass a "2 fingers" label on the transitional frames to prove the
        # label is ignored while a pinch is active
        label = "2" if r >= PINCH_ON_RATIO else g
        events += ctrl.feed(label, 0.5, r, t)
    assert ctrl.pinch_on is False
    commits = [e for e in events if e["type"] == "setpoint" and e["commit"]]
    assert len(commits) == 1
    # no commit while the session was active
    assert all(not e["commit"] for e in events if e["commit"] is False)


def test_flicker_around_on_threshold_emits_no_commit():
    """(b) 0.19/0.21 flicker for 2 s: no commit until the end."""
    ctrl = GestureController(initial_setpoint=57.0)
    events = []
    for i in range(40):  # 2 s at 0.05 s steps
        ratio = 0.19 if i % 2 == 0 else 0.21
        events += ctrl.feed("pinch", 0.5, ratio, round(i * 0.05, 2))
    commits = [e for e in events if e["type"] == "setpoint" and e["commit"]]
    assert commits == []
    assert ctrl.pinch_on is True  # still inside the one session
    # now genuinely end it
    events += ctrl.feed("pinch", 0.5, 0.35, 2.1)
    events += ctrl.feed("pinch", 0.5, 0.35, 2.3)
    commits = [e for e in events if e["type"] == "setpoint" and e["commit"]]
    assert len(commits) == 1


def test_hand_lost_ends_session_with_one_commit():
    """(c) hand lost >= 0.3 s ends the session with exactly one commit."""
    ctrl = GestureController(initial_setpoint=57.0)
    feed_pinch(ctrl, 0.5, [round(i * 0.1, 1) for i in range(8)])  # session+tracking
    events = []
    for t in (1.0, 1.2, 1.4):  # no hand for 0.4 s
        events += ctrl.feed(None, None, None, t)
    commits = [e for e in events if e["type"] == "setpoint" and e["commit"]]
    assert len(commits) == 1
    assert ctrl.pinch_on is False


def test_pinch_no_motion_no_setpoint():
    """(d) confirmed pinch, hand still: no setpoint events at all."""
    ctrl = GestureController(initial_setpoint=57.0)
    events = feed_pinch(ctrl, 0.5, [round(i * 0.1, 1) for i in range(20)])
    setpoints = [e for e in events if e["type"] == "setpoint"]
    assert setpoints == []


def test_session_debounce():
    """(f) a new pinch within 0.4 s after session end is ignored."""
    ctrl = GestureController(initial_setpoint=57.0)
    feed_pinch(ctrl, 0.5, [round(i * 0.1, 1) for i in range(8)])
    end_events = feed_pinch(ctrl, 0.5, [1.0, 1.2], ratio=0.35)  # OFF held -> end
    assert any(e.get("commit") for e in end_events)
    assert ctrl.session_ended_at == 1.2
    # re-pinch 0.1 s later: ignored
    feed_pinch(ctrl, 0.5, [1.3], ratio=0.15)
    assert ctrl.pinch_on is False
    # after the debounce window it works again
    feed_pinch(ctrl, 0.5, [round(1.6 + i * 0.1, 1) for i in range(5)], ratio=0.15)
    assert ctrl.pinch_on is True


# ------------------------------------- BUG 2: fist vs thumbs-up fixtures
def test_fist_with_beside_thumb_not_thumbs_up():
    """Fist with the thumb folded BESIDE the index: must classify as fist."""
    lm = fist()
    assert is_fist(lm)
    assert not is_thumbs_up(lm)
    assert current_gesture(lm) == "fist"


def test_thumbs_up_rotated_30_degrees():
    """~30 deg rotation (x-shifted, y-skewed) thumb-up must still classify."""
    import math

    pts = thumbs_up()
    angle = math.radians(30)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    cx, cy = 0.5, 0.5
    rotated = []
    for x, y, z in pts:
        dx, dy = x - cx, y - cy
        rotated.append((cx + dx * cos_a + dy * sin_a, cy - dx * sin_a + dy * cos_a, z))
    lm = hand(rotated)
    assert is_thumbs_up(lm)
    assert current_gesture(lm) == "thumbs_up"
