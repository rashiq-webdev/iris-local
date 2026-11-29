import { useEffect, useState } from "react";
import { disable as autostartOff, enable as autostartOn, isEnabled as autostartEnabled } from "@tauri-apps/plugin-autostart";
import type { JarvisClient } from "../api";
import type { SecurityReport, Status } from "../types";
import VoiceLock from "./VoiceLock";
import Appearance from "./Appearance";
import Keys from "./Keys";
import About from "./About";
import { confirmAsk } from "../ui/ask";
import Tabs, { useRememberedTab } from "../ui/Tabs";

const SETTINGS_TABS = [
  { id: "general", label: "General" },
  { id: "brain", label: "Brain" },
  { id: "voice", label: "Voice" },
  { id: "startup", label: "Startup & safety" },
  { id: "about", label: "About" },
];

const MODE_TEXT: Record<string, string> = {
  safe: "Look but don't touch: read-only tools only.",
  assistant: "Everyday help. Anything consequential asks you first.",
  advanced: "Adds shell commands and deeper PC control. Each risky action still asks.",
};

export default function Settings({ client, status }: { client: JarvisClient; status: Status | null }) {
  const [report, setReport] = useState<SecurityReport | null>(null);
  const [message, setMessage] = useState("");
  const [atSignIn, setAtSignIn] = useState<boolean | null>(null);
  const [rememberedTab, selectTab] = useRememberedTab("settings", SETTINGS_TABS);
  const activeTab = rememberedTab ?? "general";

  useEffect(() => {
    autostartEnabled().then(setAtSignIn, () => setAtSignIn(null));
  }, []);

  async function refresh() {
    try {
      setReport(await client.security());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
  }, [status?.mode, status?.paused, status?.cloud?.label]);

  async function run(action: () => Promise<unknown>, done: string) {
    try {
      await action();
      setMessage(done);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
    void refresh();
  }

  if (!report) return <p className="muted">Loading…</p>;
  const options = [{ id: "local", label: "Local only" }, ...(report.cloud.options ?? [])];
  const brain = report.cloud.on ? report.cloud.current ?? "" : "local";

  return (
    <div className="page">
      <header className="topbar">
        <div>
          <h1>Settings</h1>
          <p className="muted">Changes apply at once, here, in the HUD and on your phone.</p>
        </div>
        {report.paused ? (
          <button className="primary" onClick={() => void run(() => client.control("resume"), "Resumed.")}>Resume Jarvis</button>
        ) : (
          <button className="danger" onClick={async () => await confirmAsk("Pause Jarvis and stop everything it's doing?", { title: "Pause Jarvis", action: "Pause", danger: true }) && void run(() => client.control("pause"), "Paused.")}>
            Pause Jarvis
          </button>
        )}
      </header>
      {message && <p className="muted">{message}</p>}
      <Tabs tabs={SETTINGS_TABS} active={activeTab} onChange={selectTab} label="Settings sections">
      <div className="tab-content" hidden={activeTab !== "general"}>
      <Appearance />
      <Keys client={client} />

      <section className="card">
        <h2>Permission mode</h2>
        <div className="choices">
          {report.modes.map((mode) => (
            <label key={mode} className={report.mode === mode ? "option on" : "option"}>
              <input
                type="radio"
                name="mode"
                checked={report.mode === mode}
                onChange={async () => {
                  const confirmed = mode !== "advanced" || await confirmAsk("Turn on advanced mode? It allows shell commands and deeper PC control; each risky action still asks you first.", { title: "Advanced mode", action: "Turn on" });
                  if (confirmed) void run(() => client.setMode(mode, mode === "advanced"), `Mode: ${mode}.`);
                }}
              />
              <span><strong>{mode}</strong><span className="muted small"> {MODE_TEXT[mode]}</span></span>
            </label>
          ))}
        </div>
      </section>
      </div>

      <div className="tab-content" hidden={activeTab !== "brain"}>
      <section className="card">
        <h2>Brain</h2>
        <div className="choices">
          {options.map((option) => (
            <label key={option.id} className={brain === option.id ? "option on" : "option"}>
              <input type="radio" name="brain" checked={brain === option.id}
                onChange={() => void run(() => client.control("brain_set", { target: option.id }), `Brain: ${option.label}.`)} />
              <span><strong>{option.label}</strong>{option.id === "local" && <span className="muted small"> Nothing leaves this PC.</span>}</span>
            </label>
          ))}
        </div>
        {report.cloud.on && (
          <div className="choices">
            <p className="muted small sub-label">What the cloud brain may see</p>
            <label className={report.cloud.scope === "safe" ? "option on" : "option"}>
              <input type="radio" name="scope" checked={report.cloud.scope === "safe"}
                onChange={() => void run(() => client.control("scope_set", { scope: "safe" }), "The cloud brain only gets non-personal requests.")} />
              <span><strong>Privacy guard</strong><span className="muted small"> Personal requests (files, screen, phone, memory) stay on the local brain.</span></span>
            </label>
            <label className={report.cloud.scope === "all" ? "option on" : "option"}>
              <input type="radio" name="scope" checked={report.cloud.scope === "all"}
                onChange={async () => {
                  if (await confirmAsk("Send every request to the cloud brain, including personal data (files, screen, messages, memory)? You can switch back any time.", { title: "Cloud brain sees everything", action: "Allow", danger: true }))
                    void run(() => client.control("scope_set", { scope: "all", confirmed: true }), "The cloud brain now handles every request.");
                }} />
              <span><strong>Everything</strong><span className="muted small"> The cloud brain sees personal data too. Needs your consent.</span></span>
            </label>
          </div>
        )}
      </section>
      </div>

      <div className="tab-content" hidden={activeTab !== "startup"}>
      <section className="card">
        <h2>Folders Jarvis's file tools may use</h2>
        <p className="muted small">Downloads, Documents, Desktop, Pictures, Music, Videos and the workspace are always available. Add others here.</p>
        {report.approved_roots.length > 0 && (
          <ul className="plain-list">
            {report.approved_roots.map((folder) => (
              <li key={folder} className="note-row">
                <span className="mono">{folder}</span>
                <button className="small-button" onClick={() => void run(() => client.approvedFolder("remove", folder), "Folder removed.")}>Remove</button>
              </li>
            ))}
          </ul>
        )}
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            const input = (event.currentTarget.elements.namedItem("folder") as HTMLInputElement);
            if (!input.value.trim()) return;
            void run(() => client.approvedFolder("add", input.value.trim()), "Folder added.").then(() => (input.value = ""));
          }}
        >
          <input name="folder" className="field" placeholder="D:\Projects" />
          <button type="submit">Add folder</button>
        </form>
      </section>

      <section className="card">
        <h2>Standing approvals</h2>
        <p className="muted small">Actions in these groups won't ask each time. Calls, messages, shell commands, deleting and power always ask.</p>
        <div className="choices">
          {report.grantable.map((grant) => {
            const on = report.grants.includes(grant);
            return (
              <label key={grant} className={on ? "option on" : "option"}>
                <input
                  type="checkbox"
                  checked={on}
                  onChange={async () => {
                    const next = on ? report.grants.filter((item) => item !== grant) : [...report.grants, grant];
                    if (on || await confirmAsk(`Stop asking for "${grant.replaceAll("_", " ")}" actions?`)) void run(() => client.setGrants(next), "Saved.");
                  }}
                />
                <span className="grant">{grant.replaceAll("_", " ")}</span>
              </label>
            );
          })}
        </div>
      </section>

      <section className="card">
        <h2>PC</h2>
        {atSignIn !== null && (
          <label className="option">
            <input
              type="checkbox"
              checked={atSignIn}
              onChange={async (event) => {
                const on = event.target.checked;
                try {
                  await (on ? autostartOn() : autostartOff());
                  setAtSignIn(await autostartEnabled());
                  setMessage(on ? "Jarvis Desktop opens in the tray when you sign in." : "Jarvis Desktop won't open at sign-in.");
                } catch (error) {
                  setMessage(error instanceof Error ? error.message : String(error));
                }
              }}
            />
            <span><strong>Open at sign-in</strong><span className="muted small"> Starts in the tray, so the emergency hotkey Ctrl+Alt+Shift+J always works.</span></span>
          </label>
        )}
        <div className="row">
          <button onClick={() => void run(() => client.control("keep_awake_on"), "The PC stays awake for 4 hours.")}>Keep PC awake 4 h</button>
          <button onClick={() => void run(() => client.control("keep_awake_off"), "The PC may sleep again.")}>Let it sleep</button>
        </div>
      </section>
      </div>

      <div className="tab-content" hidden={activeTab !== "voice"}>
        <VoiceLock client={client} />
        <section className="card">
          <h2>Voice</h2>
          <label className="option">
            <input type="checkbox" checked={report.wake_word}
              onChange={(event) => void run(() => client.control("wake_set", { on: event.target.checked }), event.target.checked ? "Say “Hey Jarvis” first." : "Wake word off.")} />
            <span><strong>Wake word</strong><span className="muted small"> Voice requests start with “Hey Jarvis”.</span></span>
          </label>
        </section>
      </div>
      <div className="tab-content" hidden={activeTab !== "about"}>
        <About client={client} />
      </div>
      </Tabs>
    </div>
  );
}
