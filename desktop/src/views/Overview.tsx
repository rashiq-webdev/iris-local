import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { Section } from "../nav";
import type { ConnectDevice, Status, Step } from "../types";
import { confirmAsk } from "../ui/ask";

const KEYS_NOTE_DISMISSED = "jarvis.keysNoteDismissed";

function stepText(step: Step): string {
  for (const key of ["text", "summary", "tool", "event"]) {
    if (typeof step[key] === "string" && step[key]) return step[key] as string;
  }
  return JSON.stringify(step).slice(0, 140);
}

/** Recent steps with repeats in a row merged ("live screen view ×6"), newest last. */
export function mergeSteps(texts: string[], limit = 10): { text: string; count: number }[] {
  const merged: { text: string; count: number }[] = [];
  for (const text of texts) {
    const last = merged[merged.length - 1];
    if (last && last.text === text) last.count += 1;
    else merged.push({ text, count: 1 });
  }
  return merged.slice(-limit);
}

function Meter({ label, value, detail }: { label: string; value: number | null; detail: string }) {
  const pct = value === null || Number.isNaN(value) ? null : Math.max(0, Math.min(100, value));
  return (
    <div className="meter">
      <div className="meter-head">
        <span>{label}</span>
        <strong>{pct === null ? "—" : `${Math.round(pct)}%`}</strong>
      </div>
      <div className="bar" role="meter" aria-valuenow={pct ?? 0} aria-valuemin={0} aria-valuemax={100}>
        <div className={pct !== null && pct > 85 ? "fill hot" : "fill"} style={{ width: `${pct ?? 0}%` }} />
      </div>
      <span className="muted small">{detail}</span>
    </div>
  );
}

/** One paired device at a glance: online and how, battery. Opens My devices. */
function DeviceChip({ device, onOpen }: { device: ConnectDevice; onOpen: () => void }) {
  const battery = device.status?.battery;
  return (
    <button className="device-chip" onClick={onOpen} title={`Open ${device.name} in My devices`}>
      <span className={device.online ? "dot on" : "dot"} aria-hidden="true" />
      <span className="device-name">{device.name}</span>
      <span className="muted small">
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

  if (!status) return <p className="muted">Waiting for Jarvis…</p>;
  const system = status.pc?.system;
  const gpu = system?.gpu?.[0];
  const disk = system?.disks?.find((item) => item.drive.toUpperCase().startsWith("C")) ?? system?.disks?.[0];
  const sessions = status.claude_code ?? [];

  return (
    <div className="overview">
      <header className="topbar">
        <div>
          <h1>{status.paused ? "Paused" : status.busy ? "Working" : "Ready"}</h1>
          <p className="muted">
            {status.busy && status.request ? status.request : status.last_reply ? `Last: ${status.last_reply.slice(0, 160)}` : "Nothing running."}
          </p>
        </div>
        <div className="badges">
          <span className="badge">{status.mode} mode</span>
          <span className="badge">{status.cloud?.on ? `Cloud: ${status.cloud.label ?? "on"}` : "Local brain"}</span>
          {status.locked && <span className="badge warn">PC locked</span>}
          <button
            className="danger"
            disabled={busy || status.paused}
            onClick={async () => {
              if (await confirmAsk("Emergency stop: stop everything Jarvis is doing and pause it?", { title: "Emergency stop", action: "Stop everything", danger: true })) void act(() => client.stop());
            }}
          >
            Stop
          </button>
        </div>
      </header>

      {status.pending && (
        <section className="card approval" aria-live="assertive">
          <h2>Jarvis is asking first</h2>
          <pre className="summary">{status.pending.summary}</pre>
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => void act(() => client.approve(status.pending!.id, true))}>
              Allow once
            </button>
            <button disabled={busy} onClick={() => void act(() => client.approve(status.pending!.id, false))}>
              Deny
            </button>
          </div>
        </section>
      )}
      {error && <p className="error">{error}</p>}

      {noStoredKeys && !keysNoteDismissed && (
        <section className="card" aria-label="Optional API keys">
          <p>Jarvis works fully on this PC, no account or key needed. Want a cloud brain? Add your own key in Settings.</p>
          <div className="row">
            {onOpen && <button onClick={() => open("settings")}>Open Settings</button>}
            <button onClick={dismissKeysNote}>Dismiss</button>
          </div>
        </section>
      )}

      <div className="grid two">
        <section className="card">
          <div className="row spread">
            <h2>Your devices</h2>
            <button className="small-button" onClick={() => open("devices")}>Manage</button>
          </div>
          {devices === null ? (
            <p className="muted small">Loading…</p>
          ) : devices.length === 0 ? (
            <p className="muted small">No phone or tablet paired yet. <button className="link-button" onClick={() => open("devices")}>Pair one</button></p>
          ) : (
            <div className="device-strip">
              {devices.map((device) => <DeviceChip key={device.id} device={device} onOpen={() => open("devices")} />)}
            </div>
          )}
        </section>
        <section className="card">
          <h2>Quick actions</h2>
          <div className="quick-actions">
            <button onClick={() => open("chat")}>Ask Jarvis</button>
            <button onClick={() => open("devices")}>Pair a device</button>
            <button onClick={() => open("devices")}>Privacy Mode</button>
            <button onClick={() => open("files")}>Send a file</button>
            <button onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }))}>
              Search <kbd>Ctrl K</kbd>
            </button>
          </div>
        </section>
      </div>

      <div className="grid">
        <section className="card">
          <h2>Activity</h2>
          {status.steps.length === 0 ? (
            <p className="muted">No steps yet.</p>
          ) : (
            <ol className="steps">
              {mergeSteps(status.steps.map(stepText)).map((item, index) => (
                <li key={index}>{item.text}{item.count > 1 && <span className="muted small"> ×{item.count}</span>}</li>
              ))}
            </ol>
          )}
        </section>

        <section className="card">
          <h2>This PC</h2>
          {!system ? (
            <p className="muted">Measuring…</p>
          ) : system.error ? (
            <p className="error">{system.error}</p>
          ) : (
            <div className="meters">
              <Meter label="CPU" value={system.cpu_percent ?? null} detail={system.uptime_hours ? `up ${Math.round(system.uptime_hours)} h` : ""} />
              <Meter
                label="Memory"
                value={system.ram_percent ?? null}
                detail={system.ram_used_gib ? `${system.ram_used_gib.toFixed(1)} of ${system.ram_total_gib?.toFixed(0)} GB` : ""}
              />
              {gpu && (
                <Meter
                  label={`GPU · ${gpu.temperature_c}°C`}
                  value={(Number(gpu.vram_used_mib) / Number(gpu.vram_total_mib)) * 100}
                  detail={`${Math.round(Number(gpu.vram_used_mib) / 1024)} of ${Math.round(Number(gpu.vram_total_mib) / 1024)} GB video memory`}
                />
              )}
              {disk && <Meter label={`Disk ${disk.drive}`} value={disk.used_percent} detail={`${disk.free_gib.toFixed(0)} GB free`} />}
            </div>
          )}
        </section>

        <section className="card">
          <h2>Claude Code</h2>
          {sessions.length === 0 ? (
            <p className="muted">No sessions open.</p>
          ) : (
            <ul className="sessions">
              {sessions.map((row) => (
                <li key={row.session_id}>
                  <strong>{row.name || row.folder?.split(/[\\/]/).pop() || row.session_id.slice(0, 8)}</strong>
                  <span className={`state ${row.state}`}>{row.state}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
