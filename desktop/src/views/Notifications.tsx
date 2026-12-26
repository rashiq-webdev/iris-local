import { useEffect, useState } from "react";
import Loading from "../ui/Loading";
import type { JarvisClient } from "../api";
import type { CallsOverview, ClipboardState, ConnectDevice, PhoneNotifications } from "../types";
import { relative } from "../time";
import { confirmAsk, promptAsk } from "../ui/ask";
import { BRAND } from "../branding";

/** Phone notifications on the PC (Jarvis Connect C6): memory only, one-time codes hidden (best effort). The phone
 *  shares them only when its own switch is on and the device has "Show phone notifications on the PC" in
 *  My devices. */
export default function Notifications({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<PhoneNotifications | null>(null);
  const [clip, setClip] = useState<ClipboardState | null>(null);
  const [devices, setDevices] = useState<ConnectDevice[]>([]);
  const [calls, setCalls] = useState<CallsOverview | null>(null);
  const [note, setNote] = useState("");

  async function refresh() {
    try {
      setData(await client.phoneNotifications());
      setClip(await client.clipboardState());
      setDevices((await client.connectDevices()).devices);
      setCalls(await client.callsOverview().catch(() => null));
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  async function change(body: Record<string, unknown>, done = "") {
    try {
      await client.changePhoneNotifications(body);
      setNote(done);
      await refresh();
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, []);

  async function clipChange(body: Record<string, unknown>, done = "") {
    try {
      await client.changeClipboard(body);
      setNote(done);
      await refresh();
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  async function call(device: string, body: Record<string, unknown>, done: string) {
    try {
      await client.callCommand(device, body);
      setNote(done);
      await refresh();
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  const RESULT: Record<string, string> = {
    done: "done", switch_off: "the switch on the phone is off", permission_missing: "the phone needs Android's phone permissions",
    not_ringing: "it wasn't ringing", no_reply_action: "that notification can't be replied to any more",
    title_changed: "the conversation changed on the phone, so it wasn't sent", failed: "the phone couldn't do it",
  };

  const total = data?.devices.reduce((sum, d) => sum + d.items.length, 0) ?? 0;
  const name = (id: string) => devices.find((d) => d.id === id)?.name ?? (id === "this-pc" ? "This PC" : "Phone");
  return (
    <div className="page dev-sub">
      <header className="topbar">
        <div>
          <h1>Phone notifications</h1>
          <p className="muted">
            Kept in memory only (gone when {BRAND.assistant} restarts or after a day), never logged and never sent to an AI. One-time
            codes are hidden on the phone and again here, as far as they can be recognised. Password managers are never shared.
          </p>
        </div>
        <div className="row">
          <label className="toggle" title="A toast can stay in Windows' notification centre">
            <input type="checkbox" checked={!!data?.toast} onChange={(event) => void change({ op: "toast", on: event.target.checked })} /> Windows toasts
          </label>
          <button disabled={!total} onClick={() => void change({ op: "clear" }, "Cleared.")}>Clear all</button>
        </div>
      </header>
      {note && <p className="muted small">{note}</p>}
      {calls && Object.entries(calls.devices).map(([id, info]) => (info.call.state !== "idle" || info.last) && (
        <section className="card" key={`call-${id}`}>
          <h2>Calls · {name(id)}</h2>
          {info.call.state === "ringing" && (
            <div className="row">
              <strong>Incoming call</strong>
              <button onClick={() => void call(id, { kind: "answer" }, "Answer sent. Talk on the phone.")}>Answer</button>
              <button className="danger" onClick={() => void call(id, { kind: "decline" }, "Decline sent.")}>Decline</button>
            </div>
          )}
          {info.call.state === "offhook" && (
            <div className="row">
              <strong>In a call</strong> <span className="muted small">(the audio is on the phone)</span>
              <button className="danger" onClick={() => void call(id, { kind: "hangup" }, "Hang up sent.")}>Hang up</button>
            </div>
          )}
          {info.last && <p className="muted small">Last: {info.last.command} — {RESULT[info.last.result] ?? info.last.result}</p>}
        </section>
      ))}
      {!data ? <Loading /> : total === 0 ? (
        <p className="muted">
          Nothing yet. On the phone, open the {BRAND.assistant} app and turn on "Share notifications" (and give it notification
          access); here, allow "Show phone notifications on the PC" for it in My devices.
        </p>
      ) : data.devices.map((device) => (
        <section className="card" key={device.id}>
          <h2>{device.name}</h2>
          <ul className="plain-list">
            {device.items.map((item) => (
              <li key={item.key} className="note-row">
                <div>
                  <p><strong>{item.app || item.package}</strong>{item.title ? ` · ${item.title}` : ""}</p>
                  <span className="small">{item.hidden ? <em className="muted">Hidden on the phone</em> : item.text}</span>
                  <span className="muted small"> · {relative(item.time)}</span>
                </div>
                <div className="row">
                  {item.reply && (
                    <button className="small-button" onClick={async () => {
                      const text = await promptAsk(`Reply to ${item.title || item.app}`, { title: "Reply", action: "Send" });
                      if (text && text.trim()) void call(device.id, { kind: "reply", key: item.key, title: item.title, text: text.trim() }, "Reply sent to the phone.");
                    }}>Reply</button>
                  )}
                  <button className="small-button" onClick={() => void change({ op: "dismiss", device: device.id, key: item.key })}>Dismiss</button>
                  <button className="small-button" title="Never show this app's notifications"
                    onClick={async () => { if (await confirmAsk(`Stop showing notifications from ${item.app || item.package}?`)) void change({ op: "mute", package: item.package, muted: true }, "Muted."); }}>
                    Mute app
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <section className="card">
        <h2>Clipboard</h2>
        <p className="muted small">
          Text and links between your phone and this PC. Passwords, codes, card numbers, sign-in links and anything a password
          manager marks private stay on the PC. Phone text is kept out of Windows' clipboard history. History below is memory only.
        </p>
        {devices.filter((d) => d.grants.includes("clipboard")).length === 0 ? (
          <p className="muted small">No device may share the clipboard yet (My devices › "Share the clipboard").</p>
        ) : devices.filter((d) => d.grants.includes("clipboard")).map((device) => (
          <label key={device.id} className="toggle">
            <input type="checkbox" checked={!!clip?.auto.includes(device.id)}
              onChange={async (event) => {
                const on = event.target.checked;  // before the await: afterwards React has reset the checkbox (see Files.tsx)
                if (on && !await confirmAsk(`Send what you copy on this PC to ${device.name} by itself (latest copy, while it's online)?`)) return;
                void clipChange({ device: device.id, on });
              }} /> Send the PC's copies to {device.name} by itself
          </label>
        ))}
        {clip && clip.history.length > 0 && (
          <>
            <ul className="plain-list">
              {clip.history.map((item, index) => (
                <li key={index} className="note-row">
                  <div>
                    <p className="small">{item.held ? <em className="muted">Held back: {item.held}</em> : item.text}</p>
                    <span className="muted small">{item.direction} · {name(item.device)} · {relative(item.time)}</span>
                  </div>
                </li>
              ))}
            </ul>
            <button className="small-button" onClick={() => void clipChange({ op: "clear" }, "Clipboard history cleared.")}>Clear clipboard history</button>
          </>
        )}
      </section>

      {data && data.muted.length > 0 && (
        <section className="card">
          <h2>Muted apps</h2>
          <ul className="plain-list">
            {data.muted.map((pkg) => (
              <li key={pkg} className="note-row">
                <span className="mono small">{pkg}</span>
                <button className="small-button" onClick={() => void change({ op: "mute", package: pkg, muted: false }, "Unmuted.")}>Unmute</button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
