import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { DeepBrainStatus, InstallStatus, ModelInfo } from "../types";
import { confirmAsk } from "../ui/ask";
import ModelChoice from "./ModelChoice";

/** The brains Jarvis can use: local models on this PC (with their GPU memory) and the providers (Intelligence). */
export default function Models({ client }: { client: JarvisClient }) {
  const [models, setModels] = useState<ModelInfo | null>(null);
  const [note, setNote] = useState("");
  const [deep, setDeep] = useState<DeepBrainStatus | null>(null);
  const [deepError, setDeepError] = useState("");
  const [deepAction, setDeepAction] = useState<"confirm" | "start" | "stop" | null>(null);
  const [deepLoading, setDeepLoading] = useState(true);
  const [install, setInstall] = useState<InstallStatus | null>(null);
  const [installError, setInstallError] = useState("");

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
    // Only if nothing newer arrived (an Install click) while this was loading.
    client.installStatus().then((status) => setInstall((current) => current ?? status)).catch(() => undefined);
  }, []);

  // While a download runs, check its progress every 1.5 s; when it ends, reload the list of models.
  useEffect(() => {
    if (!install?.running) return;
    const timer = window.setTimeout(async () => {
      try {
        const next = await client.installStatus();
        setInstallError("");
        setInstall(next);
        if (!next.running) void refresh();
      } catch (error) {
        setInstallError(error instanceof Error ? error.message : String(error));
        setInstall((current) => current && { ...current });   // keep checking: the download goes on
      }
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [install]);

  async function startInstall(model: string) {
    const confirmed = await confirmAsk(
      `This downloads ${model} (several GB) from the internet with Ollama. It can take a while on a slow connection.`,
      { title: "Install the model?", action: "Install" },
    );
    if (!confirmed) return;
    setInstallError("");
    try {
      const started = await client.installModel(model);
      setInstall(started);
      if (!started.running) void refresh();   // it already ended
    } catch (error) {
      setInstallError(error instanceof Error ? error.message : String(error));
    }
  }

  const advice = models?.recommendation;

  return (
    <div className="page">
      <header className="topbar">
        <div>
          <h1>Models</h1>
          <p className="muted">The brains Jarvis can use. Local ones run on this PC; cloud ones only when you allow them in Settings.</p>
        </div>
        <button onClick={() => {
          void refresh();
          if (!deepAction && !deepLoading) void refreshDeep();
        }}>Refresh</button>
      </header>
      {note && <p className="error">{note}</p>}
      <section className="card">
        <h2>Recommended for this PC</h2>
        {advice ? (
          <>
            <dl>
              <dt>This PC</dt>
              <dd>
                {advice.hardware.gpu
                  ? `${advice.hardware.gpu} (${advice.hardware.vram_gb ?? "?"} GB)`
                  : "No graphics card found"}
                {` · ${advice.hardware.ram_gb ?? "?"} GB RAM, ${advice.hardware.cores ?? "?"} cores`}
              </dd>
              <dt>Everyday brain</dt>
              <dd>{advice.model}</dd>
              <dt>Why</dt>
              <dd>{advice.why}</dd>
              <dt>Voices</dt>
              <dd>{advice.speech === "gpu" ? "on the graphics card" :
                advice.speech === "cpu" ? "on the processor" : "on the graphics card if there's room"}</dd>
            </dl>
            {advice.differs.length > 0 && (
              <>
                <p>Your settings differ:</p>
                <ul>{advice.differs.map((difference) => <li key={difference}>{difference}</li>)}</ul>
                <p>Change the profile with: jarvis-settings profile {advice.profile}</p>
              </>
            )}
            {!models?.installed.some((model) => model.name === advice.model) && (
              <div aria-live="polite">
                {install?.running && install.model === advice.model ? (
                  <p>
                    Downloading {advice.model}…{" "}
                    {install.total > 0 ? `${Math.floor((install.completed / install.total) * 100)}%` : install.status}
                  </p>
                ) : (
                  <>
                    <p>Not installed yet.</p>
                    <button disabled={install?.running} onClick={() => void startInstall(advice.model)}>
                      Install {advice.model}
                    </button>
                  </>
                )}
                {install?.status === "failed" && install.model === advice.model && (
                  <p className="error">The download failed: {install.error}</p>
                )}
                {installError && <p className="error">{installError}</p>}
              </div>
            )}
          </>
        ) : <p className="muted">{models ? "Couldn't check this PC's hardware." : "Checking this PC…"}</p>}
      </section>
      <ModelChoice client={client} models={models} onLoad={() => void refresh()} />
    <section className="card">
      <h2>Local models</h2>
      {!models ? <p className="muted">Loading…</p> : models.error ? <p className="error">{models.error}</p> : (
        <>
          {models.free_vram_mb != null && <p className="muted small">{(models.free_vram_mb / 1024).toFixed(1)} GB video memory free</p>}
          <ul className="plain-list">
            {models.installed.map((model) => {
              const loaded = models.loaded.find((item) => item.name === model.name);
              return (
                <li key={model.name} className="note-row">
                  <div>
                    <p className="mono">{model.name}</p>
                    <span className="muted small">
                      {[model.parameters, model.quantization, model.size_gib && `${model.size_gib} GB`].filter(Boolean).join(" · ")}
                      {loaded ? ` · loaded (${loaded.vram_gib ?? "?"} GB VRAM)` : ""}
                    </span>
                  </div>
                  {loaded && (
                    <button className="small-button" onClick={async () => { await client.unloadModel(model.name).catch(() => undefined); void refresh(); }}>
                      Unload
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
          {models.providers && (
            <>
              <h2 className="spaced">Brains</h2>
              <ul className="plain-list">
                {models.providers.map((provider) => (
                  <li key={provider.id} className="note-row">
                    <div>
                      <p>{provider.label} <span className="muted small">{provider.kind === "local" ? "on this PC" : "cloud"}</span></p>
                      <span className="muted small">{provider.models.map((model) => model.label).join(" · ")}</span>
                    </div>
                    <span className={provider.ready ? "state working" : "state"}>
                      {provider.active ? "in use" : provider.ready ? "ready" : provider.kind === "local" ? "not set up" : "no key"}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
      <section className="card">
        <h2>Deep brain (Colibri)</h2>
        <div aria-live="polite">
          {deepAction === "start" ? <p>Starting… (this can take a few minutes)</p> : deep ? (
            <p>{deep.running ? "Running" : deep.configured ? "Stopped" : "Not set up"}</p>
          ) : deepLoading ? <p className="muted">Loading…</p> : null}
          {deepError && <p className="error">{deepError}</p>}
        </div>
        {deep?.model && <p className="mono">{deep.model}</p>}
        {deep && !deep.configured && (
          <p className="muted small">Set it up with: <code>{"jarvis-settings deep-brain colibri --model-dir <folder>"}</code></p>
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
