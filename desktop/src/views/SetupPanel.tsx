import { useEffect, useRef, useState, type ReactNode } from "react";
import { BRAND } from "../branding";
import { DOWNLOADS, minutesLeft, parseProgress, runSetup, setupState, type SetupOptions, type SetupPart, type SetupProgress, type SetupState } from "../setup";
import type { HubView } from "../aiHub";
import { openLink, VOICE_RUNTIME } from "../links";
import "./SetupPanel.css";

const PARTS: Record<SetupPart, string> = {
  python: "Python",
  iris: `${BRAND.assistant} itself`,
  voice: "Voice",
  ai: "Local AI engine",
  start: `Starting ${BRAND.assistant}`,
};
const CORE_GB = 0.55, VOICE_GB = 1.2, GPU_GB = 2.2, AI_GB = 1.95;

export type Part = "voice" | "ollama";

/** Sets Iris up on a PC without it: choose the parts (voice and the local AI are ticked), then one bar with a real percentage,
 *  the time left, and the reason in plain words when it stops. Where Iris is already set up, the same panel repairs it and adds
 *  the parts that are missing; `add` is the part the person came for (ticked). */
export default function SetupPanel({ setup, onSetup, onDone, add }: {
  setup: SetupState;
  onSetup: (onLine: (line: string) => void, options: SetupOptions) => Promise<void>;
  onDone: () => void;
  add?: Part;
}) {
  const repair = setup.installed;
  const offerVoice = !repair || setup.voice_installed === false;
  const [speech, setSpeech] = useState(!repair || (offerVoice && add === "voice"));
  const [gpu, setGpu] = useState(false);
  const [ollama, setOllama] = useState(!repair || add === "ollama");
  const useGpu = setup.nvidia && speech && gpu;
  const installOllama = !setup.ollama_installed && ollama;
  const [phase, setPhase] = useState<"choose" | "running" | "failed">("choose");
  const [progress, setProgress] = useState<SetupProgress>({ percent: 0, parts: [] });
  const [left, setLeft] = useState("");
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState("");
  const first = useRef<{ at: number; percent: number } | null>(null);
  const adding = repair && (speech || installOllama);
  const total = (repair ? 0 : CORE_GB) + (speech ? VOICE_GB : 0) + (useGpu ? GPU_GB : 0) + (installOllama ? AI_GB : 0);

  function onLine(line: string) {
    const next = parseProgress(line);
    if (!next) return setLines((all) => [...all.slice(-200), line]);
    first.current ??= { at: Date.now(), percent: next.percent };
    setProgress(next);
    setLeft(minutesLeft(first.current, { at: Date.now(), percent: next.percent }));
  }

  async function begin() {
    setPhase("running");
    setError("");
    setLines([]);
    setLeft("");
    setProgress({ percent: 0, parts: [] });
    first.current = null;
    try {
      await onSetup(onLine, { speech, gpu: useGpu, ollama: installOllama });
      onDone();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setPhase("failed");
    }
  }

  const log = lines.length > 0 && (
    <details>
      <summary>Show details</summary>
      <pre className="setup-log">{lines.slice(-60).join("\n")}</pre>
    </details>
  );

  if (phase === "running") {
    return (
      <section className="setup-panel" aria-label={`Set up ${BRAND.assistant}`}>
        <h2>{repair ? adding ? `Adding to ${BRAND.assistant}` : `Repairing ${BRAND.assistant}` : `Setting up ${BRAND.assistant}`}</h2>
        <div className="setup-percent">
          <strong>{progress.percent}%</strong>
          <span className="muted">{progress.percent === 0 ? "Starting…" : left}</span>
        </div>
        <div className="setup-bar" role="progressbar" aria-label="Setup progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress.percent}>
          <div style={{ width: `${progress.percent}%` }} />
        </div>
        <ul className="setup-parts">
          {progress.parts.map(({ part, percent }) => {
            const state = percent >= 100 ? "done" : percent > 0 ? "now" : "";
            return (
              <li key={part} className={state}>
                <span className="setup-mark" aria-hidden="true">{state === "done" ? "✓" : state === "now" ? "●" : "○"}</span>
                <span>{PARTS[part]}</span>
                <span className="setup-size">{state === "done" ? "Done" : state === "now" ? `${percent}%` : "Waiting"}</span>
              </li>
            );
          })}
        </ul>
        <p className="muted small">Keep this window open. You can use your PC as usual.</p>
        {log}
      </section>
    );
  }

  const option = (on: boolean, change: (on: boolean) => void, title: string, text: string, size: string) => (
    <li>
      <label className={on ? "setup-option on" : "setup-option"}>
        <input type="checkbox" aria-label={title} checked={on} onChange={(event) => change(event.currentTarget.checked)} />
        <span><strong>{title}</strong><span className="muted">{text}</span></span>
        <span className="setup-size">{size}</span>
      </label>
    </li>
  );

  return (
    <section className="setup-panel" aria-label={`Set up ${BRAND.assistant}`}>
      <h2>{!repair ? `Set up ${BRAND.assistant} on this PC` : add === "voice" ? "Add voice" : add === "ollama" ? "Add the local AI engine"
        : `Repair ${BRAND.assistant} or add parts`}</h2>
      {phase === "failed" && (
        <div className="setup-problem" role="alert">
          <strong>{repair ? "It" : "Setup"} stopped at {progress.percent}%</strong>
          <span className="error">{error}</span>
        </div>
      )}
      {phase === "failed" && log}
      <ul className="setup-options">
        <li>
          <div className="setup-option on">
            <span aria-hidden="true">✓</span>
            <span><strong>{BRAND.assistant}</strong><span className="muted">{repair
              ? "Its program files are put back and it starts again. Your chats, settings and AI models stay" : "Always included"}</span></span>
            <span className="setup-size">{repair ? "" : "0.55 GB"}</span>
          </div>
        </li>
        {offerVoice && option(speech, (on) => { setSpeech(on); if (!on) setGpu(false); }, "Voice", `Talk to ${BRAND.assistant} and hear it answer`, "1.2 GB")}
        {setup.nvidia && speech && option(gpu, setGpu, "Faster voice on your NVIDIA card", "Optional. Voice also works without it", "2.2 GB")}
        {!setup.ollama_installed && option(ollama, setOllama, "Local AI engine (Ollama)", "Runs AI on this PC, so your chats stay here", "1.95 GB")}
      </ul>
      {!repair && !setup.ollama_installed && !ollama && <p className="muted small">
        Without it {BRAND.assistant} knows only quick commands, such as opening apps and setting reminders. You can add it later in Settings, About.</p>}
      <div className="setup-go">
        <span className="muted">{total > 0 ? `Total: about ${total.toFixed(1)} GB of downloads and disk space` : "Takes a few minutes"}</span>
        <button className="primary" onClick={() => void begin()}>{repair ? phase === "failed" ? "Try again" : adding ? "Download and add" : `Repair ${BRAND.assistant}`
          : phase === "failed" ? "Set up again" : `Set up ${BRAND.assistant}`}</button>
      </div>
      {!repair && <p className="muted small">
        No administrator rights are needed. {BRAND.assistant} starts when you sign in to Windows.{" "}
        {setup.ollama_installed ? "Ollama is already on this PC. " : ""}You choose an AI model in the next step.
      </p>}
      {total > 0 && <details>
        <summary>What is downloaded, and from where</summary>
        <ul>
          {DOWNLOADS.filter((item) => (!repair || item.speech || item.gpu || item.ollama) && (!item.speech || speech) && (!item.gpu || useGpu) && (!item.ollama || installOllama)).map((item) => (
            <li key={item.what}>{item.what}, from {item.from}</li>
          ))}
        </ul>
      </details>}
    </section>
  );
}

