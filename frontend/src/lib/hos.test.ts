import { describe, expect, it } from "vitest";
import { driveAtClock, positionAtDrive } from "./hos";

const H = 3600;

describe("driveAtClock (mirrors backend timeline.py)", () => {
  it("drives straight for the first 8 hours", () => {
    expect(driveAtClock(5 * H, 40 * H, true)).toEqual({ drive: 5 * H, state: "driving" });
  });
  it("takes a 30-minute break after 8 h of driving", () => {
    expect(driveAtClock(8.25 * H, 40 * H, true)).toEqual({ drive: 8 * H, state: "break" });
    expect(driveAtClock(9.5 * H, 40 * H, true)).toEqual({ drive: 9 * H, state: "driving" });
  });
  it("rests 10 h after 11 h of driving", () => {
    expect(driveAtClock(15 * H, 40 * H, true)).toEqual({ drive: 11 * H, state: "rest" });
    expect(driveAtClock(22.5 * H, 40 * H, true)).toEqual({ drive: 12 * H, state: "driving" });
  });
  it("handles departure/arrival and no-HOS mode", () => {
    expect(driveAtClock(-1, 10 * H, true).state).toBe("not_departed");
    expect(driveAtClock(30 * H, 5 * H, true)).toEqual({ drive: 5 * H, state: "arrived" });
    expect(driveAtClock(9 * H, 20 * H, false)).toEqual({ drive: 9 * H, state: "driving" });
  });
});

describe("positionAtDrive", () => {
  it("interpolates between vertices by driving time", () => {
    const geom: [number, number][] = [[0, 0], [0, 10], [10, 10]];
    expect(positionAtDrive(geom, [0, 100, 300], 50)).toEqual([0, 5]);
    expect(positionAtDrive(geom, [0, 100, 300], 200)).toEqual([5, 10]);
    expect(positionAtDrive(geom, [0, 100, 300], 999)).toEqual([10, 10]);
  });
});
