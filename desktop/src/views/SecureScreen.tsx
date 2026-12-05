import { useEffect, useState } from "react";

import { confirmAsk } from "../ui/ask";
import type { JarvisClient } from "../api";

export type SecureScreenStatus = { on: boolean; installed: boolean };

export function describe(status: SecureScreenStatus) {
  if (!status.installed) {
    const how = "The PC's unlock helper is not set up for this yet. Run scripts\\setup-unlock.ps1 -Update once (it asks for administrator approval).";
    return status.on ? "The switch is on, but nothing is shown. " + how : how;
  }
  return status.on
    ? "On. A paired phone that has this permission (Devices) can see the lock screen and Windows permission prompts, view only."
    : "Off. Nothing about the lock screen is shown on any phone.";
}

export default function SecureScreen({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<SecureScreenStatus | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    try {
      setStatus(await client.secureScreen());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function change(on: boolean) {
    // The value comes from the event before any await (React resets a controlled checkbox during one).
    if (on && !await confirmAsk(
      "Let a paired phone see this PC's lock screen and Windows permission (UAC) prompts? It is view only: nothing can be " +
      "typed or clicked there. It can show a PIN or password field while you type, and any program running as you could also " +
      "ask the unlock helper for that picture. You also have to give each phone the permission under Devices.",
      { title: "Show the lock screen on a phone", action: "Turn on" },
    )) return;
    setBusy(true);
    try {
      await client.setSecureScreen(on, on);
      setMessage("");
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  if (!status) return message ? <p className="settings-message">{message}</p> : null;
  return (
    <section className="card">
      <h2>Lock screen on your phone</h2>
      <label className="option toggle settings-switch">
        <input type="checkbox" checked={status.on} disabled={busy || (!status.installed && !status.on)}
          onChange={(event) => { const on = event.target.checked; void change(on); }} />
        <span><strong>Show the lock screen and permission prompts</strong>
          <span className="muted small"> View only, one picture a second, only while the PC is locked or Windows is asking for permission.</span></span>
      </label>
      <p className="muted small">{describe(status)}</p>
      {message && <p className="settings-message">{message}</p>}
    </section>
  );
}
