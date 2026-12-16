/**
 * Pure parsing/reduction for HEATWIN gesture WebSocket messages.
 *
 * The gesture service (gesture/server.py) sends exactly these shapes:
 *   {"type":"status","hand":boolean,"gesture":string,"fps":number,"hold":number}
 *   {"type":"controller","value":"P"|"PI"|"PID"}
 *   {"type":"setpoint","value":number,"commit":boolean}
 *   {"type":"apply"}
 *   {"type":"playpause"}
 *   {"type":"reset"}
 * Unknown types / malformed input parse to null; parseGestureMessage never throws.
 */

export type GestureMessage =
  | {
      kind: "status";
      hand: boolean;
      gesture: string;
      fps: number;
      hold: number;
    }
  | { kind: "controller"; value: "P" | "PI" | "PID" }
  | { kind: "setpoint"; value: number; commit: boolean }
  | { kind: "apply" }
  | { kind: "playpause" }
  | { kind: "reset" };

const CONTROLLERS = ["P", "PI", "PID"] as const;
const SETPOINT_MIN = 35;
const SETPOINT_MAX = 70;
const SETPOINT_STEP = 0.5;

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** Clamp to [35, 70] and snap to the nearest 0.5 degC. */
export function clampSetpoint(value: number): number {
  const clamped = Math.min(SETPOINT_MAX, Math.max(SETPOINT_MIN, value));
  return Math.round(clamped / SETPOINT_STEP) * SETPOINT_STEP;
}

/**
 * Parse one raw WebSocket frame. Returns null on malformed JSON, unknown
 * types, wrong value types or non-finite numbers — never throws.
 */
export function parseGestureMessage(raw: string): GestureMessage | null {
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    return null;
  }
  const msg = data as Record<string, unknown>;

  switch (msg.type) {
    case "status": {
      if (
        typeof msg.hand !== "boolean" ||
        typeof msg.gesture !== "string" ||
        !isFiniteNumber(msg.fps) ||
        !isFiniteNumber(msg.hold)
      ) {
        return null;
      }
      const hold = Math.min(1, Math.max(0, msg.hold));
      return {
        kind: "status",
        hand: msg.hand,
        gesture: msg.gesture,
        fps: msg.fps,
        hold,
      };
    }
    case "controller": {
      const value = msg.value;
      if (
        typeof value !== "string" ||
        !(CONTROLLERS as readonly string[]).includes(value)
      ) {
        return null;
      }
      return { kind: "controller", value: value as "P" | "PI" | "PID" };
    }
    case "setpoint": {
      if (!isFiniteNumber(msg.value) || typeof msg.commit !== "boolean") {
        return null;
      }
      return {
        kind: "setpoint",
        value: clampSetpoint(msg.value),
        commit: msg.commit,
      };
    }
    case "apply":
    case "playpause":
    case "reset":
      return { kind: msg.type };
    default:
      return null;
  }
}
