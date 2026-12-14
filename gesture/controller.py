"""Turn per-frame gestures into DISCRETE EVENTS with latching and relative setpoint.

Discrete events (playpause/apply/reset/controller): hold ~0.8 s to confirm,
then LATCH — the same event cannot fire again until the gesture changes to a
different gesture or the hand disappears for >= RELEASE_SECONDS. A shorter
cooldown gates DIFFERENT events. Holding a gesture produces exactly ONE event.

Setpoint: RELATIVE. A confirmed pinch anchors the hand's y position and the
current base setpoint; hand movement then shifts the setpoint (up = higher).
The pinch must be stable for PINCH_STABLE_SECONDS before tracking starts, is
ignored for PINCH_LOCKOUT_SECONDS after any discrete event, and ends with
hysteresis (ratio must rise past PINCH_OFF_RATIO before tracking stops). On
end, one final setpoint event is emitted and it becomes the new base.
"""

from __future__ import annotations

from typing import Optional

from gesture.classifier import PINCH_OFF_RATIO, PINCH_ON_RATIO

HOLD_SECONDS = 0.8  # hold to confirm a discrete event
COOLDOWN_SECONDS = 1.0  # minimum gap between DIFFERENT discrete events
RELEASE_SECONDS = 0.5  # no-hand time that un-latches the last event
EMA_ALPHA = 0.25  # weight of each new y sample in the EMA
EMIT_DELTA = 1.0  # degC: emit only when |v - last_emitted| >= this
PINCH_STABLE_SECONDS = 0.25  # pinch stable this long before tracking starts
PINCH_LOCKOUT_SECONDS = 0.5  # ignore pinch this long after a discrete event
RELATIVE_GAIN = 60.0  # degC per full frame height (0.25 frame = 15 degC)
DEFAULT_BASE = 57.0
SETPOINT_MIN, SETPOINT_MAX, SETPOINT_STEP = 35.0, 70.0, 0.5

EVENT_GESTURES = {
    "1": "controller",
    "2": "controller",
    "3": "controller",
    "open_palm": "playpause",
    "fist": "reset",
    "thumbs_up": "apply",
}
CONTROLLER_BY_COUNT = {"1": "P", "2": "PI", "3": "PID"}


def clamp_setpoint(value: float) -> float:
    """Clamp to [35, 70] and snap to the 0.5 degC grid (float-tolerant)."""
    snapped = (
        round((value - SETPOINT_MIN) / SETPOINT_STEP + 1e-6) * SETPOINT_STEP
        + SETPOINT_MIN
    )
    return round(max(SETPOINT_MIN, min(SETPOINT_MAX, snapped)), 2)


