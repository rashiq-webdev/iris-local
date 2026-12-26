import "./ConnectAlt.css";
import Loading from "../ui/Loading";
import RefreshButton from "../ui/RefreshButton";
import { useEffect, useId, useState } from "react";
import type { JarvisClient } from "../api";
import type { AddressCheck, AltCheck, AltGenerated, AltStatus, CertificateStatus, CheckState, PhoneAddress, PhoneAddresses } from "../types";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

function message(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function qrSrc(svg: string) {
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

const STATE_WORDS: Record<CheckState, string> = { ok: "OK", warn: "Check this", fail: "Not working", unknown: "Can't tell" };

/** A state is always words as well as color. */
function StateBadge({ state }: { state: CheckState }) {
  return <span className={`alt-state alt-${state}`}>{STATE_WORDS[state]}</span>;
}

function CopyButton({ text, label, onNote }: { text: string; label: string; onNote: (note: string) => void }) {
  return (
    <button type="button" aria-label={label} onClick={async () => {
      try {
        await navigator.clipboard.writeText(text);
        onNote("Copied.");
      } catch {
        onNote("Couldn't copy: select the text instead.");
      }
    }}>Copy</button>
  );
}

/** The private-VPN listener's certificate: days left, whether the DuckDNS token is stored, the last renewal result. */
function CertificateLine({ cert }: { cert: CertificateStatus }) {
  const days = cert.days_left;
  const level: CheckState = !cert.present || (days !== null && days < 0) ? "fail" : days !== null && days <= 7 ? "fail"
    : cert.due || !cert.token_stored ? "warn" : "ok";
  return (
    <div className="alt-cert" role="status" aria-label="Certificate renewal">
      <p className="small">
        <StateBadge state={level} /> <strong>Certificate {cert.domain}</strong>{" "}
        {cert.present && days !== null
          ? (days < 0 ? `expired ${-days} days ago (${cert.expires})` : `${days} days left (expires ${cert.expires})`)
          : (cert.problem || "not found")}
      </p>
      <p className="small">
        Renewal: {cert.token_stored
          ? <span>token stored, renews on its own when {cert.renew_days} or fewer days are left.</span>
          : <span><strong>Token not stored.</strong> To let it renew, choose WireGuard + DuckDNS and save your DuckDNS name and token there.</span>}
        {" "}Last renewal check: {cert.last ? `${cert.last.at.replace("T", " ")}, ${cert.last.message}` : "never."}
      </p>
    </div>
  );
}

const METHODS = [
  { id: "tailscale", label: "Tailscale", badge: "Recommended",
    text: "The easiest and safest for most people. No router changes, nothing opened to the internet." },
  { id: "wireguard", label: "WireGuard + DuckDNS", badge: "Advanced",
    text: "You forward one UDP port on your router and keep a free DuckDNS name up to date. Choose this only if Tailscale can't be used." },
] as const;

type MethodId = typeof METHODS[number]["id"];

export function OtherWaysPanel({ client }: { client: JarvisClient }) {
  const [method, setMethod] = useState<MethodId>("tailscale");
  const [status, setStatus] = useState<AltStatus | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [token, setToken] = useState("");
  const [port, setPort] = useState("51820");
  const [made, setMade] = useState<AltGenerated | null>(null);
  const [showText, setShowText] = useState(false);
  const [check, setCheck] = useState<AltCheck | null>(null);
  const groupId = useId();

  async function refresh() {
    try {
      const next = await client.altStatus();
      setStatus(next);
      setName((current) => current || next.duckdns.subdomain);
      setPort(String(next.wireguard.port));
    } catch (error) {
      setNote(message(error));
    }
  }

  useEffect(() => { void refresh(); }, []);
  // The phone's config holds a private key: it lives only in this component's memory (never stored) and goes with it.

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setNote("");
    try {
      await work();
    } catch (error) {
      setNote(message(error));
    } finally {
      setBusy(false);
    }
  }

  const saveDuckdns = () => run(async () => {
    await client.altDuckdns({ subdomain: name, ...(token ? { token } : {}) });
    setToken("");
    setNote(token ? "Saved. The token is kept in Windows Credential Manager and is never shown again." : "Saved.");
    await refresh();
  });

  const setUpdater = (updater: boolean) => run(async () => {
    const reply = await client.altDuckdns({ updater, update_now: updater });
    setNote(reply.update ? (reply.update.ok ? "DuckDNS is up to date." : reply.update.message) : "Updater turned off.");
    await refresh();
  });

  const updateNow = () => run(async () => {
    const reply = await client.altDuckdns({ update_now: true });
    setNote(reply.update?.ok ? "DuckDNS is up to date." : reply.update?.message ?? "");
    await refresh();
  });

  const forget = () => run(async () => {
    if (!await confirmAsk("Remove the DuckDNS token from this PC? The name stays, but it will stop being kept up to date.",
      { title: "Remove token", action: "Remove" })) return;
    await client.altForget();
    setNote("Token removed.");
    await refresh();
  });

  const generate = () => run(async () => {
    const again = !!status?.wireguard.generated;
    if (!await confirmAsk(
      again ? "Make new keys? The phone config you made before stops working, and you need to add the new tunnel file in WireGuard on this PC and scan the new QR code on the phone."
        : `Make the WireGuard keys now? ${BRAND.assistant} saves this PC's half on this PC (only your Windows user can read it) and shows the phone's half once, as a QR code.`,
      { title: "WireGuard keys", action: again ? "Make new keys" : "Make keys" })) return;
    setMade(await client.altGenerate(Number(port)));
    setShowText(false);
    await refresh();
  });

  const runCheck = () => run(async () => {
    setCheck(await client.altCheck());
  });

  const w = status?.wireguard;
  const d = status?.duckdns;

  return (
    <section className="dev-panel alt-panel" aria-labelledby={`${groupId}-title`}>
      <div className="dev-spread">
        <h2 id={`${groupId}-title`}>Other ways to connect</h2>
      </div>
      <p className="dev-caption">Pick how your phone reaches this PC when you are away from home.</p>
      <div role="radiogroup" aria-label="Connection method" className="alt-methods">
        {METHODS.map((item) => (
          <label key={item.id} className={`alt-method${method === item.id ? " alt-selected" : ""}`}>
            <input type="radio" name={`${groupId}-method`} value={item.id} checked={method === item.id}
              onChange={() => setMethod(item.id)} />
            <span className="alt-method-text">
              <strong>{item.label}</strong> <span className="alt-badge">{item.badge}</span>
              <span className="dev-caption">{item.text}</span>
            </span>
          </label>
        ))}
      </div>

      {method === "tailscale" && (
        <p className="small">
          Use the <strong>Phone access</strong> panel above: it shows this PC's Tailscale address and the steps still missing.
          {status?.methods[0].ready ? " Tailscale is ready on this PC." : ""}
        </p>
      )}

      {method === "wireguard" && (
        <ol className="alt-steps">
          <li>
            <h3>1. Your DuckDNS name and token</h3>
            <p className="small">Make a free name at DuckDNS (a different one from any name you use for the private-VPN listener).
              Type just the part before the dot. The token is on the same page.</p>
            <div className="alt-fields">
              <label>DuckDNS name
                <input value={name} onChange={(event) => setName(event.target.value)} placeholder="my-home" autoComplete="off" spellCheck={false} />
              </label>
              <label>Token {d?.token_stored ? "(stored; type a new one to replace it)" : ""}
                <input type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" spellCheck={false} />
              </label>
              <button className="primary" disabled={busy || !name} onClick={() => void saveDuckdns()}>Save</button>
              {d?.token_stored && <button disabled={busy} onClick={() => void forget()}>Remove token</button>}
            </div>
            <p className="dev-caption">The token goes into Windows Credential Manager only. It is never written to a file or shown again.
              Treat it like a password; you can make a new one on the DuckDNS page at any time.</p>
          </li>
          <li>
            <h3>2. Keep the name pointing at your home</h3>
            <label className="dev-action">
              <input className="dev-switch" type="checkbox" role="switch" checked={!!d?.updater} disabled={busy || !d?.token_stored || !d?.subdomain}
                onChange={(event) => void setUpdater(event.target.checked)} />
              {d?.updater ? " Updating every 5 minutes" : " Updater off"}
            </label>
            <button disabled={busy || !d?.token_stored} onClick={() => void updateNow()}>Update now</button>
            {d?.last_update && <p className="dev-caption">Last update {d.last_update.at.replace("T", " ")}: {d.last_update.ok ? "OK" : "failed"}.
              It runs while {BRAND.assistant} is running.</p>}
          </li>
          <li>
            <h3>3. Make the tunnel keys</h3>
            <div className="alt-fields">
              <label>UDP port
                <input inputMode="numeric" value={port} onChange={(event) => setPort(event.target.value.replace(/\D/g, ""))} />
              </label>
              <button className="primary" disabled={busy || !d?.subdomain} onClick={() => void generate()}>
                {w?.generated ? "Make new keys" : "Make keys"}
              </button>
            </div>
            {w?.generated && (
              <div className="small">
                <p>This PC's tunnel file ({w.tunnel}) is saved here, readable only by your Windows user:</p>
                <div className="dev-actions"><code className="dev-address" aria-label="Tunnel file path">{w.conf_path}</code>
                  <CopyButton text={w.conf_path} label="Copy the tunnel file path" onNote={setNote} /></div>
                <p>{w.installed ? "In WireGuard on this PC choose Add Tunnel, pick that file, then Activate."
                  : "Install WireGuard for Windows from wireguard.com first, then Add Tunnel, pick that file, then Activate."}</p>
              </div>
            )}
            {made && (
              <div className="alt-phone" role="group" aria-label="Phone config, shown once">
                <p className="small"><strong>Scan this once with the WireGuard app on your phone.</strong> It holds the phone's private key,
                  so it is shown only now and there is no copy button on purpose. Closing it removes it from this screen.</p>
                {made.qr_svg && <img className="pair-qr" alt="WireGuard phone config QR code" src={qrSrc(made.qr_svg)} />}
                <div className="dev-actions">
                  <button onClick={() => setShowText((value) => !value)} aria-expanded={showText}>{showText ? "Hide text" : "Show as text"}</button>
                  <button onClick={() => { setMade(null); setShowText(false); }}>Close</button>
                </div>
                {showText && <textarea className="alt-config" readOnly rows={12} value={made.phone_config} aria-label="Phone WireGuard config" />}
              </div>
            )}
          </li>
          <li>
            <h3>4. Forward the port on your router</h3>
            <p className="small">{status?.router.text}</p>
            <div className="dev-actions">
              {status?.router.lan_ip && <><code className="dev-address" aria-label="This PC's home network address">{status.router.lan_ip}</code>
                <CopyButton text={status.router.lan_ip} label="Copy this PC's home network address" onNote={setNote} /></>}
              <code className="dev-address" aria-label="UDP port">{status?.router.protocol} {status?.router.port}</code>
              <CopyButton text={String(status?.router.port ?? "")} label="Copy the port number" onNote={setNote} />
            </div>
            <p className="dev-caption">{BRAND.assistant} never changes your router. If your internet provider shares one address between many
              homes, port forwarding can't work: use Tailscale instead.</p>
          </li>
          <li>
            <h3>5. On the phone, then check</h3>
            <p className="small">Install the official WireGuard app, choose Add tunnel, scan the QR code from step 3, and turn it on while the phone
              is on mobile data. Then press Check.</p>
            <button className="primary" disabled={busy} onClick={() => void runCheck()}>Check</button>
            {check && (
              <div className="alt-check" aria-live="polite">
                <ul>
                  {check.rows.map((row) => (
                    <li key={row.id}>
                      <StateBadge state={row.state} /> <strong>{row.label}</strong>
                      <span className="small"> {row.detail}</span>
                      {row.fix && row.state !== "ok" && <span className="dev-caption">What to do: {row.fix}</span>}
                    </li>
                  ))}
                </ul>
                <h4>Not checked from this PC</h4>
                <ul className="small">{check.not_verified.map((item) => <li key={item}>{item}</li>)}</ul>
              </div>
            )}
            <p className="dev-caption">Turning the tunnel on only gives the phone a private road to this PC. For the {BRAND.assistant} app to use it you
              also need the private-VPN listener (a second DuckDNS name for the tunnel address, with a certificate) and a phone already paired over
              Tailscale. See Help: Connect over your own WireGuard.</p>
          </li>
        </ol>
      )}
      {status?.certificate && status.certificate.domain && <CertificateLine cert={status.certificate} />}
      <p className="dev-caption" aria-live="polite">{note}</p>
    </section>
  );
}

const PAIR_WORDS: Record<PhoneAddress["pair_here"], string> = { yes: "Pair here: yes", no: "Pair here: no", check: "Pair here: press Check" };

const MODE_WORDS: Record<Exclude<PhoneAddress["pair_mode"], "">, string> = {
  ca: "normal certificate",
  pinned: "this PC's own certificate, pinned by its fingerprint",
};

/** What the entry says about pairing, with the result of Check applied (a custom address only learns it there). */
function pairing(item: PhoneAddress, result: AddressCheck | "busy" | undefined) {
  const live = result && result !== "busy" && result.pair_here ? result : null;
  return {
    here: live?.pair_here ?? item.pair_here,
    mode: live?.pair_mode ?? item.pair_mode,
    code: live?.check_code ?? item.check_code,
    qr: live ? live.qr_svg ?? "" : item.qr_svg,
  };
}

export function PhoneAddressesPanel({ client }: { client: JarvisClient }) {
  const [list, setList] = useState<PhoneAddresses | null>(null);
  const [checks, setChecks] = useState<Record<string, AddressCheck | "busy">>({});
  const [shown, setShown] = useState<string | null>(null);
  const [custom, setCustom] = useState("");
  const [note, setNote] = useState("");
  const inputId = useId();

  async function load() {
    try {
      setList(await client.phoneAddresses());
      return true;
    } catch (error) {
      setNote(message(error));
      return false;
    }
  }

  useEffect(() => { void load(); }, []);

  async function checkOne(id: string) {
    setChecks((current) => ({ ...current, [id]: "busy" }));
    try {
      const result = await client.checkPhoneAddress(id);
      setChecks((current) => ({ ...current, [id]: result }));
    } catch (error) {
      setChecks((current) => ({ ...current, [id]: { id, state: "unknown", detail: message(error) } }));
    }
  }

  async function change(action: "add" | "remove", address: string) {
    setNote("");
    try {
      await client.customPhoneAddress(action, address);
      if (action === "add") setCustom("");
      await load();
    } catch (error) {
      setNote(message(error));
    }
  }

  return (
    <section className="dev-panel alt-panel" aria-labelledby={`${inputId}-title`}>
      <div className="dev-spread">
        <h2 id={`${inputId}-title`}>Phone addresses</h2>
        <RefreshButton onRefresh={() => { setNote(""); return load(); }} />
      </div>
      <p className="dev-caption">Every address this PC can be reached at, and whether the {BRAND.assistant} app can be given it. The app takes one
        address and pairs there with the 6-digit code, at any address marked Pair here: yes. Scan an address's QR code with the app: it
        carries the address and this PC's certificate fingerprint (never a code), so nothing in the middle can pose as the PC. If you type
        the home Wi-Fi address instead, the phone shows a check code to compare with the one in Pair a device. After pairing the phone learns
        the other addresses by itself, so switching among them keeps the pairing; if the in-tunnel name isn't offered yet, close and reopen{" "}
        {BRAND.assistant} on the phone once.</p>
      {!list && !note && <Loading />}
      <ul className="alt-addresses">
        {list?.addresses.map((item) => {
          const result = checks[item.id];
          const pair = pairing(item, result);
          return (
            <li key={item.id}>
              <div className="dev-spread">
                <strong>{item.label}</strong>
                <span className="alt-badge">{PAIR_WORDS[pair.here]}</span>
              </div>
              {pair.here === "yes" && pair.mode && <p className="dev-caption">Trusted by: {MODE_WORDS[pair.mode]}.
                {pair.code && <> Check code: <strong className="mono">{pair.code}</strong></>}</p>}
              {item.address ? (
                <div className="dev-actions">
                  <code className="dev-address" aria-label={`${item.label} address`}>{item.address}</code>
                  <CopyButton text={item.address} label={`Copy ${item.label} address`} onNote={setNote} />
                  {pair.qr && <button aria-expanded={shown === item.id} onClick={() => setShown(shown === item.id ? null : item.id)}>QR</button>}
                  <button disabled={result === "busy"} onClick={() => void checkOne(item.id)}>Check</button>
                  {item.custom && <button aria-label={`Remove ${item.address}`} onClick={() => void change("remove", item.address)}>Remove</button>}
                </div>
              ) : <p className="muted small">Not available.</p>}
              <p className="dev-caption">{item.why}</p>
              {shown === item.id && pair.qr && <img className="pair-qr" alt={`QR code for ${item.address}`} src={qrSrc(pair.qr)} />}
              <div aria-live="polite">
                {result === "busy" && <p className="small muted">Checking…</p>}
                {result && result !== "busy" && <p className="small"><StateBadge state={result.state} /> {result.detail}</p>}
              </div>
            </li>
          );
        })}
      </ul>
      <form className="alt-fields" onSubmit={(event) => { event.preventDefault(); void change("add", custom); }}>
        <label htmlFor={`${inputId}-add`}>Add an address
          <input id={`${inputId}-add`} className="field" value={custom} onChange={(event) => setCustom(event.target.value)}
            placeholder="my-pc.example.net:8443" autoComplete="off" spellCheck={false} />
        </label>
        <button type="submit" disabled={!custom.trim()}>Add</button>
      </form>
      {list?.notes.map((text) => <p key={text} className="dev-caption">{text}</p>)}
      <p className="dev-caption" aria-live="polite">{note}</p>
    </section>
  );
}
