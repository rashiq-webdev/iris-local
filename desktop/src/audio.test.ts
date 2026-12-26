import { describe, expect, it } from "vitest";
import { microphoneProblem, resample, toPcm16 } from "./audio";

describe("a microphone that doesn't open", () => {
  it("is explained with the next step instead of the browser's own text", () => {
    const says = (name: string) => microphoneProblem(new DOMException("Requested device not found", name)).message;
    expect(says("NotFoundError")).toMatch(/^No microphone was found\./);
    expect(says("NotAllowedError")).toMatch(/Windows Settings, Privacy & security, Microphone/);
    expect(says("NotReadableError")).toMatch(/Another program/);
    expect(microphoneProblem(new Error("other")).message).toBe("other");
  });
});

describe("audio encoding", () => {
  it("writes little-endian 16-bit samples and clips out-of-range values", () => {
    const pcm = new DataView(toPcm16([new Float32Array([0, 1, -1, 2, -2, 0.5])]));
    expect(pcm.byteLength).toBe(12);
    expect([0, 2, 4, 6, 8, 10].map((offset) => pcm.getInt16(offset, true))).toEqual([0, 32767, -32768, 32767, -32768, 16383]);
  });

  it("joins chunks in order", () => {
    const pcm = new DataView(toPcm16([new Float32Array([0.25]), new Float32Array([-0.25])]));
    expect([pcm.getInt16(0, true), pcm.getInt16(2, true)]).toEqual([8191, -8192]);
  });

  it("resamples 48 kHz to 16 kHz", () => {
    const input = new Float32Array(48000).map((_, i) => Math.sin(i / 10));
    const out = resample(input, 48000);
    expect(out.length).toBe(16000);
    expect(out[100]).toBeCloseTo(input[300], 5);
    expect(resample(input, 16000, 16000)).toBe(input);
  });
});
