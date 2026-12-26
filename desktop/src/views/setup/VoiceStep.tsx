import { useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../../api";
import { openMicrophone } from "../../audio";
import LiveSetup from "../LiveSetup";
import { onLinux } from "../../setup";
import { PartsPanel, VoiceRuntime } from "../SetupPanel";
import { BRAND } from "../../branding";
import { MICROPHONE_SETTINGS, openLink } from "../../links";

/** A live microphone level, read on this PC only. Nothing is recorded, saved or uploaded. */
export interface Meter {
  /** 0 to 1. */
  level: () => number;
  stop: () => void;
  device?: string;
}

/** The real meter: the desktop's microphone through an analyser node. */
export async function openMeter(): Promise<Meter> {
  const stream = await openMicrophone();
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  return {
    device: stream.getAudioTracks()[0]?.label || undefined,
    level() {
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const value of samples) sum += value * value;
      return Math.min(1, Math.sqrt(sum / samples.length) * 6);
    },
    stop() {
      stream.getTracks().forEach(track => track.stop());
      void context.close().catch(() => undefined);
    },
  };
}

const HEARD = 0.08;
const TEST_MS = 6000;
const TICK_MS = 100;

type Phase = "idle" | "opening" | "testing" | "heard" | "silent" | "failed";

/** Step 6, voice (optional): a microphone test with a live level meter, and the optional Live voice download. Skip is
 *  always there. The meter is local; no audio leaves this window. */
export default function VoiceStep({ client, wanted, onDone, onSkip, open = openMeter }: {
  client: JarvisClient;
  /** The person said they want voice. Only changes the wording; nothing is downloaded for them. */
  wanted: boolean;
  onDone: () => void;
  onSkip: () => void;
  open?: () => Promise<Meter>;
}) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [level, setLevel] = useState(0);
  const [device, setDevice] = useState("");
  const [error, setError] = useState("");
  const [live, setLive] = useState(false);
  const meter = useRef<Meter | null>(null);
  const timer = useRef<ReturnType<typeof setInterval>>(undefined);

  function release() {
    clearInterval(timer.current);
    meter.current?.stop();
    meter.current = null;
  }
  useEffect(() => release, []);

  async function test() {
    release();
    setPhase("opening");
    setError("");
    setLevel(0);
    try {
      const opened = await open();
      meter.current = opened;
      setDevice(opened.device ?? "");
      setPhase("testing");
      let peak = 0;
      const began = Date.now();
      timer.current = setInterval(() => {
        const now = opened.level();
        peak = Math.max(peak, now);
        setLevel(now);
        if (peak >= HEARD) { release(); setPhase("heard"); }
        else if (Date.now() - began >= TEST_MS) { release(); setPhase("silent"); }
      }, TICK_MS);
    } catch (reason) {
      setPhase("failed");
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  return <section className="sw-body" aria-labelledby="sw-voice-title">
    <h2 id="sw-voice-title">Voice and microphone</h2>
    <p>{wanted ? "You asked for voice." : "Voice is optional."} Check that your microphone works so you can talk to {BRAND.assistant}.
      The level you see is measured on this PC; nothing is recorded or sent anywhere.</p>
    <PartsPanel part="voice" />
    <VoiceRuntime />
    <div className="sw-actions">
      <button className="primary" disabled={phase === "opening" || phase === "testing"} onClick={() => void test()}>
        {phase === "idle" ? "Test microphone" : "Test again"}</button>
      {(phase === "silent" || phase === "failed") && !onLinux() && <button onClick={() => void openLink(MICROPHONE_SETTINGS)}>
        Open Windows microphone settings</button>}
    </div>
    <div className="sw-meter" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)}>
      <span style={{ width: `${Math.round(level * 100)}%` }} />
    </div>
    <p role="status" aria-live="polite">
      {phase === "opening" && "Opening the microphone…"}
      {phase === "testing" && "Say something, such as “Hello”."}
      {phase === "heard" && `I can hear you${device ? ` on ${device}` : ""}. The microphone works.`}
      {phase === "silent" && "I didn't hear anything. Check that the right microphone is selected in Windows and not muted, and that microphone access is on in Windows Settings, Privacy & security, Microphone, then test again."}
      {phase === "failed" && error}
    </p>
    <p className="muted small">The wake phrase is “{BRAND.wakePhrase}” (Experimental). You can turn it on later in Settings, Voice.</p>
    <button className="small-button" aria-expanded={live} onClick={() => setLive(v => !v)}>
      Optional: set up {BRAND.live} (voice calls with {BRAND.assistant})</button>
    {live && <LiveSetup client={client} />}
    <div className="sw-actions">
      {(phase === "heard" || phase === "silent" || phase === "failed") && <button className="primary" onClick={onDone}>Continue</button>}
      <button onClick={onSkip}>Skip for now</button>
    </div>
  </section>;
}
