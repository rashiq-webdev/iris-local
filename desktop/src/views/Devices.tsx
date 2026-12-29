import "./Devices.css";
import Loading from "../ui/Loading";
import RefreshButton from "../ui/RefreshButton";
import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { InputShareEdge, InputShareStatus, IrisClient, PrivacyStatus } from "../api";
import type { ConnectDevice, ConnectDevices, LanStatus, PairingStart, PhoneAccessJob, RemoteAccess } from "../types";
import { relative } from "../time";
import { confirmAsk, promptAsk } from "../ui/ask";
import Tabs, { useRememberedTab, type TabRequest } from "../ui/Tabs";
import { BRAND } from "../branding";
import PinSignIn from "./PinSignIn";
import OtherPcs from "./OtherPcs";
import { OtherWaysPanel, PhoneAddressesPanel } from "./ConnectAlt";

const DEVICE_TABS = [
  { id: "devices", label: "Devices" },
  { id: "pair", label: "Pair" },
  { id: "pcs", label: "Other PCs" },
  { id: "privacy", label: "Privacy & network" },
];

const ICON_PATHS = {
  phone: "M8 2.5h8a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2ZM11 18.5h2",
  tablet: "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM11 18h2",
  pc: "M3 4h18v13H3zM12 17v4m-4 0h8",
  devices: "M14 16H3V4h16v3M8 16v4m-4 0h8M16 10h5v11h-5z",
  plus: "M12 5v14M5 12h14",
  refresh: "M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
  privacy: "m3 3 18 18M9.7 5.4A12 12 0 0 1 12 5c5 0 8.5 4.5 10 7a18 18 0 0 1-3 3.8M6.4 6.4A19 19 0 0 0 2 12c1.5 2.5 5 7 10 7 1.8 0 3.3-.5 4.7-1.3M10 10a3 3 0 0 0 4 4",
  keyboard: "M2 6h20v12H2zM5 10h1m3 0h1m3 0h1m3 0h1M7 14h10",
  folder: "M3 6a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v10H3z",
  sound: "M3 9h4l5-4v14l-5-4H3zM16 9a5 5 0 0 1 0 6m3-9a9 9 0 0 1 0 12",
  key: "M14 4a5 5 0 1 1-2 9l-7 7H2v-3l7-7a5 5 0 0 1 5-6Zm2 3h.01",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  previous: "M5 5v14M19 5 8 12l11 7z",
  playPause: "m3 5 9 7-9 7zM16 5v14m5-14v14",
  next: "M19 5v14M5 5l11 7-11 7z",
  charge: "m13 2-9 12h7l-1 8 10-13h-8z",
};

type IconName = keyof typeof ICON_PATHS;

function Icon({ name }: { name: IconName }) {
  return (
    <svg className="dev-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={ICON_PATHS[name]} />
    </svg>
  );
}

function deviceIcon(type: string): IconName {
  if (type === "phone" || type === "tablet" || type === "pc") return type;
  return "devices";
}

function since(iso?: string) {
  return iso ? relative(Date.parse(iso) / 1000) : "not yet";
}

function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function DeviceSummary({ device, selected, onSelect }: {
  device: ConnectDevice; selected: boolean; onSelect: () => void;
}) {
  const status = device.status ?? {};
  const transport = device.transport === "lan" ? "local network" : device.transport;

  return (
    <button type="button" className="dev-summary" aria-pressed={selected}
      aria-label={device.name} onClick={onSelect}>
      <span className="dev-summary-head">
        <span className="dev-tile"><Icon name={deviceIcon(device.type)} /></span>
        <span className="dev-summary-copy">
          <span className="dev-name-row">
            <strong>{device.name}</strong>
            {selected && <span className="dev-selected">Selected</span>}
          </span>
          <span className="dev-caption">
            {[device.type, status.model, status.os].filter(Boolean).join(" · ")}
          </span>
        </span>
        <span className={device.online ? "dev-status dev-online" : "dev-status"}>
          {device.online ? `online${transport ? ` · ${transport}` : ""}` : "offline"}
        </span>
      </span>
      <span className="dev-facts">
        {typeof status.battery === "number" && (
          <span>
            <span className="dev-kicker">Battery</span>
            <span className="dev-value">
              {status.battery}%
              {status.charging && <><Icon name="charge" /> Charging</>}
            </span>
          </span>
        )}
        <span>
          <span className="dev-kicker">Last seen</span>
          <span className="dev-value">{since(device.last_seen)}</span>
        </span>
      </span>
      {(device.trusted || device.preferred) && (
        <span className="dev-tags">
          {device.trusted && <span className="dev-trusted">trusted</span>}
          {device.preferred && <span>preferred</span>}
        </span>
      )}
    </button>
  );
}

