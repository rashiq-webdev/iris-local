import IrisMark from "../ui/IrisMark";
import { useState } from "react";
import type { JarvisClient } from "../api";
import { DOWNLOADS, LINUX_INSTALL, type SetupOptions, type SetupState } from "../setup";
import LiveSetup from "./LiveSetup";
import ModelStep from "./ModelStep";
import SetupWizard from "./SetupWizard";
import type { SetupStatus } from "../onboardingApi";
import type { Section } from "../nav";
import { BRAND } from "../branding";

export interface Check {
  label: string;
  ok: boolean;
  detail: string;
}

/** The first screen: is Jarvis running on this PC and can the app sign in; and on a PC without Jarvis, setting it up
 *  (D3), after saying what will be downloaded and from where. Once Jarvis answers, the first run continues with
 *  "Choose your AI model" (`chooseModel`), which can always be skipped. */
export default function Onboarding({ checks, onRetry, setup, onSetup, chooseModel, liveSetup, wizard, checking }: {
  checks: Check[];
  onRetry: () => void;
  setup?: SetupState | null;
  onSetup?: (onLine: (line: string) => void, options: SetupOptions) => Promise<void>;
  chooseModel?: { client: JarvisClient; onDone: (next?: "ai-hub") => void };
  /** The optional Jarvis Live step after the model step; skippable. */
  liveSetup?: { client: JarvisClient; onDone: () => void };
  /** Iris Setup, the ten-step first run. `initial` null = the server has no saved setup state. */
  wizard?: { client: JarvisClient; initial: SetupStatus | null; onFinish: (open?: Section) => void };
  /** Reading the saved setup state, before deciding whether to show setup. */
  checking?: boolean;
}) {
  const failed = checks.some((check) => !check.ok);
  const linuxSetup = Boolean(setup && setup.platform === "linux" && !setup.installed && !setup.other_setup);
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
    <div className={wizard && !checking ? "onboarding onboarding-rail" : "onboarding"}>
      <div className={wizard && !checking ? "card wide onboarding-model onboarding-wizard" : chooseModel || liveSetup || wizard ? "card wide onboarding-model" : "card wide"}>
        {!(wizard && !checking) && <>
        <div className="brand big">
          <IrisMark size={56} variant="full" />
          {BRAND.assistant}
        </div>
        <p className="muted">Your private AI agent for work, development and everyday life, running on this PC.</p>
        </>}
        {checking ? (
          <p role="status">Checking your setup…</p>
        ) : wizard ? (
          <SetupWizard client={wizard.client} initial={wizard.initial} onFinish={wizard.onFinish} />
        ) : liveSetup ? (
          <LiveSetup client={liveSetup.client} onboarding onDone={liveSetup.onDone} />
        ) : chooseModel ? (
          <ModelStep client={chooseModel.client} onDone={chooseModel.onDone} />
        ) : linuxSetup ? (
          <section aria-label={`Set up ${BRAND.assistant}`}>
            <h2>Set up {BRAND.assistant} on this PC</h2>
            <p>{BRAND.desktopApp} is the window and tray. {BRAND.assistant}'s server is installed separately with the install script
              from the {BRAND.assistant} download. Open a terminal in that folder and run:</p>
            <pre className="setup-log">{LINUX_INSTALL.command}</pre>
            <p className="muted small">
              No administrator rights are needed for your own files. {BRAND.assistant} keeps its data in {LINUX_INSTALL.data} and
              runs as a user service you can check with <code>{LINUX_INSTALL.service}</code>. Secrets go into your desktop keyring.
            </p>
            <button className="primary" onClick={onRetry}>I ran it, check again</button>
          </section>
        ) : canSetUp ? (
          <section aria-label={`Set up ${BRAND.assistant}`}>
            <h2>Set up {BRAND.assistant} on this PC</h2>
            <p>{BRAND.assistant} runs on this PC for your Windows account. Setting it up downloads:</p>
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
              No administrator rights are needed. {BRAND.assistant} starts when you sign in to Windows; you can remove it with
              scripts\uninstall.ps1 in its folder.{" "}
              {setup?.ollama_installed
                ? "Ollama is already on this PC: choose a model in AI Hub > Brains after setup."
                : "Choose a local AI model in AI Hub > Brains after setup."}
            </p>
            <button className="primary" disabled={running} onClick={() => void begin()}>
              {running ? "Setting up…" : `Set up ${BRAND.assistant}`}
            </button>
            {(running || lines.length > 0) && (
              <pre className="setup-log" aria-live="polite">{lines.slice(-12).join("\n") || "Starting…"}</pre>
            )}
            {error && <p className="error">{error}</p>}
          </section>
        ) : (
          <>
            <ul className="checks">
              {checks.length === 0 && <li className="pending">Looking for {BRAND.assistant} on this PC…</li>}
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
        {!(wizard && !checking) && <p className="fine">
          {BRAND.desktopApp} only talks to {BRAND.assistant} on this PC. Nothing here goes to the internet unless you turned the
          cloud brain on in {BRAND.assistant}'s settings{canSetUp ? ", apart from the setup downloads above" : ""}
          {chooseModel || wizard ? ", apart from a model download you confirm" : ""}
          {liveSetup ? `, apart from the optional ${BRAND.live} download you confirm` : ""}.
        </p>}
      </div>
    </div>
  );
}
