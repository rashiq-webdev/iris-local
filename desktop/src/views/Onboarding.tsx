import { useState } from "react";
import type { JarvisClient } from "../api";
import { DOWNLOADS, type SetupOptions, type SetupState } from "../setup";
import LiveSetup from "./LiveSetup";
import ModelStep from "./ModelStep";

export interface Check {
  label: string;
  ok: boolean;
  detail: string;
}

/** The first screen: is Jarvis running on this PC and can the app sign in; and on a PC without Jarvis, setting it up
 *  (D3), after saying what will be downloaded and from where. Once Jarvis answers, the first run continues with
 *  "Choose your AI model" (`chooseModel`), which can always be skipped. */
export default function Onboarding({ checks, onRetry, setup, onSetup, chooseModel, liveSetup }: {
  checks: Check[];
  onRetry: () => void;
  setup?: SetupState | null;
  onSetup?: (onLine: (line: string) => void, options: SetupOptions) => Promise<void>;
  chooseModel?: { client: JarvisClient; onDone: (next?: "ai-hub") => void };
  /** The optional Jarvis Live step after the model step; skippable. */
  liveSetup?: { client: JarvisClient; onDone: () => void };
}) {
  const failed = checks.some((check) => !check.ok);
  const canSetUp = Boolean(setup && setup.available && !setup.installed && !setup.other_setup && onSetup);
  const [speech, setSpeech] = useState(false);
  const [gpu, setGpu] = useState(false);
  const [ollama, setOllama] = useState(false);
  const showGpuOption = speech && setup?.nvidia === true;
  const useGpu = showGpuOption && gpu;
  const showOllamaOption = setup?.ollama_installed === false;
  const installOllama = showOllamaOption && ollama;
  const [running, setRunning] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState("");

  async function begin() {
    if (!onSetup) return;
    setRunning(true);
    setError("");
    setLines([]);
    try {
      await onSetup((line) => setLines((all) => [...all.slice(-200), line]), { speech, gpu: useGpu, ollama: installOllama });
      onRetry();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="onboarding">
      <div className={chooseModel || liveSetup ? "card wide onboarding-model" : "card wide"}>
        <div className="brand big">
          <span className="ring" aria-hidden="true" />
          Jarvis
        </div>
        <p className="muted">Your private AI agent for work, development and everyday life, running on this PC.</p>
        {liveSetup ? (
          <LiveSetup client={liveSetup.client} onboarding onDone={liveSetup.onDone} />
        ) : chooseModel ? (
          <ModelStep client={chooseModel.client} onDone={chooseModel.onDone} />
        ) : canSetUp ? (
          <section aria-label="Set up Jarvis">
            <h2>Set up Jarvis on this PC</h2>
            <p>Jarvis runs on this PC for your Windows account. Setting it up downloads:</p>
            <ul>
              {DOWNLOADS.filter((item) => (!item.speech || speech) && (!item.gpu || useGpu) && (!item.ollama || installOllama)).map((item) => (
                <li key={item.what}>{item.what}, from {item.from}</li>
              ))}
            </ul>
            <label>
              <input
                type="checkbox"
                checked={speech}
                disabled={running}
                onChange={(event) => {
                  const checked = event.currentTarget.checked;
                  setSpeech(checked);
                  if (!checked) setGpu(false);
                }}
              />
              Also set up voice (about 1.2 GB more)
            </label>
            {showGpuOption && (
              <div>
                <label>
                  <input
                    type="checkbox"
                    checked={gpu}
                    disabled={running}
                    onChange={(event) => setGpu(event.currentTarget.checked)}
                  />
                  Use the NVIDIA graphics card for voice (about 2.2 GB more)
                </label>
              </div>
            )}
            {showOllamaOption && (
              <div>
                <label>
                  <input
                    type="checkbox"
                    checked={ollama}
                    disabled={running}
                    onChange={(event) => setOllama(event.currentTarget.checked)}
                  />
                  Also install Ollama (the local AI runtime, about 1.95 GB)
                </label>
              </div>
            )}
            <p className="muted small">
              No administrator rights are needed. Jarvis starts when you sign in to Windows; you can remove it with
              scripts\uninstall.ps1 in its folder.{" "}
              {setup?.ollama_installed
                ? "Ollama is already on this PC: choose a model in Models after setup."
                : "Choose a local AI model in Models after setup."}
            </p>
            <button className="primary" disabled={running} onClick={() => void begin()}>
              {running ? "Setting up…" : "Set up Jarvis"}
            </button>
            {(running || lines.length > 0) && (
              <pre className="setup-log" aria-live="polite">{lines.slice(-12).join("\n") || "Starting…"}</pre>
            )}
            {error && <p className="error">{error}</p>}
          </section>
        ) : (
          <>
            <ul className="checks">
              {checks.length === 0 && <li className="pending">Looking for Jarvis on this PC…</li>}
              {checks.map((check) => (
                <li key={check.label} className={check.ok ? "ok" : "bad"}>
                  <strong>{check.ok ? "✓" : "✕"} {check.label}</strong>
                  {check.detail && <span>{check.detail}</span>}
                </li>
              ))}
            </ul>
            {failed && (
              <button className="primary" onClick={onRetry}>
                Try again
              </button>
            )}
          </>
        )}
        <p className="fine">
          Jarvis Desktop only talks to Jarvis on this PC. Nothing here goes to the internet unless you turned the
          cloud brain on in Jarvis's settings{canSetUp ? ", apart from the setup downloads above" : ""}
          {chooseModel ? ", apart from a model download you confirm" : ""}
          {liveSetup ? ", apart from the optional Jarvis Live download you confirm" : ""}.
        </p>
      </div>
    </div>
  );
}