function PcAudioPanel({ client, microphone = false, reload = 0 }: { client: IrisClient; microphone?: boolean; reload?: number }) {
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
      (error) => { if (!cancelled) setNote(message(error)); },
    );
    return () => { cancelled = true; };
  }, [client, microphone, readAttempt, reload]);

  async function toggle(next: boolean) {
    setSaving(true);
    setNote("");
    try {
      const result = await (microphone ? client.setPcMic(next) : client.setPcAudio(next));
      setEnabled(result.enabled);
    } catch (error) {
      setNote(message(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="dev-panel dev-audio">
      <label className="dev-control">
        <span>{microphone ? "PC microphone on phones (preview)" : "PC sound on phones (preview)"}</span>
        <input className="dev-switch" type="checkbox" role="switch" aria-describedby={description}
          checked={enabled === true} disabled={enabled === null || saving}
          onChange={(event) => void toggle(event.target.checked)} />
      </label>
      <p id={description} className="dev-caption">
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

function PcCameraPanel({ client, reload = 0 }: { client: IrisClient; reload?: number }) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState("");
  const [readAttempt, setReadAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setEnabled(null);
    setNote("");
    client.pcCamSettings().then(
      ({ enabled }) => { if (!cancelled) setEnabled(enabled); },
      (error) => { if (!cancelled) setNote(message(error)); },
    );
    return () => { cancelled = true; };
  }, [client, readAttempt, reload]);

  async function toggle(next: boolean) {
    setSaving(true);
    setNote("");
    try {
      setEnabled((await client.setPcCam(next)).enabled);
    } catch (error) {
      setNote(message(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="dev-panel dev-audio">
      <label className="dev-control">
        <span>PC camera on phones (preview)</span>
        <input className="dev-switch" type="checkbox" role="switch" aria-describedby="pc-cam-description"
          checked={enabled === true} disabled={enabled === null || saving}
          onChange={(event) => void toggle(event.target.checked)} />
      </label>
      <p id="pc-cam-description" className="dev-caption">
        Lets phones with the PC camera permission see this PC's camera (video only, nothing is recorded, one phone at a time, 30 minutes
        at most). A notice shows at the top of this screen, and the camera's own light comes on, while anyone watches.
      </p>
      {note && <p className="error" role="alert">{note}</p>}
      {note && enabled === null && (
        <button type="button" onClick={() => setReadAttempt((attempt) => attempt + 1)}>Try again</button>
      )}
    </section>
  );
}

const GROUPS = [
  { id: "input", title: "Core & input", icon: "keyboard" },
  { id: "files", title: "Files & media", icon: "folder" },
  { id: "audio", title: "Audio & peripherals", icon: "sound" },
] as const;

type Group = typeof GROUPS[number]["id"];

// The server supplies the permission label, including for newly added capabilities.
function permissionInfo(key: string, label: string, allowed: boolean): [Group, string] {
  const words = `${key} ${label}`.toLowerCase().replace(/[_-]/g, " ");
  if (/\bpc cam\b|\bcamera\b/.test(words)) return ["audio", "See this PC's camera (video only, with a notice on the PC)."];
  if (/\bmicrophone\b|\bpc mic\b/.test(words)) return ["audio", "Hear sound picked up by this PC’s microphone."];
  if (/\btalkback\b|\btalk through\b|\bintercom\b/.test(words)) return ["audio", "Speak through this PC’s speakers."];
  if (/\bpc audio\b|\bpc sound\b/.test(words)) return ["audio", "Listen to sound playing on this PC."];
  if (/\bclipboard\b/.test(words)) return ["input", "Share copied content between devices."];
  if (/\binput share\b/.test(words)) return ["input", "Use the PC’s keyboard and mouse on this device."];
  if (/\bkeyboard\b|\bmouse\b/.test(words)) return ["input", "Allow keyboard and mouse input."];
  if (/\bscreen\b/.test(words)) return ["input", "Allow access to the shared screen."];
  if (/\bassistant\b/.test(words)) return ["input", `Use ${BRAND.assistant} from this device.`];
  if (/\bcontinuity\b/.test(words)) return ["files", "Send links, text and files to this device."];
  if (/\bfiles?\b/.test(words)) return ["files", "Allow file access for this device."];
  if (/\bnotifications?\b/.test(words)) return ["files", `Share notifications with ${BRAND.assistant}.`];
  if (/\bcalls?\b/.test(words)) return ["files", `Use phone call features with ${BRAND.assistant}.`];
  const group = /\baudio\b|\bsound\b|\bspeakers?\b/.test(words) ? "audio" : "input";
  return [group, allowed ? "Allowed for this device." : "Off for this device."];
}

// Sensitive abilities named in the "Enable all" confirmation, so nothing is switched on without being read.
const ENABLE_ALL_WARNING =
  "This turns on EVERY ability for this device, including the sensitive ones: viewing the lock screen and Windows prompts, " +
  "tapping and typing on the lock screen (the phone must still be enrolled by an administrator), unlocking or switching the PC's " +
  "account, controlling the PC, seeing the PC's camera, hearing the PC's microphone, and downloading, deleting and switching AI models. " +
  "It also turns on the PC-side switches for PC sound, PC microphone and PC camera on phones (each still shows its notice on this " +
  "screen while someone watches). Not included: the lock-screen viewing and control switches in Security. Turn those on there.";

// What another PC can use here (views/OtherPcs.tsx). It isn't offered the rest, which needs a phone; one that is already on still
// shows, so it can be switched off.
const PC_USES = new Set(["assistant", "screen.view", "screen.input", "files.read", "files.write", "clipboard"]);

function suits(device: ConnectDevice, key: string) {
  return device.type !== "pc" || PC_USES.has(key) || device.grants.includes(key);
}

const ENABLE_PC_WARNING =
  "This lets the other PC see this PC's screen, control it with mouse and keyboard, read and change files in the folders you share, " +
  "and share the clipboard. Only do this for a PC you own.";

function BulkPermissions({ device, labels, client, onChange, onPcChanged }: {
  device: ConnectDevice; labels: Record<string, string>; client: IrisClient; onChange: () => void; onPcChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [lines, setLines] = useState<{ ok: boolean; text: string }[]>([]);
  const keys = Object.keys(labels).filter((key) => suits(device, key));
  const isPc = device.type === "pc";

  async function enableAll() {
    if (busy || !await confirmAsk(`${isPc ? ENABLE_PC_WARNING : ENABLE_ALL_WARNING}\n\nDevice: ${device.name}`, {
      title: "Enable all permissions?", action: "Enable all", danger: true,
    })) return;
    setBusy(true);
    setLines([]);
    const result: { ok: boolean; text: string }[] = [];
    try {
      await client.updateDevice(device.id, { grants: keys });
      result.push({ ok: true, text: `${device.name}: all ${keys.length} abilities allowed.` });
    } catch (error) {
      result.push({ ok: false, text: `${device.name}: abilities not changed (${message(error)}).` });
    }
    if (!isPc) for (const [label, turnOn] of [["PC sound", () => client.setPcAudio(true)], ["PC microphone", () => client.setPcMic(true)],
      ["PC camera", () => client.setPcCam(true)]] as const) {
      try {
        await turnOn();
        result.push({ ok: true, text: `${label} on phones: on.` });
      } catch (error) {
        result.push({ ok: false, text: `${label} on phones: not turned on (${message(error)}).` });
      }
    }
    setLines(result);
    setBusy(false);
    onPcChanged();   // the three switches below re-read what the PC really says
    onChange();      // and the permission list below re-reads this device
  }

  async function disableAll() {
    if (busy || !await confirmAsk(
      `Turn off every ability for ${device.name}?${isPc ? "" : " The PC-side switches (PC sound, microphone, camera on phones) stay as they are."}`,
      { title: "Turn all permissions off?", action: "Turn all off" })) return;
    setBusy(true);
    setLines([]);
    try {
      await client.updateDevice(device.id, { grants: [] });
      setLines([{ ok: true, text: `${device.name}: all abilities turned off.` }]);
    } catch (error) {
      setLines([{ ok: false, text: `${device.name}: abilities not changed (${message(error)}).` }]);
    }
    setBusy(false);
    onChange();
  }

  return (
    <section className="dev-panel dev-bulk" aria-label={`All permissions for ${device.name}`}>
      <div className="dev-spread">
        <span className="dev-caption">{device.grants.length} of {keys.length} abilities allowed</span>
        <span className="dev-actions">
          <button type="button" className="primary" disabled={busy || !keys.length} onClick={() => void enableAll()}>
            Enable all permissions
          </button>
          <button type="button" disabled={busy || !device.grants.length} onClick={() => void disableAll()}>Turn all off</button>
        </span>
      </div>
      {lines.length > 0 && (
        <ul className="dev-caption" role="status" aria-label="Result">
          {lines.map((line) => <li key={line.text} className={line.ok ? undefined : "error"}>{line.ok ? "✓ " : "✗ "}{line.text}</li>)}
        </ul>
      )}
    </section>
  );
}

function DeviceCard({ device, labels, client, onChange, canStartSharing, onStartSharing, onPcChanged, children }: {
  device: ConnectDevice; labels: Record<string, string>; client: IrisClient; onChange: () => void;
  canStartSharing: boolean; onPcChanged: () => void;
  onStartSharing: (device: ConnectDevice, edge: InputShareEdge) => void;
  children?: ReactNode;
}) {
  const [name, setName] = useState(device.name);
  const [note, setNote] = useState("");
  const [edge, setEdge] = useState<InputShareEdge>("right");
  const descriptionId = useId();
  const permissions = Object.entries(labels).filter(([key]) => suits(device, key)).map(([key, label]) => {
    const on = device.grants.includes(key);
    const [group, description] = permissionInfo(key, label, on);
    return { key, label, on, group, description };
  });

  async function save(change: Parameters<IrisClient["updateDevice"]>[1], done = "Saved.") {
    try {
      await client.updateDevice(device.id, change);
      setNote(done);
      onChange();
    } catch (error) {
      setNote(message(error));
    }
  }

  async function changeGrant(key: string, label: string, on: boolean) {
    const grants = on ? device.grants.filter((grant) => grant !== key) : [...device.grants, key];
    if (on || await confirmAsk(`Allow ${device.name} to: ${label.toLowerCase()}?`, {
      title: "Allow this ability?", action: "Allow",
    })) void save({ grants });
  }

  async function remove() {
    if (!await confirmAsk(`Remove ${device.name}? It stops working with ${BRAND.assistant} at once and must pair again.`, {
      title: "Remove this device", action: "Remove", danger: true,
    })) return;
    try {
      await client.revokeDevice(device.id);
    } catch (error) {
      setNote(`${device.name} was NOT removed: ${message(error)}`);   // a lost phone must not look removed when it isn't
      return;
    }
    onChange();
  }

  return (
    <section className="dev-detail">
      <div className="dev-panel dev-identity">
        <div className="dev-identity-head">
          <span className="dev-tile dev-accent"><Icon name={deviceIcon(device.type)} /></span>
          <div>
            <h3>{device.name}</h3>
            <span className="dev-caption">
              {[device.status?.model || device.type, device.status?.os].filter(Boolean).join(" · ")}
            </span>
          </div>
        </div>
        <form className="dev-form" onSubmit={(event) => {
          event.preventDefault();
          if (name.trim() && name !== device.name) void save({ name: name.trim() }, "Renamed.");
        }}>
          <input className="field" value={name} onChange={(event) => setName(event.target.value)}
            maxLength={60} aria-label="Device name" />
          <button type="submit" disabled={!name.trim() || name === device.name}>Rename</button>
        </form>
        <div className="dev-flags">
          <label><input type="checkbox" className="dev-switch" checked={device.trusted}
            onChange={(event) => void save({ trusted: event.target.checked })} /> Trusted</label>
          <label><input type="checkbox" className="dev-switch" checked={device.preferred}
            onChange={(event) => void save({ preferred: event.target.checked })} /> Preferred device</label>
        </div>
        {device.by_pin && (
          <p className="dev-caption">This device signed in with only the PIN, so it can say no but not approve anything. If it is yours, turn on Trusted.</p>
        )}
      </div>

      <BulkPermissions device={device} labels={labels} client={client} onChange={onChange} onPcChanged={onPcChanged} />

      {children}

      <section className="dev-permissions">
        <h4 className="dev-section-title">What this device may do</h4>
        <div className="dev-permission-grid">
          {GROUPS.map(({ id, title, icon }) => {
            const entries = permissions.filter((permission) => permission.group === id);
            if (!entries.length) return null;
            return (
              <section className="dev-group" key={id}>
                <h5>{title}<Icon name={icon} /></h5>
                {entries.map(({ key, label, on, description }) => (
                  <label key={key} className="dev-permission">
                    <span>
                      <span className="dev-permission-name">{label}</span>
                      <span className="dev-caption" id={`${descriptionId}-${key}`}>{description}</span>
                    </span>
                    <input className="dev-switch" type="checkbox" aria-label={label}
                      aria-describedby={`${descriptionId}-${key}`} checked={on}
                      onChange={() => void changeGrant(key, label, on)} />
                  </label>
                ))}
              </section>
            );
          })}
        </div>
      </section>

      {device.grants.includes("continuity") && <SendPanel device={device} client={client} onNote={setNote} />}

      {device.grants.includes("input_share") && (
        <div className="dev-panel dev-tools">
          <h4 className="dev-section-title">Share keyboard and mouse</h4>
          <div className="dev-actions">
            <label>
              PC screen edge{" "}
              <select value={edge} onChange={(event) => setEdge(event.target.value as InputShareEdge)}>
                <option value="left">Left</option>
                <option value="right">Right</option>
                <option value="top">Top</option>
                <option value="bottom">Bottom</option>
              </select>
            </label>
            <button type="button" disabled={!canStartSharing} onClick={() => onStartSharing(device, edge)}>Start</button>
          </div>
        </div>
      )}

      <footer className="dev-panel dev-footer">
        <div className="dev-key">
          <Icon name="key" />
          <div>
            {device.identity?.state === "pinned" && (
              <p>Security key pinned: <code>{device.identity.fingerprint}</code></p>
            )}
            {(!device.identity || device.identity.state === "none") && (
              <p>No security key yet: this device can't use the local-network connection. Update its app, or pair it again.</p>
            )}
            {device.identity?.state === "offered" && (
              <>
                <p>This device offers a security key <code>{device.identity.fingerprint}</code>. Accept it only if the device shows the same code.</p>
                <div className="dev-actions">
                  <button onClick={() => void save({ accept_key: true }, "Key accepted.")}>Accept</button>
                  <button onClick={() => void save({ accept_key: false }, "Key declined.")}>Decline</button>
                </div>
              </>
            )}
          </div>
        </div>
        <button className="dev-remove" onClick={() => void remove()}><Icon name="trash" />Remove device</button>
        {note && <p className="dev-feedback" aria-live="polite">{note}</p>}
      </footer>
    </section>
  );
}

function SendPanel({ device, client, onNote }: { device: ConnectDevice; client: IrisClient; onNote: (n: string) => void }) {
  const [value, setValue] = useState("");

  async function send(body: Record<string, unknown>, done: string) {
    try {
      await client.sendToDevice(device.id, body);
      onNote(done);
    } catch (error) {
      onNote(message(error));
    }
  }

  async function call() {
    const number = await promptAsk(`Call which number from ${device.name}? (digits only)`, {
      title: "Call from the phone", action: "Next", placeholder: "+91 98765 43210",
    });
    if (!number || !await confirmAsk(`Call ${number} from ${device.name}? The call happens on the phone.`, {
      title: "Place the call?", action: "Call",
    })) return;
    try {
      await client.callCommand(device.id, { kind: "dial", number, confirmed: true });
      onNote(`Asked ${device.name} to call (it reports back in Notifications › Calls).`);
    } catch (error) {
      onNote(message(error));
    }
  }

  return (
    <div className="dev-panel dev-tools">
      <h4 className="dev-section-title">Send to {device.name}</h4>
      <div className="dev-form">
        <input className="field" value={value} onChange={(event) => setValue(event.target.value)}
          placeholder="A link, some text, or a file path on this PC" aria-label={`Send to ${device.name}`} />
        <button disabled={!value.trim()} onClick={() => {
          const v = value.trim();
          const body = /^https?:\/\/\S+$/i.test(v) ? { kind: "link", url: v }
            : /^[a-zA-Z]:\\/.test(v) ? { kind: "file", path: v } : { kind: "text", text: v };
          void send(body, `Sent to ${device.name}.`).then(() => setValue(""));
        }}>Send</button>
      </div>
      <div className="dev-actions">
        <button onClick={() => void send({ kind: "ring" }, `Asked ${device.name} to ring (if its switch allows).`)}>Ring</button>
        {device.grants.includes("calls") && <button onClick={() => void call()}>Call…</button>}
        <button onClick={() => void send({ kind: "ring_stop" }, "Stop sent.")}>Stop ringing</button>
        <button aria-label="⏮" title="Previous track" onClick={() => void send({ kind: "media", action: "previous" }, "Sent.")}><Icon name="previous" /></button>
        <button aria-label="⏯" title="Play or pause" onClick={() => void send({ kind: "media", action: "play_pause" }, "Sent.")}><Icon name="playPause" /></button>
        <button aria-label="⏭" title="Next track" onClick={() => void send({ kind: "media", action: "next" }, "Sent.")}><Icon name="next" /></button>
      </div>
    </div>
  );
}

function QrImage({ svg, alt }: { svg: string; alt: string }) {
  return <img className="pair-qr" alt={alt} src={`data:image/svg+xml;utf8,${encodeURIComponent(svg)}`} />;
}

/** What the phone needs before a pairing code (which lasts 5 minutes) is of any use. */
function NewPhone({ client, first }: { client: IrisClient; first: boolean }) {
  const [access, setAccess] = useState<RemoteAccess | null>(null);
  useEffect(() => {
    let gone = false;
    void (async () => {
      try {
        const next = await client.remoteAccess();
        if (!gone) setAccess(next);
      } catch { /* the steps are still right without the QR code */ }
    })();
    return () => { gone = true; };
  }, [client]);
  return (
    <details open={first}>
      <summary>New phone? Do this first</summary>
      <div className="pair-panel">
        {access?.app_qr_svg && <QrImage svg={access.app_qr_svg} alt="QR code of the app's download page" />}
        <ol className="small">
          <li>Get the {BRAND.assistant} app on the phone: {access?.app_page
            ? <>scan this with the phone's camera, or open <code className="dev-address">{access.app_page}</code> in its browser.</>
            : "download it with the phone's browser."} Android asks to allow installs from the browser: allow it for this one.</li>
          <li>Install Tailscale from the Play Store, sign in with the same account as on this PC, and switch it on. (Not needed when you
            use only the home Wi-Fi connection.)</li>
          <li>Then press Pair a new device below, and scan the code it shows with the phone.</li>
        </ol>
      </div>
    </details>
  );
}

export function PairPanel({ client, onPaired, count, step }: { client: IrisClient; onPaired: () => void; count: number; step?: string }) {
  const [pairing, setPairing] = useState<PairingStart | null>(null);
  const [left, setLeft] = useState(0);
  const [note, setNote] = useState("");
  const [startCount, setStartCount] = useState(count);

  useEffect(() => {
    if (!pairing) return;
    const timer = window.setInterval(() => {
      setLeft((value) => Math.max(0, value - 1));
      onPaired();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [pairing]);

  useEffect(() => {
    if (pairing && count > startCount) {
      setPairing(null);
      setNote(`Paired. It can only talk to ${BRAND.assistant} for now. To let it see or control this PC, switch that on in the Devices tab.`);
    }
  }, [count]);

  useEffect(() => {
    if (pairing && left <= 0) {
      setPairing(null);
      setNote("The pairing code expired. Press Pair a new device for a new one.");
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
      setNote(message(error));
    }
  }

  async function cancel() {
    await client.cancelPairing().catch(() => undefined);
    setPairing(null);
    setNote("Pairing cancelled.");
  }

  return (
    <section className="dev-panel">
      <div className="dev-spread">
        <div className="dev-step-head">{step && <span className="dev-step">{step}</span>}<h2>Pair a device</h2></div>
        {pairing && <button onClick={() => void cancel()}>Cancel</button>}
      </div>
      {pairing ? (
        <div className="pair-panel">
          {pairing.qr_svg && <QrImage svg={pairing.qr_svg} alt="Pairing QR code" />}
          <div>
            {pairing.reachable === false && <p className="error" role="alert">A new phone can't reach this PC yet. Set up phone access first, then pair. (Or, for the
              same Wi-Fi only: turn on Local network connection in Privacy &amp; network.)</p>}
            {pairing.qr_needs_code ? <>
              <p>1. Install the {BRAND.assistant} app and Tailscale on the phone, and sign in to Tailscale with the same account.</p>
              <p>2. Scan the QR code with the phone's camera. It gives the app this PC's address.</p>
              <p>3. Enter this code in the app:</p>
            </> : <p>Scan the QR code with the phone's camera, or open the {BRAND.assistant} app and enter this code:</p>}
            <p className="pair-code mono" aria-label="Pairing code">{pairing.code.slice(0, 3)} {pairing.code.slice(3)}</p>
            {pairing.address && (
              <p className="dev-caption">{pairing.qr_needs_code ? "If the app asks for the computer's address, or the camera doesn't open the app"
                : "The QR code works only on this PC's own Wi-Fi. On another network"}, type this in the app:{" "}
                <code className="dev-address" aria-label="Address to type">{pairing.address.replace("https://", "")}</code></p>
            )}
            {pairing.check_code && (
              <p className="dev-caption">If the phone or the other PC asks you to compare a check code, it must read exactly{" "}
                <strong className="mono" aria-label="Check code">{pairing.check_code}</strong>. If it differs, stop: do not pair.</p>
            )}
            <p className="dev-caption">Works once, for about {Math.max(1, Math.ceil((left * 3) / 60))} more minute(s). Only pair devices you own.</p>
            {pairing.again_qr_svg && (
              <details>
                <summary>This phone was paired with this PC before</summary>
                <p className="dev-caption">If the app says to change the address in Settings, scan this code instead. No digits are needed.</p>
                <QrImage svg={pairing.again_qr_svg} alt="QR code for a phone that was paired before" />
              </details>
            )}
          </div>
        </div>
      ) : (<>
        {note && <p className="dev-note" role="status">{note}</p>}
        <NewPhone client={client} first={count === 0} />
        <div className="dev-pair-start">
          <button className="primary dev-action" data-tour="devices-pair" onClick={() => void start()}><Icon name="plus" />Pair a new device</button>
          <p className="dev-caption">Shows a code for the phone to scan. The code works once and only for a few minutes. At first it can only
            talk to {BRAND.assistant}. Switch on what else it may do in the Devices tab.</p>
        </div>
      </>)}
    </section>
  );
}

/** One button for the whole Tailscale set-up. The PC does the work (jarvis_core/phone_access.py); this shows how it goes. */
export function PhoneAccessSetup({ client, onReady, needed = true, every = 1500, label = "Set up phone access", onlyRestrict = false }: {
  client: IrisClient; onReady: () => void; needed?: boolean; every?: number; label?: string;
  /** Already published: the press only limits who gets in, so the question says that. */
  onlyRestrict?: boolean;
}) {
  const [job, setJob] = useState<PhoneAccessJob | null>(null);
  const [note, setNote] = useState("");
  const running = job?.running === true;

  function take(next: PhoneAccessJob) {
    setJob(next);
    if (next.done) onReady();
  }

  useEffect(() => {
    let gone = false;
    const look = () => client.phoneAccessSetup().then(next => { if (!gone) take(next); }, () => undefined);
    if (!job) void look();       // a set-up started before this screen was opened
    if (!running) return () => { gone = true; };
    const timer = window.setInterval(() => void look(), every);
    return () => { gone = true; window.clearInterval(timer); };
  }, [client, running]);

  async function send(stop: boolean) {
    setNote("");
    if (!stop && !await (onlyRestrict
      ? confirmAsk(`Let in only your own Tailscale account? After this, only devices signed in with the account this PC uses can open ` +
        `${BRAND.assistant}'s sign-in page. Other accounts on your Tailscale network are refused.`, { title: "Phone access", action: "Let in only my account" })
      : confirmAsk(`Set up phone access? This installs Tailscale if it's missing, asks you to sign in on Tailscale's page, and ` +
        `lets devices signed in with your own Tailscale account reach ${BRAND.assistant} on this PC. Nobody on the internet can.`,
        { title: "Phone access", action: "Set up" }))) return;
    try {
      take(await client.changePhoneAccessSetup(stop));
    } catch (error) {
      setNote(message(error));
    }
  }

  if (!needed && !running && !job?.error) return null;   // published but the check failed: that still has to be said
  return <div className="dev-stack">
    {running ? <>
      <p role="status">{job.message}</p>
      {job.link && <p className="dev-caption">If no page opened, copy this address into your browser: <code className="dev-address">{job.link}</code></p>}
      <button onClick={() => void send(true)}>Stop</button>
    </> : <>
      {job?.error && <p className="error" role="alert">{job.error}</p>}
      {job?.error && job.link && <p className="dev-caption">Page that helps: <code className="dev-address">{job.link}</code></p>}
      <button className="primary dev-action" onClick={() => void send(false)}>{job?.error ? "Continue" : label}</button>
    </>}
    {note && <p className="error">{note}</p>}
  </div>;
}

export function PhoneAccessPanel({ client, step }: { client: IrisClient; step?: string }) {
  const [access, setAccess] = useState<RemoteAccess | null>(null);
  const [note, setNote] = useState("");

  async function refresh() {
    setNote("");
    try {
      setAccess(await client.remoteAccess());
      return true;
    } catch (error) {
      setNote(message(error));
      return false;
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

  // The step that is a command to type (let in only the owner's login) has a button here; the command stays for those who want it.
  // The server lists it just before the last line, the one about the phone; a missing certificate comes earlier and stays in view.
  const byHand = access?.address && access.open_to_tailnet ? access.next.slice(-2, -1) : [];
  const rest = access ? access.next.filter((line) => !byHand.includes(line)) : [];
  // With an address, a single line left is the one about the phone. Only then is nothing missing on this PC.
  const onlyPhoneLeft = !!access?.address && rest.length <= 1;
  const ready = onlyPhoneLeft && !access?.other_login && !access?.open_to_tailnet;
  const steps = step && onlyPhoneLeft ? [] : rest;      // in the two-step flow, step 2 says what to do on the phone

  return (
    <section className="dev-panel">
      <div className="dev-spread">
        <div className="dev-step-head">{step && <span className="dev-step">{step}</span>}<h2>Phone access</h2></div>
        <RefreshButton label="Check again" onRefresh={refresh} />
      </div>
      {!access && !note && <Loading label="Checking…" lines={2} />}
      {access && (
        access.address ? (
          <>
            {ready && <p className="dev-ready"><span className="dev-ready-mark" aria-hidden="true">✓</span> Ready: your phone can reach this PC.</p>}
            <p className="dev-caption">The pairing code gives the phone this address. If the app asks for the computer's address, type:</p>
            <div className="dev-actions">
              <code className="dev-address" aria-label="This PC's address">{access.address}</code>
              <button onClick={() => void copy()}>Copy</button>
            </div>
            <p className="dev-caption">Reachable only from devices signed in to your own Tailscale, never from the internet, and only while
              this PC is on and awake.</p>
            {access.open_to_tailnet && <p className="dev-warning" role="alert"><strong>One thing left.</strong> Right now anyone signed in
              to your Tailscale network can open {BRAND.assistant}'s sign-in page. Press the button below so that only your own account
              gets in.</p>}
          </>
        ) : (
          <p className="muted">
            {access.installed ? `Your phone can't reach ${BRAND.assistant} yet.` : "Tailscale isn't installed on this PC."} Your
            phone reaches {BRAND.assistant} through your own Tailscale network. {BRAND.assistant} works on this PC without it.
          </p>
        )
      )}
      {access?.other_login && <p className="error" role="alert">Only {access.other_login} is let in, but this PC now uses another Tailscale
        account, so your phone is refused. Press Set up phone access to let in the account this PC uses.</p>}
      {access && <PhoneAccessSetup client={client} needed={!access.address || !!access.other_login || !!access.open_to_tailnet}
        label={access.address && access.open_to_tailnet ? "Let in only my account" : undefined}
        onlyRestrict={!!access.address && !!access.open_to_tailnet && !access.other_login} onReady={() => void refresh()} />}
      {byHand.length > 0 && (
        <details className="small"><summary>Do it by hand instead</summary>
          <ol>{byHand.map((line) => <li key={line}>{line}</li>)}</ol></details>
      )}
      {access && steps.length > 0 && (access.address
        ? (steps.length === 1 ? <p className="small">{steps[0]}</p> : <ol className="small">{steps.map((line) => <li key={line}>{line}</li>)}</ol>)
        : <details className="small"><summary>Do it by hand instead</summary>
            <ol>{steps.map((line) => <li key={line}>{line}</li>)}</ol></details>
      )}
      {access?.error && <p className="error">Tailscale: {access.error}</p>}
      <p className="dev-caption" aria-live="polite">{note}</p>
    </section>
  );
}

// Both tabs control the same PC setting and share one poll.
function usePrivacy(client: IrisClient) {
  const [privacy, setPrivacy] = useState<PrivacyStatus | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function refresh() {
      try {
        const next = await client.privacyStatus();
        if (!cancelled) setPrivacy(next);
      } catch (error) {
        if (!cancelled) setNote(message(error));
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [client]);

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
      setNote(message(error));
    } finally {
      setBusy(false);
    }
  }

  return { privacy, note, busy, change };
}

function PrivacyPanel({ privacy, note, busy, change }: ReturnType<typeof usePrivacy>) {
  return (
    <section className="dev-panel dev-privacy" data-tour="devices-privacy">
      <span className="dev-tile dev-accent"><Icon name="privacy" /></span>
      <div className="dev-privacy-copy">
        <h2>Privacy Mode</h2>
        <p className="dev-caption">
          Hides this PC's screens while you work on it from a paired device. It needs the signed Virtual Display Driver.
        </p>
        {privacy && !privacy.supported && <p className="small">Not available here: {privacy.why}</p>}
        {privacy?.on && <p className="small"><strong>On</strong> since {since(privacy.since)}{privacy.device ? ` (from ${privacy.device})` : ""}.</p>}
        {privacy?.on && privacy.audio_muted && <p className="small">The PC's speakers are muted until Privacy Mode ends.</p>}
        {privacy?.pending_restore && (
          <p className="error small" role="alert">{BRAND.assistant} couldn't restore the speakers last time; it will try again.</p>
        )}
        {privacy && !privacy.on && privacy.ended && (
          <p className="dev-caption">Last ended {since(privacy.ended)}{privacy.end_reason ? `: ${privacy.end_reason}` : ""}.</p>
        )}
        {note && <p className="error">{note}</p>}
      </div>
      {privacy?.supported && (
        <button className="dev-privacy-button" data-tour="devices-privacy-toggle" aria-pressed={privacy.on} disabled={busy}
          onClick={() => void change(!privacy.on)}>
          <span className="dev-switch dev-privacy-track" aria-hidden="true" />
          {privacy.on ? "Turn off (locks Windows)" : "Turn on"}
        </button>
      )}
    </section>
  );
}

function LanPanel({ client }: { client: IrisClient }) {
  const [lan, setLan] = useState<LanStatus | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    client.lanStatus().then(setLan).catch((error) => setNote(message(error)));
  }, []);

  async function toggle(enabled: boolean) {
    if (enabled && !await confirmAsk(
      `Turn on the local network connection? Paired devices with a security key can then reach ${BRAND.assistant} directly on this Wi-Fi ` +
      "(HTTPS with a certificate pinned at pairing, every request signed). Windows may ask to allow Python on private networks.", { title: "Local network connection", action: "Turn on" })) return;
    setBusy(true);
    try {
      setLan(await client.setLan(enabled));
      setNote("");
    } catch (error) {
      setNote(message(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="dev-panel">
      <div className="dev-spread">
        <h2>Local network connection</h2>
        <label className="dev-action">
          <input className="dev-switch" type="checkbox" disabled={!lan || busy} checked={!!lan?.enabled}
            onChange={(event) => void toggle(event.target.checked)} />
          {lan?.enabled ? (lan.running ? " On" : " On, not running") : " Off"}
        </label>
      </div>
      <p className="dev-caption">
        Faster at home, and works without Tailscale on the same Wi-Fi. Off by default. Only paired devices with a pinned security key
        can use it, and only from this home network.
      </p>
      {lan?.running && (
        <p className="small">
          Port {lan.port}{lan.addresses.length ? ` on ${lan.addresses.join(", ")}` : ""}
          {lan.discovery ? " · discoverable" : " · not discoverable"}
          <br />
          <span className="muted">Certificate </span><code className="dev-address">{lan.fingerprint.slice(0, 23).replace(/(..)(?=.)/g, "$1:")}…</code>
        </p>
      )}
      {(lan?.error || note) && <p className="error">{lan?.error || note}</p>}
    </section>
  );
}

export default function Devices({ client, requestedTab }: { client: IrisClient; requestedTab?: TabRequest | null }) {
  const [data, setData] = useState<ConnectDevices | null>(null);
  const [note, setNote] = useState("");
  const [initialTab, setInitialTab] = useState<string>();
  const [rememberedTab, selectTab] = useRememberedTab("devices", DEVICE_TABS);
  const activeTab = rememberedTab ?? initialTab ?? "devices";
  useEffect(() => { // Help asked for a tab (a fixed registry id): same effect as clicking it
    if (requestedTab && DEVICE_TABS.some((tab) => tab.id === requestedTab.tab)) selectTab(requestedTab.tab);
  }, [requestedTab]); // eslint-disable-line react-hooks/exhaustive-deps
  const [pcReload, setPcReload] = useState(0);
  const [moreOpen, setMoreOpen] = useState(() => {
    try { return window.localStorage.getItem("jarvis.pair.more") === "1"; } catch { return false; }
  });
  useEffect(() => {
    try { window.localStorage.setItem("jarvis.pair.more", moreOpen ? "1" : "0"); } catch { /* still works for this visit */ }
  }, [moreOpen]);
  const [selectedId, setSelectedId] = useState<ConnectDevice["id"]>();
  const selected = data?.devices.find((device) => device.id === selectedId) ?? data?.devices[0];
  const privacy = usePrivacy(client);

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
      setSelectedId((previous) => result.devices.some((device) => device.id === previous)
        ? previous : result.devices[0]?.id);
      setData(result);
      return true;
    } catch (error) {
      setNote(message(error));
      return false;
    }
  }

  useEffect(() => { void refresh(); }, []);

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
        if (!cancelled) setSharingReadError(message(error));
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
      if (!actions.current.stopping) setSharingError(message(error));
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
      // A pending Start can reach the server after the first Stop.
      if (pendingStart) await Promise.allSettled([client.stopInputShare(), pendingStart]);
      setSharing(await client.stopInputShare());
    } catch (error) {
      setSharingError(message(error));
    } finally {
      actions.current.stopping = false;
      setOperation(null);
    }
  }

  return (
    <div className="dev-page">
      <header className="dev-heading">
        <div>
          <div className="dev-breadcrumb">Connect <span>/</span> <b>My devices</b></div>
          <div className="dev-title">
            <h1>My devices</h1>
            {data && <span className="dev-count">{data.devices.length} paired {data.devices.length === 1 ? "device" : "devices"}</span>}
          </div>
          <p className="dev-caption">
            Phones, tablets and PCs paired with {BRAND.assistant}. Each one can do only what you allow here; new abilities start off.
            {data && ` Up to ${data.max} devices.`}
          </p>
        </div>
        <div className="dev-actions">
          <RefreshButton className="dev-action" onRefresh={() => { setNote(""); return refresh(); }} />
          {activeTab !== "pair" && (
            <button className="primary dev-action" onClick={() => selectTab("pair")}><Icon name="plus" />Pair a new device</button>
          )}
        </div>
      </header>
      {note && <p className="error">{note}</p>}
      {showSharing && (
        <section className="dev-panel" aria-label="Keyboard and mouse sharing">
          <div className="dev-spread">
            <p role="status">
              {operation === "starting" ? "Starting keyboard and mouse sharing…"
                : operation === "stopping" ? "Stopping keyboard and mouse sharing…"
                : active ? `Keyboard and mouse sharing is active${shareTarget ? ` with ${shareTarget}` : ""} (${phase === "forwarding" ? "sending input" : phase.replace(/_/g, " ")}).`
                : phase === "idle" ? "Keyboard and mouse sharing is off."
                : "Checking keyboard and mouse sharing…"}
            </p>
            <button type="button" onClick={() => void stopSharing()}>Stop</button>
          </div>
          <p className="dev-caption">Press Ctrl+Alt+Shift+Esc on the PC to take keyboard and mouse back.</p>
          {sharingError && <p className="error" role="alert">{sharingError}</p>}
          {sharingReadError && <p className="error" role="alert">Couldn’t check sharing. {sharingReadError}</p>}
        </section>
      )}
      <Tabs tabs={DEVICE_TABS} active={activeTab} onChange={selectTab} label="Device sections">
        <div className="tab-content" hidden={activeTab !== "devices"}>
          {data === null ? <Loading /> : data.devices.length === 0 ? (
            <div className="dev-panel dev-empty">
              <p>No device is paired yet.</p>
              <button type="button" className="dev-action" onClick={() => selectTab("pair")}><Icon name="plus" />Pair your first device</button>
            </div>
          ) : (
            <>
              <div className="dev-device-grid">
                {data.devices.map((device) => (
                  <DeviceSummary key={device.id} device={device} selected={device.id === selected?.id}
                    onSelect={() => setSelectedId(device.id)} />
                ))}
              </div>
              {data.devices.map((device) => (
                <div key={device.id} hidden={device.id !== selected?.id}>
                  <DeviceCard device={device} labels={data.capabilities} client={client}
                    onChange={() => void refresh()} canStartSharing={canStartSharing} onStartSharing={startSharing}
                    onPcChanged={() => setPcReload((n) => n + 1)}>
                    {activeTab === "devices" && device.id === selected?.id && <PrivacyPanel {...privacy} />}
                  </DeviceCard>
                </div>
              ))}
            </>
          )}
          <section className="dev-pc-settings">
            <h2 className="dev-section-title">Audio on this PC</h2>
            <div className="dev-audio-grid">
              <PcAudioPanel client={client} reload={pcReload} />
              <PcAudioPanel client={client} microphone reload={pcReload} />
              <PcCameraPanel client={client} reload={pcReload} />
            </div>
          </section>
        </div>
        <div className="tab-content" hidden={activeTab !== "pair"}>
          <p className="dev-lead">Two steps: let your phone reach this PC, then pair it with a code. It takes a few minutes.</p>
          <PhoneAccessPanel client={client} step="Step 1" />
          <PairPanel client={client} onPaired={() => void refresh()} count={data?.devices.length ?? 0} step="Step 2" />
          <details className="dev-more" open={moreOpen} onToggle={(event) => setMoreOpen(event.currentTarget.open)}>
            <summary>
              <span className="dev-more-title">More ways to connect</span>
              <span className="dev-caption">Other ways to connect (WireGuard, without Tailscale) and Phone addresses (every address of this
                PC). Most people never need these.</span>
            </summary>
            <div className="dev-more-body">
              <OtherWaysPanel client={client} />
              <PhoneAddressesPanel client={client} />
            </div>
          </details>
          <PinSignIn key={data?.devices.length ?? 0} client={client} />
        </div>
        <div className="tab-content" hidden={activeTab !== "pcs"}>
          {activeTab === "pcs" && <OtherPcs client={client} />}
        </div>
        <div className="tab-content" hidden={activeTab !== "privacy"}>
          {activeTab === "privacy" && <PrivacyPanel {...privacy} />}
          <LanPanel client={client} />
        </div>
      </Tabs>
    </div>
  );
}
