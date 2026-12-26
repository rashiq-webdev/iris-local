import IrisMark from "../ui/IrisMark";
import type { JarvisClient } from "../api";
import { LINUX_INSTALL, MACOS_INSTALL, type SetupOptions, type SetupState } from "../setup";
import LiveSetup from "./LiveSetup";
import ModelStep from "./ModelStep";
import SetupPanel from "./SetupPanel";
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
  const macSetup = Boolean(setup && setup.platform === "macos" && !setup.installed && !setup.other_setup);
  // Set up by this app's installer but not answering: the installer can put it right (files, sign-in task, start).
  const canRepair = failed && Boolean(setup && setup.available && setup.installed && onSetup);
  const canSetUp = Boolean(setup && setup.available && !setup.installed && !setup.other_setup && onSetup);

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
        ) : macSetup ? (
          <section aria-label={`Set up ${BRAND.assistant}`}>
            <h2>Set up {BRAND.assistant} on this Mac</h2>
            <p>This app is only the window. {BRAND.assistant} itself is set up once, in Terminal. Open the folder you downloaded in
              Terminal and run:</p>
            <pre className="setup-log">{MACOS_INSTALL.command}</pre>
            <p className="muted small">
              It shows what it will do and asks before it starts. No administrator password is needed. Your data stays on this Mac,
              in {MACOS_INSTALL.data}. Keys go into your Keychain.
            </p>
            <button className="primary" onClick={onRetry}>I ran it, check again</button>
          </section>
        ) : canSetUp && setup && onSetup ? (
          <SetupPanel setup={setup} onSetup={onSetup} onDone={onRetry} />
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
            {canRepair && setup && onSetup && <SetupPanel setup={setup} onSetup={onSetup} onDone={onRetry} />}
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
