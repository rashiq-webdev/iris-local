import { describe, expect, it } from "vitest";
import { mergeSteps } from "./Overview";

describe("activity steps", () => {
  it("merges repeats in a row and keeps the newest", () => {
    expect(mergeSteps(["a", "a", "b", "a", "a", "a"])).toEqual([
      { text: "a", count: 2 }, { text: "b", count: 1 }, { text: "a", count: 3 }]);
    expect(mergeSteps(["1", "2", "3"], 2)).toEqual([{ text: "2", count: 1 }, { text: "3", count: 1 }]);
  });
});
