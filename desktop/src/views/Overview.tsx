import "./Overview.css";
import Loading from "../ui/Loading";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import { Icon, openSearch, type Section } from "../nav";
import type { ConnectDevice, Status, Step } from "../types";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

const KEYS_NOTE_DISMISSED = "jarvis.keysNoteDismissed";
const SHOWN_SESSIONS = 3;  // more would stretch the whole row of cards; the rest is one press away

function stepText(step: Step): string {
  for (const key of ["text", "summary", "tool", "event"]) {
    if (typeof step[key] === "string" && step[key]) return step[key] as string;
  }
  return JSON.stringify(step).slice(0, 140);
}

/** Consecutive repeats share one row. The newest step is last. */
export function mergeSteps(texts: string[], limit = 10): { text: string; count: number }[] {
  const merged: { text: string; count: number }[] = [];
  for (const text of texts) {
    const last = merged[merged.length - 1];
    if (last && last.text === text) last.count += 1;
    else merged.push({ text, count: 1 });
  }
  return merged.slice(-limit);
}

function reading(value: unknown): number | null {
  if (typeof value !== "number" && !(typeof value === "string" && value.trim())) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function Meter({ label, value, detail }: { label: string; value: number | null; detail: string }) {
  const number = reading(value);
  const pct = number === null ? null : Math.max(0, Math.min(100, number));
  return (
    <div className="ov-meter">
      <div className="ov-reading">
        <span>{label}</span>
        <strong>{pct === null ? "—" : `${Math.round(pct)}%`}</strong>
      </div>
      <div className="ov-track" role="meter" aria-label={label} aria-valuenow={pct ?? 0}
           aria-valuetext={pct === null ? "Unavailable" : `${Math.round(pct)}%`} aria-valuemin={0} aria-valuemax={100}>
        {pct !== null && (
          <div className={pct > 85 ? "ov-fill ov-hot" : "ov-fill"} style={{ width: `${pct}%` }} />
        )}
      </div>
      {detail && <div className="ov-meter-detail">{detail}</div>}
    </div>
  );
}

function DeviceChip({ device, onOpen }: { device: ConnectDevice; onOpen: () => void }) {
  const battery = device.status?.battery;
  return (
    <button className="ov-device" onClick={onOpen} title={`Open ${device.name} in My devices`}>
      <span className={device.online ? "ov-dot ov-online" : "ov-dot"} aria-hidden="true" />
      <span className="ov-device-name">{device.name}</span>
      <span className="ov-device-detail">
        {device.online ? `online${device.transport ? ` · ${device.transport}` : ""}` : "offline"}
        {battery != null ? ` · ${battery}%${device.status?.charging ? " charging" : ""}` : ""}
      </span>
    </button>
  );
}

export default function Overview({ client, status, onOpen }: {
  client: JarvisClient; status: Status | null; onOpen?: (section: Section) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [devices, setDevices] = useState<ConnectDevice[] | null>(null);
  const [keysNoteDismissed, setKeysNoteDismissed] = useState(() => {
    try {
      return window.localStorage.getItem(KEYS_NOTE_DISMISSED) === "true";
    } catch {
      return false;
    }
  });
  const [noStoredKeys, setNoStoredKeys] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = () => client.connectDevices().then((found) => alive && setDevices(found.devices)).catch(() => undefined);
    void load();
    const timer = window.setInterval(load, 20000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [client]);

  useEffect(() => {
    setNoStoredKeys(false);
    if (keysNoteDismissed) return;

    let alive = true;
    async function loadKeys() {
      try {
        const result = await client.keys();
        if (alive) setNoStoredKeys(!result.keys.some((key) => key.stored));
      } catch {
        if (alive) setNoStoredKeys(false);
      }
    }
    void loadKeys();
    return () => { alive = false; };
  }, [client, keysNoteDismissed]);

  function dismissKeysNote() {
    setKeysNoteDismissed(true);
    try {
      window.localStorage.setItem(KEYS_NOTE_DISMISSED, "true");
    } catch {
      // The note is still dismissed for this visit.
    }
  }

  const open = (section: Section) => onOpen?.(section);

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  if (!status) return <p className="ov-wait">Waiting for {BRAND.assistant}…</p>;

  const system = status.pc?.system;
  const gpu = system?.gpu?.[0];
  const disk = system?.disks?.find((item) => item.drive.toUpperCase().startsWith("C")) ?? system?.disks?.[0];
  const sessions = status.claude_code ?? [];
  const state = status.paused ? "Paused" : status.busy ? "Working" : "Ready";
  const pending = status.pending;
  const gpuUsed = reading(gpu?.vram_used_mib);
  const gpuTotal = reading(gpu?.vram_total_mib);
  const temperature = reading(gpu?.temperature_c);
  const gpuPct = gpuUsed !== null && gpuTotal !== null && gpuTotal > 0 ? gpuUsed / gpuTotal * 100 : null;

  return (
    <div className="ov-page">
      <div className="ov-heading">
        <h1>Welcome back</h1>
        <div className="ov-chips">
          <span className={`ov-chip ov-${state.toLowerCase()}`}>
            <span className="ov-dot" aria-hidden="true" />{state}
          </span>
          <span className="ov-chip">{status.cloud?.on ? `Cloud: ${status.cloud.label ?? "on"}` : "Runs on this PC"}</span>
          <span className="ov-chip">{status.mode} mode</span>
          {status.locked && <span className="ov-chip ov-paused">PC locked</span>}
        </div>
        <button className="ov-stop" data-tour="overview-stop" aria-label="Stop" title="Emergency stop" disabled={busy || status.paused}
                onClick={async () => {
                  if (await confirmAsk(`Emergency stop: stop everything ${BRAND.assistant} is doing and pause it?`, {
                    title: "Emergency stop", action: "Stop everything", danger: true,
                  })) void act(() => client.stop());
                }}>
          <Icon path="M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0zM9 9h6v6H9z" />
          Emergency stop
        </button>
        <p className="ov-context">
          {status.busy && status.request ? status.request : status.last_reply ? `Last: ${status.last_reply.slice(0, 160)}` : status.paused ? "Nothing is running." : `${BRAND.assistant} is ready when you are.`}
        </p>
      </div>

      {pending && (
        <section className="ov-approval" aria-live="assertive">
          <span className="ov-shield">
            <Icon path="m12 3 8 3v5c0 5-3 8-8 10-5-2-8-5-8-10V6zm-4 8 3 3 5-6" />
          </span>
          <div className="ov-proposal">
            <h2>{BRAND.assistant} is asking first</h2>
            <p className="ov-approval-hint">Nothing happens until you choose.</p>
            <pre>{pending.summary}</pre>
          </div>
          <div className="ov-decisions">
            <button disabled={busy} onClick={() => void act(() => client.approve(pending.id, false))}>Deny</button>
            <button className="primary" disabled={busy} onClick={() => void act(() => client.approve(pending.id, true))}>
              Allow once
            </button>
          </div>
        </section>
      )}
      <section className="ov-prompt" data-tour="overview-quick" aria-label="Quick actions">
        <h2 className="ov-section-title">Quick actions</h2>
        <div className="ov-actions">
          <button className="ov-action" data-tour="overview-ask" onClick={() => open("chat")} aria-label={`Ask ${BRAND.assistant}`}>
            <span className="ov-action-top">
              <span className="ov-action-icon"><Icon path="M4 5h16v11H9l-5 4z" /></span>
              <kbd>Ctrl+Alt+J</kbd>
            </span>
            <strong>Ask {BRAND.assistant}</strong>
            <span className="ov-action-text">Start a new conversation or press Ctrl+Alt+J for Quick ask.</span>
          </button>
          <button className="ov-action" onClick={() => open("chat")}>
            <span className="ov-action-top">
              <span className="ov-action-icon"><Icon path="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" /></span>
              <span className="ov-badge ov-badge-exp">Experimental</span>
            </span>
            <strong>Voice</strong>
            <span className="ov-action-text">Talk to {BRAND.assistant} with this microphone.</span>
          </button>
          <button className="ov-action" onClick={() => open("devices")}>
            <span className="ov-action-top">
              <span className="ov-action-icon"><Icon path="M8 3h8v18H8zm3 15h2" /></span>
              <span className="ov-action-tag">Private link</span>
            </span>
            <strong>Connect phone</strong>
            <span className="ov-action-text">Pair an Android phone with a QR code and a comparison code.</span>
          </button>
        </div>
        <div className="ov-shortcuts">
          <button onClick={() => open("devices")}>Privacy Mode</button>
          <button onClick={() => open("files")}>Send a file</button>
          <button onClick={openSearch} aria-label="Search Ctrl K">Search <kbd>Ctrl+K</kbd></button>
        </div>
      </section>

      {error && <p className="ov-error" role="alert">{error}</p>}

      <div className="ov-grid" data-cards={sessions.length > 0 ? 4 : 3}>
        <section className="ov-card">
          <div className="ov-card-head">
            <h2><Icon path="M12 16H3V5h15v3M8 16v3m-4 0h8m3-8h6v10h-6z" />Your devices</h2>
            <button className="ov-link" onClick={() => open("devices")}>Manage</button>
          </div>
          <div className="ov-body">
            {devices === null ? (
              <Loading lines={2} />
            ) : devices.length === 0 ? (
              <p className="ov-empty">No phone or tablet paired yet. <button className="ov-link" onClick={() => open("devices")}>Pair one</button></p>
            ) : (
              <div className="ov-devices">
                {devices.map((device) => <DeviceChip key={device.id} device={device} onOpen={() => open("devices")} />)}
              </div>
            )}
          </div>
        </section>

        {/* Coding sessions matter only to people who use them: no empty card for everyone else. */}
        {sessions.length > 0 && <section className="ov-card">
          <div className="ov-card-head">
            <h2><Icon path="M4 7h16v13H4zm8-4v4m-5 6h1m8 0h1m-8 4h6" />Claude Code</h2>
            {sessions.length > 0 && <span className="ov-count">{sessions.length} open</span>}
          </div>
          <div className="ov-body">
            <ul className="ov-sessions">
                {sessions.slice(0, SHOWN_SESSIONS).map((row) => (
                  <li key={row.session_id}>
                    <strong>{row.name || row.folder?.split(/[\\/]/).pop() || row.session_id.slice(0, 8)}</strong>
                    <span className="ov-state" data-state={row.state}>{row.state}</span>
                  </li>
                ))}
            </ul>
            {sessions.length > SHOWN_SESSIONS && (
              <button className="ov-link ov-more" onClick={() => open("developer")}>Show all {sessions.length}</button>
            )}
          </div>
        </section>}

        <section className="ov-card">
          <div className="ov-card-head">
            <h2><Icon path="M3 10a9 9 0 1 1 1 7M3 4v6h6m3-3v5l4 3" />Activity</h2>
          </div>
          <div className="ov-body">
            {status.steps.length === 0 ? (
              <p className="ov-empty">Nothing yet. What {BRAND.assistant} does for you shows up here.</p>
            ) : (
              <ol className="ov-feed" role="list">
                {mergeSteps(status.steps.map(stepText)).map((item, index) => (
                  <li key={index}>
                    <Icon path="M4 7h10M4 12h16M4 17h12" />
                    <span>{item.text}{item.count > 1 && <span className="ov-repeat"> ×{item.count}</span>}</span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </section>

        <section className="ov-card">
          <div className="ov-card-head">
            <h2><Icon path="M3 4h18v13H3zm5 9 3-5 2 4 3-3m-4 8v3m-4 0h8" />This PC</h2>
          </div>
          <div className="ov-body">
            {!system ? (
              <Loading label="Measuring…" />
            ) : system.error ? (
              <p className="ov-error">{system.error}</p>
            ) : (
              <div className="ov-meters">
                <Meter label="CPU" value={system.cpu_percent ?? null}
                       detail={system.uptime_hours != null ? `up ${Math.round(system.uptime_hours)} h` : ""} />
                <Meter label="Memory" value={system.ram_percent ?? null}
                       detail={system.ram_used_gib != null && system.ram_total_gib != null
                         ? `${system.ram_used_gib.toFixed(1)} of ${system.ram_total_gib.toFixed(0)} GB` : ""} />
                {gpu && (
                  <Meter label={temperature === null ? "GPU" : `GPU · ${temperature}°C`} value={gpuPct}
                         detail={gpuUsed !== null && gpuTotal !== null
                           ? `${Math.round(gpuUsed / 1024)} of ${Math.round(gpuTotal / 1024)} GB video memory` : ""} />
                )}
                {disk && <Meter label={`Disk ${disk.drive}`} value={disk.used_percent} detail={`${disk.free_gib.toFixed(0)} GB free`} />}
              </div>
            )}
          </div>
        </section>
      </div>

      {noStoredKeys && !keysNoteDismissed && (
        <section className="ov-keys" aria-label="Optional API keys">
          <p>{BRAND.assistant} works fully on this PC, no account or key needed. Want a cloud brain? Add your own key in Settings.</p>
          <div className="ov-decisions">
            {onOpen && <button onClick={() => open("settings")}>Open Settings</button>}
            <button onClick={dismissKeysNote}>Dismiss</button>
          </div>
        </section>
      )}
    </div>
  );
}
