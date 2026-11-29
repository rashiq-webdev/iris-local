import { describe, expect, it } from "vitest";
import { resample, toPcm16 } from "./audio";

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