class GestureController:
    """Stateful frame -> event machine. Feed one frame per call."""

    def __init__(self, initial_setpoint: float = DEFAULT_BASE) -> None:
        self.current: Optional[str] = None
        self.hold_start: Optional[float] = None
        self.last_event_at = -COOLDOWN_SECONDS
        self.latched: Optional[str] = None  # gesture whose event already fired
        self.last_no_hand_at: Optional[float] = None

        # pinch / relative setpoint state
        self.base = initial_setpoint
        self.pinch_on = False
        self.pinch_stable_since: Optional[float] = None
        self.pinch_anchor_y: Optional[float] = None
        self.pinch_anchor_base: Optional[float] = None
        self.ema_y: Optional[float] = None
        self.last_emitted: Optional[float] = None
        self.pinch_ignored_until = 0.0

    # ------------------------------------------------------------------ #
    def _release_if_idle(self, now: float) -> None:
        """Un-latch after the hand has been gone for RELEASE_SECONDS."""
        if self.current is None:
            if self.last_no_hand_at is None:
                self.last_no_hand_at = now
            elif now - self.last_no_hand_at >= RELEASE_SECONDS - 1e-9:
                self.latched = None
        else:
            self.last_no_hand_at = None

    # ------------------------------------------------------------------ #
    def _finish_pinch(self, events: list[dict]) -> None:
        """End tracking: emit one final setpoint (commit=True), set new base."""
        if self.pinch_anchor_y is None and not self.pinch_on:
            self.ema_y = None
            self.last_emitted = None
            return
        final = clamp_setpoint(
            self.last_emitted
            if self.last_emitted is not None
            else (
                self.pinch_anchor_base
                if self.pinch_anchor_base is not None
                else self.base
            )
        )
        events.append({"type": "setpoint", "value": final, "commit": True})
        self.base = final
        self.pinch_on = False
        self.pinch_stable_since = None
        self.pinch_anchor_y = None
        self.pinch_anchor_base = None
        self.ema_y = None
        self.last_emitted = None

    # ------------------------------------------------------------------ #
    def feed(
        self,
        gesture: Optional[str],
        pinch_y: Optional[float],
        pinch_ratio_value: Optional[float],
        now: float,
    ):
        """Consume one frame. Returns a list of event dicts (may be empty).

        gesture: classified label or None (no hand). For pinch frames the
        caller passes gesture="pinch" together with pinch_y (normalised y of
        the pinch midpoint) and pinch_ratio_value (thumb-index/hand-size).
        """
        events: list[dict] = []
        self._release_if_idle(now)

        if gesture is None:
            self.current, self.hold_start = None, None
            self._finish_pinch(events)
            self._release_if_idle(
                now
            )  # runs AFTER current=None so it counts no-hand time
            return events

        if gesture != self.current:
            self.current, self.hold_start = gesture, now
            self._finish_pinch(events)
            return events

        if self.hold_start is None:
            self.hold_start = now
            return events
        held = now - self.hold_start

        # --- pinch: continuous relative setpoint -------------------------- #
        if gesture == "pinch":
            # hysteresis
            if not self.pinch_on:
                if pinch_ratio_value is not None and pinch_ratio_value < PINCH_ON_RATIO:
                    self.pinch_on = True
                    self.pinch_stable_since = now
                return events
            if pinch_ratio_value is None or pinch_ratio_value > PINCH_OFF_RATIO:
                self._finish_pinch(events)
                return events
            if now < self.pinch_ignored_until:
                return events

            self.ema_y = (
                pinch_y
                if self.ema_y is None
                else self.ema_y + EMA_ALPHA * (pinch_y - self.ema_y)
            )
            if self.pinch_anchor_y is None:
                # not yet anchored: wait for stability before anchoring
                if now - self.pinch_stable_since >= PINCH_STABLE_SECONDS - 1e-9:
                    self.pinch_anchor_y = self.ema_y
                    self.pinch_anchor_base = self.base
                return events

            value = (
                self.pinch_anchor_base
                + (self.pinch_anchor_y - self.ema_y) * RELATIVE_GAIN
            )
            candidate = clamp_setpoint(value)
            raw = (
                self.pinch_anchor_base
                + (self.pinch_anchor_y - self.ema_y) * RELATIVE_GAIN
            )
            settled = abs(raw - candidate) < 0.05  # snapped value == raw (converged)
            if (
                self.last_emitted is None
                or abs(candidate - self.last_emitted) >= EMIT_DELTA
                or (settled and candidate != self.last_emitted)
            ):
                self.last_emitted = candidate
                events.append({"type": "setpoint", "value": candidate, "commit": False})
            return events

        # --- discrete events after hold, latched --------------------------- #
        if (
            gesture in EVENT_GESTURES
            and held >= HOLD_SECONDS - 1e-9
            and self.latched != gesture
            and now - self.last_event_at >= COOLDOWN_SECONDS - 1e-9
        ):
            kind = EVENT_GESTURES[gesture]
            if kind == "controller":
                events.append(
                    {"type": "controller", "value": CONTROLLER_BY_COUNT[gesture]}
                )
            else:
                events.append({"type": kind})
            self.last_event_at = now
            self.latched = gesture
            self.hold_start = None
            self.pinch_ignored_until = now + PINCH_LOCKOUT_SECONDS
        return events

    def hold_progress(self, now: float) -> float:
        """0..1 progress toward confirming the currently held gesture."""
        if self.current is None or self.hold_start is None or self.current == "pinch":
            return 0.0
        return min(max((now - self.hold_start) / HOLD_SECONDS, 0.0), 1.0)
