import { useEffect, useState } from "react";

import { confirmAsk } from "../ui/ask";
import type { JarvisClient } from "../api";
import { BRAND } from "../branding";

type Engine = "python" | "auto" | "rust";
export type VideoEngineStatus = {
  engine: Engine; accepted: boolean; installed: boolean; capable: boolean; using: "python" | "rust"; reason: string;
};

const CHOICES: { id: Engine; label: string; text: string }[] = [
  { id: "python", label: "Python (default)", text: "The long-tested worker. Always available." },
  { id: "auto", label: "Native when ready",
    text: "Uses the faster Rust worker when it is installed and passes its checks, and Python otherwise." },
  { id: "rust", label: "Native only if possible",
    text: "Tries the Rust worker first; still falls back to Python if it cannot start." },
];

export function describe(status: VideoEngineStatus) {
  const native = !status.installed ? "The native worker is not installed on this PC."
    : status.capable ? "The native worker is installed and verified." : "The native worker is installed but failed its checks.";
  return `Streaming now uses: ${status.using === "rust" ? "native (Rust)" : "Python"}. ${native}`;
}

export default function VideoEngine({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<VideoEngineStatus | null>(null);
  const [message, setMessage] = useState("");

  async function load() {
    try {
      setStatus(await client.videoEngine());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function choose(engine: Engine) {
    // Read nothing from the event after an await: the choice is a plain argument.
    if (engine !== "python" && !await confirmAsk(
      "Use the native (Rust) screen-video worker? It captures and encodes on the GPU and is faster, but it is newer than the " +
      `Python worker. If it fails before sending a frame ${BRAND.assistant} switches to Python by itself, and you can come back here at any time.`,
      { title: "Native video worker", action: "Use native" },
    )) return;
    try {
      setStatus(await client.setVideoEngine(engine, engine !== "python"));
      setMessage("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  if (!status) return message ? <p className="settings-message">{message}</p> : null;
  return (
    <section className="card">
      <details className="settings-fold" open={status.engine !== "python" || undefined}>
      <summary>
        <h2>Screen video engine</h2>
        <span className="muted small">Advanced: how the PC screen is sent to your phone. Most people never change this.
          Now: {CHOICES.find((choice) => choice.id === status.engine)?.label ?? status.engine}.</span>
      </summary>
      <div className="settings-options">
        {CHOICES.map((choice) => (
          <label key={choice.id} className={status.engine === choice.id ? "option on" : "option"}>
            <input type="radio" name="video-engine" checked={status.engine === choice.id}
              onChange={() => void choose(choice.id)} />
            <span><strong>{choice.label}</strong><span className="muted small"> {choice.text}</span></span>
          </label>
        ))}
      </div>
      <p className="muted small">{describe(status)}{status.reason ? ` (${status.reason}.)` : ""}</p>
      {message && <p className="settings-message">{message}</p>}
      </details>
    </section>
  );
}
