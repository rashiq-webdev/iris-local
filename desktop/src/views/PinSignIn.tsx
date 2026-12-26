import { useEffect, useState } from "react";
import { ApiError, type JarvisClient } from "../api";
import type { PinAccess } from "../types";
import { BRAND } from "../branding";

/** Signing in with the call PIN from another device: on or off, and what such a browser may do. */
export default function PinSignIn({ client }: { client: JarvisClient }) {
  const [access, setAccess] = useState<PinAccess | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [pin, setPin] = useState("");

  useEffect(() => {
    client.pinAccess().then(setAccess).catch((error) => {
      if (error instanceof ApiError && error.status === 404) return;  // an older server: nothing to show
      setNote(error instanceof Error ? error.message : String(error));
    });
  }, []);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    try {
      await work();
      setNote("");
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  const change = (next: { remote_sign_in?: boolean; grants?: string[] }) => run(async () => setAccess(await client.setPinAccess(next)));

  const makePin = () => run(async () => {
    setAsking(false);
    setPin((await client.newPin()).pin);
    setAccess(await client.pinAccess());
  });

  if (!access) return note ? <section className="dev-panel"><h2>PIN sign-in</h2><p className="error">{note}</p></section> : null;
  return (
    <section className="dev-panel">
      <div className="dev-spread">
        <h2>PIN sign-in</h2>
        <label className="dev-action">
          <input className="dev-switch" type="checkbox" role="switch" aria-label="Sign in with the PIN from other devices" disabled={busy}
            checked={access.remote_sign_in} onChange={(event) => void change({ remote_sign_in: event.target.checked })} />
          {access.remote_sign_in ? " On" : " Off"}
        </label>
      </div>
      <p className="dev-caption">
        Lets a browser on another device open {BRAND.assistant} with your call PIN. Paired phones and this PC don't need it.
      </p>
      {access.suggest_off && (
        <p className="dev-caption"><strong>You can turn this off now.</strong> Your phone is paired with its own security key, which is safer than a PIN.</p>
      )}
      {access.remote_sign_in && (
        <fieldset disabled={busy}>
          <legend className="small">A browser signed in with the PIN may:</legend>
          {Object.entries(access.choices).map(([key, label]) => (
            <label key={key} className="small" style={{ display: "block" }}>
              <input type="checkbox" checked={access.grants.includes(key)} onChange={(event) => void change({
                grants: event.target.checked ? [...access.grants, key] : access.grants.filter((item) => item !== key),
              })} />{" "}{label}
            </label>
          ))}
          <p className="dev-caption">It can say no to a waiting action, but never approve one. That needs this PC or a paired phone.</p>
        </fieldset>
      )}
      {access.locked && access.locked.length > 0 && (
        <div>
          <p className="dev-caption"><strong>Too many wrong PINs.</strong> Waiting before another try: {access.locked.map((item) => item.who).join(", ")}.</p>
          <button disabled={busy} onClick={() => void run(async () => setAccess(await client.unlockPin()))}>Let them try again</button>
        </div>
      )}
      {access.short_pin && !asking && (
        <p className="dev-caption"><strong>Your call PIN is short.</strong> A new one has 8 digits and is much harder to guess.</p>
      )}
      {asking ? (
        <div role="group" aria-label="Confirm a new PIN">
          <p className="dev-caption">A new PIN unpairs every phone and signs out every browser. You will have to pair your phones again.</p>
          <button className="danger" disabled={busy} onClick={() => void makePin()}>Make a new PIN and unpair</button>{" "}
          <button disabled={busy} onClick={() => setAsking(false)}>Keep the PIN</button>
        </div>
      ) : access.short_pin !== undefined && <button disabled={busy} onClick={() => setAsking(true)}>Make a new PIN…</button>}
      {pin && <p>Your new call PIN: <strong className="mono" aria-label="New call PIN">{pin}</strong></p>}
      {note && <p className="error">{note}</p>}
    </section>
  );
}
