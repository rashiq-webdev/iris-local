// @vitest-environment node
import { describe, expect, it } from "vitest";
import { applyEvents, arrowHead, companionState, MAX_SHAPES, readEvent, toLocal } from "./guideOverlay";

const origin = { x: 0, y: 0, scale: 1 };
const point = (seq: number, extra: Record<string, unknown> = {}) => ({ seq, at: 100, ttl: 20, verb: "point", x: seq, y: 5, label: "", ...extra });

describe("readEvent", () => {
  it("accepts an event with the fields its verb needs", () => {
    expect(readEvent(point(1))?.verb).toBe("point");
    expect(readEvent({ seq: 2, at: 1, verb: "clear" })?.verb).toBe("clear");
  });
  it.each([null, "x", {}, { seq: 1, at: 1, verb: "click", x: 1, y: 1 }, { seq: 1, at: 1, verb: "circle", x: 1, y: 1 },
    { seq: 1, at: 1, verb: "point", x: "1", y: 1 }, { seq: 1, at: 1, verb: "point", x: NaN, y: 1 }])("ignores %j", (raw) => {
    expect(readEvent(raw)).toBeNull();
  });
  it("caps a long label and a huge ttl", () => {
    const event = readEvent(point(1, { label: "x".repeat(200), ttl: 9999 }))!;
    expect(event.label).toHaveLength(60);
    expect(event.ttl).toBe(120);
  });
});

describe("toLocal", () => {
  it("subtracts the overlay origin and divides by the display scale", () => {
    expect(toLocal(-1500, 300, { x: -1920, y: 0, scale: 1.5 })).toEqual({ x: 280, y: 200 });
    expect(toLocal(10, 10, { x: 0, y: 0, scale: 0 })).toEqual({ x: 10, y: 10 });
  });
});

describe("applyEvents", () => {
  it("draws each verb in window coordinates", () => {
    const shapes = applyEvents([], [
      { seq: 1, at: 100, ttl: 20, verb: "circle", x: 200, y: 100, r: 40 },
      { seq: 2, at: 100, ttl: 20, verb: "highlight", x: 20, y: 10, w: 100, h: 60 },
      { seq: 3, at: 100, ttl: 20, verb: "arrow", x1: 0, y1: 0, x2: 50, y2: 50 },
    ], { x: 0, y: 0, scale: 2 }, 101);
    expect(shapes.map((shape) => shape.kind)).toEqual(["circle", "highlight", "arrow"]);
    expect(shapes[0]).toMatchObject({ x: 100, y: 50, r: 20 });
    expect(shapes[1]).toMatchObject({ w: 50, h: 30 });
    expect(shapes[2]).toMatchObject({ x2: 25, y2: 25 });
  });
  it("drops expired shapes and expired events", () => {
    const first = applyEvents([], [point(1)], origin, 101);
    expect(applyEvents(first, [], origin, 121)).toEqual([]);
    expect(applyEvents([], [point(1)], origin, 500)).toEqual([]);
  });
  it("clear empties the screen but keeps what comes after it", () => {
    const shapes = applyEvents([], [point(1), { seq: 2, at: 100, ttl: 20, verb: "clear" }, point(3)], origin, 101);
    expect(shapes.map((shape) => shape.id)).toEqual([3]);
  });
  it("keeps only the newest shapes and skips unknown events", () => {
    const events = Array.from({ length: MAX_SHAPES + 3 }, (_, index) => point(index + 1));
    const shapes = applyEvents([], [...events, { verb: "bogus" }], origin, 101);
    expect(shapes).toHaveLength(MAX_SHAPES);
    expect(shapes[shapes.length - 1].id).toBe(MAX_SHAPES + 3);
  });
});

describe("companion state and arrow head", () => {
  it("falls back to idle for an unknown state", () => {
    expect(companionState("working")).toBe("working");
    expect(companionState("dancing")).toBe("idle");
  });
  it("puts the barbs behind the tip", () => {
    const [ax, ay, bx, by] = arrowHead(0, 0, 100, 0);
    expect(ax).toBeLessThan(100);
    expect(bx).toBeLessThan(100);
    expect(ay).toBeCloseTo(-by);
  });
});
