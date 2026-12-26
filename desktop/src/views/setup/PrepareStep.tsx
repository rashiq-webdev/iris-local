import { useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../../api";
import { changeDownload, getDownloads, getHub } from "../../aiHub";
import type { Download } from "../../aiHub";
import { selectModel } from "../../modelApi";
import { Bar, tag } from "../AiHub";
import { BRAND } from "../../branding";

const message = (e: unknown) => e instanceof Error ? e.message : String(e);

export type Problem = "disk" | "network" | "engine" | "stopped" | "other";

/** The same problem reads the same everywhere (docs/help error taxonomy): a plain sentence and one next action, never
 *  a raw error string or a terminal command. The original text stays available under "Details". */
export function classify(download: Pick<Download, "error" | "state">): { kind: Problem; text: string } {
  const raw = (download.error ?? "").toLowerCase();
  if (!raw && download.state === "cancelled") {
    return { kind: "stopped", text: "The download is stopped. Press Resume to carry on from where it got to." };
  }
  if (/not enough disk|disk space|no space/.test(raw)) {
    return { kind: "disk", text: "There isn't enough free space on this PC for this AI. Free some space, or choose a smaller AI." };
  }
  if (/connect|network|timed? ?out|resolve|unreachable|offline|eof|reset|interrupted/.test(raw)) {
    return { kind: "network", text: "Download paused: no connection. Check your internet, then press Resume. Nothing already downloaded is lost." };
  }
  if (/ollama|engine|refused|11436/.test(raw)) {
    return { kind: "engine", text: `The local AI engine isn't answering. Press Try again. If that doesn't help, restart the PC; setup carries on here.` };
  }
  return { kind: "other", text: "The download didn't finish. Press Try again; it carries on from where it stopped." };
}

/** Step 5, "Prepare your AI": real progress from the server, Stop, Resume (retry from the partial file: Ollama keeps it) and
 *  recovery for the failures a first-time user meets. Nothing here needs a terminal. */
export default function PrepareStep({ client, onDone, onChooseAnother, onSkip }: {
  client: JarvisClient;
  /** The AI is on this PC (and selected). */
  onDone: () => void;
  /** Back to "Choose your AI" (a smaller one, or a different one). */
  onChooseAnother: () => void;
  /** Reflex mode only: carry on without an AI. */
  onSkip: () => void;
}) {
  const [download, setDownload] = useState<Download | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [ready, setReady] = useState(false);
  const [details, setDetails] = useState(false);
  const alive = useRef(true);
  const selected = useRef(false);

  async function refresh() {
    try {
      const next = (await getDownloads(client)).download;
      if (alive.current) setDownload(next);
      return next;
    } catch (error) {
      if (alive.current) setNote(`${BRAND.assistant} couldn't read the download: ${message(error)}`);
      return null;
    }
  }

  useEffect(() => {
    alive.current = true;
    void (async () => {
      const first = await refresh();
      // Nothing downloading: is the model that was chosen already here? (a resumed setup, or "already installed")
      if (first && !first.running && !first.error) {
        try {
          const hub = await getHub(client);
          const chosen = hub.models.find(m => m.id === first.id || tag(m) === first.model) ?? hub.models.find(m => tag(m) === hub.selected);
          if (alive.current && chosen?.installed && first.state !== "cancelled") { setName(chosen.name); setReady(true); }
        } catch { /* the plain "nothing is downloading" screen is still honest */ }
      }
    })();
    return () => { alive.current = false; };
  }, [client]);

  const running = !!download?.running;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void refresh(), 1500);
    return () => clearInterval(timer);
  }, [running]);

  const stopped = !!download && !download.running && (!!download.error || download.state === "cancelled" || download.state === "failed");
  const finished = !!download && !download.running && !stopped && (download.state === "done" || download.already_installed || ready);

  // When the model arrives, make it the everyday AI (the person chose it here; setup says so) once, and say if that failed.
  useEffect(() => {
    if (!finished || selected.current) return;
    selected.current = true;
    void (async () => {
      try {
        const hub = await getHub(client);
        const chosen = hub.models.find(m => m.id === download?.id || tag(m) === download?.model);
        if (chosen) setName(chosen.name);
        if (chosen && hub.selected !== tag(chosen)) await selectModel(client, tag(chosen));
      } catch (error) {
        if (alive.current) setNote(`${BRAND.assistant} couldn't switch to the new AI: ${message(error)} You can pick it later in AI Hub.`);
      }
    })();
  }, [finished]);

  async function act(action: "cancel" | "retry") {
    setBusy(true);
    setNote("");
    try {
      await changeDownload(client, action === "cancel" ? { action } : { action, confirmed: true });
      await refresh();
    } catch (error) {
      setNote(message(error));
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  const percent = download ? download.percent ?? (download.total ? download.completed * 100 / download.total : 0) : 0;
  const problem = stopped && download ? classify(download) : null;
  const title = name || download?.name || download?.model || "your AI";

  return <section className="sw-body" aria-labelledby="sw-prepare-title">
    <h2 id="sw-prepare-title">Prepare your AI</h2>
    {!download && !note && <p role="status">Checking the download…</p>}

    {running && download && <div className="hub-card sw-progress" aria-live="polite">
      <div className="hub-between"><strong>{title}</strong><span>{Math.round(percent)}%</span></div>
      <Bar value={percent} total={100} label="Download progress" />
      <small>{download.state === "verifying" ? "Checking the download…" : "Downloading."} You can close this window: the download carries on, and setup picks up here next time.</small>
      <div className="sw-actions"><button disabled={busy} onClick={() => void act("cancel")}>Stop download</button></div>
    </div>}

    {problem && download && <div className="hub-card sw-problem" role="alert">
      <strong>{title}</strong>
      <p>{problem.text}</p>
      <div className="sw-actions">
        {problem.kind !== "disk" && <button className="primary" disabled={busy} onClick={() => void act("retry")}>
          {problem.kind === "stopped" || problem.kind === "network" ? "Resume" : "Try again"}</button>}
        <button onClick={onChooseAnother}>Choose a smaller AI</button>
        <button onClick={onSkip}>Skip for now</button>
      </div>
      {download.error && <>
        <button className="small-button" aria-expanded={details} onClick={() => setDetails(v => !v)}>Details</button>
        {details && <pre className="setup-log">{download.error}</pre>}
      </>}
    </div>}

    {(finished || ready) && !running && <div className="hub-card sw-ok" role="status">
      <strong>{title} is ready on this PC.</strong>
      <p>It runs on this PC and works offline.</p>
      <div className="sw-actions"><button className="primary" onClick={onDone}>Continue</button></div>
    </div>}

    {download && !running && !stopped && !finished && !ready && <div className="hub-card" role="status">
      <p>Nothing is downloading right now.</p>
      <div className="sw-actions">
        <button className="primary" onClick={onChooseAnother}>Choose an AI</button>
        <button onClick={onSkip}>Skip for now</button>
      </div>
      <p className="muted small">Until an AI is installed, {BRAND.assistant} uses quick commands (Reflex mode): opening apps, setting reminders.</p>
    </div>}
    {note && <p className="error" role="alert">{note}</p>}
  </section>;
}
