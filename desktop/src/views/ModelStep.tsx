import "./AiHub.css";
import "./ModelStep.css";
import { useEffect, useId, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import { changeDownload, getDownloads, getHub } from "../aiHub";
import type { Download, HubModel, HubView, Purpose } from "../aiHub";
import { selectModel } from "../modelApi";
import { confirmAsk } from "../ui/ask";
import { Bar, blocked, Chip, gb, purposes, sentences, size, tag } from "./AiHub";
import { BRAND } from "../branding";
import { AddEngine } from "./SetupPanel";
import type { Intent, SetupLevel } from "../onboardingApi";

const message = (e: unknown) => e instanceof Error ? e.message : String(e);
const purposeKeys = Object.keys(purposes) as Purpose[];

/** Recommended models for a purpose that exist in the catalog and can run on this PC. */
export function resolve(view: HubView, ids: string[] | undefined) {
  return (ids ?? []).map(id => view.models.find(m => m.id === id))
    .filter((m): m is HubModel => !!m && !blocked.has(m.fit.class));
}

/** The top three for everyday use: Everyday recommendations, topped up from Lite. */
export function everydayModels(view: HubView) {
  const seen = new Set<string>();
  return [...resolve(view, view.recommendations.balanced), ...resolve(view, view.recommendations.lite)]
    .filter(m => !seen.has(m.id) && !!seen.add(m.id)).slice(0, 3);
}

/** The setup wizard's plain-language choices, from the same recommendation lists: Fast = the best Lite model, Smart =
 *  the best Balanced one, Advanced Intelligence = the best Deep one that is not blocked on this PC. Easy shows one
 *  recommendation; a "code" intent adds the best coding model (preselected, never downloaded by itself). */
export interface Choice { label: string; model: HubModel }
export function wizardChoices(view: HubView, level: SetupLevel, intents: Intent[] = []): Choice[] {
  const first = (purpose: Purpose) => resolve(view, view.recommendations[purpose])[0];
  const picks: [string, HubModel | undefined][] = level === "easy"
    ? [["Smart", first("balanced")], ["Fast", first("lite")]] : [["Fast", first("lite")], ["Smart", first("balanced")]];
  if (level !== "easy") picks.push(["Advanced Intelligence", first("deep")]);
  if (intents.includes("code") && level !== "easy") picks.push(["For coding", first("coding")]);
  const seen = new Set<string>();
  const list = picks.filter((pick): pick is [string, HubModel] => !!pick[1] && !seen.has(pick[1].id) && !!seen.add(pick[1].id))
    .map(([label, model]) => ({ label, model }));
  return level === "easy" ? list.slice(0, 1) : list;
}

export function thisPc(view: HubView) {
  const { gpus, primary_gpu, memory } = view.hardware;
  const primary = primary_gpu === null ? undefined : gpus[primary_gpu];
  const gpu = primary && !primary.integrated ? primary : gpus.find(g => !g.integrated);
  const budget = view.models[0]?.fit.gpu_budget_gb;
  const graphics = gpu
    ? `${gpu.name}${budget != null ? ` with ${gb(budget)} of graphics memory free for AI` : ""}`
    : "No dedicated graphics card (models run on the processor)";
  return `${graphics} · ${gb(memory.total_gb)} RAM · ${gb(view.storage.free_gb)} free disk space`;
}

/** Plain-language hints from the catalog data only: where it runs and how many parameters it has. */
function speedHint(m: HubModel) {
  if (m.fit.class === "slow" || m.fit.placement === "cpu") return "Slower replies";
  if (m.fit.placement === "hybrid") return "Slower replies (part of it runs from RAM)";
  return "Quick replies";
}
function brainsHint(m: HubModel) {
  const p = m.params_b;
  const count = `${p < 1 ? p.toFixed(2).replace(/0$/, "") : Math.round(p * 10) / 10} billion parameters`;
  const words = p < 2 ? "Small: simple chats and commands"
    : p < 6 ? "Medium: good for everyday tasks"
    : p < 15 ? "Large: smarter with multi-step tasks"
    : "Very large: the most capable here";
  return `${words} (${count})`;
}

function ModelCard({ m, name, checked, onPick, label, simple }: {
  m: HubModel; name: string; checked: boolean; onPick: () => void;
  /** Setup wizard: the plain-language label (Fast, Smart...) and, for Easy, no technical numbers. */
  label?: string; simple?: boolean;
}) {
  const memory = m.fit.placement === "gpu" ? "graphics memory" : "memory";
  const id = useId();
  return <label className="hub-card ms-option" data-checked={checked}>
    <span className="hub-between">
      <span className="ms-name">
        <input type="radio" name={name} value={m.id} checked={checked} onChange={onPick} aria-label={m.name}
          aria-describedby={id} />
        <strong>{m.name}</strong>
      </span>
      {m.installed && <Chip tone="ok">Installed — ready</Chip>}
    </span>
    {label && <span className="ms-badges">
      <Chip tone="ok">{label}</Chip>
      <Chip tone="ok">Works offline</Chip>
      <Chip>{m.installed ? "Already on this PC" : `${gb(size(m))} download`}</Chip>
    </span>}
    <span id={id} className="ms-facts">
      {!simple && <span>{m.fit.placement ? sentences[m.fit.placement] : "Placement unknown"}</span>}
      {!simple && <span>{m.fit.measured ? "Uses" : "About"} {gb(m.fit.need_gb)} of {memory}{m.installed || label ? "" : ` · ${gb(size(m))} download`}</span>}
      <span>{speedHint(m)}{simple ? "" : ` · ${brainsHint(m)}`}</span>
      <span>Licence: {m.license.name}{" "}
        {m.license.commercial ? null : <Chip tone="warn">Non-commercial use only</Chip>}</span>
    </span>
  </label>;
}

function Progress({ d, view }: { d: Download; view: HubView | null }) {
  const name = d.name || view?.models.find(m => m.id === d.id || m.id === d.model || tag(m) === d.model)?.name
    || d.model || "Model";
  const percent = d.percent ?? (d.total ? d.completed * 100 / d.total : 0);
  const failed = !d.running && (d.error || ["failed", "error", "cancelled"].includes(d.state));
  return <div className="hub-card ms-progress" aria-live="polite">
    <div className="hub-between"><strong>{name}</strong>
      <span>{d.running ? `${Math.round(percent)}%` : failed ? "Stopped" : "Downloaded — ready"}</span></div>
    {d.running && <Bar value={percent} total={100} label="Download progress" />}
    <small>{d.running ? "Downloading. You can carry on; it continues in the background (see AI Hub)."
      : failed ? d.error || "The download stopped. You can try again in AI Hub." : "The model is installed."}</small>
  </div>;
}

/** First-run step: choose a local AI model. Never downloads without the user's click and confirmation, and Skip
 *  is always available. */
export default function ModelStep({ client, onDone, wizard }: {
  client: JarvisClient;
  onDone: (next?: "ai-hub") => void;
  /** The setup wizard (Iris Setup): plain labels, the level's amount of detail, and a hand-over to the "prepare" step
   *  once a download has started (progress, Stop, Resume and error recovery live there). */
  wizard?: { level: SetupLevel; intents: Intent[]; onStarted: () => void; onInstalled: () => void };
}) {
  const [view, setView] = useState<HubView | null>(null);
  const [loadError, setLoadError] = useState("");
  const [choice, setChoice] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [download, setDownload] = useState<Download | null>(null);
  const life = useRef<AbortController | null>(null);
  const group = useId();

  async function load() {
    const signal = life.current?.signal;
    if (!signal || signal.aborted) return;
    setLoadError("");
    try {
      const next = await getHub(client, signal);
      if (signal.aborted) return;
      setView(next);
      const top = wizard ? wizardChoices(next, wizard.level, wizard.intents).map(item => item.model) : everydayModels(next);
      const coding = wizard?.intents.includes("code") ? wizardChoices(next, wizard.level, wizard.intents).find(item => item.label === "For coding") : undefined;
      setChoice(old => old || (top.find(m => m.installed) ?? coding?.model ?? top[0])?.id || "");
      if (next.download.running) setDownload(next.download);
    } catch (err) {
      if (!signal.aborted) setLoadError(message(err));
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    life.current = controller;
    void load();
    return () => controller.abort();
  }, [client]);

  const running = !!download?.running;
  useEffect(() => {
    if (!running) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await getDownloads(client, controller.signal);
        if (controller.signal.aborted) return;
        setDownload(next.download);
        if (!next.download.running) return;
      } catch {
        if (controller.signal.aborted) return;
      }
      timer = setTimeout(poll, 1500);
    }
    timer = setTimeout(poll, 1500);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [client, running]);

  const labelled = view && wizard ? wizardChoices(view, wizard.level, wizard.intents) : [];
  const top = wizard ? labelled.map(item => item.model) : view ? everydayModels(view) : [];
  const easy = wizard?.level === "easy";
  const chosen = view?.models.find(m => m.id === choice);
  const installedPick = chosen?.installed ? chosen : top.find(m => m.installed);

  async function startDownload() {
    const signal = life.current?.signal;
    if (!view || !chosen || chosen.installed || busy || running || !signal) return;
    setBusy(true);
    setError("");
    try {
      const licence = chosen.license.commercial ? "commercial use allowed" : "non-commercial use only";
      const text = `${gb(size(chosen))} download from the Ollama library. Licence: ${chosen.license.name} ` +
        `(${licence}). ${gb(view.storage.free_gb)} free on this PC.`;
      if (!await confirmAsk(text, { title: `Download ${chosen.name}?`, action: "Download" }) || signal.aborted) return;
      await changeDownload(client, { action: "start", model: chosen.id, confirmed: true }, signal);
      if (signal.aborted) return;
      if (wizard) return wizard.onStarted();
      setDownload({
        ...view.download, model: chosen.id, id: chosen.id, name: chosen.name, running: true,
        state: "starting", status: "starting", completed: 0, total: 0, percent: 0, error: null,
      });
    } catch (err) {
      if (!signal.aborted) setError(message(err));
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  async function useInstalled() {
    const signal = life.current?.signal;
    if (!view || !installedPick || busy || !signal) return;
    const installed = wizard?.onInstalled ?? onDone;
    if (tag(installedPick) === view.selected) return installed();
    setBusy(true);
    setError("");
    try {
      await selectModel(client, tag(installedPick));
      if (!signal.aborted) installed();
    } catch (err) {
      if (!signal.aborted) {
        setError(`${BRAND.assistant} couldn't switch to ${installedPick.name}: ${message(err)} You can choose it later in AI Hub.`);
        setBusy(false);
      }
    }
  }

  const noEngine = view?.hardware.engines.ollama.installed === false;
  const reflex = !!loadError || !!view?.reflex_only;
  const started = !!download;
  return <section className="ms-step" aria-labelledby={`${group}-title`}>
    <h2 id={`${group}-title`}>Choose your AI model</h2>
    {view && !easy && <p className="ms-pc"><strong>This PC:</strong> {thisPc(view)}</p>}
    <p className="muted">
      A local AI model is the brain {BRAND.assistant} uses to understand you; it runs on this PC, is free and keeps your
      words private. Bigger models are smarter but slower and need more memory.
    </p>
    {reflex && <div className="hub-card ms-reflex" role="status">
      {loadError ? `${BRAND.assistant} couldn't check which models suit this PC right now. ` : ""}
      Until a model is installed, {BRAND.assistant} uses quick commands (Reflex mode), such as opening apps and setting
      reminders. You can add a model any time from AI Hub.
      {loadError && <> <button className="small-button" onClick={() => void load()}>Try again</button></>}
    </div>}
    {!view && !loadError && <p role="status">Checking this PC…</p>}
    {view && <AddEngine view={view} onDone={() => void load()} />}
    {view && (top.length ? <div role="radiogroup" aria-label="Recommended models for everyday use"
      className="ms-options">
      {wizard ? labelled.map(({ label, model: m }) => <ModelCard key={m.id} m={m} name={`${group}-everyday`} label={label}
        simple={easy} checked={choice === m.id} onPick={() => setChoice(m.id)} />)
        : top.map(m => <ModelCard key={m.id} m={m} name={`${group}-everyday`}
        checked={choice === m.id} onPick={() => setChoice(m.id)} />)}
    </div> : !reflex && <p>No model fits this PC yet. {BRAND.assistant} will use quick commands (Reflex mode) for now.</p>)}

    {download && <Progress d={download} view={view} />}
    {error && <p className="error" role="alert">{error}</p>}

    <div className="ms-actions">
      {started ? <button className="primary" onClick={() => onDone()}>Continue</button> : <>
        {chosen && !chosen.installed && <button className="primary"
          disabled={busy || running || noEngine || blocked.has(chosen.fit.class)} onClick={() => void startDownload()}>
          Download and continue</button>}
        {installedPick && <button className={chosen?.installed ? "primary" : ""} disabled={busy}
          title={`Use ${installedPick.name}`} onClick={() => void useInstalled()}>Use installed model</button>}
      </>}
      <button onClick={() => onDone()}>{started ? "Continue later" : "Skip for now"}</button>
    </div>

    {view && !easy && <div className="ms-advanced">
      <button className="small-button" aria-expanded={advanced} onClick={() => setAdvanced(v => !v)}>
        Advanced</button>
      {advanced && <div className="ms-advanced-body">
        {purposeKeys.map(key => {
          const list = resolve(view, view.recommendations[key]).slice(0, 3);
          return <div key={key} role="radiogroup" aria-label={`${purposes[key][0]}: ${purposes[key][1]}`}>
            <h3 className="hub-label">{purposes[key][0]} · {purposes[key][1]}</h3>
            {list.length ? <div className="ms-options">{list.map(m => <ModelCard key={m.id} m={m}
              name={`${group}-${key}`} checked={choice === m.id} onPick={() => setChoice(m.id)} />)}</div>
              : <p className="muted small">No model fits this PC yet.</p>}
          </div>;
        })}
        {wizard?.level === "advanced" && <p className="muted small">
          Community and imported models live in AI Hub, are never recommended here, and need their own opt-in.</p>}
        <button onClick={() => onDone("ai-hub")}>Open AI Hub</button>
      </div>}
    </div>}
  </section>;
}
