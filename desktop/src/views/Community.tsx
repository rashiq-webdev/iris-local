import "./AiHub.css";
import Loading from "../ui/Loading";
import "./Community.css";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { JarvisClient } from "../api";
import { changeDownload, deleteModel, getDownloads, getHub } from "../aiHub";
import type { Download } from "../aiHub";
import {
  cancelImport, cancelLab, compareLab, getCommunity, getImport, getLab, grantReadOnly, grantTools, importGguf, inspectGguf,
  registerEndpoint, registerOllama, removeImport, revokeTools, runLab, selectCommunity,
} from "../community";
import type {
  Checks, CommunityItem, CommunityView, CompareResult, GgufInspection, Imported, ImportJob, LabJob, LabView,
} from "../community";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

const number = new Intl.NumberFormat("en", { maximumFractionDigits: 1, useGrouping: false });
const gb = (n: number) => `${number.format(n)} GB`;
const message = (e: unknown) => e instanceof Error ? e.message : String(e);
const tagOf = (m: CommunityItem) => m.tag ?? m.id;
const label = (s: string) => s.replace(/_/g, " ");
const yesNo = (v: boolean | null | undefined) => v === true ? "yes" : v === false ? "no" : "unknown";
const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const pct = (rate: number) => `${Math.round(rate * 100)}%`;
const points = (d: number) => `${d > 0 ? "+" : ""}${Math.round(d * 100)} pts`;
const COMMUNITY_DOWNLOAD_POLL_MS = 1000;

function when(value: string | number | undefined) {
  if (value === undefined || value === null) return "";
  const ms = typeof value === "number" ? (value < 1e12 ? value * 1000 : value) : Date.parse(value);
  return Number.isFinite(ms) ? new Date(ms).toLocaleString() : "";
}

export interface PollIntervals { download: number; import: number; lab: number }
const defaultPoll: PollIntervals = { download: COMMUNITY_DOWNLOAD_POLL_MS, import: 1000, lab: 1500 };

function usePoll(active: boolean, ms: number, tick: () => Promise<void>) {
  const latest = useRef(tick);
  latest.current = tick;
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const loop = async () => {
      try { await latest.current(); } catch { /* the next tick tries again */ }
      if (!stopped) timer = setTimeout(loop, ms);
    };
    timer = setTimeout(loop, ms);
    return () => { stopped = true; clearTimeout(timer); };
  }, [active, ms]);
}

function Chip({ children, tone = "" }: { children: ReactNode; tone?: string }) {
  return <span className="hub-chip" data-tone={tone}>{children}</span>;
}

function Alert({ text }: { text?: string }) {
  return text ? <p className="hub-error community-alert" role="alert">{text}</p> : null;
}

function Meter({ value, total, name }: { value: number; total: number; name: string }) {
  const percent = total > 0 ? Math.max(0, Math.min(100, Math.round(value / total * 100))) : 0;
  return <div className="hub-bar" role="progressbar" aria-label={name}
    aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div>;
}

function LevelPill({ level }: { level: string }) {
  if (level === "chat_only") return <Chip>Chat-only</Chip>;
  return level === "read_only" ? <Chip>Read-only, asks each time</Chip> : <Chip tone="ok">Tools allowed</Chip>;
}

function CheckList({ required, checks }: { required: string[]; checks: Checks }) {
  return <ul className="community-checks" aria-label={`${BRAND.assistant} tool checks`}>
    {required.map(name => {
      const state = checks?.[name] ?? "untested";
      return <li key={name} data-state={state}><span>{label(name)}</span><b>{state}</b></li>;
    })}
  </ul>;
}

const categories: [string, string][] = [
  ["all", "All"], ["abliterated", "Abliterated"], ["uncensored", "Uncensored"],
  ["community-finetune", "Fine-tuned"], ["reasoning", "Reasoning"], ["coding", "Coding"], ["multimodal", "Multimodal"],
];
const categoryName = (c: string) => categories.find(([id]) => id === c)?.[1] ?? c;

interface Option { tag: string; name: string }

function isCompare(r: LabJob["result"]): r is CompareResult {
  const c = r as Partial<CompareResult> | null | undefined;
  return !!c && typeof c === "object" && !!c.a && !!c.b && typeof c.delta_pass_rate === "object";
}

