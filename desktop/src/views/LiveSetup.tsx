import "./AiHub.css";
import "./LiveSetup.css";
import { useCallback, useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import { changeLiveSetup, getLiveSetup, type LiveAction, type LiveComponent, type LiveSetupStatus } from "../liveSetup";
import { confirmAsk } from "../ui/ask";
import { Bar, Chip } from "./AiHub";
import { BRAND } from "../branding";

const message = (e: unknown) => e instanceof Error ? e.message : String(e);
const POLL_MS = 1500;

const COMPONENT_LABEL: Record<string, string> = { server: "LiveKit server", packages: "Voice packages", config: "Configuration" };

function chip(part: LiveComponent) {
  if (part.state === "verified") return <Chip tone="ok">Verified{part.origin === "other" ? " (already on this PC)" : ""}</Chip>;
  if (part.state === "present") return <Chip tone="ok">Installed{part.origin === "other" ? " (already on this PC)" : ""}</Chip>;
  if (part.state === "mismatch") return <Chip tone="danger">Does not match</Chip>;
  return <Chip>Not installed</Chip>;
}

/** Jarvis Live's optional setup: what will be downloaded, then Set up / Cancel / Remove with live progress.
 *  `onboarding` adds the first-run Skip/Continue buttons. Nothing downloads until the user confirms. */
export default function LiveSetup({ client, onboarding, onDone }: {
  client: Pick<JarvisClient, "request">;
  onboarding?: boolean;
  onDone?: () => void;
}) {
  const [status, setStatus] = useState<LiveSetupStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    try {
      const next = await getLiveSetup(client);
      if (!alive.current) return;
      setStatus(next);
      setError("");
    } catch (reason) {
      if (alive.current) setError(message(reason));
    }
  }, [client]);

  useEffect(() => {
    alive.current = true;
    void refresh();
    return () => { alive.current = false; };
  }, [refresh]);

  const running = status?.job.phase === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(timer);
  }, [running, refresh]);

  async function act(action: LiveAction) {
    setBusy(true);
    setError("");
    try {
      await changeLiveSetup(client, action);
      await refresh();
    } catch (reason) {
      setError(message(reason));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  async function begin() {
    const ok = await confirmAsk(
      `Download and set up ${BRAND.live}? ${BRAND.assistant} will download the LiveKit server (about 20 MB, checked against a fixed `
      + "SHA-256 fingerprint before it is unpacked) and some Python packages from pypi.org (a few hundred MB), into "
      + "their own folders. You can remove it again.",
      { title: `Set up ${BRAND.live}`, action: "Download and set up" },
    );
    if (ok) await act("start");
  }

  async function remove() {
    const ok = await confirmAsk(
      `Remove what ${BRAND.live} setup installed? Only the files it created are deleted.`,
      { title: `Remove ${BRAND.live}`, action: "Remove", danger: true },
    );
    if (ok) await act("remove");
  }

  const job = status?.job;
  const plan = status?.plan;
  const finished = job?.phase === "done" || (status?.ready === true && !running);

  return (
    <section className="live-setup" aria-label={`${BRAND.live} setup`}>
      <h2>{BRAND.live} <Chip tone="accent">Optional</Chip></h2>
      <p>
        Hands-free voice calls with {BRAND.assistant}, on this PC and from your phone. You can skip this and set it up
        later in Settings &gt; Voice.
      </p>

      {!status && !error && <p className="muted" role="status">Checking {BRAND.live}…</p>}

      {plan && (
        <div className="hub-card live-plan">
          <strong>What setup downloads</strong>
          <ul>
            <li>
              The LiveKit server, about 20 MB, from the official LiveKit release on GitHub. {BRAND.assistant} checks its SHA-256
              fingerprint before unpacking it. The server program is not code-signed by LiveKit, so Windows may say so.
            </li>
            <li>The Python packages for the voice agent (pinned versions), from pypi.org, into their own environment. The main {BRAND.assistant} environment is not changed.</li>
          </ul>
          <strong>Licences</strong>
          <ul>{plan.licences.map((text) => <li key={text}>{text}</li>)}</ul>
          <p className="muted small">
            Nothing is bundled with {BRAND.assistant}; it is downloaded only after you confirm. Windows may ask to allow network
            access during the test. You can remove it any time.
          </p>
        </div>
      )}

      {status && (
        <ul className="live-parts" aria-label="Status">
          {(Object.keys(status.components) as (keyof LiveSetupStatus["components"])[]).map((key) => (
            <li key={key}><span>{COMPONENT_LABEL[key]}</span>{chip(status.components[key])}</li>
          ))}
        </ul>
      )}

      {job && job.phase !== "idle" && (
        <div className="live-progress" aria-live="polite">
          {running && <Bar value={job.percent ?? 0} total={100} label={`${BRAND.live} setup progress`} />}
          <ol>
            {(job.steps ?? []).map((step) => (
              <li key={step.id} data-state={step.state}>
                {step.label}{step.state === "done" ? " ✓" : step.state === "failed" ? " ✕" : step.state === "running" ? "…" : ""}
              </li>
            ))}
          </ol>
          {running && job.detail && <p className="muted small">{job.detail}</p>}
          {job.phase === "done" && <p role="status">{BRAND.live} is set up and tested.</p>}
          {job.phase === "cancelled" && <p role="status">Setup was cancelled. Nothing else was changed.</p>}
          {job.phase === "error" && <p className="error" role="alert">{job.error}</p>}
        </div>
      )}

      {error && <p className="error" role="alert">{error}</p>}
      {status?.enabled && status.removable && (
        <p className="muted small">{BRAND.live} is switched on. Turn it off before removing it.</p>
      )}

      <div className="live-actions">
        {!running && !finished && (
          <button className="primary" disabled={busy || !status} onClick={() => void begin()}>Set up {BRAND.live}</button>
        )}
        {running && <button disabled={busy} onClick={() => void act("cancel")}>Cancel</button>}
        {!running && status?.removable && (
          <button disabled={busy} onClick={() => void remove()}>Remove</button>
        )}
        <button disabled={busy} onClick={() => void refresh()}>Check status</button>
        {onboarding && (
          <button onClick={() => onDone?.()}>
            {running ? "Continue in the background" : finished ? "Continue" : "Skip for now"}
          </button>
        )}
      </div>
    </section>
  );
}
