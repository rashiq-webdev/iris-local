import { useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import { Recorder } from "../audio";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

// The same phrases as the HUD's voice teaching (English and Tamil, like real requests).
const PHRASES = [
  `${BRAND.assistant}, what is my GPU temperature right now?`,
  "Open YouTube and play some Tamil songs for me, please.",
  `${BRAND.assistantTamil}, இன்றைக்கு எனக்கு என்ன நினைவூட்டல்கள் இருக்கின்றன?`,
  "Remind me at six in the evening to check the build on my computer.",
  "என் கணினியின் நினைவக பயன்பாடு எவ்வளவு என்று சொல்லு.",
];

export interface VoiceStatus {
  enrolled: boolean;
  lock: boolean;
  clips: number;
  created?: string | null;
  desktop?: { clips: number; created: string } | null;
}

export default function VoiceLock({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [step, setStep] = useState<number | null>(null);   // the phrase being taught, or null
  const [recording, setRecording] = useState(false);
  const [note, setNote] = useState("");
  const recorder = useRef<Recorder | null>(null);

  async function refresh() {
    try {
      setStatus(await client.voiceStatus());
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function record() {
    if (step === null) return;
    if (!recording) {
      const next = new Recorder();
      try {
        await next.start();
        recorder.current = next;
        setRecording(true);
        setNote("");
      } catch (error) {
        setNote(`Can't use the microphone: ${error instanceof Error ? error.message : String(error)}`);
      }
      return;
    }
    setRecording(false);
    const pcm = (await recorder.current?.stop()) ?? new ArrayBuffer(0);
    recorder.current = null;
    try {
      await client.voiceEnroll(step, pcm);
      if (step + 1 < PHRASES.length) {
        setStep(step + 1);
      } else {
        setStatus(await client.voiceSave());
        setStep(null);
        setNote(`This PC now knows your voice. Voice requests from ${BRAND.desktopApp} are checked against it.`);
      }
    } catch (error) {
      setNote(`${error instanceof Error ? error.message : String(error)} Try that phrase again.`);
    }
  }

  async function lock(action: "on" | "off" | "reset_desktop", done: string) {
    try {
      setStatus(await client.voiceLock(action));
      setNote(done);
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <section className="card">
      <h2>Voice lock</h2>
      <p className="muted small">
        Only your voice gets answered. Your phone and the call page use the voiceprint taught there; teach this PC's
        microphone separately so {BRAND.desktopApp} recognises you too.
      </p>
      {status && (
        <dl className="facts">
          <dt>Lock</dt><dd>{status.lock ? "on" : "off"}</dd>
          <dt>Main voiceprint</dt><dd>{status.enrolled ? `${status.clips} phrases, ${status.created?.slice(0, 10)}` : "not taught"}</dd>
          <dt>This PC's microphone</dt><dd>{status.desktop ? `${status.desktop.clips} phrases, ${status.desktop.created.slice(0, 10)}` : "not taught (uses the main voiceprint)"}</dd>
        </dl>
      )}
      {step !== null ? (
        <div className="enrol">
          <p className="muted small">Phrase {step + 1} of {PHRASES.length}: press Record, read it out normally, then press Stop.</p>
          <p className="phrase">{PHRASES[step]}</p>
          <div className="row">
            <button className={recording ? "danger" : "primary"} onClick={() => void record()}>{recording ? "Stop" : "Record"}</button>
            <button onClick={() => { void recorder.current?.stop(); recorder.current = null; setRecording(false); setStep(null); }}>Cancel</button>
          </div>
        </div>
      ) : (
        <div className="row wrap">
          <button className="primary" onClick={() => { setNote(""); setStep(0); }}>
            {status?.desktop ? "Re-teach this PC" : "Teach my voice on this PC"}
          </button>
          {status?.enrolled && (
            status.lock ? (
              <button onClick={async () => await confirmAsk("Turn the voice lock off? Anyone's voice will be answered.", { title: "Voice lock", action: "Turn off", danger: true }) && void lock("off", "Voice lock off.")}>Turn lock off</button>
            ) : (
              <button onClick={() => void lock("on", "Voice lock on.")}>Turn lock on</button>
            )
          )}
          {status?.desktop && (
            <button onClick={async () => await confirmAsk(`Forget this PC's voiceprint? ${BRAND.desktopApp} then uses the main one.`, { title: "Voiceprint", action: "Forget", danger: true }) && void lock("reset_desktop", "This PC's voiceprint is forgotten.")}>
              Forget this PC's voice
            </button>
          )}
        </div>
      )}
      {note && <p className="muted small">{note}</p>}
    </section>
  );
}