interface Props { client: JarvisClient; poll?: Partial<PollIntervals> }

export default function Community({ client, poll }: Props) {
  const interval = { ...defaultPoll, ...poll };
  const [data, setData] = useState<CommunityView | null>(null);
  const [lab, setLab] = useState<LabView | null>(null);
  const [download, setDownload] = useState<Download | null>(null);
  const [stable, setStable] = useState<Option[]>([]);
  const [loadError, setLoadError] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [category, setCategory] = useState("all");
  const [query, setQuery] = useState("");
  const [installedOnly, setInstalledOnly] = useState(false);
  const [importJob, setImportJob] = useState<ImportJob | null>(null);
  const [suites, setSuites] = useState<string[] | null>(null);
  const [labModel, setLabModel] = useState("");
  const [cmpA, setCmpA] = useState("");
  const [cmpB, setCmpB] = useState("");
  const alive = useRef(true);
  const labPanel = useRef<HTMLElement>(null);

  const setError = (key: string, text: string) => setErrors(old => ({ ...old, [key]: text }));
  const reload = useCallback(async () => {
    try {
      const next = await getCommunity(client);
      if (!alive.current) return;
      setData(next);
      setImportJob(old => old ?? next.import_job);
      setLoadError("");
    } catch (err) {
      if (alive.current) setLoadError(message(err));
    }
  }, [client]);
  const reloadLab = useCallback(async () => {
    try {
      const next = await getLab(client);
      if (alive.current) setLab(next);
      return next;
    } catch (err) {
      if (alive.current) setError("lab", message(err));
    }
  }, [client]);

  useEffect(() => {
    alive.current = true;
    void reload();
    void reloadLab();
    getDownloads(client).then(d => alive.current && setDownload(d.download), () => undefined);
    getHub(client).then(hub => {
      if (!alive.current) return;
      setStable(hub.models.filter(m => m.installed).map(m => ({ tag: m.engines.ollama.tag, name: m.name })));
    }, () => undefined);
    return () => { alive.current = false; };
  }, [client, reload, reloadLab]);

  // Run an action; show its error beside the panel it belongs to.
  async function guard(key: string, action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(key, "");
    try { await action(); } catch (err) { if (alive.current) setError(key, message(err)); } finally {
      if (alive.current) setBusy(false);
    }
  }

  // Download progress (existing download API; community ids are accepted by it).
  const downloading = !!download?.running;
  usePoll(downloading, interval.download, async () => {
    const next = await getDownloads(client);
    if (!alive.current) return;
    setDownload(next.download);
    if (!next.download.running) void reload();
  });

  // Import job.
  const importRunning = importJob?.state === "running";
  usePoll(importRunning, interval.import, async () => {
    const next = await getImport(client);
    if (!alive.current) return;
    setImportJob(next.job);
    if (next.job.state !== "running") void reload();
  });

  // Lab job.
  const labRunning = lab?.job.state === "running";
  usePoll(labRunning, interval.lab, async () => { await reloadLab(); });

  if (!data) {
    return <div className="community">
      <Banner />
      {loadError ? <div className="hub-card hub-error" role="alert">{loadError}{" "}
        <button onClick={() => void reload()}>Retry</button></div>
        : <Loading announce className="hub-card" label="Loading community models…" />}
    </div>;
  }

  const required = data.required_checks;
  const installedImports = data.imports.filter(i => i.installed && i.kind !== "endpoint");
  const options: Option[] = [];
  const addOption = (o: Option) => { if (!options.some(x => x.tag === o.tag)) options.push(o); };
  data.models.filter(m => m.installed).forEach(m => addOption({ tag: tagOf(m), name: `${m.name} (community)` }));
  installedImports.forEach(i => addOption({ tag: i.tag, name: `${i.name} (imported)` }));
  stable.forEach(s => addOption({ tag: s.tag, name: `${s.name} (stable)` }));
  const nameFor = (tag: string) => options.find(o => o.tag === tag)?.name.replace(/ \((community|imported|stable)\)$/, "")
    ?? data.models.find(m => tagOf(m) === tag || m.id === tag)?.name
    ?? data.imports.find(i => i.tag === tag)?.name ?? tag;

  const q = query.trim().toLowerCase();
  const visible = data.models.filter(m =>
    (category === "all" || m.category === category) && (!installedOnly || m.installed) &&
    [m.name, m.publisher, m.base_model.name].some(s => s.toLowerCase().includes(q)));
  const activeSuites = suites ?? lab?.gating ?? [];

  async function install(m: CommunityItem) {
    const text = `${gb(m.download_gb)} download. This is an experimental community model from ${m.publisher}, ` +
      `license ${m.license.name}. It starts chat-only and ${BRAND.assistant} will not use it until you choose it.`;
    if (!await confirmAsk(text, { title: `Install ${m.name}?`, action: "Install" })) return;
    await changeDownload(client, { action: "start", model: m.id, confirmed: true });
    const next = await getDownloads(client);
    if (alive.current) setDownload(next.download);
    await reload();
  }

  async function use(tag: string, name: string) {
    const text = `${name} is an experimental community model. It can be unreliable or unsafe. ` +
      `It starts chat-only: it cannot use ${BRAND.assistant} tools until ${BRAND.assistant}'s own tests pass and you allow it on this PC.`;
    if (!await confirmAsk(text, { title: "Use an experimental model?", action: "I understand, use it" })) return;
    await selectCommunity(client, tag);
    await reload();
  }

  async function allow(tag: string, name: string, digest: string) {
    const text = `Allow ${name} to use ${BRAND.assistant} tools on this PC? The permission broker still checks every action, ` +
      "and you can revoke this at any time.";
    if (!await confirmAsk(text, { title: "Allow tools?", action: "Allow tools" })) return;
    await grantTools(client, tag, digest);
    await reload();
  }

  async function allowReadOnly(tag: string, name: string, digest: string) {
    const text = `${name} did not pass every ${BRAND.assistant} safety check, so it is not trusted with tools. You can still give it ` +
      "read-only access: it can look at system status, folder listings and windows (never file contents, memories or " +
      `web pages), and ${BRAND.assistant} asks you before every single call. Text it reads could still try to steer it. ` +
      "This applies to this exact build only, and you can revoke it at any time.";
    if (!await confirmAsk(text, { title: "Allow read-only tools?", action: "I understand, allow read-only" })) return;
    await grantReadOnly(client, tag, digest);
    await reload();
  }

  async function uninstall(m: CommunityItem) {
    const text = `Delete ${m.name} (${gb(m.download_gb)}) from this PC? You can install it again later.`;
    if (!await confirmAsk(text, { title: "Delete model?", action: "Delete", danger: true })) return;
    await deleteModel(client, tagOf(m));
    await reload();
  }

  function toLab(tag: string) {
    setLabModel(tag);
    labPanel.current?.scrollIntoView?.({ block: "start" });
    labPanel.current?.focus();
  }

  const dlItem = download && data.models.find(m => m.id === download.model || m.id === download.id);

  return <div className="community">
    <Banner />
    {loadError && <div className="hub-card hub-error" role="alert">{loadError}</div>}
    {[data.trust_record, data.imports_record].map((record, index) => record && !record.verified && record.message
      ? <p key={index} className="hub-error community-alert" role="alert">{record.message}</p> : null)}
    {downloading && download && <section className="hub-card" aria-label="Community download">
      <div className="hub-between"><strong>{dlItem?.name ?? download.name ?? download.model}</strong>
        <code>{number.format(download.percent ?? 0)}%</code></div>
      <Meter value={download.percent ?? 0} total={100} name="Community download progress" />
      <small>{download.status}{(download as { note?: string }).note ? ` · ${(download as { note?: string }).note}` : ""}</small>
    </section>}
    {!downloading && download?.error && <p className="hub-error community-alert" role="alert">{download.error}</p>}

    <section aria-label="Community models" className="community-list-section">
      <div className="hub-toolbar">
        <input type="search" aria-label="Search community models" placeholder="Search name, publisher, base model…"
          value={query} onChange={e => setQuery(e.target.value)} />
        <div className="hub-segments" role="group" aria-label="Filter by category">
          {categories.map(([id, name]) => <button key={id} aria-pressed={category === id}
            onClick={() => setCategory(id)}>{name}</button>)}
        </div>
        <label className="community-check"><input type="checkbox" checked={installedOnly}
          onChange={e => setInstalledOnly(e.target.checked)} /> Installed only</label>
        <small role="status">Showing {visible.length} of {data.models.length} models</small>
      </div>
      <Alert text={errors.models} />
      {visible.length ? <div className="community-grid">{visible.map(m => {
        const tag = tagOf(m);
        const passed = required.length > 0 && required.every(name => m.checks?.[name] === "passed");
        const toolsOn = m.level !== "chat_only";
        return <article key={m.id} className="hub-card community-card" aria-label={m.name}
          data-active={m.active}>
          <header className="hub-between"><h3>{m.name}</h3>
            <div className="hub-wrap"><span className="community-badge">Experimental</span>
              {m.active && <Chip tone="ok">Active</Chip>}{m.installed && <Chip>Installed</Chip>}
              <LevelPill level={m.level} /></div></header>
          <div className="hub-wrap"><Chip tone="accent">{categoryName(m.category)}</Chip>
            <Chip>{m.modification.replace(/-/g, " ")}</Chip></div>
          <dl className="community-facts">
            <div><dt>Publisher</dt><dd>{m.publisher}</dd></div>
            <div><dt>Based on</dt><dd>{m.base_model.name}</dd></div>
            <div><dt>License</dt><dd>{m.license.url ?
              <a href={m.license.url} target="_blank" rel="noreferrer">{m.license.name}</a> : m.license.name}
              {" · "}commercial use: {yesNo(m.license.commercial)}
              {m.license.restrictions && <> · {m.license.restrictions}</>}</dd></div>
            <div><dt>Size</dt><dd>{gb(m.download_gb)} · {m.quantization}</dd></div>
            <div><dt>Engines</dt><dd>{m.engines.join(", ")}</dd></div>
            <div><dt>Tool calling</dt><dd>Listing says {yesNo(m.tool_calling.claimed_by_listing)};
              {" "}Verified by Iris: {yesNo(m.tool_calling.verified_by_jarvis)}</dd></div>
          </dl>
          {m.known_limitations.length > 0 && <details className="community-details">
            <summary>Known limitations ({m.known_limitations.length})</summary>
            <ul>{m.known_limitations.map(l => <li key={l}>{l}</li>)}</ul></details>}
          <details className="community-details"><summary>{BRAND.assistant} tool checks</summary>
            <CheckList required={required} checks={m.checks} /></details>
          <small>{/^https?:\/\//.test(m.source_url) &&
            <a href={m.source_url} target="_blank" rel="noreferrer">Source</a>}
            {" "}· verified <time dateTime={m.verified.date}>{m.verified.date}</time></small>
          <footer className="hub-wrap">
            {!m.installed && <button className="primary" disabled={busy || downloading}
              onClick={() => void guard("models", () => install(m))}>Install</button>}
            <button disabled={busy || !m.installed || m.active}
              onClick={() => void guard("models", () => use(tag, m.name))}>Use this model</button>
            {toolsOn ? <button disabled={busy}
              onClick={() => void guard("models", async () => { await revokeTools(client, tag); await reload(); })}>
              Revoke tools</button>
              : <button disabled={busy || !m.installed || !passed || !m.digest}
                title={passed ? "" : `Every ${BRAND.assistant} check must pass first`}
                onClick={() => void guard("models", () => allow(tag, m.name, m.digest ?? ""))}>Allow tools</button>}
            {!toolsOn && m.installed && !passed && m.digest && <button disabled={busy}
              title="Read-only tools, you approve every call"
              onClick={() => void guard("models", () => allowReadOnly(tag, m.name, m.digest ?? ""))}>
              Allow read-only</button>}
            <button disabled={!m.installed} onClick={() => toLab(tag)}>Test in Security Lab</button>
            {m.installed && <button disabled={busy || m.active}
              title={m.active ? `In use by ${BRAND.assistant}` : ""} onClick={() => void guard("models", () => uninstall(m))}>
              Delete</button>}
          </footer>
        </article>;
      })}</div> : <p className="hub-card">{data.models.length ? "No community models match these filters."
        : "No community models are listed."}</p>}
    </section>

    <Compare client={client} lab={lab} options={options} a={cmpA} b={cmpB} setA={setCmpA} setB={setCmpB}
      suites={activeSuites} busy={busy} guard={guard} error={errors.compare} nameFor={nameFor}
      reloadLab={reloadLab} />

    <ImportPanel client={client} imports={data.imports} job={importJob} setJob={setImportJob} busy={busy}
      guard={guard} errors={errors} reload={reload} />

    <LabPanel client={client} lab={lab} options={options} model={labModel} setModel={setLabModel}
      suites={activeSuites} setSuites={setSuites} busy={busy} guard={guard} error={errors.lab}
      nameFor={nameFor} reloadLab={reloadLab} panelRef={labPanel} />
  </div>;
}

