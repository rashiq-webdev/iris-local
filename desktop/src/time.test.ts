import { describe, expect, it } from "vitest";
import { relative } from "./time";

describe("relative times", () => {
  it("reads naturally in both directions", () => {
    const now = 1_000_000;
    expect(relative(now - 2, now)).toBe("just now");
    expect(relative(now - 30, now)).toBe("30 s ago");
    expect(relative(now - 600, now)).toBe("10 min ago");
    expect(relative(now + 90, now)).toBe("in 2 min");
    expect(relative(now - 7200, now)).toBe("2 h ago");
    expect(relative(now + 3 * 86400, now)).toBe("in 3 d");
  });
});