/** The parts this app can add or repair, or null where it can't (not the desktop app, a set-up made by hand). */
function useParts(again: unknown) {
  const [setup, setSetup] = useState<SetupState | null>(null);
  useEffect(() => {
    let alive = true;
    void setupState().then((found) => { if (alive) setSetup(found); });
    return () => { alive = false; };
  }, [again]);
  return setup?.installed && setup.available ? setup : null;
}

/** Adds a part that was left out at set-up, right where it is needed. `otherwise` is shown where the app can't do it, or when the
 *  part is already there. */
export function PartsPanel({ part, onDone, otherwise = null }: { part: Part; onDone?: () => void; otherwise?: ReactNode }) {
  const [done, setDone] = useState(false);
  const setup = useParts(done);
  if (done) return <p role="status">Done. {BRAND.assistant} is running again.</p>;
  if (!setup || (part === "voice" ? setup.voice_installed !== false : setup.ollama_installed)) return otherwise;
  return <SetupPanel setup={setup} add={part} onSetup={runSetup} onDone={() => { setDone(true); onDone?.(); }} />;
}

/** Ollama was left out at set-up: add it here instead of failing the download. */
export function AddEngine({ view, onDone }: { view: HubView; onDone: () => void }) {
  if (view.hardware.engines.ollama.installed !== false) return null;
  return <PartsPanel part="ollama" onDone={onDone} otherwise={<div className="hub-card" role="status">
    <p>AI models need the free program Ollama, and it isn't on this PC. Install it from{" "}
      <a href="https://ollama.com/download" target="_blank" rel="noreferrer">ollama.com/download</a>, then press Check again.</p>
    <button className="small-button" onClick={onDone}>Check again</button>
  </div>} />;
}