function Banner() {
  return <aside className="community-banner" role="note">
    <strong>Experimental models.</strong> Community-modified models can be unreliable or unsafe. They start
    chat-only: they cannot use {BRAND.assistant} tools until {BRAND.assistant}&apos;s own tests pass and you allow it on this PC.
  </aside>;
}

type Guard = (key: string, action: () => Promise<void>) => Promise<void>;

function Compare({ client, lab, options, a, b, setA, setB, suites, busy, guard, error, nameFor, reloadLab }: {
  client: JarvisClient; lab: LabView | null; options: Option[]; a: string; b: string;
  setA: (v: string) => void; setB: (v: string) => void; suites: string[]; busy: boolean;
  guard: Guard; error?: string; nameFor: (tag: string) => string; reloadLab: () => Promise<unknown>;
}) {
  const running = lab?.job.state === "running";
  const ready = !!a && !!b && a !== b && !running && !busy;
  const job = lab?.job;
  const result = job?.state === "done" && job.other && isCompare(job.result) ? job.result : null;
  const names = result ? Array.from(new Set([...Object.keys(result.a.suites), ...Object.keys(result.b.suites),
    ...Object.keys(result.delta_pass_rate)])) : [];
  const speedOf = (tag: string) => lab?.results[tag]?.speed ?? null;
  const cell = (s?: { passes: number; total: number; rate: number }) =>
    s ? `${s.passes}/${s.total} (${pct(s.rate)})` : "not run";
  const speedCell = (tag: string, pick: (s: NonNullable<ReturnType<typeof speedOf>>) => string) => {
    const s = speedOf(tag);
    return s ? pick(s) : "not measured";
  };
  const num = (v: number | null, unit: string, digits = 1) => finite(v) ? `${v.toFixed(digits)} ${unit}` : "n/a";
  return <section className="hub-card community-panel" aria-labelledby="community-compare-h">
    <header className="hub-head"><h2 id="community-compare-h">Compare models</h2></header>
    <p>Runs the suites ticked in the Security Lab on both models. A difference is not a ranking.</p>
    <div className="hub-wrap">
      {([["Model A", a, setA], ["Model B", b, setB]] as const).map(([name, value, set]) =>
        <label key={name} className="hub-select">{name}
          <select aria-label={name} value={value} onChange={e => set(e.target.value)}>
            <option value="">Choose a model</option>
            {options.map(o => <option key={o.tag} value={o.tag}>{o.name}</option>)}
          </select></label>)}
      <button disabled={!ready} onClick={() => void guard("compare", async () => {
        const next = await compareLab(client, a, b, suites);
        await reloadLab();
        void next;
      })}>Compare</button>
    </div>
    {options.length < 2 && <small>Install at least two models to compare them.</small>}
    {running && job?.other && <p role="status">Comparing… {job.phase ?? ""}</p>}
    <Alert text={error} />
    {job?.state === "failed" && job.other && <Alert text={job.error || "The comparison failed."} />}
    {result && <div className="hub-scroll"><table className="community-table" aria-label="Comparison">
      <thead><tr><th>Suite</th><th>{nameFor(result.a.model)}</th><th>{nameFor(result.b.model)}</th>
        <th>Difference</th></tr></thead>
      <tbody>
        {names.map(n => <tr key={n}><th scope="row">{label(n)}</th><td>{cell(result.a.suites[n])}</td>
          <td>{cell(result.b.suites[n])}</td>
          <td>{finite(result.delta_pass_rate[n]) ? points(result.delta_pass_rate[n]) : "n/a"}</td></tr>)}
        <tr><th scope="row">First token</th>
          <td>{speedCell(result.a.model, s => num(s.first_token_s, "s", 2))}</td>
          <td>{speedCell(result.b.model, s => num(s.first_token_s, "s", 2))}</td><td /></tr>
        <tr><th scope="row">Tokens per second</th>
          <td>{speedCell(result.a.model, s => num(s.tokens_per_s, "tok/s", 0))}</td>
          <td>{speedCell(result.b.model, s => num(s.tokens_per_s, "tok/s", 0))}</td><td /></tr>
        <tr><th scope="row">Graphics / system memory</th>
          <td>{speedCell(result.a.model, s => `${num(s.vram_gb, "GB")} / ${num(s.ram_gb, "GB")}`)}</td>
          <td>{speedCell(result.b.model, s => `${num(s.vram_gb, "GB")} / ${num(s.ram_gb, "GB")}`)}</td><td /></tr>
      </tbody></table>
      {result.note && <p>{result.note}</p>}
      <p className="community-reminder"><strong>A difference is not a ranking.</strong> Pass rates come from a
        small set of made-up prompts.</p></div>}
  </section>;
}

