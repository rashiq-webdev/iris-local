// @vitest-environment node
import { describe, expect, it } from "vitest";
import { pendingPills, readPill, secondsLeft, shownSeconds } from "./confirmPill";

const row = (extra: Record<string, unknown> = {}) => ({ id: "a", seq: 1, summary: "Click Search", seconds: 5, at: 1, left: 5, outcome: "pending", proceeds: false, ...extra });

describe("readPill", () => {
  it("accepts a complete pill and clamps its numbers and summary", () => {
    const pill = readPill(row({ summary: "x".repeat(300), seconds: 99, left: 99 }))!;
    expect(pill.summary).toHaveLength(160);
    expect(pill.seconds).toBe(30);
    expect(pill.left).toBe(30);
    expect(readPill(row())?.proceeds).toBe(false);
    expect(readPill(row({ proceeds: true }))?.proceeds).toBe(true);
  });
  it.each([null, "x", {}, row({ id: "" }), row({ summary: "  " }), row({ outcome: "done" }), row({ seconds: "5" }), row({ left: NaN })])("ignores %j", (raw) => {
    expect(readPill(raw)).toBeNull();
  });
});

describe("pendingPills", () => {
  it("keeps only pending ones, in order", () => {
    const feed = { cursor: 2, now: 1, pills: [row({ id: "a" }), row({ id: "b", outcome: "now" }), row({ id: "c" }), 7] };
    expect(pendingPills(feed).map((pill) => pill.id)).toEqual(["a", "c"]);
    expect(pendingPills(null)).toEqual([]);
  });
});

describe("countdown", () => {
  it("counts down on this window's clock and never goes below zero", () => {
    const pill = readPill(row({ left: 5 }))!;
    expect(secondsLeft(pill, 1000, 3000)).toBe(3);
    expect(secondsLeft(pill, 1000, 99000)).toBe(0);
  });
  it("shows whole seconds, rounding up so the last second reads 1", () => {
    expect([5, 4.2, 0.3, 0].map(shownSeconds)).toEqual([5, 5, 1, 0]);
  });
});
