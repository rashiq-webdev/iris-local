import { useEffect, useRef, useState } from "react";
import type { InputShareEdge, InputShareStatus, JarvisClient, PrivacyStatus } from "../api";
import type { ConnectDevice, ConnectDevices, LanStatus, PairingStart, RemoteAccess } from "../types";
import { relative } from "../time";
import { confirmAsk, promptAsk } from "../ui/ask";
import Tabs, { useRememberedTab } from "../ui/Tabs";

const DEVICE_TABS = [
  { id: "devices", label: "Devices" },
  { id: "pair", label: "Pair" },
  { id: "privacy", label: "Privacy & network" },
];

function since(iso?: string) {
  return iso ? relative(Date.parse(iso) / 1000) : "not yet";
}

function PcAudioPanel({ client, microphone = false }: { client: JarvisClient; microphone?: boolean }) {
  const description = microphone ? "pc-mic-description" : "pc-audio-description";
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState("");
  const [readAttempt, setReadAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setEnabled(null);
    setNote("");
    (microphone ? client.pcMicSettings() : client.pcAudioSettings()).then(
      ({ enabled }) => { if (!cancelled) setEnabled(enabled); },
      (error) => { if (!cancelled) setNote(error instanceof Error ? error.message : String(error)); },
    );
    return () => { cancelled = true; };
  }, [client, microphone, readAttempt]);

  async function toggle(next: boolean) {
    setSaving(true);
    setNote("");
    try {
      const result = await (microphone ? client.setPcMic(next) : client.setPcAudio(next));
      setEnabled(result.enabled);
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="card">
      <label className="toggle">
        <input
          type="checkbox"
          role="switch"
          aria-describedby={description}
          checked={enabled === true}
          disabled={enabled === null || saving}
          onChange={(event) => void toggle(event.target.checked)}
        />
        {microphone ? "PC microphone on phones (preview)" : "PC sound on phones (preview)"}
      </label>
      <p id={description} className="muted small">
        {microphone
          ? "Lets phones with the microphone permission hear this PC's surroundings. A notice shows on this screen while anyone listens."
          : "Lets phones with the PC sound permission play this PC's audio"}
      </p>
      {note && <p className="error" role="alert">{note}</p>}
      {note && enabled === null && (
        <button type="button" onClick={() => setReadAttempt((attempt) => attempt + 1)}>Try again</button>
      )}
    </section>
  );
}

