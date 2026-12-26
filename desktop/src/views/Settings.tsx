import "./Settings.css";
import Loading from "../ui/Loading";
import { useEffect, useRef, useState } from "react";
import { disable as autostartOff, enable as autostartOn, isEnabled as autostartEnabled } from "@tauri-apps/plugin-autostart";
import type { JarvisClient } from "../api";
import type { SecurityReport, Status } from "../types";
import { confirmAsk } from "../ui/ask";
import SecureScreen from "./SecureScreen";
import { PartsPanel, VoiceRuntime } from "./SetupPanel";
import ActMode from "./ActMode";
import VideoEngine from "./VideoEngine";
import AgentLoopSwitch from "./AgentLoopSwitch";
import Tabs, { useRememberedTab, type TabRequest } from "../ui/Tabs";
import About from "./About";
import Appearance from "./Appearance";
import Keys from "./Keys";
import LiveSetup from "./LiveSetup";
import VoiceLock from "./VoiceLock";
import { BRAND } from "../branding";

const SETTINGS_TABS = [
  { id: "general", label: "General" },
  { id: "brain", label: "Brain" },
  { id: "voice", label: "Voice" },
  { id: "startup", label: "Startup & safety" },
  { id: "about", label: "About" },
];

export const MODE_TEXT: Record<string, string> = {
  safe: "Look but don't touch: read-only tools only.",
  assistant: "Everyday help. Anything consequential asks you first.",
  advanced: "Adds shell commands and deeper PC control. Each risky action still asks.",
};

const ICON_PATHS = {
  shield: "m12 3 8 3v5c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6l8-3Zm-3 9 2 2 4-4",
  chip: "M6 6h12v12H6zM9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4M18 9h4m-4 6h4",
  cloud: "M7 18a5 5 0 0 1-1-9.9A6 6 0 0 1 17.5 7a5.5 5.5 0 0 1 .5 11H7Z",
  folder: "M3 7V5h6l2 2h10v12H3V7Z",
  check: "M4 12.5 9 17l11-11",
  pc: "M3 4h18v13H3zM12 17v3m-5 1h10",
  voice: "M3 10v4m4-8v12m5-16v20m5-16v12m4-8v4",
};

/** The headings of a long tab as a row of buttons: one press brings that card into view. It lists what is really on the page. */
function OnThisPage({ active }: { active: boolean }) {
  const row = useRef<HTMLElement>(null);
  const [names, setNames] = useState<string[]>([]);
  const headings = () => Array.from(row.current?.parentElement?.querySelectorAll<HTMLElement>(".card h2") ?? []);

  useEffect(() => {
    const page = row.current?.parentElement;
    if (!page) return;
    const read = () => setNames((before) => {
      const now = headings().map((heading) => heading.textContent?.trim() ?? "").filter(Boolean);
      return now.join("|") === before.join("|") ? before : now;
    });
    read();
    const watch = new MutationObserver(read);    // the cards load on their own, and some appear only when they apply
    watch.observe(page, { childList: true, subtree: true });
    return () => watch.disconnect();
  }, []);

  function go(name: string) {
    const heading = headings().find((item) => item.textContent?.trim() === name);
    const fold = heading?.closest("details");
    if (fold) fold.open = true;
    heading?.scrollIntoView?.({ block: "start" });
    heading?.setAttribute("tabindex", "-1");
    heading?.focus({ preventScroll: true });
  }

  return (
    <nav ref={row} className="settings-jump" aria-label="On this page" hidden={!active || names.length < 4}>
      <span className="muted small">On this page</span>
      {names.map((name) => <button key={name} type="button" className="small-button" onClick={() => go(name)}>{name}</button>)}
    </nav>
  );
}

function SectionTitle({ icon, children }: { icon: keyof typeof ICON_PATHS; children: string }) {
  return (
    <h2 className="settings-section-title">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d={ICON_PATHS[icon]} />
      </svg>
      {children}
    </h2>
  );
}

