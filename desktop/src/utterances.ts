// Hands-free listening for live call mode (the HUD's call loop, same numbers): learn the room's background level,
// start a sentence when sound rises well above it (keeping 400 ms from just before), end it after 1 s of pause or at
// 12 s, and drop coughs and clicks shorter than 350 ms of speech. Pure, so it is unit tested.

export const END_SILENCE_MS = 1000;
export const MIN_SPEECH_MS = 350;
export const MAX_MS = 12000;
export const PREROLL_MS = 400;

export class Utterances {
  floor = 0.01;
  private recording = false;
  private speechMs = 0;
  private silenceMs = 0;
  private parts: Float32Array[] = [];
  private preroll: Float32Array[] = [];

  constructor(private rate = 16000) {}

  get listening() {
    return !this.recording;
  }

  /** The level above which sound counts as speech. */
  speechLevel() {
    return Math.max(0.035, this.floor * 3);
  }

  private ms(samples: Float32Array) {
    return (samples.length / this.rate) * 1000;
  }

  /** One block of 16 kHz samples. Returns a finished sentence, or null. */
  feed(samples: Float32Array): Float32Array | null {
    let energy = 0;
    for (const value of samples) energy += value * value;
    const rms = Math.sqrt(energy / Math.max(1, samples.length));
    const ms = this.ms(samples);
    if (!this.recording) this.floor += (rms - this.floor) * (rms < this.floor ? 0.2 : 0.02);
    if (rms > this.speechLevel()) {
      this.speechMs += ms;
      this.silenceMs = 0;
      if (!this.recording) {
        this.recording = true;
        this.parts = this.preroll.slice();
      }
    } else if (this.recording) this.silenceMs += ms;
    if (this.recording) this.parts.push(samples);
    else {
      this.preroll.push(samples);
      while (this.preroll.reduce((total, part) => total + this.ms(part), 0) > PREROLL_MS) this.preroll.shift();
    }
    const total = this.parts.reduce((sum, part) => sum + this.ms(part), 0);
    if (this.recording && (this.silenceMs > END_SILENCE_MS || total > MAX_MS)) return this.finish();
    return null;
  }

  private finish(): Float32Array | null {
    const enough = this.speechMs >= MIN_SPEECH_MS;
    const parts = this.parts;
    this.reset();
    if (!enough) return null;  // a cough or a click
    const out = new Float32Array(parts.reduce((total, part) => total + part.length, 0));
    let offset = 0;
    for (const part of parts) {
      out.set(part, offset);
      offset += part.length;
    }
    return out;
  }

  /** Forget the current sentence and the pre-roll (Jarvis is thinking or speaking: nothing it hears counts). */
  reset() {
    this.recording = false;
    this.speechMs = 0;
    this.silenceMs = 0;
    this.parts = [];
    this.preroll = [];
  }
}
