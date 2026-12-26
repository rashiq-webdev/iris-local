import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, JarvisClient } from "./api";
import type { Status } from "./types";
import Onboarding, { type Check } from "./views/Onboarding";
import { parseProgress, runSetup, setupState, startServer, systemName, updateServer, type SetupState } from "./setup";
import { launchFlags, onSetupLiveRequest } from "./liveSetup";
import Overview from "./views/Overview";
import Chat from "./views/Chat";
import Tasks from "./views/Tasks";
import AiWorkspace from "./views/AiWorkspace";
import Developer from "./views/Developer";
import Memory from "./views/Memory";
import Devices from "./views/Devices";
import Files from "./views/Files";
import Notifications from "./views/Notifications";
import Companion from "./views/Companion";
import PhoneScreen from "./views/PhoneScreen";
import Security from "./views/Security";
import Settings from "./views/Settings";
import AiHub from "./views/AiHub";
import HelpPanel from "./ui/HelpPanel";
import { TourHost } from "./ui/Tour";
import type { TabRequest } from "./ui/Tabs";
import { toggleHelpPanel } from "./help";
import {
  legacyModelStepDone, loadSetup, LIVE_STEP_DONE, MODEL_STEP_DONE, onSetupRequest, writeLegacyLiveStep, getSetupStatus,
  type SetupStatus,
} from "./onboardingApi";
const Help = lazy(() => import("./views/Help"));
import { CommandPalette, PausedBanner, Sidebar, SubNav, TitleBar, type Section } from "./nav";
import { BRAND } from "./branding";
import Loading from "./ui/Loading";

const LiveCall = lazy(() => import("./views/LiveCall"));

// The first-run flags moved to onboardingApi.ts (and the server keeps the real state); these names stay exported.
export { LIVE_STEP_DONE, MODEL_STEP_DONE };

