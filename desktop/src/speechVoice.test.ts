import { describe, expect, it } from "vitest";
import { pickVoice } from "./speechVoice";

const voices = [
  { name: "Online (Natural)", lang: "en-US", localService: false },
  { name: "Local David", lang: "en-US", localService: true },
  { name: "Local Valluvar", lang: "ta-IN", localService: true },
];

describe("pickVoice", () => {
  it("lets the browser choose when strict mode is off", () => {
    expect(pickVoice(voices, "en-US", false)).toEqual({ voice: null, allowed: true });
  });
  it("only ever picks a local voice in strict mode", () => {
    expect(pickVoice(voices, "en-US", true).voice?.name).toBe("Local David");
    expect(pickVoice(voices, "ta-IN", true).voice?.name).toBe("Local Valluvar");
    expect(pickVoice(voices, "en-GB", true).voice?.localService).toBe(true);
  });
  it("stays silent in strict mode when no local voice exists", () => {
    expect(pickVoice([voices[0]], "en-US", true)).toEqual({ voice: null, allowed: false });
    expect(pickVoice([], "en-US", true).allowed).toBe(false);
  });
});