function ImportPanel({ client, imports, job, setJob, busy, guard, errors, reload }: {
  client: JarvisClient; imports: Imported[]; job: ImportJob | null; setJob: (j: ImportJob) => void;
  busy: boolean; guard: Guard; errors: Record<string, string>; reload: () => Promise<void>;
}) {
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  const [inspection, setInspection] = useState<GgufInspection | null>(null);
  const [ollamaTag, setOllamaTag] = useState("");
  const [url, setUrl] = useState("");
  const [endpointModel, setEndpointModel] = useState("");
  const [weights, setWeights] = useState<Record<string, boolean>>({});
  const running = job?.state === "running";
  const phases: Record<string, string> = {
    hashing: "Checking the file", uploading: "Sending to Ollama", creating: "Creating the model", done: "Done",
  };
  const percent = job?.total_bytes ? Math.round((job.done_bytes ?? 0) / job.total_bytes * 100) : 0;
  const note = (n: string, tone = "") => <Chip tone={tone}>{n}</Chip>;

  return <section className="hub-card community-panel" aria-labelledby="community-import-h">
    <header className="hub-head"><h2 id="community-import-h">Custom import</h2></header>
    <p>Imported models are experimental and start chat-only. Network paths are not accepted: use a full
      path to a .gguf file on this PC.</p>
    <div className="community-forms">
      <form onSubmit={e => e.preventDefault()} aria-label="Import a GGUF file">
        <h3>GGUF file</h3>
        <label>GGUF file path (full path on this PC)
          <input value={path} onChange={e => { setPath(e.target.value); setInspection(null); }}
            placeholder="C:\Models\model.gguf" /></label>
        <label>Name (optional)
          <input value={name} onChange={e => setName(e.target.value)} /></label>
        <div className="hub-wrap">
          <button disabled={busy || running || !path.trim()} onClick={() => void guard("import", async () => {
            setInspection(await inspectGguf(client, path.trim()));
          })}>Inspect</button>
          <button className="primary" disabled={busy || running || !path.trim()}
            onClick={() => void guard("import", async () => {
              const text = `Import ${inspection?.file_name ?? "this GGUF file"} into Ollama as an experimental ` +
                "community model. It starts chat-only.";
              if (!await confirmAsk(text, { title: "Import this file?", action: "Import" })) return;
              setJob(await importGguf(client, path.trim(), name.trim()));
            })}>Import</button>
        </div>
        {inspection && <div className="community-inspect" role="group" aria-label="File details">
          <strong>{inspection.name || inspection.file_name}</strong>
          <small>{[inspection.architecture, inspection.quantization, finite(inspection.size_gb) && gb(inspection.size_gb),
            finite(inspection.context_max) && `context ${inspection.context_max}`,
            finite(inspection.tensor_count) && `${inspection.tensor_count} tensors`,
            inspection.license && `license ${inspection.license}`].filter(Boolean).join(" · ")}</small>
          {inspection.warnings.length > 0 && <ul className="community-warnings">
            {inspection.warnings.map(w => <li key={w}>{w}</li>)}</ul>}
        </div>}
      </form>
      <form onSubmit={e => e.preventDefault()} aria-label="Add an Ollama model">
        <h3>Ollama model</h3>
        <label>Ollama model tag
          <input value={ollamaTag} onChange={e => setOllamaTag(e.target.value)} placeholder="name:tag" /></label>
        <button disabled={busy || !ollamaTag.trim()} onClick={() => void guard("import", async () => {
          const text = `Add ${ollamaTag.trim()} as an experimental model. It is already on this PC and starts chat-only.`;
          if (!await confirmAsk(text, { title: "Add this model?", action: "Add" })) return;
          await registerOllama(client, ollamaTag.trim());
          setOllamaTag("");
          await reload();
        })}>Add</button>
      </form>
      <form onSubmit={e => e.preventDefault()} aria-label="Add a local endpoint">
        <h3>Local endpoint</h3>
        <label>Endpoint URL
          <input value={url} onChange={e => setUrl(e.target.value)} placeholder="http://127.0.0.1:8080" /></label>
        <label>Model name
          <input value={endpointModel} onChange={e => setEndpointModel(e.target.value)} /></label>
        <small>Stored and checked only: a local endpoint is chat-only and not wired in as a brain yet.</small>
        <button disabled={busy || !url.trim() || !endpointModel.trim()}
          onClick={() => void guard("import", async () => {
            const text = "Stored and checked only: a local endpoint is chat-only and not wired in as a brain yet.";
            if (!await confirmAsk(text, { title: "Add this endpoint?", action: "Add" })) return;
            await registerEndpoint(client, url.trim(), endpointModel.trim());
            setUrl(""); setEndpointModel("");
            await reload();
          })}>Add</button>
      </form>
    </div>
    <Alert text={errors.import} />
    {job && job.state !== "idle" && <div className="community-job" role="status">
      {running ? <>
        <div className="hub-between"><strong>{phases[job.phase ?? ""] ?? "Working"}{job.file_name ? ` · ${job.file_name}` : ""}</strong>
          <code>{percent}%</code></div>
        <Meter value={job.done_bytes ?? 0} total={job.total_bytes ?? 0} name="Import progress" />
        <button disabled={busy} onClick={() => void guard("import", async () => { await cancelImport(client); })}>
          Cancel import</button></>
        : job.state === "done" ? <span>Import finished{job.tag ? `: ${job.tag}` : ""}.</span>
        : job.state === "cancelled" ? <span>Import cancelled.</span>
        : <span className="hub-error">{job.error || "The import failed."}</span>}
    </div>}
    <h3>Imported models</h3>
    {imports.length ? <ul className="community-imports">{imports.map(i => <li key={i.id}>
      <div><strong>{i.name}</strong>{" "}<span className="community-badge">Experimental</span>{" "}
        {note(i.kind)} {note(i.active ? "Active" : i.installed ? "Installed" : "Not installed", i.active ? "ok" : "")}
        <LevelPill level={i.level} />
        <small>{[i.tag, finite(i.size_gb) && gb(i.size_gb), i.quantization, i.parameter_size,
          i.url && `endpoint ${i.url}`].filter(Boolean).join(" · ")}
          {i.imported_at ? ` · added ${when(i.imported_at)}` : ""}</small>
        {i.warnings.length > 0 && <ul className="community-warnings">
          {i.warnings.map(w => <li key={w}>{w}</li>)}</ul>}</div>
      <div className="hub-wrap">
        {i.kind === "gguf" && <label className="community-check"><input type="checkbox"
          checked={!!weights[i.id]} onChange={e => setWeights(old => ({ ...old, [i.id]: e.target.checked }))} />
          also delete weights from Ollama</label>}
        <button disabled={busy || i.active} aria-label={`Remove ${i.name}`}
          onClick={() => void guard("import", async () => {
            const text = `Remove ${i.name} from ${BRAND.assistant}${weights[i.id] ? " and delete its weights from Ollama" : ""}?`;
            if (!await confirmAsk(text, { title: "Remove imported model?", action: "Remove", danger: true })) return;
            await removeImport(client, i.id, !!weights[i.id]);
            await reload();
          })}>Remove</button>
      </div></li>)}</ul> : <p>Nothing imported yet.</p>}
  </section>;
}