export default function App() {
  const client = useMemo(() => new JarvisClient(), []);
  const [checks, setChecks] = useState<Check[]>([]);
  const [ready, setReady] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [connected, setConnected] = useState(false);
  const [section, setSection] = useState<Section>("overview");
  const [setup, setSetup] = useState<SetupState | null>(null);
  const [liveCallGeneration, setLiveCallGeneration] = useState(0);
  const [helpArticle, setHelpArticle] = useState<string | null>(null);
  // Help can ask for an inner tab (AI Hub, Settings, My devices); the view only accepts ids it really has.
  const [tabRequest, setTabRequest] = useState<TabRequest | null>(null);
  const tabNonce = useRef(0);
  const openSection = useCallback((next: Section, tab?: string) => {
    setSection(next);
    setTabRequest(tab ? { tab, nonce: ++tabNonce.current } : null);
  }, []);
  // First-run setup (Iris Setup). Someone whose old WebView flag says "done" goes straight to the app and the server's
  // answer follows; anyone else waits (briefly) for the saved setup state. An older server without it falls back to
  // the flags alone.
  const [gate, setGate] = useState<"checking" | "setup" | "done">(() => legacyModelStepDone() ? "done" : "checking");
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [setupRun, setSetupRun] = useState(0);

  // The optional Live voice step, opened by the installer's --setup-live flag (the first run has it inside Voice).
  const [showLive, setShowLive] = useState(false);
  const [pendingLive, setPendingLive] = useState(false);

  function finishLiveStep() {
    writeLegacyLiveStep();
    setShowLive(false);
  }

  function finishSetup(open?: Section) {
    setGate("done");
    if (open) setSection(open);
  }

  async function start(tryStarting = true, tryUpdating = true) {
    setReady(false);
    const result: Check[] = [];
    const show = () => setChecks([...result]);
    /** Runs the bundled installer (update or repair) with its percentage; false when it stopped (`why` keeps the reason). */
    let why = "";
    const install = (label: string, run: (onLine: (line: string) => void) => Promise<void>) => {
      setChecks([{ label, ok: true, detail: "" }]);
      return run((line) => {
        const progress = parseProgress(line);
        if (progress) setChecks([{ label, ok: true, detail: `${progress.percent}% done. Keep this window open.` }]);
      }).then(() => true, (error) => { why = error instanceof Error ? error.message : String(error); return false; });
    };
    try {
      const health = await client.health();
      result.push({ label: `${BRAND.assistant} is running on this PC`, ok: true, detail: health.build ? `build ${health.build}` : "" });
    } catch {
      const found = await setupState();
      setSetup(found);
      // Set up but not answering (stopped or crashed): start it through its sign-in task and wait for it.
      if (tryStarting && (found?.installed || found?.other_setup)) {
        setChecks([{ label: `Starting ${BRAND.assistant}…`, ok: true, detail: "Just after the PC starts this can take a few minutes." }]);
        const canInstall = found.installed && found.available;
        // The new version may be what makes it start again, and an app that was uninstalled and installed again has no start-up task.
        if (canInstall && found.outdated && tryUpdating) {
          if (await install(`Updating ${BRAND.assistant} to the new version…`, updateServer)) return start(false, false);
        } else if (await startServer()) {
          for (let i = 0; i < 90; i++) {
            await new Promise((done) => setTimeout(done, 1000));
            if (await client.health().then(() => true, () => false)) return start(false, tryUpdating);
          }
        } else if (canInstall) {
          const plain = { speech: false, gpu: false, ollama: false };
          if (await install(`Repairing ${BRAND.assistant}…`, (onLine) => runSetup(onLine, plain))) return start(false, false);
        }
      }
      result.push({
        label: `${BRAND.assistant} is running on this PC`,
        ok: false,
        detail: found?.installed && found.platform === "linux"
          ? `${BRAND.assistant} isn't answering on 127.0.0.1:8765. It runs as the iris-server user service: try systemctl --user start iris-server (logs: journalctl --user -u iris-server), then try again.`
          : found?.installed && found.platform === "macos"
          ? `${BRAND.assistant} isn't answering on 127.0.0.1:8765. It starts when you sign in to your Mac. Sign out and back in, then try again. If that does not help, run install.sh again: your data stays.`
          : why || (found?.installed
          ? `${BRAND.assistant} didn't start. Wait a minute and it may still come up by itself; if it doesn't, press Repair ${BRAND.assistant} below, or restart the PC.`
          : found && !found.other_setup
          ? `This copy of the app can't set ${BRAND.assistant} up, because its files are not all here. Download the installer again and run it.`
          : `${BRAND.assistant} didn't start. Restart the PC, then open this app again.`),
      });
      return show();
    }
    // The app was updated but the installed server is still the old version: update it (it restarts), then check again.
    if (tryUpdating) {
      const found = await setupState();
      if (found?.installed && found.outdated) {
        if (await install(`Updating ${BRAND.assistant} to the new version…`, updateServer)) return start(true, false);
        // A failed update keeps the old server working (the installer swaps only after a good copy): carry on with it.
      }
    }
    setSetup(null);
    show();
    const account = systemName();
    try {
      await client.signIn();
      result.push({ label: `Signed in as this ${account} account`, ok: true, detail: "" });
    } catch (error) {
      const why = error instanceof ApiError || error instanceof Error ? error.message : String(error);
      result.push({ label: `Signed in as this ${account} account`, ok: false, detail: why });
      return show();
    }
    show();
    setReady(true);
  }

  useEffect(() => {
    void start();
  }, []);

  // A slow PC can need longer than the wait above: when Iris answers after all, go on without a click.
  const stuck = !ready && setup?.installed === true && checks.some((check) => !check.ok);
  useEffect(() => {
    if (!stuck) return;
    const timer = setInterval(() => void client.health().then(() => { clearInterval(timer); void start(false); }, () => undefined), 5000);
    return () => clearInterval(timer);
  }, [stuck]);

  // Iris stopped while the app is open: its start-up task starts it again (nothing happens if it is only restarting). After a while
  // the person gets a button that does the whole start again, with repair.
  const [lostLong, setLostLong] = useState(false);
  useEffect(() => {
    setLostLong(false);
    if (!ready || connected) return;
    const again = setTimeout(() => void startServer(), 20_000);
    const offer = setTimeout(() => setLostLong(true), 45_000);
    return () => { clearTimeout(again); clearTimeout(offer); };
  }, [ready, connected]);

  useEffect(() => {
    let alive = true;
    void launchFlags().then((flags) => { if (alive && flags?.setup_live) setPendingLive(true); });
    const stop = onSetupLiveRequest(() => {
      void launchFlags();  // clears the flag; the event itself is the request
      setPendingLive(true);
    });
    return () => { alive = false; stop(); };
  }, []);

  useEffect(() => {
    if (!ready) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error("timed out")), 8000); });
    Promise.race([loadSetup(client), timeout]).then(
      (found) => { if (alive) { setSetupStatus(found); setGate(found.needs_setup ? "setup" : "done"); } },
      () => { if (alive) { setSetupStatus(null); setGate(legacyModelStepDone() ? "done" : "setup"); } },
    ).finally(() => clearTimeout(timer));
    return () => { alive = false; clearTimeout(timer); };
  }, [ready, client]);

  // Settings > About: "Resume setup" / "Run setup again".
  useEffect(() => onSetupRequest(() => {
    void getSetupStatus(client).then((found) => {
      setSetupStatus(found);
      setSetupRun((value) => value + 1);
      setGate("setup");
    }, () => undefined);
  }), [client]);

  useEffect(() => {
    if (ready && pendingLive) {
      setShowLive(true);
      setPendingLive(false);
    }
  }, [ready, pendingLive]);

  useEffect(() => {
    if (!ready) return;
    return client.events(setStatus, setConnected);
  }, [ready, client]);

  // The tray or hotkey has already confirmed the stop.
  useEffect(() => {
    let unlisten: (() => void) | undefined;
    import("@tauri-apps/api/event")
      .then(({ listen }) =>
        listen<string>("jarvis-control", (event) => {
          if (event.payload === "stop") {
            setLiveCallGeneration(value => value + 1);
            void client.stop().catch(() => undefined);
          }
          if (event.payload === "resume") void client.control("resume").catch(() => undefined);
        }),
      )
      .then((stop) => (unlisten = stop))
      .catch(() => undefined);
    return () => unlisten?.();
  }, [client]);

  if (!ready) return <Onboarding checks={checks} onRetry={() => void start()} setup={setup} onSetup={(onLine, options) => runSetup(onLine, options)} />;
  if (gate === "checking") return <Onboarding checks={checks} onRetry={() => void start()} checking />;
  if (gate === "setup") return <Onboarding key={setupRun} checks={checks} onRetry={() => void start()} wizard={{ client, initial: setupStatus, onFinish: finishSetup }} />;
  if (showLive) return <Onboarding checks={checks} onRetry={() => void start()} liveSetup={{ client, onDone: finishLiveStep }} />;

  return (
    <div className="shell">
      <TitleBar connected={connected} onHelp={toggleHelpPanel} />
      <aside className="sidebar">
        <Sidebar section={section} onOpen={openSection}>
          {status?.pending && section !== "overview" && (
            <button className="nav pending" onClick={() => setSection("overview")}>
              Approval waiting
            </button>
          )}
          {(status?.claude_approvals?.length ?? 0) > 0 && section !== "developer" && (
            <button className="nav pending" onClick={() => setSection("developer")}>
              Coding agent asking
            </button>
          )}
        </Sidebar>
      </aside>
      <CommandPalette onOpen={openSection} />
      <main className="content">
        <SubNav section={section} onOpen={openSection} />
        {!connected && (
          <div className="offline-banner" role="alert">
            Lost the connection to {BRAND.assistant} on this PC. Reconnecting… What you see may be out of date, and actions may not
            go through until it is back.
            {lostLong && <> <button className="small-button" onClick={() => void start()}>Start {BRAND.assistant} again</button></>}
          </div>
        )}
        {connected && status?.paused && <PausedBanner onResume={() => client.control("resume")} />}
        {section === "overview" && <Overview client={client} status={status} onOpen={openSection} />}
        {/* Chat stays mounted so a conversation survives switching sections. */}
        <div hidden={section !== "chat"} className="fill-height">
          <Chat client={client} status={status} onOpen={openSection} />
        </div>
        {section === "tasks" && <Tasks client={client} visible={section === "tasks"} />}
        {section === "ai-workspace" && <AiWorkspace client={client} visible={section === "ai-workspace"} onOpen={openSection} />}
        {section === "developer" && <Developer client={client} status={status} visible={section === "developer"} />}
        {/* "models" = the old Models page, now the AI Hub's Brains tab (a saved section still opens the Hub). */}
        {(section === "ai-hub" || section === "models") && <AiHub client={client} requestedTab={section === "ai-hub" || section === "models" ? tabRequest : null} />}
        {section === "jarvis-live" && (
          status?.paused ? <p role="status">Calls are off while {BRAND.assistant} is paused.</p> :
          <Suspense fallback={<Loading announce label={`Opening ${BRAND.live}…`} />}>
            <LiveCall key={liveCallGeneration} client={client} />
          </Suspense>
        )}
        {section === "memory" && <Memory client={client} />}
        {section === "devices" && <Devices client={client} requestedTab={tabRequest} />}
        {section === "files" && <Files client={client} />}
        {section === "notifications" && <Notifications client={client} />}
        {section === "companion" && <Companion client={client} />}
        {section === "phone" && <PhoneScreen client={client} />}
        {section === "security" && <Security client={client} />}
        {section === "settings" && <Settings client={client} status={status} requestedTab={tabRequest} />}
        {section === "help" && (
          <Suspense fallback={<Loading announce label="Opening Help…" />}>
            <Help client={client} onNavigate={openSection} openArticle={helpArticle} onArticleOpened={() => setHelpArticle(null)} />
          </Suspense>
        )}
      </main>
      <TourHost client={client} onNavigate={openSection} />
      <HelpPanel client={client} section={section} onNavigate={openSection}
                 onOpenArticle={(id) => { setHelpArticle(id); setSection("help"); }} onOpenCenter={() => setSection("help")} />
    </div>
  );
}
