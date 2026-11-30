import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { ApiError, JarvisClient } from "./api";
import type { Status } from "./types";
import Onboarding, { type Check } from "./views/Onboarding";
import { runSetup, setupState, type SetupState } from "./setup";
import Overview from "./views/Overview";
import Chat from "./views/Chat";
import Tasks from "./views/Tasks";
import Developer from "./views/Developer";
import Memory from "./views/Memory";
import Devices from "./views/Devices";
import Files from "./views/Files";
import Notifications from "./views/Notifications";
import PhoneScreen from "./views/PhoneScreen";
import Security from "./views/Security";
import Settings from "./views/Settings";
import Models from "./views/Models";
import { CommandPalette, Sidebar, type Section } from "./nav";

const LiveCall = lazy(() => import("./views/LiveCall"));

export default function App() {
  const client = useMemo(() => new JarvisClient(), []);
  const [checks, setChecks] = useState<Check[]>([]);
  const [ready, setReady] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [connected, setConnected] = useState(false);
  const [section, setSection] = useState<Section>("overview");
  const [setup, setSetup] = useState<SetupState | null>(null);
  const [liveCallGeneration, setLiveCallGeneration] = useState(0);

  async function start() {
    setReady(false);
    const result: Check[] = [];
    const show = () => setChecks([...result]);
    try {
      const health = await client.health();
      result.push({ label: "Jarvis is running on this PC", ok: true, detail: health.build ? `build ${health.build}` : "" });
    } catch {
      // Not answering: not set up yet (offer setup), or set up but not running (say how to start it).
      const found = await setupState();
      setSetup(found);
      result.push({
        label: "Jarvis is running on this PC",
        ok: false,
        detail: found?.installed
          ? "Jarvis isn't answering on 127.0.0.1:8765. It starts when you sign in to Windows; or start it now with: Start-ScheduledTask Jarvis-Server"
          : "Jarvis isn't answering on 127.0.0.1:8765. Start the Jarvis server on this PC, then try again.",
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
    if (!ready) return;
    return client.events(setStatus, setConnected);
  }, [ready, client]);

  // The tray and the global hotkey (Ctrl+Alt+Shift+J) already paused Jarvis through its flag file; here the running
  // work is ended too (the same as the Stop button, without asking: pressing the hotkey is the decision).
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
      .catch(() => undefined); // not inside Tauri (tests, a plain browser)
    return () => unlisten?.();
  }, [client]);

  if (!ready) return <Onboarding checks={checks} onRetry={() => void start()} setup={setup} onSetup={(onLine, options) => runSetup(onLine, options)} />;

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Sections">
        <div className="brand">
          <span className="ring" aria-hidden="true" />
          Jarvis
        </div>
        <button className="search-button" onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }))}>
          Search <kbd>Ctrl K</kbd>
        </button>
        <Sidebar section={section} onOpen={setSection} />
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
        <div className={connected ? "link ok" : "link"} role="status">
          <span className="dot" aria-hidden="true" />
          {connected ? "Connected to Jarvis" : "Reconnecting…"}
        </div>
      </nav>
      <CommandPalette onOpen={setSection} />
      <main className="content">
        {!connected && (
          <div className="offline-banner" role="alert">
            Lost the connection to Jarvis on this PC. Reconnecting… What you see may be out of date, and actions may not
            go through until it is back.
          </div>
        )}
        {section === "overview" && <Overview client={client} status={status} onOpen={setSection} />}
        {/* Chat stays mounted so a conversation survives switching sections */}
        <div hidden={section !== "chat"} className="fill-height">
          <Chat client={client} status={status} />
        </div>
        {section === "tasks" && <Tasks client={client} visible={section === "tasks"} />}
        {section === "developer" && <Developer client={client} status={status} visible={section === "developer"} />}
        {section === "models" && <Models client={client} />}
        {section === "jarvis-live" && (
          status?.paused ? <p role="status">Jarvis is paused. Resume Jarvis to call.</p> :
          <Suspense fallback={<p role="status">Opening Jarvis Live…</p>}>
            <LiveCall key={liveCallGeneration} client={client} />
          </Suspense>
        )}
        {section === "memory" && <Memory client={client} />}
        {section === "devices" && <Devices client={client} />}
        {section === "files" && <Files client={client} />}
        {section === "notifications" && <Notifications client={client} />}
        {section === "phone" && <PhoneScreen client={client} />}
        {section === "security" && <Security client={client} />}
        {section === "settings" && <Settings client={client} status={status} />}
      </main>
    </div>
  );
}
