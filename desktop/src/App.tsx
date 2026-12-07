import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { ApiError, JarvisClient } from "./api";
import type { Status } from "./types";
import Onboarding, { type Check } from "./views/Onboarding";
import { runSetup, setupState, type SetupState } from "./setup";
import { launchFlags, onSetupLiveRequest } from "./liveSetup";
import Overview from "./views/Overview";
import Chat from "./views/Chat";
import Tasks from "./views/Tasks";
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
import { toggleHelpPanel } from "./help";
const Help = lazy(() => import("./views/Help"));
import JarvisCore from "./ui/JarvisCore";
import { CommandPalette, Icon, openSearch, Sidebar, type Section } from "./nav";
import { BRAND } from "./branding";

const LiveCall = lazy(() => import("./views/LiveCall"));

/** Set once the first-run "Choose your AI model" step was finished or skipped. */
export const MODEL_STEP_DONE = "jarvis.onboarding.model-step";

/** Set once the optional first-run "Jarvis Live" step was finished or skipped. */
export const LIVE_STEP_DONE = "jarvis.onboarding.live-step";

function liveStepDone() {
  try {
    return window.localStorage.getItem(LIVE_STEP_DONE) === "done";
  } catch {
    return false;
  }
}

function modelStepDone() {
  try {
    return window.localStorage.getItem(MODEL_STEP_DONE) === "done";
  } catch {
    return false;
  }
}

