"""Turn per-frame gestures into DISCRETE EVENTS with latching and relative setpoint.

Discrete events (playpause/apply/reset/controller): hold ~0.8 s to confirm,
then LATCH — the same event cannot fire again until the gesture changes to a
different gesture or the hand disappears for >= RELEASE_SECONDS. A shorter
cooldown gates DIFFERENT events. Holding a gesture produces exactly ONE event.

PINCH SESSIONS (relative setpoint) are driven ONLY by pinch_ratio and hand
visibility, never by the raw finger-count classification:
  ON  when ratio < PINCH_ON_RATIO (immediate),
  OFF when ratio > PINCH_OFF_RATIO for >= PINCH_OFF_HOLD_SECONDS,
      or when the hand is lost for >= PINCH_LOST_SECONDS.
Between the two thresholds an active pinch stays active, whatever the
finger-count label says. A session reaches the tracking state after
PINCH_STABLE_SECONDS (the anchor is taken at the END of that window from the
EMA-smoothed pinch midpoint). Exactly ONE commit:true setpoint is emitted at
session end, and only if tracking was actually reached; a debounce
(PINCH_DEBOUNCE_SECONDS) suppresses a new session right after one ends.
"""

from __future__ import annotations

from typing import Optional

from gesture.classifier import PINCH_OFF_RATIO, PINCH_ON_RATIO

