import { describe, expect, it } from "vitest";
import { clampSetpoint, parseGestureMessage } from "./gestureMessages";

describe("parseGestureMessage", () => {
  it("parses all six action/status types", () => {
    expect(
      parseGestureMessage(
        '{"type":"status","hand":true,"gesture":"pinch","fps":24.0,"hold":0.4}',
      ),
    ).toEqual({
      kind: "status",
      hand: true,
      gesture: "pinch",
      fps: 24.0,
      hold: 0.4,
    });
    expect(parseGestureMessage('{"type":"controller","value":"PI"}')).toEqual({
      kind: "controller",
      value: "PI",
    });
    expect(
      parseGestureMessage('{"type":"setpoint","value":61.5,"commit":false}'),
    ).toEqual({
      kind: "setpoint",
      value: 61.5,
      commit: false,
    });
    expect(parseGestureMessage('{"type":"apply"}')).toEqual({ kind: "apply" });
    expect(parseGestureMessage('{"type":"playpause"}')).toEqual({
      kind: "playpause",
    });
    expect(parseGestureMessage('{"type":"reset"}')).toEqual({ kind: "reset" });
  });

  it("returns null on malformed input", () => {
    expect(parseGestureMessage("not json")).toBeNull();
    expect(parseGestureMessage('{"type":"meteor"}')).toBeNull();
    expect(
      parseGestureMessage('{"type":"controller","value":"PIDD"}'),
    ).toBeNull();
    expect(parseGestureMessage('{"type":"controller"}')).toBeNull();
    expect(
      parseGestureMessage('{"type":"setpoint","value":NaN,"commit":false}'),
    ).toBeNull();
    expect(
      parseGestureMessage('{"type":"setpoint","value":"61.5","commit":false}'),
    ).toBeNull();
    expect(parseGestureMessage('{"type":"setpoint","value":61.5}')).toBeNull();
    expect(
      parseGestureMessage('{"type":"setpoint","commit":false}'),
    ).toBeNull();
    expect(
      parseGestureMessage(
        '{"type":"status","hand":"yes","gesture":"pinch","fps":24,"hold":0.4}',
      ),
    ).toBeNull();
    expect(parseGestureMessage('{"type":"status"}')).toBeNull();
    expect(parseGestureMessage("[]")).toBeNull();
    expect(parseGestureMessage("null")).toBeNull();
    expect(parseGestureMessage('"apply"')).toBeNull();
    expect(parseGestureMessage('{"type":"apply","extra":true}')).toEqual({
      kind: "apply",
    });
    expect(parseGestureMessage('{"type":"playpause"} ')).toEqual({
      kind: "playpause",
    });
  });

  it("never throws on garbage", () => {
    for (const garbage of [
      "",
      "{{",
      '{"type":"setpoint","value":Infinity,"commit":true}',
      "123",
      "{}",
    ]) {
      const result = parseGestureMessage(garbage);
      if (result !== null && result.kind !== "status") {
        // accepted inputs must still be one of the known kinds
        expect([
          "controller",
          "setpoint",
          "apply",
          "playpause",
          "reset",
        ]).toContain(result.kind);
      }
    }
  });
});

describe("setpoint clamping and snapping", () => {
  it("clamps to 35..70", () => {
    expect(clampSetpoint(80)).toBe(70);
    expect(clampSetpoint(20)).toBe(35);
    expect(
      parseGestureMessage('{"type":"setpoint","value":80,"commit":false}'),
    ).toEqual({
      kind: "setpoint",
      value: 70,
      commit: false,
    });
    expect(
      parseGestureMessage('{"type":"setpoint","value":20,"commit":false}'),
    ).toEqual({
      kind: "setpoint",
      value: 35,
      commit: false,
    });
  });

  it("snaps to the nearest 0.5", () => {
    expect(clampSetpoint(61.3)).toBe(61.5);
    expect(clampSetpoint(61.24)).toBe(61.0);
    expect(clampSetpoint(57)).toBe(57);
    expect(clampSetpoint(69.9)).toBe(70);
  });
});
