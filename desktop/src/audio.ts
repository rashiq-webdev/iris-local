// Microphone capture for talking to Jarvis (Jarvis 2.0 milestone 6.2): 16 kHz, 16-bit mono PCM, the format the
// server's voice endpoint expects (the same voice lock and noise gate as the phone run on the server).

import { Utterances } from "./utterances";

export const SAMPLE_RATE = 16000;
export const MAX_SECONDS = 30;

/** Float samples (-1..1) to little-endian 16-bit PCM. */
export function toPcm16(chunks: Float32Array[]): ArrayBuffer {
  const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const out = new DataView(new ArrayBuffer(total * 2));
  let offset = 0;
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i += 1) {
      const sample = Math.max(-1, Math.min(1, chunk[i]));
      out.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
      offset += 2;
    }
  }
  return out.buffer;
}

/** Linear resampling, for microphones that won't record at 16 kHz directly. */
export function resample(input: Float32Array, from: number, to: number = SAMPLE_RATE): Float32Array {
  if (from === to) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i += 1) {
    const position = i * ratio;
    const left = Math.floor(position);
    const right = Math.min(left + 1, input.length - 1);
    out[i] = input[left] + (input[right] - input[left]) * (position - left);
  }
  return out;
}

/** Why the microphone didn't open, in plain words with the next step (the browser's own texts say neither). */
export function microphoneProblem(error: unknown): Error {
  const name = error && typeof error === "object" && "name" in error ? String(error.name) : "";
  if (/^(NotFound|DevicesNotFound|Overconstrained)Error$/.test(name)) {
    return new Error("No microphone was found. Plug one in or connect a headset, then try again.");
  }
  if (/^(NotAllowed|Security|PermissionDenied)Error$/.test(name)) {
    return new Error("Windows is blocking the microphone. Open Windows Settings, Privacy & security, Microphone, and turn on "
      + "“Microphone access” and “Let desktop apps access your microphone”. Then try again.");
  }
  if (/^(NotReadable|TrackStart|Abort)Error$/.test(name)) {
    return new Error("Another program may be using the microphone. Close other calls and recorders, then try again.");
  }
  return error instanceof Error ? error : new Error(String(error));
}

/** The microphone, or a clear error within 8 s (a prompt nobody answers, or this account isn't on screen). */
export async function openMicrophone(): Promise<MediaStream> {
  const request = navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(
      () => reject(new Error("The microphone didn't answer. Unplug it and plug it in again, or choose another one in Windows Settings, System, Sound.")),
      8000,
    );
  });
  try {
    const stream = await Promise.race([request, timeout]);
    return stream;
  } catch (error) {
    request.then((late) => late.getTracks().forEach((track) => track.stop()), () => undefined);  // answered too late
    throw microphoneProblem(error);
  } finally {
    clearTimeout(timer);
  }
}

export class Recorder {
  private chunks: Float32Array[] = [];
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private node: ScriptProcessorNode | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(private onLevel: (level: number) => void = () => {}, private onLimit: () => void = () => {}) {}

  async start(): Promise<void> {
    this.chunks = [];
    this.stream = await openMicrophone();
    this.context = new AudioContext({ sampleRate: SAMPLE_RATE });
    const source = this.context.createMediaStreamSource(this.stream);
    this.node = this.context.createScriptProcessor(4096, 1, 1);
    const rate = this.context.sampleRate;
    this.node.onaudioprocess = (event) => {
      const samples = new Float32Array(event.inputBuffer.getChannelData(0));
      this.chunks.push(resample(samples, rate));
      let peak = 0;
      for (const value of samples) peak = Math.max(peak, Math.abs(value));
      this.onLevel(peak);
    };
    source.connect(this.node);
    this.node.connect(this.context.destination);
    this.timer = setTimeout(() => this.onLimit(), MAX_SECONDS * 1000);
  }

  /** Stop and return the recording as 16 kHz PCM (empty when nothing was captured). */
  async stop(): Promise<ArrayBuffer> {
    if (this.timer) clearTimeout(this.timer);
    this.node?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    await this.context?.close();
    this.node = null;
    this.stream = null;
    this.context = null;
    return toPcm16(this.chunks);
  }
}

/** Play base64 WAV audio from Jarvis; resolves when it ends. */
export function playWav(base64: string, meter = false): {
  done: Promise<void>;
  stop: () => void;
  readLevel: () => number;
} {
  const audio = new Audio(`data:audio/wav;base64,${base64}`);
  let context: AudioContext | undefined;
  let readLevel = () => 0;
  if (meter) {
    try {
      context = new AudioContext();
      const analyser = context.createAnalyser();
      const samples = new Float32Array(analyser.fftSize);
      analyser.connect(context.destination);
      context.createMediaElementSource(audio).connect(analyser);
      void context.resume().catch(() => undefined);
      readLevel = () => {
        if (audio.paused || audio.ended) return 0;
        analyser.getFloatTimeDomainData(samples);
        let peak = 0;
        for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
        return peak;
      };
    } catch {
      // The reply can still play through the media element if metering is unavailable.
      void context?.close().catch(() => undefined);
      context = undefined;
    }
  }
  let finish = () => {};
  const done = new Promise<void>((resolve) => {
    finish = () => {
      audio.onended = null;
      audio.onerror = null;
      void context?.close().catch(() => undefined);
      context = undefined;
      resolve();
    };
    audio.onended = finish;
    audio.onerror = finish;
  });
  void audio.play().catch(finish);
  return { done, readLevel: () => readLevel(), stop: () => { audio.pause(); finish(); } };
}

/**
 * Live call mode: the microphone stays open and every finished sentence (see Utterances) goes to `onSentence`.
 * While paused (Jarvis is thinking or speaking) everything heard is dropped, so Jarvis never hears itself.
 */
export class LiveListener {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private node: ScriptProcessorNode | null = null;
  private detector = new Utterances();
  private paused = false;

  constructor(private onSentence: (pcm: ArrayBuffer) => void, private onLevel: (level: number) => void = () => {}) {}

  async start(): Promise<void> {
    this.stream = await openMicrophone();
    this.context = new AudioContext({ sampleRate: SAMPLE_RATE });
    const source = this.context.createMediaStreamSource(this.stream);
    this.node = this.context.createScriptProcessor(4096, 1, 1);
    const rate = this.context.sampleRate;
    this.node.onaudioprocess = (event) => {
      if (this.paused) {
        this.onLevel(0);
        return;
      }
      const samples = resample(new Float32Array(event.inputBuffer.getChannelData(0)), rate);
      let peak = 0;
      for (const value of samples) peak = Math.max(peak, Math.abs(value));
      this.onLevel(peak);
      const sentence = this.detector.feed(samples);
      if (sentence) this.onSentence(toPcm16([sentence]));
    };
    source.connect(this.node);
    this.node.connect(this.context.destination);
  }

  pause() {
    this.paused = true;
    this.detector.reset();
  }

  resume() {
    this.detector.reset();
    this.paused = false;
  }

  async stop() {
    this.node?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    await this.context?.close();
    this.node = null;
    this.stream = null;
    this.context = null;
  }
}