export default function App() {
  const client = useMemo(() => new JarvisClient(), []);
  const [checks, setChecks] = useState<Check[]>([]);
  const [ready, setReady] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [connected, setConnected] = useState(false);
  const [section, setSection] = useState<Section>("overview");
  const [setup, setSetup] = useState<SetupState | null>(null);
  const [liveCallGeneration, setLiveCallGeneration] = useState(0);
  const [version, setVersion] = useState("");
  const [helpArticle, setHelpArticle] = useState<string | null>(null);
  const [chooseModel, setChooseModel] = useState(() => !modelStepDone());

  // The optional Jarvis Live step: part of the first run only (an existing user finds it in Settings), or opened by
  // the installer's --setup-live flag.
  const [showLive, setShowLive] = useState(() => !modelStepDone() && !liveStepDone());
  const [pendingLive, setPendingLive] = useState(false);

  function finishLiveStep() {
    try {
      window.localStorage.setItem(LIVE_STEP_DONE, "done");
    } catch {
      // Without storage the step simply shows again next time; it never blocks.
    }
    setShowLive(false);
  }

  function finishModelStep(next?: "ai-hub") {
    try {
      window.localStorage.setItem(MODEL_STEP_DONE, "done");
    } catch {
      // Without storage the step simply shows again next time; it never blocks.
    }
    setChooseModel(false);
    if (next) setSection(next);
  }

  async function start() {
    setReady(false);
    const result: Check[] = [];
    const show = () => setChecks([...result]);
    try {
      const health = await client.health();
      result.push({ label: `${BRAND.assistant} is running on this PC`, ok: true, detail: health.build ? `build ${health.build}` : "" });
    } catch {
      const found = await setupState();
      setSetup(found);
      result.push({
        label: `${BRAND.assistant} is running on this PC`,
        ok: false,
        detail: found?.installed
          ? `${BRAND.assistant} isn't answering on 127.0.0.1:8765. It starts when you sign in to Windows; or start it now with: Start-ScheduledTask Jarvis-Server`
          : `${BRAND.assistant} isn't answering on 127.0.0.1:8765. Start the ${BRAND.assistant} server on this PC, then try again.`,
      });
      return show();
    }
    setSetup(null);
    show();
    try {
      await client.signIn();
      result.push({ label: "Signed in as this Windows account", ok: true, detail: "" });
    } catch (error) {
      const why = error instanceof ApiError || error instanceof Error ? error.message : String(error);
      result.push({ label: "Signed in as this Windows account", ok: false, detail: why });
      return show();
    }
    show();
    setReady(true);
  }

  useEffect(() => {
    void start();
  }, []);

  useEffect(() => {
    let alive = true;
    import("@tauri-apps/api/app")
      .then(({ getVersion }) => getVersion())
      .then((value) => { if (alive) setVersion(value); })
      .catch(() => undefined);
    return () => { alive = false; };
  }, []);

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
  if (chooseModel) return <Onboarding checks={checks} onRetry={() => void start()} chooseModel={{ client, onDone: finishModelStep }} />;
  if (showLive) return <Onboarding checks={checks} onRetry={() => void start()} liveSetup={{ client, onDone: finishLiveStep }} />;

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Sections">
        <div className="brand">
          <JarvisCore />
          <span>{BRAND.assistant}</span>
          {version && <span className="app-version" title={`Version ${version}`}>v{version}</span>}
        </div>
        <button className="search-button" aria-label="Search Ctrl K" title={`Search ${BRAND.assistant} (Ctrl+K)`} onClick={openSearch}>
          <Icon path="M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0zm-2 4 6 6" />
          <span>Search</span>
          <kbd>Ctrl+K</kbd>
        </button>
        <div className="app-nav-scroll">
          <Sidebar section={section} onOpen={setSection}>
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
        </div>
      </nav>

      <header className="app-bar">
        <div className={connected ? "app-connection connected" : "app-connection"} role="status">
          <span className="app-status-dot" aria-hidden="true" />
          {connected ? `Connected to ${BRAND.assistant}` : "Reconnecting…"}
        </div>
        <button type="button" className="small-button help-ask" aria-label="Ask Iris for help (Ctrl+/)" title="Ask Iris (Ctrl+/)" onClick={toggleHelpPanel}>Ask Iris</button>
      </header>
      <CommandPalette onOpen={setSection} />
      <main className="content">
        {!connected && (
          <div className="offline-banner" role="alert">
            Lost the connection to {BRAND.assistant} on this PC. Reconnecting… What you see may be out of date, and actions may not
            go through until it is back.
          </div>
        )}
        {section === "overview" && <Overview client={client} status={status} onOpen={setSection} />}
        {/* Chat stays mounted so a conversation survives switching sections. */}
        <div hidden={section !== "chat"} className="fill-height">
          <Chat client={client} status={status} />
        </div>
        {section === "tasks" && <Tasks client={client} visible={section === "tasks"} />}
        {section === "developer" && <Developer client={client} status={status} visible={section === "developer"} />}
        {/* "models" = the old Models page, now the AI Hub's Brains tab (a saved section still opens the Hub). */}
        {(section === "ai-hub" || section === "models") && <AiHub client={client} />}
        {section === "jarvis-live" && (
          status?.paused ? <p role="status">{BRAND.assistant} is paused. Resume {BRAND.assistant} to call.</p> :
          <Suspense fallback={<p role="status">Opening {BRAND.live}…</p>}>
            <LiveCall key={liveCallGeneration} client={client} />
          </Suspense>
        )}
        {section === "memory" && <Memory client={client} />}
        {section === "devices" && <Devices client={client} />}
        {section === "files" && <Files client={client} />}
        {section === "notifications" && <Notifications client={client} />}
        {section === "companion" && <Companion client={client} />}
        {section === "phone" && <PhoneScreen client={client} />}
        {section === "security" && <Security client={client} />}
        {section === "settings" && <Settings client={client} status={status} />}
        {section === "help" && (
          <Suspense fallback={<p role="status">Opening Help…</p>}>
            <Help client={client} onNavigate={setSection} openArticle={helpArticle} onArticleOpened={() => setHelpArticle(null)} />
          </Suspense>
        )}
      </main>
      <HelpPanel client={client} section={section} onNavigate={setSection}
                 onOpenArticle={(id) => { setHelpArticle(id); setSection("help"); }} onOpenCenter={() => setSection("help")} />
    </div>
  );
}
