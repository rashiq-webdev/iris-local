import { useRef, useState } from "react";
import { BRAND } from "../branding";
import { DOWNLOADS, minutesLeft, parseProgress, type SetupOptions, type SetupPart, type SetupProgress, type SetupState } from "../setup";
import "./SetupPanel.css";

const PARTS: Record<SetupPart, string> = {
  python: "Python",
  iris: `${BRAND.assistant} itself`,
  voice: "Voice",
  ai: "Local AI engine",
  start: `Starting ${BRAND.assistant}`,
};
const CORE_GB = 0.55, VOICE_GB = 1.2, GPU_GB = 2.2, AI_GB = 1.95;

/** Sets Iris up on a PC without it: choose the parts (voice and the local AI are ticked), then one bar with a real percentage,
 *  the time left, and the reason in plain words when it stops. */
export default function SetupPanel({ setup, onSetup, onDone }: {
  setup: SetupState;
  onSetup: (onLine: (line: string) => void, options: SetupOptions) => Promise<void>;
  onDone: () => void;
}) {
  const [speech, setSpeech] = useState(true);
  const [gpu, setGpu] = useState(false);
  const [ollama, setOllama] = useState(true);
  const useGpu = setup.nvidia && speech && gpu;
  const installOllama = !setup.ollama_installed && ollama;
  const [phase, setPhase] = useState<"choose" | "running" | "failed">("choose");
  const [progress, setProgress] = useState<SetupProgress>({ percent: 0, parts: [] });
  const [left, setLeft] = useState("");
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState("");
  const first = useRef<{ at: number; percent: number } | null>(null);
  const total = CORE_GB + (speech ? VOICE_GB : 0) + (useGpu ? GPU_GB : 0) + (installOllama ? AI_GB : 0);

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
        <h2>Setting up {BRAND.assistant}</h2>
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
      <h2>Set up {BRAND.assistant} on this PC</h2>
      {phase === "failed" && (
        <div className="setup-problem" role="alert">
          <strong>Setup stopped at {progress.percent}%</strong>
          <span className="error">{error}</span>
        </div>
      )}
      {phase === "failed" && log}
      <ul className="setup-options">
        <li>
          <div className="setup-option on">
            <span aria-hidden="true">✓</span>
            <span><strong>{BRAND.assistant}</strong><span className="muted">Always included</span></span>
            <span className="setup-size">0.55 GB</span>
          </div>
        </li>
        {option(speech, (on) => { setSpeech(on); if (!on) setGpu(false); }, "Voice", `Talk to ${BRAND.assistant} and hear it answer`, "1.2 GB")}
        {setup.nvidia && speech && option(gpu, setGpu, "Faster voice on your NVIDIA card", "Optional. Voice also works without it", "2.2 GB")}
        {!setup.ollama_installed && option(ollama, setOllama, "Local AI engine (Ollama)", "Runs AI on this PC, so your chats stay here", "1.95 GB")}
      </ul>
      <div className="setup-go">
        <span className="muted">Total: about {total.toFixed(1)} GB of downloads and disk space</span>
        <button className="primary" onClick={() => void begin()}>{phase === "failed" ? "Set up again" : `Set up ${BRAND.assistant}`}</button>
      </div>
      <p className="muted small">
        No administrator rights are needed. {BRAND.assistant} starts when you sign in to Windows.{" "}
        {setup.ollama_installed ? "Ollama is already on this PC. " : ""}You choose an AI model in the next step.
      </p>
      <details>
        <summary>What is downloaded, and from where</summary>
        <ul>
          {DOWNLOADS.filter((item) => (!item.speech || speech) && (!item.gpu || useGpu) && (!item.ollama || installOllama)).map((item) => (
            <li key={item.what}>{item.what}, from {item.from}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}