function DeviceCard({ device, labels, client, onChange, canStartSharing, onStartSharing }: {
  device: ConnectDevice; labels: Record<string, string>; client: JarvisClient; onChange: () => void;
  canStartSharing: boolean;
  onStartSharing: (device: ConnectDevice, edge: InputShareEdge) => void;
}) {
  const [name, setName] = useState(device.name);
  const [note, setNote] = useState("");
  const [edge, setEdge] = useState<InputShareEdge>("right");
  const status = device.status ?? {};

  async function save(change: Parameters<JarvisClient["updateDevice"]>[1], done = "Saved.") {
    try {
      await client.updateDevice(device.id, change);
      setNote(done);
      onChange();
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <section className="card device-card">
      <div className="row spread">
        <div>
          <h3 className="device-name">{device.name}</h3>
          <span className="muted small">
            {device.type}{status.model ? ` · ${status.model}` : ""}{status.os ? ` · ${status.os}` : ""} · seen {since(device.last_seen)}
          </span>
        </div>
        <div className="badges">
          {device.online
            ? <span className="badge ok-text">online{device.transport ? ` · ${device.transport === "lan" ? "local network" : device.transport}` : ""}</span>
            : <span className="badge muted">offline</span>}
          {typeof status.battery === "number" && (
            <span className="badge">{status.battery}%{status.charging ? " ⚡" : ""}</span>
          )}
          {device.trusted && <span className="badge ok-text">trusted</span>}
          {device.preferred && <span className="badge">preferred</span>}
        </div>
      </div>

      <form className="row" onSubmit={(event) => { event.preventDefault(); if (name.trim() && name !== device.name) void save({ name: name.trim() }, "Renamed."); }}>
        <input className="field" value={name} onChange={(event) => setName(event.target.value)} maxLength={60} aria-label="Device name" />
        <button type="submit" disabled={!name.trim() || name === device.name}>Rename</button>
      </form>

      <div className="row wrap">
        <label className="toggle"><input type="checkbox" checked={device.trusted} onChange={(event) => void save({ trusted: event.target.checked })} /> Trusted</label>
        <label className="toggle"><input type="checkbox" checked={device.preferred} onChange={(event) => void save({ preferred: event.target.checked })} /> Preferred device</label>
      </div>

      <p className="muted small">
        {device.identity?.state === "pinned" && <>Security key pinned: <span className="mono">{device.identity.fingerprint}</span></>}
        {(!device.identity || device.identity.state === "none") && "No security key yet: this device can't use the local-network connection. Update its app, or pair it again."}
      </p>
      {device.identity?.state === "offered" && (
        <div className="row wrap">
          <span className="small">
            This device offers a security key <span className="mono">{device.identity.fingerprint}</span>. Accept it only if the
            device shows the same code.
          </span>
          <button className="small-button" onClick={() => void save({ accept_key: true }, "Key accepted.")}>Accept</button>
          <button className="small-button" onClick={() => void save({ accept_key: false }, "Key declined.")}>Decline</button>
        </div>
      )}

      {device.grants.includes("continuity") && <SendPanel device={device} client={client} onNote={setNote} />}

      {device.grants.includes("input_share") && (
        <div>
          <h4 className="sub-label">Share keyboard and mouse</h4>
          <label>
            PC screen edge{" "}
            <select className="field" value={edge} onChange={(event) => setEdge(event.target.value as InputShareEdge)}>
              <option value="left">Left</option>
              <option value="right">Right</option>
              <option value="top">Top</option>
              <option value="bottom">Bottom</option>
            </select>
          </label>
          <button type="button" disabled={!canStartSharing} onClick={() => onStartSharing(device, edge)}>Start</button>
        </div>
      )}

      <h4 className="sub-label">What this device may do</h4>
      <div className="grant-grid">
        {Object.entries(labels).map(([capability, label]) => {
          const on = device.grants.includes(capability);
          return (
            <label key={capability} className={on ? "option on" : "option"}>
              <input
                type="checkbox"
                checked={on}
                onChange={async () => {
                  const next = on ? device.grants.filter((grant) => grant !== capability) : [...device.grants, capability];
                  if (on || await confirmAsk(`Allow ${device.name} to: ${label.toLowerCase()}?`, { title: "Allow this ability?", action: "Allow" })) void save({ grants: next });
                }}
              />
              <span>{label}</span>
            </label>
          );
        })}
      </div>

      <div className="row spread">
        <span className="muted small">{note}</span>
        <button
          className="danger small-button"
          onClick={async () => {
            if (!await confirmAsk(`Remove ${device.name}? It stops working with Jarvis at once and must pair again.`, { title: "Remove this device", action: "Remove", danger: true })) return;
            await client.revokeDevice(device.id).catch(() => undefined);
            onChange();
          }}
        >
          Remove device
        </button>
      </div>
    </section>
  );
}

/** Send to this device (Jarvis Connect C9): a link or text (a notification there), a file (a one-time download),
 *  ring it, its music. "Sent" means queued: ringing and music also need the switch on the phone. */
function SendPanel({ device, client, onNote }: { device: ConnectDevice; client: JarvisClient; onNote: (n: string) => void }) {
  const [value, setValue] = useState("");
  async function send(body: Record<string, unknown>, done: string) {
    try {
      await client.sendToDevice(device.id, body);
      onNote(done);
    } catch (error) {
      onNote(error instanceof Error ? error.message : String(error));
    }
  }
  const isLink = /^https?:\/\/\S+$/i.test(value.trim());
  return (
    <div className="send-panel">
      <h4 className="sub-label">Send to {device.name}</h4>
      <div className="row">
        <input className="field" value={value} onChange={(e) => setValue(e.target.value)}
          placeholder="A link, some text, or a file path on this PC" aria-label={`Send to ${device.name}`} />
        <button disabled={!value.trim()} onClick={() => {
          const v = value.trim();
          const body = isLink ? { kind: "link", url: v } : /^[a-zA-Z]:\\/.test(v) ? { kind: "file", path: v } : { kind: "text", text: v };
          void send(body, `Sent to ${device.name}.`).then(() => setValue(""));
        }}>Send</button>
      </div>
      <div className="row wrap">
        <button className="small-button" onClick={() => void send({ kind: "ring" }, `Asked ${device.name} to ring (if its switch allows).`)}>Ring</button>
        {device.grants.includes("calls") && (
          <button className="small-button" onClick={async () => {
            const number = await promptAsk(`Call which number from ${device.name}? (digits only)`, { title: "Call from the phone", action: "Next", placeholder: "+91 98765 43210" });
            if (!number || !await confirmAsk(`Call ${number} from ${device.name}? The call happens on the phone.`, { title: "Place the call?", action: "Call" })) return;
            try {
              await client.callCommand(device.id, { kind: "dial", number, confirmed: true });
              onNote(`Asked ${device.name} to call (it reports back in Notifications › Calls).`);
            } catch (error) {
              onNote(error instanceof Error ? error.message : String(error));
            }
          }}>Call…</button>
        )}
        <button className="small-button" onClick={() => void send({ kind: "ring_stop" }, "Stop sent.")}>Stop ringing</button>
        <button className="small-button" onClick={() => void send({ kind: "media", action: "previous" }, "Sent.")}>⏮</button>
        <button className="small-button" onClick={() => void send({ kind: "media", action: "play_pause" }, "Sent.")}>⏯</button>
        <button className="small-button" onClick={() => void send({ kind: "media", action: "next" }, "Sent.")}>⏭</button>
      </div>
    </div>
  );
}

/** Pair a new device: a one-time 6-digit code and QR code, valid for a few minutes (Jarvis Connect C2). */
function PairPanel({ client, onPaired, count }: { client: JarvisClient; onPaired: () => void; count: number }) {
  const [pairing, setPairing] = useState<PairingStart | null>(null);
  const [left, setLeft] = useState(0);
  const [note, setNote] = useState("");
  const [startCount, setStartCount] = useState(count);

  useEffect(() => {
    if (!pairing) return;
    const timer = window.setInterval(() => {
      setLeft((value) => Math.max(0, value - 1));
      onPaired(); // refresh the list: a new device shows up there once the phone redeems the code
    }, 1000 * 3);
    return () => window.clearInterval(timer);
  }, [pairing]);

  useEffect(() => {
    if (pairing && count > startCount) {
      setPairing(null);
      setNote("Paired. Choose what the new device may do in the Devices tab.");
    }
  }, [count]);

  useEffect(() => {
    if (pairing && left <= 0) {
      setPairing(null);
      setNote("The pairing code expired.");
    }
  }, [left]);

  async function start() {
    try {
      const started = await client.startPairing();
      setStartCount(count);
      setPairing(started);
      setLeft(Math.floor(started.expires_in / 3));
      setNote("");
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  async function cancel() {
    await client.cancelPairing().catch(() => undefined);
    setPairing(null);
    setNote("Pairing cancelled.");
  }

  return (
    <section className="card">
      <div className="row spread">
        <h2>Pair a device</h2>
        {pairing ? <button onClick={() => void cancel()}>Cancel</button> : <button onClick={() => void start()}>Pair a new device</button>}
      </div>
      {pairing ? (
        <div className="pair-panel">
          {pairing.qr_svg && (
            <img className="pair-qr" alt="Pairing QR code" src={`data:image/svg+xml;utf8,${encodeURIComponent(pairing.qr_svg)}`} />
          )}
          <div>
            <p>Scan the QR code with the phone's camera, or open the Jarvis app and enter this code:</p>
            <p className="pair-code mono" aria-label="Pairing code">{pairing.code.slice(0, 3)} {pairing.code.slice(3)}</p>
            <p className="muted small">Works once, for about {Math.max(1, Math.ceil((left * 3) / 60))} more minute(s). Only pair devices you own.</p>
          </div>
        </div>
      ) : (
        <p className="muted small">{note || "Gives a new phone or tablet its own key. It starts with the usual phone abilities; you choose the rest."}</p>
      )}
    </section>
  );
}

/** This PC's address for the phone's setup, from the user's own Tailscale; or the steps still to do. Read-only:
 *  publishing Jarvis to the tailnet stays an explicit step the user runs. */
export function PhoneAccessPanel({ client }: { client: JarvisClient }) {
  const [access, setAccess] = useState<RemoteAccess | null>(null);
  const [note, setNote] = useState("");

  async function refresh() {
    setNote("");
    try {
      setAccess(await client.remoteAccess());
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => { void refresh(); }, []);

  async function copy() {
    if (!access?.address) return;
    try {
      await navigator.clipboard.writeText(access.address);
      setNote("Copied.");
    } catch {
      setNote("Couldn't copy: select the address instead.");
    }
  }

  return (
    <section className="card">
      <div className="row spread">
        <h2>Phone access</h2>
        <button onClick={() => void refresh()}>Check again</button>
      </div>
      {!access && !note && <p className="muted">Checking…</p>}
      {access && (
        access.address ? (
          <>
            <p>Enter this address in the Jarvis app's setup on your phone:</p>
            <div className="row">
              <code className="mono" aria-label="This PC's address">{access.address}</code>
              <button onClick={() => void copy()}>Copy</button>
            </div>
            <p className="muted small">Reachable only from devices signed in to your own Tailscale, never from the internet.</p>
          </>
        ) : (
          <p className="muted">
            {access.installed ? "Your phone can't reach Jarvis yet." : "Tailscale isn't installed on this PC."} Your
            phone reaches Jarvis through your own Tailscale network. Jarvis works on this PC without it.
          </p>
        )
      )}
      {access && access.next.length > 0 && (
        <ol className="small">{access.next.map((step) => <li key={step}>{step}</li>)}</ol>
      )}
      {access?.error && <p className="error">Tailscale: {access.error}</p>}
      <p className="muted small" aria-live="polite">{note}</p>
    </section>
  );
}

/**
 * Privacy Mode from Jarvis Desktop (Connect C4): the same switch as on the phone. On: every physical screen goes dark and
 * only the virtual monitor stays, for working on this PC from a paired device. Off: the screens come back and Windows
 * locks, so nobody walks up to an unlocked PC. Win+P or signing in at the PC always brings the screens back.
 */
function PrivacyPanel({ client }: { client: JarvisClient }) {
  const [privacy, setPrivacy] = useState<PrivacyStatus | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function refresh() {
    try {
      setPrivacy(await client.privacyStatus());
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, []);

  async function change(on: boolean) {
    if (on && !await confirmAsk(
      "Turn on Privacy Mode? Every screen of this PC goes dark (including this window); only the virtual monitor stays, " +
      "for a paired phone or tablet to work on. Turning it off locks Windows. Win+P or signing in at the PC brings " +
      "the screens back at any time.", { title: "Privacy Mode", action: "Turn on" })) return;
    setBusy(true);
    setNote("");
    try {
      setPrivacy(await client.setPrivacy(on));
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <div className="row spread">
        <h2>Privacy Mode</h2>
        {privacy?.supported && (
          <button className={privacy.on ? "" : "primary"} disabled={busy} onClick={() => void change(!privacy.on)}>
            {privacy.on ? "Turn off (locks Windows)" : "Turn on"}
          </button>
        )}
      </div>
      <p className="muted small">
        Hides this PC's screens while you work on it from a paired device. It needs the signed Virtual Display Driver.
      </p>
      {privacy && !privacy.supported && <p className="small">Not available here: {privacy.why}</p>}
      {privacy?.on && <p className="small"><strong>On</strong> since {since(privacy.since)}{privacy.device ? ` (from ${privacy.device})` : ""}.</p>}
      {privacy?.on && privacy.audio_muted && (
        <p className="small">The PC's speakers are muted until Privacy Mode ends.</p>
      )}
      {privacy?.pending_restore && (
        <p className="error small" role="alert">Jarvis couldn't restore the speakers last time; it will try again.</p>
      )}
      {privacy && !privacy.on && privacy.ended && (
        <p className="muted small">Last ended {since(privacy.ended)}{privacy.end_reason ? `: ${privacy.end_reason}` : ""}.</p>
      )}
      {note && <p className="error">{note}</p>}
    </section>
  );
}

/** The local-network connection: off by default; only devices with a pinned key can use it (Connect C2). */
function LanPanel({ client }: { client: JarvisClient }) {
  const [lan, setLan] = useState<LanStatus | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    client.lanStatus().then(setLan).catch((error) => setNote(error instanceof Error ? error.message : String(error)));
  }, []);

  async function toggle(enabled: boolean) {
    if (enabled && !await confirmAsk(
      "Turn on the local network connection? Paired devices with a security key can then reach Jarvis directly on this Wi-Fi " +
      "(encrypted, every request signed). Windows may ask to allow Python on private networks.", { title: "Local network connection", action: "Turn on" })) return;
    setBusy(true);
    try {
      setLan(await client.setLan(enabled));
      setNote("");
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <div className="row spread">
        <h2>Local network connection</h2>
        <label className="toggle">
          <input type="checkbox" disabled={!lan || busy} checked={!!lan?.enabled} onChange={(event) => void toggle(event.target.checked)} />
          {lan?.enabled ? (lan.running ? " On" : " On, not running") : " Off"}
        </label>
      </div>
      <p className="muted small">
        Faster at home, and works without Tailscale on the same Wi-Fi. Off by default. Only paired devices with a pinned security key
        can use it, and only from this home network.
      </p>
      {lan?.running && (
        <p className="small">
          Port {lan.port}{lan.addresses.length ? ` on ${lan.addresses.join(", ")}` : ""}
          {lan.discovery ? " · discoverable" : " · not discoverable"}
          <br />
          <span className="muted">Certificate </span><span className="mono">{lan.fingerprint.slice(0, 23).replace(/(..)(?=.)/g, "$1:")}…</span>
        </p>
      )}
      {(lan?.error || note) && <p className="error">{lan?.error || note}</p>}
    </section>
  );
}

export default function Devices({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<ConnectDevices | null>(null);
  const [note, setNote] = useState("");
  const [initialTab, setInitialTab] = useState<string>();
  const [rememberedTab, selectTab] = useRememberedTab("devices", DEVICE_TABS);
  const activeTab = rememberedTab ?? initialTab ?? "devices";

  const [sharing, setSharing] = useState<InputShareStatus | null>(null);
  const [operation, setOperation] = useState<"starting" | "stopping" | null>(null);
  const [sharingError, setSharingError] = useState("");
  const [sharingReadError, setSharingReadError] = useState("");
  const actions = useRef<{ start: Promise<InputShareStatus> | null; stopping: boolean }>({ start: null, stopping: false });
  const phase = sharing?.phase;
  const active = phase !== undefined && phase !== "idle";
  const showSharing = active || operation !== null || !!data?.devices.some((device) => device.grants.includes("input_share"));
  const canStartSharing = phase === "idle" && operation === null && !sharingReadError;
  const shareTarget = data?.devices.find((device) => device.id === sharing?.device)?.name;

  async function refresh() {
    try {
      const result = await client.connectDevices();
      setInitialTab((previous) => previous ?? (result.devices.length === 0 ? "pair" : "devices"));
      setData(result);
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  useEffect(() => {
    if (!showSharing || operation) return;
    let cancelled = false;
    let timer: number | undefined;

    async function readSharing() {
      let poll = true;
      try {
        const next = await client.inputShareStatus();
        if (cancelled) return;
        setSharing(next);
        setSharingReadError("");
        poll = next.phase !== "idle";
      } catch (error) {
        if (!cancelled) setSharingReadError(error instanceof Error ? error.message : String(error));
      }
      if (!cancelled && poll) timer = window.setTimeout(() => void readSharing(), 2000);
    }

    void readSharing();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [client, showSharing, operation]);

  async function startSharing(device: ConnectDevice, edge: InputShareEdge) {
    if (!canStartSharing || actions.current.start || actions.current.stopping || !device.grants.includes("input_share")) return;
    setOperation("starting");
    setSharingError("");
    const pending = client.startInputShare(device.id, edge);
    actions.current.start = pending;
    try {
      const next = await pending;
      if (!actions.current.stopping) setSharing(next);
    } catch (error) {
      if (!actions.current.stopping) setSharingError(error instanceof Error ? error.message : String(error));
    } finally {
      actions.current.start = null;
      if (!actions.current.stopping) setOperation(null);
    }
  }

  async function stopSharing() {
    if (actions.current.stopping) return;
    actions.current.stopping = true;
    const pendingStart = actions.current.start;
    setOperation("stopping");
    setSharingError("");
    try {
      // Stop immediately, and stop again if the pending Start could have reached the server afterward.
      if (pendingStart) await Promise.allSettled([client.stopInputShare(), pendingStart]);
      setSharing(await client.stopInputShare());
    } catch (error) {
      setSharingError(error instanceof Error ? error.message : String(error));
    } finally {
      actions.current.stopping = false;
      setOperation(null);
    }
  }

  return (
    <div className="page">
      <header className="topbar">
        <div>
          <h1>My devices</h1>
          <p className="muted">
            Phones and tablets paired with Jarvis. Each one can do only what you allow here; new abilities start off.
            {data && ` Up to ${data.max} devices.`}
          </p>
        </div>
        <button onClick={() => void refresh()}>Refresh</button>
      </header>
      {note && <p className="error">{note}</p>}
      {showSharing && (
        <section className="card" aria-label="Keyboard and mouse sharing">
          <div className="row spread">
            <p role="status">
              {operation === "starting" ? "Starting keyboard and mouse sharing…"
                : operation === "stopping" ? "Stopping keyboard and mouse sharing…"
                : active ? `Keyboard and mouse sharing is active${shareTarget ? ` with ${shareTarget}` : ""} (${phase === "forwarding" ? "sending input" : phase.replace(/_/g, " ")}).`
                : phase === "idle" ? "Keyboard and mouse sharing is off."
                : "Checking keyboard and mouse sharing…"}
            </p>
            <button type="button" onClick={() => void stopSharing()}>Stop</button>
          </div>
          <p className="small">Press Ctrl+Alt+Shift+Esc on the PC to take keyboard and mouse back.</p>
          {sharingError && <p className="error" role="alert">{sharingError}</p>}
          {sharingReadError && <p className="error" role="alert">Couldn’t check sharing. {sharingReadError}</p>}
        </section>
      )}
      <Tabs tabs={DEVICE_TABS} active={activeTab} onChange={selectTab} label="Device sections">
        <div className="tab-content" hidden={activeTab !== "devices"}>
          <PcAudioPanel client={client} />
          <PcAudioPanel client={client} microphone />
          {data === null ? <p className="muted">Loading…</p> : data.devices.length === 0 ? (
            <p className="muted">No devices paired yet. Use Pair a new device in the Pair tab.</p>
          ) : (
            <div className="device-list">
              {data.devices.map((device) => (
                <DeviceCard key={device.id} device={device} labels={data.capabilities} client={client}
                  onChange={() => void refresh()} canStartSharing={canStartSharing}
                  onStartSharing={startSharing} />
              ))}
            </div>
          )}
        </div>
        <div className="tab-content" hidden={activeTab !== "pair"}>
          <PhoneAccessPanel client={client} />
          <PairPanel client={client} onPaired={() => void refresh()} count={data?.devices.length ?? 0} />
        </div>
        <div className="tab-content" hidden={activeTab !== "privacy"}>
          <PrivacyPanel client={client} />
          <LanPanel client={client} />
        </div>
      </Tabs>
    </div>
  );
}
