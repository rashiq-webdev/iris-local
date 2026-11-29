import { describe, expect, it } from "vitest";
import { Utterances } from "./utterances";

const block = (level: number, ms = 100) => new Float32Array((16000 * ms) / 1000).map((_, i) => (i % 2 ? level : -level));

function feed(u: Utterances, level: number, ms: number) {
  let out: Float32Array | null = null;
  for (let t = 0; t < ms; t += 100) out = u.feed(block(level)) ?? out;
  return out;
}

describe("live call sentences", () => {
  it("a sentence ends after a one-second pause and keeps the moment before it started", () => {
    const u = new Utterances();
    feed(u, 0.005, 2000);                         // the room
    expect(feed(u, 0.3, 1500)).toBeNull();        // speaking
    const sentence = feed(u, 0.005, 1200);        // pause
    expect(sentence).not.toBeNull();
    // 400 ms pre-roll + 1.5 s speech + ~1.1 s of the pause before it ended
    expect(sentence!.length / 16000).toBeGreaterThan(2.8);
    expect(sentence!.length / 16000).toBeLessThan(3.2);
  });

  it("coughs and clicks are dropped", () => {
    const u = new Utterances();
    feed(u, 0.005, 1000);
    feed(u, 0.3, 200);
    expect(feed(u, 0.005, 1200)).toBeNull();
  });

  it("a long monologue is cut at 12 seconds", () => {
    const u = new Utterances();
    feed(u, 0.005, 500);
    const sentence = feed(u, 0.3, 13000);
    expect(sentence).not.toBeNull();
    expect(sentence!.length / 16000).toBeLessThanOrEqual(12.6);
  });

  it("a noisy room raises the bar", () => {
    const u = new Utterances();
    feed(u, 0.03, 8000);                          // a fan or the TV, steady
    expect(u.speechLevel()).toBeGreaterThan(0.06);
    expect(feed(u, 0.04, 2000)).toBeNull();       // not much louder than the room: not speech
  });

  it("reset forgets the half-heard sentence", () => {
    const u = new Utterances();
    feed(u, 0.005, 500);
    feed(u, 0.3, 800);
    u.reset();
    expect(feed(u, 0.005, 1500)).toBeNull();
    expect(u.listening).toBe(true);
  });
});
