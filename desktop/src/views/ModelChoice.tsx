import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import { getModelChoices, loadModel, selectModel } from "../modelApi";
import type { ModelChoices } from "../modelApi";
import type { ModelInfo } from "../types";

export default function ModelChoice({ client, models, onLoad }: {
  client: JarvisClient;
  models: ModelInfo | null;
  onLoad: () => void;
}) {
  const [choices, setChoices] = useState<ModelChoices | null>(null);
  const [busy, setBusy] = useState<"select" | "load" | null>(null);
  const [readError, setReadError] = useState("");
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    if (busy) return;
    let active = true;
    getModelChoices(client).then((next) => {
      if (!active) return;
      setChoices(next);
      setReadError("");
    }).catch((error) => {
      if (active) setReadError(error instanceof Error ? error.message : String(error));
    });
    return () => { active = false; };
  }, [client, models, busy]);

  async function change(action: "select" | "load", model: string) {
    setBusy(action);
    setActionError("");
    try {
      if (action === "select") {
        const { selected } = await selectModel(client, model);
        setChoices((current) => current && { ...current, selected });
      } else {
        await loadModel(client, model);
        onLoad();
      }
    } catch (error) {
      setActionError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="card">
      <h2>Fast brain (Ollama)</h2>
      {readError ? <p role="alert" className="error">{readError}</p> : !choices ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <p>Selected: {choices.selected}</p>
          {choices.options.length === 0 && <p>No approved models installed.</p>}
          <ul className="plain-list">
            {choices.options.map(({ name, vram_mb }) => (
              <li key={name} className="note-row">
                <div>
                  <span className="mono">{name}</span>
                  {vram_mb != null && <p className="muted small">About {(vram_mb / 1024).toFixed(1)} GB GPU memory</p>}
                </div>
                <div>
                  <button disabled={busy !== null || choices.selected === name} aria-label={`Select ${name}`} onClick={() => void change("select", name)}>Select</button>
                  <button disabled={busy !== null || models?.loaded?.some((item) => item.name === name)} aria-label={`Load ${name}`} onClick={() => void change("load", name)}>Load</button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      {busy && <p role="status">{busy === "load" ? "Loading model…" : "Saving selection…"}</p>}
      {actionError && <p role="alert" className="error">{actionError}</p>}
    </section>
  );
}