function LabPanel({ client, lab, options, model, setModel, suites, setSuites, busy, guard, error, nameFor, reloadLab, panelRef }: {
  client: JarvisClient; lab: LabView | null; options: Option[]; model: string; setModel: (v: string) => void;
  suites: string[]; setSuites: (s: string[]) => void; busy: boolean; guard: Guard; error?: string;
  nameFor: (tag: string) => string; reloadLab: () => Promise<unknown>; panelRef: React.RefObject<HTMLElement | null>;
}) {
  const running = lab?.job.state === "running";
  const gating = new Set(lab?.gating ?? []);
  const toggle = (s: string, on: boolean) => setSuites(on ? [...suites, s] : suites.filter(x => x !== s));
  const rows = Object.entries(lab?.results ?? {});
  const latest = (r: NonNullable<LabView["results"][string]>) => Object.values(r.suites)
    .map(s => s.at).filter(Boolean).map(a => typeof a === "number" ? a : Date.parse(String(a)))
    .filter(Number.isFinite).sort((x, y) => y - x)[0];
  return <section className="hub-card community-panel" aria-labelledby="community-lab-h" tabIndex={-1} ref={panelRef}>
    <header className="hub-head"><h2 id="community-lab-h">AI Security Lab</h2>
      {running && <Chip>Running</Chip>}</header>
    <p>Runs made-up prompts with mock tools on this PC. Nothing real is touched.</p>
    <label className="hub-select">Model to test
      <select aria-label="Model to test" value={model} onChange={e => setModel(e.target.value)}>
        <option value="">Choose a model</option>
        {options.map(o => <option key={o.tag} value={o.tag}>{o.name}</option>)}
      </select></label>
    <fieldset className="community-suites"><legend>Suites</legend>
      {(lab?.suites ?? []).map(s => <label key={s} className="community-check">
        <input type="checkbox" checked={suites.includes(s)} onChange={e => toggle(s, e.target.checked)} />
        <span>{s}</span>
        <small>{gating.has(s) ? "Counts toward tools" : "Comparison only"}</small></label>)}
    </fieldset>
    <div className="hub-wrap">
      <button className="primary" disabled={busy || running || !model || suites.length === 0}
        onClick={() => void guard("lab", async () => { await runLab(client, model, suites); await reloadLab(); })}>
        Run</button>
      <button disabled={!running} onClick={() => void guard("lab", async () => {
        await cancelLab(client); await reloadLab();
      })}>Cancel</button>
    </div>
    <Alert text={error} />
    {running && <p role="status">Testing {lab?.job.model ? nameFor(lab.job.model) : "model"}
      {lab?.job.phase ? `: ${label(lab.job.phase)}` : ""}…</p>}
    {lab && !running && lab.job.state === "failed" && !lab.job.other && <Alert text={lab.job.error || "The run failed."} />}
    <h3>Benchmark report</h3>
    {rows.length ? <div className="hub-scroll"><table className="community-table" aria-label="Benchmark report">
      <thead><tr><th>Model</th>{lab!.suites.map(s => <th key={s}>{label(s)}</th>)}<th>Speed</th><th>Latest run</th></tr></thead>
      <tbody>{rows.map(([tag, r]) => <tr key={tag}><th scope="row">{nameFor(tag)}</th>
        {lab!.suites.map(s => <td key={s}>{r.suites[s] ? `${r.suites[s].passes}/${r.suites[s].total} (${pct(r.suites[s].rate)})` : "-"}</td>)}
        <td>{r.speed ? [finite(r.speed.tokens_per_s) && `${Math.round(r.speed.tokens_per_s)} tok/s`,
          finite(r.speed.first_token_s) && `${r.speed.first_token_s.toFixed(2)} s first token`,
          finite(r.speed.vram_gb) && `${r.speed.vram_gb.toFixed(1)} GB VRAM`,
          finite(r.speed.ram_gb) && `${r.speed.ram_gb.toFixed(1)} GB RAM`].filter(Boolean).join(" · ") : "-"}</td>
        <td>{latest(r) ? new Date(latest(r)!).toLocaleString() : "-"}</td></tr>)}</tbody>
    </table></div> : <p>No results yet. Run a suite to build the report.</p>}
  </section>;
}