/** Voice is on this PC but Windows lacks a free Microsoft part it needs (a brand-new PC may not have it): one button to Microsoft's download. */
export function VoiceRuntime() {
  const [setup, setSetup] = useState<SetupState | null>(null);
  const [checked, setChecked] = useState(0);
  useEffect(() => {
    let alive = true;
    void setupState().then((found) => { if (alive) setSetup(found); });
    return () => { alive = false; };
  }, [checked]);
  if (!setup?.voice_installed || setup.voice_runtime !== false) return null;
  return (
    <div className="card" role="status">
      <strong>One more step for voice</strong>
      <p>Voice needs a free part from Microsoft (Visual C++ Redistributable) that isn't on this PC. Download it, open the file and follow
        it; Windows asks for permission once. Then restart the PC.</p>
      <div className="setup-buttons">
        <button type="button" className="primary" onClick={() => void openLink(VOICE_RUNTIME)}>Download from Microsoft</button>
        <button type="button" onClick={() => setChecked((count) => count + 1)}>Check again</button>
      </div>
    </div>
  );
}

/** Settings, About: a button for each missing part, and one that repairs Iris. */
export function PartsButtons() {
  const [open, setOpen] = useState<Part | "repair" | "">("");
  const [done, setDone] = useState(0);
  const setup = useParts(done);
  if (!setup) return null;
  if (open) return <SetupPanel key={open} setup={setup} add={open === "repair" ? undefined : open} onSetup={runSetup}
    onDone={() => { setOpen(""); setDone((count) => count + 1); }} />;
  return (
    <div className="about-setup">
      <h3>Repair and parts</h3>
      <p className="muted small" role="status">{done > 0 ? `Done. ${BRAND.assistant} is running again.`
        : `If ${BRAND.assistant} misbehaves, repair puts its program files back. Your chats, settings and AI models stay.`}</p>
      <div className="setup-buttons">
        {!setup.ollama_installed && <button type="button" onClick={() => setOpen("ollama")}>Add the local AI engine</button>}
        {setup.voice_installed === false && <button type="button" onClick={() => setOpen("voice")}>Add voice</button>}
        <button type="button" onClick={() => setOpen("repair")}>Repair {BRAND.assistant}</button>
      </div>
    </div>
  );
}
