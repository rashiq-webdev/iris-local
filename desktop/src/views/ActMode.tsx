import { useEffect, useState } from "react";

import { confirmAsk } from "../ui/ask";
import type { JarvisClient } from "../api";
import { BRAND } from "../branding";

export type ActModeId = "drive" | "background" | "guide" | "dry_run";
export type ActModeStatus = {
  act_mode: ActModeId;
  effective: ActModeId;
  note: string;
  legacy: { dry_run: boolean; guide_mode: boolean };
  drive_consent: { required: boolean; granted: boolean };
  modes: { id: ActModeId; text: string }[];
};

const LABELS: Record<ActModeId, string> = {
  drive: "Drive",
  background: "Background",
  guide: "Guide",
  dry_run: "Dry run",
};
const ORDER: ActModeId[] = ["drive", "background", "guide", "dry_run"];

export function describe(status: ActModeStatus) {
  if (status.effective === status.act_mode) return `Acting now: ${LABELS[status.effective]}.`;
  return `Chosen: ${LABELS[status.act_mode]}. Acting now: ${LABELS[status.effective]}${status.note ? ` (${status.note}.)` : "."}`;
}

export default function ActMode({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<ActModeStatus | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        setStatus(await client.actMode());
      } catch (error) {
        setMessage(error instanceof Error ? error.message : String(error));
      }
    })();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function choose(mode: ActModeId) {
    // Drive uses the real mouse and keyboard: say so and ask once. The choice is a plain argument (nothing read from the event after an await).
    if (mode === "drive" && !await confirmAsk(
      `Let ${BRAND.assistant} use your real mouse and keyboard? It will move the pointer and take focus while it works. ` +
      "You can switch back at any time, and Esc twice or the emergency stop ends it.",
      { title: "Drive mode", action: "Use Drive" },
    )) return;
    try {
      setStatus(await client.setActMode(mode, mode === "drive"));
      setMessage("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  if (!status) return message ? <p className="settings-message">{message}</p> : null;
  const text = new Map(status.modes.map((mode) => [mode.id, mode.text]));
  return (
    <section className="card">
      <h2>Acting mode</h2>
      <p className="muted small">How {BRAND.assistant} acts on your screen.</p>
      <div className="settings-options">
        {ORDER.map((id) => (
          <label key={id} className={status.act_mode === id ? "option on" : "option"}>
            <input type="radio" name="act-mode" checked={status.act_mode === id} onChange={() => void choose(id)} />
            <span><strong>{LABELS[id]}</strong><span className="muted small"> {text.get(id)}</span></span>
          </label>
        ))}
      </div>
      <p className="muted small" role="status">{describe(status)}</p>
      {message && <p className="settings-message">{message}</p>}
    </section>
  );
}
