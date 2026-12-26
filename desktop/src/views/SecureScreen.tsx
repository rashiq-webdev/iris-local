import { useEffect, useState } from "react";

import { confirmAsk } from "../ui/ask";
import type { JarvisClient } from "../api";
import { BRAND } from "../branding";

export type SecureScreenStatus = { on: boolean; installed: boolean; control?: boolean; helper?: "running" | "stopped" | "missing";
  /** False: this version does not include the unlock helper (the public download), so there is nothing to set up. */
  can_set_up?: boolean };

export function describe(status: SecureScreenStatus) {
  if (!status.installed || status.helper === "missing") {
    const how = "The PC's unlock helper is not set up (or was lost). Press Set up unlock below: Windows asks for administrator approval once.";
    return status.on ? "The switch is on, but nothing is shown. " + how : how;
  }
  return status.on
    ? "On. A paired phone that has this permission (Devices) can see the lock screen and Windows permission prompts, view only."
    : "Off. Nothing about the lock screen is shown on any phone.";
}

export function describeControl(status: SecureScreenStatus) {
  if (!status.on) return "Turn on showing the lock screen first.";
  return status.control
    ? `On. A phone can tap and type on the lock screen only if an administrator enrolled it (press Enrol a phone below) AND you gave it the control permission under Devices. Every tap is signed by the phone. Removing a phone in ${BRAND.assistant} does not remove its enrolment: press Remove a phone too.`
    : "Off. No phone can tap or type on the lock screen.";
}

export default function SecureScreen({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<SecureScreenStatus | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function setupHelper() {
    if (!await confirmAsk(
      `${BRAND.assistant} installs a small helper that runs as the Windows system account, so it can type your saved PIN on the lock screen and show it to your paired phone. ` +
      "Windows will ask for administrator approval. The first time, you also type your Windows PIN in the window that opens (it is stored encrypted for the helper only, never shown, logged or sent anywhere).",
      { title: "Set up unlock", action: "Continue" },
    )) return;
    setBusy(true);
    try {
      const result = await client.setupUnlock();
      setMessage(result.detail);
      window.setTimeout(() => { void load(); }, 15000);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function enrol(remove: boolean, showKey = false) {
    if (!await confirmAsk(
      showKey
        ? "Windows asks for administrator approval, then a window prints the fingerprint of this PC's lock screen typing key. Trust the key on your phone (Lock screen control) only if it shows exactly the same. A PIN typed on a Windows prompt is encrypted to that key."
        : remove
        ? "Remove a phone from the PC's list of phones that may tap on the lock screen? Windows asks for administrator approval."
        : "Windows asks for administrator approval, then a window asks for the fingerprint your phone shows (Lock screen control, in the " +
          `${BRAND.assistant} app). You type it yourself: that proves you are looking at that phone. Nothing is enrolled without both.`,
      { title: showKey ? "Show typing key" : remove ? "Remove a phone" : "Enrol a phone", action: "Continue" },
    )) return;
    setBusy(true);
    try {
      const result = await client.enrolPhone(remove, showKey);
      setMessage(result.detail);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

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

  async function changeControl(on: boolean) {
    // The value comes from the event before any await (React resets a controlled checkbox during one).
    if (on && !await confirmAsk(
      "Let an enrolled phone tap and type on this PC's lock screen and Windows permission (UAC) prompts, like AnyDesk? " +
      "Every tap and key must be signed by the phone's own key, and only a phone an administrator enrolled here can do it, so " +
      `a program running without administrator rights on this PC cannot fake one. It can type a password or PIN: you type it yourself on the phone, and ${BRAND.assistant} ` +
      "never saves or logs it. Anyone holding your unlocked, enrolled phone could unlock this PC or approve an administrator prompt.",
      { title: "Control the lock screen from a phone", action: "Turn on" },
    )) return;
    setBusy(true);
    try {
      await client.setSecureScreenControl(on, on);
      setMessage("");
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  if (!status) return message ? <p className="settings-message">{message}</p> : null;
  if (!status.installed && !status.on && status.can_set_up === false) return null;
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
      {(!status.installed || status.helper !== "running") && (
        <p><button type="button" className="button" disabled={busy} onClick={() => { void setupHelper(); }}>
          {status.installed && status.helper ? "Repair unlock" : "Set up unlock"}</button></p>
      )}
      <label className="option toggle settings-switch">
        <input type="checkbox" checked={status.control === true} disabled={busy || (!status.on && status.control !== true)}
          onChange={(event) => { const on = event.target.checked; void changeControl(on); }} />
        <span><strong>Let an enrolled phone tap and type there</strong>
          <span className="muted small"> Every tap is signed by the phone itself; needs a one-time administrator enrolment.</span></span>
      </label>
      <p className="muted small">{describeControl(status)}</p>
      {status.installed && status.helper !== "missing" && (
        <p>
          <button type="button" className="button" disabled={busy} onClick={() => { void enrol(false); }}>Enrol a phone</button>{" "}
          <button type="button" className="button" disabled={busy} onClick={() => { void enrol(true); }}>Remove a phone</button>{" "}
          <button type="button" className="button" disabled={busy} onClick={() => { void enrol(false, true); }}>Show typing key</button>
        </p>
      )}
      {message && <p className="settings-message">{message}</p>}
    </section>
  );
}