export default function Settings({ client, status, requestedTab }: { client: JarvisClient; status: Status | null; requestedTab?: TabRequest | null }) {
  const [report, setReport] = useState<SecurityReport | null>(null);
  const [message, setMessage] = useState("");
  const [atSignIn, setAtSignIn] = useState<boolean | null>(null);
  const [rememberedTab, selectTab] = useRememberedTab("settings", SETTINGS_TABS);
  const activeTab = rememberedTab ?? "general";
  useEffect(() => { // Help asked for a tab (a fixed registry id): same effect as clicking it
    if (requestedTab && SETTINGS_TABS.some((tab) => tab.id === requestedTab.tab)) selectTab(requestedTab.tab);
  }, [requestedTab]); // eslint-disable-line react-hooks/exhaustive-deps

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

  if (!report) {
    return (
      <div className="settings-page">
        <Loading className="settings-loading" />
        {message && <p className="settings-message">{message}</p>}
      </div>
    );
  }

  const options = [{ id: "local", label: "Local only" }, ...(report.cloud.options ?? [])];
  const brain = report.cloud.on ? report.cloud.current ?? "" : "local";

  return (
    <div className="settings-page">
      <header className="settings-header">
        <div>
          <h1>Settings</h1>
          <p>Changes apply at once, here and on your phone.</p>
        </div>
        {report.paused ? (
          <button className="primary" onClick={() => void run(() => client.control("resume"), "Resumed.")}>
            Resume {BRAND.assistant}
          </button>
        ) : (
          <button className="danger" onClick={async () => {
            if (await confirmAsk(`Pause ${BRAND.assistant} and stop everything it's doing?`, {
              title: `Pause ${BRAND.assistant}`, action: "Pause", danger: true,
            })) void run(() => client.control("pause"), "Paused.");
          }}>
            Pause {BRAND.assistant}
          </button>
        )}
      </header>

      {message && <p className="settings-message" role="status">{message}</p>}

      <Tabs tabs={SETTINGS_TABS} active={activeTab} onChange={selectTab} label="Settings sections">
        <div className="tab-content settings-sections" hidden={activeTab !== "general"}>
          <OnThisPage active={activeTab === "general"} />
          <div className="settings-column">
            <Appearance />
            <section className="card">
              <SectionTitle icon="shield">Permission mode</SectionTitle>
              <p className="settings-description">How much {BRAND.assistant} may do on this PC.</p>
              <div className="settings-options">
                {report.modes.map((mode) => (
                  <label key={mode} className={report.mode === mode ? "option on" : "option"}>
                    <input type="radio" name="mode" checked={report.mode === mode}
                      onChange={async () => {
                        const confirmed = mode !== "advanced" || await confirmAsk(
                          "Turn on advanced mode? It allows shell commands and deeper PC control; each risky action still asks you first.",
                          { title: "Advanced mode", action: "Turn on" },
                        );
                        if (confirmed) void run(() => client.setMode(mode, mode === "advanced"), `Mode: ${mode}.`);
                      }}
                    />
                    <span><strong>{mode}</strong><span className="muted small"> {MODE_TEXT[mode]}</span></span>
                  </label>
                ))}
              </div>
            </section>
            <ActMode client={client} />
            <AgentLoopSwitch client={client} />
            <section className="card">
              <SectionTitle icon="shield">Privacy</SectionTitle>
              <label className="option toggle settings-switch">
                <input type="checkbox" checked={report.local_only_mode === true}
                  onChange={async (event) => {
                    const on = event.target.checked;
                    const confirmed = on || await confirmAsk(
                      "Turn off strict local-only mode? Cloud brains and cloud voices may be used again.",
                      { title: "Strict local-only mode", action: "Turn off" },
                    );
                    if (confirmed) void run(() => client.setLocalOnly(on, !on), on ? "Strict local-only mode is on." : "Strict local-only mode is off.");
                  }}
                />
                <span><strong>Strict local-only mode</strong><span className="muted small"> Nothing you say, type or show is sent to a cloud AI or speech service: cloud brains, cloud voices and sending to Claude Code or Codex are all refused, and your phone follows. {BRAND.assistant} says &ldquo;Local-only mode is on: this stays on your PC.&rdquo; Web searches you ask for still use the internet. Turning it off needs this PC.</span></span>
              </label>
            </section>
            <VideoEngine client={client} />
            <SecureScreen client={client} />
          </div>
          <div className="settings-column">
            <Keys client={client} />
          </div>
        </div>

        <div className="tab-content settings-sections" hidden={activeTab !== "brain"}>
          <section className="card">
            <SectionTitle icon="chip">Brain</SectionTitle>
            <div className="settings-options">
              {options.map((option) => (
                <label key={option.id} className={brain === option.id ? "option on" : "option"}>
                  <input type="radio" name="brain" checked={brain === option.id}
                    onChange={() => void run(() => client.control("brain_set", { target: option.id }), `Brain: ${option.label}.`)}
                  />
                  <span>
                    <strong>{option.label}</strong>
                    {option.id === "local" && <span className="muted small"> Runs on this PC. Cloud is off unless you add a key.</span>}
                    {option.note && <span className="muted small"> {option.note}</span>}
                    {option.chat_only && <span className="muted small"> Chat only: no tools.</span>}
                  </span>
                </label>
              ))}
              {options.filter((option) => option.id === brain && option.models && option.models.length > 0).map((option) => (
                <div key={`${option.id}-model`} className="row">
                  <label className="muted small" htmlFor="cloud-model">{option.label} model</label>
                  <select id="cloud-model" className="field" value={option.model ?? ""}
                    onChange={(event) => void run(() => client.control("brain_set", { target: option.id, model: event.target.value }), `Model: ${event.target.value}.`)}>
                    {option.models!.map((model) => <option key={model} value={model}>{model}</option>)}
                  </select>
                  {option.any_model && (
                    <form onSubmit={(event) => {
                      event.preventDefault();
                      const input = event.currentTarget.elements.namedItem("other-model") as HTMLInputElement;
                      const model = input.value.trim();
                      if (model) void run(() => client.control("brain_set", { target: option.id, model }), `Model: ${model}.`);
                    }}>
                      <input className="field" name="other-model" aria-label="Another model id" placeholder="vendor/model:free" />
                      <button type="submit">Use</button>
                    </form>
                  )}
                </div>
              ))}
            </div>
          </section>

          {report.cloud.on && (
            <section className="card">
              <SectionTitle icon="cloud">What the cloud brain may see</SectionTitle>
              <div className="settings-options">
                <label className={report.cloud.scope === "safe" ? "option on" : "option"}>
                  <input type="radio" name="scope" checked={report.cloud.scope === "safe"}
                    onChange={() => void run(() => client.control("scope_set", { scope: "safe" }), "The cloud brain only gets non-personal requests.")}
                  />
                  <span>
                    <strong>Privacy guard</strong>
                    <span className="muted small"> Personal requests (files, screen, phone, memory) stay on the local brain.</span>
                  </span>
                </label>
                <label className={report.cloud.scope === "all" ? "option on" : "option"}>
                  <input type="radio" name="scope" checked={report.cloud.scope === "all"}
                    onChange={async () => {
                      if (await confirmAsk(
                        "Send every request to the cloud brain, including personal data (files, screen, messages, memory)? You can switch back any time.",
                        { title: "Cloud brain sees everything", action: "Allow", danger: true },
                      )) void run(() => client.control("scope_set", { scope: "all", confirmed: true }), "The cloud brain now handles every request.");
                    }}
                  />
                  <span>
                    <strong>Everything</strong>
                    <span className="muted small"> The cloud brain sees personal data too. Needs your consent.</span>
                  </span>
                </label>
              </div>
            </section>
          )}
        </div>

        <div className="tab-content settings-sections" hidden={activeTab !== "voice"}>
          <PartsPanel part="voice" />
          <VoiceRuntime />
          <VoiceLock client={client} />
          <div className="card"><LiveSetup client={client} /></div>
          <section className="card">
            <SectionTitle icon="voice">Voice</SectionTitle>
            <label className="option toggle settings-switch">
              <input type="checkbox" checked={report.wake_word}
                onChange={(event) => {
                  const on = event.target.checked;
                  void run(() => client.control("wake_set", { on }), on ? `Say “${BRAND.wakePhrase}” first.` : "Wake word off.");
                }}
              />
              <span><strong>Wake word<span className="settings-badge">Experimental</span></strong><span className="muted small"> Voice requests start with “{BRAND.wakePhrase}”.</span></span>
            </label>
          </section>
        </div>

        <div className="tab-content settings-sections" hidden={activeTab !== "startup"}>
          <div className="settings-column">
            <section className="card">
              <SectionTitle icon="folder">{`Folders ${BRAND.assistant}'s file tools may use`}</SectionTitle>
              <p className="settings-description">
                Downloads, Documents, Desktop, Pictures, Music, Videos and the workspace are always available. To add another: in
                File Explorer, right-click the folder, choose Copy as path, and paste it here.
              </p>
              {report.approved_roots.length > 0 && (
                <ul className="settings-folders">
                  {report.approved_roots.map((folder) => (
                    <li key={folder}>
                      <span>{folder}</span>
                      <button className="small-button" onClick={() => void run(() => client.approvedFolder("remove", folder), "Folder removed.")}>
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <form className="settings-folder-form" onSubmit={(event) => {
                event.preventDefault();
                const input = event.currentTarget.elements.namedItem("folder") as HTMLInputElement;
                const folder = input.value.trim().replace(/^"(.*)"$/, "$1");  // Windows' "Copy as path" adds quotes
                if (!folder) return;
                void run(() => client.approvedFolder("add", folder), "Folder added.").then(() => (input.value = ""));
              }}>
                <input name="folder" className="field" placeholder="D:\Projects" aria-label="Folder path" />
                <button type="submit">Add folder</button>
              </form>
            </section>

            <section className="card">
              <SectionTitle icon="pc">PC</SectionTitle>
              {atSignIn !== null && (
                <label className="option toggle settings-switch">
                  <input type="checkbox" checked={atSignIn}
                    onChange={async (event) => {
                      const on = event.target.checked;
                      try {
                        await (on ? autostartOn() : autostartOff());
                        setAtSignIn(await autostartEnabled());
                        setMessage(on ? `${BRAND.desktopApp} opens in the tray when you sign in.` : `${BRAND.desktopApp} won't open at sign-in.`);
                      } catch (error) {
                        setMessage(error instanceof Error ? error.message : String(error));
                      }
                    }}
                  />
                  <span>
                    <strong>Open at sign-in</strong>
                    <span className="muted small"> Starts in the tray, so the emergency hotkey Ctrl+Alt+Shift+J always works.</span>
                  </span>
                </label>
              )}
              <div className="settings-actions">
                <button onClick={() => void run(() => client.control("keep_awake_on"), "The PC stays awake for 4 hours.")}>Keep PC awake 4 h</button>
                <button onClick={() => void run(() => client.control("keep_awake_off"), "The PC may sleep again.")}>Let it sleep</button>
              </div>
            </section>
          </div>

          <section className="card">
            <SectionTitle icon="check">Standing approvals</SectionTitle>
            <p className="settings-description">
              Actions in these groups won't ask each time. Calls, messages, shell commands, deleting and power always ask.
            </p>
            <div className="settings-options">
              {report.grantable.map((grant) => {
                const on = report.grants.includes(grant);
                return (
                  <label key={grant} className={on ? "option on" : "option"}>
                    <input type="checkbox" checked={on}
                      onChange={async () => {
                        const next = on ? report.grants.filter((item) => item !== grant) : [...report.grants, grant];
                        if (on || await confirmAsk(`Stop asking for "${grant.replaceAll("_", " ")}" actions?`)) {
                          void run(() => client.setGrants(next), "Saved.");
                        }
                      }}
                    />
                    <span className="grant">{grant.replaceAll("_", " ")}</span>
                  </label>
                );
              })}
            </div>
          </section>
        </div>

        <div className="tab-content settings-sections" hidden={activeTab !== "about"}>
          <About client={client} />
        </div>
      </Tabs>
    </div>
  );
}
