import { useEffect, useState } from "react";
import Loading from "../ui/Loading";
import type { JarvisClient } from "../api";
import type { DeepBrainStatus, ModelInfo } from "../types";
import { confirmAsk } from "../ui/ask";
import BrainProfiles from "./BrainProfiles";
import ModelChoice from "./ModelChoice";
import { BRAND } from "../branding";

/** The AI Hub's "Brains" tab (2026-12-02: the separate Models page was folded into the AI Hub; its hardware advice and
 *  install button were replaced by the Hub's recommendations and downloads). Which model Jarvis uses every day, the
 *  models in memory now (Unload), the brains it can use (local and optional cloud) and the Colibri deep brain. */
export default function Models({ client }: { client: JarvisClient }) {
  const [models, setModels] = useState<ModelInfo | null>(null);
  const [note, setNote] = useState("");
  const [deep, setDeep] = useState<DeepBrainStatus | null>(null);
  const [deepError, setDeepError] = useState("");
  const [deepAction, setDeepAction] = useState<"confirm" | "start" | "stop" | null>(null);
  const [deepLoading, setDeepLoading] = useState(true);

  async function refreshDeep() {
    setDeepLoading(true);
    setDeepError("");
    try {
      setDeep(await client.deepBrain());
    } catch (error) {
      setDeepError(error instanceof Error ? error.message : String(error));
    } finally {
      setDeepLoading(false);
    }
  }

  async function changeDeep(action: "start" | "stop") {
    setDeepAction(action === "start" ? "confirm" : "stop");
    try {
      if (action === "start") {
        const confirmed = await confirmAsk(
          "Colibri uses most of this PC's memory while it runs, so other AI and voice can be slow. It can take a few minutes to start.",
          { title: "Start the deep brain?", action: "Start" },
        );
        if (!confirmed) return;
        setDeepAction("start");
      }
      setDeepError("");
      const { running } = await client.setDeepBrain(action);
      setDeep((status) => status && { ...status, running });
    } catch (error) {
      setDeepError(error instanceof Error ? error.message : String(error));
    } finally {
      setDeepAction(null);
    }
  }

  async function refresh() {
    try {
      setModels(await client.models());
      setNote("");
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
    void refreshDeep();
  }, []);

  return (
    <div className="hub-brains">
      {note && <p className="error">{note}</p>}
      <ModelChoice client={client} models={models} onLoad={() => void refresh()} />
      <BrainProfiles client={client} />
      <section className="card">
        <h2>In memory now</h2>
        {!models ? <Loading /> : models.error ? <p className="error">{models.error}</p> : (
          <>
            {models.free_vram_mb != null && <p className="muted small">{(models.free_vram_mb / 1024).toFixed(1)} GB video memory free</p>}
            {models.loaded.length === 0 ? <p className="muted">No model is loaded. {BRAND.assistant} loads one when it needs it.</p> : (
              <ul className="plain-list">
                {models.loaded.map((model) => (
                  <li key={model.name} className="note-row">
                    <div>
                      <p className="mono">{model.name}</p>
                      <span className="muted small">{model.vram_gib != null ? `${model.vram_gib} GB of video memory` : "loaded"}</span>
                    </div>
                    <button className="small-button" onClick={async () => { await client.unloadModel(model.name).catch(() => undefined); void refresh(); }}>
                      Unload
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>
      {models?.providers && (
        <section className="card">
          <h2>Brains</h2>
          <p className="muted small">Local brains run on this PC; cloud ones only when you allow them in Settings.</p>
          <ul className="plain-list">
            {models.providers.map((provider) => (
              <li key={provider.id} className="note-row">
                <div>
                  <p>{provider.label} <span className="muted small">{provider.kind === "local" ? "on this PC" : "cloud"}</span></p>
                  <span className="muted small">{provider.models.map((model) => model.label).join(" · ")}</span>
                  {provider.note && <p className="muted small">{provider.note}</p>}
                  {provider.chat_only && <p className="muted small">Chat only: {BRAND.assistant} won't give it tools.</p>}
                </div>
                <span className={provider.ready ? "state working" : "state"}>
                  {provider.active ? "in use" : provider.ready ? "ready" : provider.kind === "local" ? "not set up" : "no key"}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="card">
        <h2>Deep brain (Colibri)</h2>
        <div aria-live="polite">
          {deepAction === "start" ? <p>Starting… (this can take a few minutes)</p> : deep ? (
            <p>{deep.running ? "Running" : deep.configured ? "Stopped" : "Not set up"}</p>
          ) : deepLoading ? <Loading lines={2} /> : null}
          {deepError && <p className="error">{deepError}</p>}
        </div>
        {deep?.model && <p className="mono">{deep.model}</p>}
        {deep && !deep.configured && (
          <p className="muted small">Set it up with: <code>{"iris-settings deep-brain colibri --model-dir <folder>"}</code></p>
        )}
        {deep?.running ? (
          <button disabled={deepLoading || deepAction !== null} onClick={() => void changeDeep("stop")}>Stop</button>
        ) : deep?.configured && deepAction !== "start" && (
          <button disabled={deepLoading || deepAction !== null} onClick={() => void changeDeep("start")}>Start</button>
        )}
      </section>
    </div>
  );
}