HOLD_SECONDS = 0.8  # hold to confirm a discrete event
COOLDOWN_SECONDS = 1.0  # minimum gap between DIFFERENT discrete events
RELEASE_SECONDS = 0.5  # no-hand time that un-latches the last event
EMA_ALPHA = 0.25  # weight of each new y sample in the EMA
EMIT_DELTA = 1.0  # degC: emit only when |v - last_emitted| >= this
PINCH_STABLE_SECONDS = 0.25  # stable this long before the anchor is taken
PINCH_LOCKOUT_SECONDS = 0.5  # ignore pinch this long after a discrete event
PINCH_OFF_HOLD_SECONDS = 0.15  # ratio above OFF threshold this long ends it
PINCH_LOST_SECONDS = 0.3  # hand lost this long ends the session
PINCH_DEBOUNCE_SECONDS = 0.4  # ignore a new pinch right after a session ends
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

        # pinch session state (driven only by ratio + visibility)
        self.base = initial_setpoint
        self.pinch_on = False  # ON confirmed (ratio below ON threshold)
        self.pinch_session = False  # ON stable, session started
        self.pinch_on_since: Optional[float] = None
        self.pinch_off_since: Optional[float] = None
        self.pinch_lost_since: Optional[float] = None
        self.pinch_anchor_y: Optional[float] = None
        self.pinch_anchor_base: Optional[float] = None
        self.ema_y: Optional[float] = None
        self.last_emitted: Optional[float] = None
        self.session_ended_at: Optional[float] = None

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
    def _end_session(self, events: list[dict], now: float) -> None:
        """Close the pinch session: ONE commit:true, then debounce."""
        tracking = self.pinch_anchor_y is not None
        if tracking:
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
        self.session_ended_at = now if tracking else self.session_ended_at
        self.pinch_on = False
        self.pinch_session = False
        self.pinch_on_since = None
        self.pinch_off_since = None
        self.pinch_lost_since = None
        self.pinch_anchor_y = None
        self.pinch_anchor_base = None
        self.ema_y = None
        self.last_emitted = None

    # ------------------------------------------------------------------ #
    def _pinch_state(
        self,
        events: list[dict],
        hand_visible: bool,
        y: Optional[float],
        ratio: Optional[float],
        now: float,
        pinch_allowed: bool,
    ) -> None:
        """Update the pinch state machine from ratio/visibility only."""
        # --- no hand ------------------------------------------------------ #
        if not hand_visible:
            if self.pinch_on:
                if self.pinch_lost_since is None:
                    self.pinch_lost_since = now
                elif now - self.pinch_lost_since >= PINCH_LOST_SECONDS - 1e-9:
                    self._end_session(events, now)
            else:
                self._end_session(events, now)  # clears any stale anchor
            return

        # --- hand visible ------------------------------------------------- #
        self.pinch_lost_since = None
        if ratio is None:
            return

        if not self.pinch_on:
            # new session requires debounce + lockout windows to have passed
            debounce_ok = (
                self.session_ended_at is None
                or now - self.session_ended_at >= PINCH_DEBOUNCE_SECONDS - 1e-9
            )
            if ratio < PINCH_ON_RATIO and pinch_allowed and debounce_ok:
                self.pinch_on = True
                self.pinch_on_since = now
                self.pinch_off_since = None
            return

        # pinch_on: OFF only when ratio stays above OFF for OFF_HOLD seconds
        if ratio > PINCH_OFF_RATIO:
            if self.pinch_off_since is None:
                self.pinch_off_since = now
            elif now - self.pinch_off_since >= PINCH_OFF_HOLD_SECONDS - 1e-9:
                self._end_session(events, now)
            return
        self.pinch_off_since = None

        # session progression: anchor at the END of the stability window
        if not self.pinch_session:
            if y is None:
                return
            self.ema_y = (
                y if self.ema_y is None else self.ema_y + EMA_ALPHA * (y - self.ema_y)
            )
            if now - self.pinch_on_since >= PINCH_STABLE_SECONDS - 1e-9:
                self.pinch_session = True
                self.pinch_anchor_y = self.ema_y
                self.pinch_anchor_base = self.base
                self.last_emitted = None  # nothing emitted while hand is still
            return

        # tracking: relative movement from the anchor
        if y is None:
            return
        self.ema_y = self.ema_y + EMA_ALPHA * (y - self.ema_y)
        value = (
            self.pinch_anchor_base + (self.pinch_anchor_y - self.ema_y) * RELATIVE_GAIN
        )
        candidate = clamp_setpoint(value)
        raw = value
        settled = abs(raw - candidate) < 0.05
        reference = (
            self.pinch_anchor_base if self.last_emitted is None else self.last_emitted
        )
        if abs(candidate - reference) >= EMIT_DELTA or (
            settled and candidate != self.last_emitted and self.last_emitted is not None
        ):
            self.last_emitted = candidate
            events.append({"type": "setpoint", "value": candidate, "commit": False})

    # ------------------------------------------------------------------ #
    def feed(
        self,
        gesture: Optional[str],
        pinch_y: Optional[float],
        pinch_ratio_value: Optional[float],
        now: float,
    ):
        """Consume one frame. Returns a list of event dicts (may be empty).

        gesture: classified label or None (no hand). The pinch state machine
        uses only pinch_y (normalised pinch-midpoint y) and pinch_ratio_value
        (thumb-index distance / hand_size) plus hand visibility — never the
        finger-count label.
        """
        events: list[dict] = []
        self._release_if_idle(now)
        hand_visible = gesture is not None

        self._pinch_state(
            events,
            hand_visible,
            pinch_y,
            pinch_ratio_value,
            now,
            pinch_allowed=True,
        )

        if gesture is None:
            self.current, self.hold_start = None, None
            self._release_if_idle(now)  # after current=None, counts no-hand time
            return events

        if gesture != self.current:
            self.current, self.hold_start = gesture, now
            return events

        if self.hold_start is None:
            self.hold_start = now
            return events
        held = now - self.hold_start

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
            self._pinch_state(
                events, True, pinch_y, pinch_ratio_value, now, pinch_allowed=False
            )
        return events

    def hold_progress(self, now: float) -> float:
        """0..1 progress toward confirming the currently held gesture."""
        if self.current is None or self.hold_start is None or self.current == "pinch":
            return 0.0
        return min(max((now - self.hold_start) / HOLD_SECONDS, 0.0), 1.0)
