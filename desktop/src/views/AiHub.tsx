import "./AiHub.css";
import Loading from "../ui/Loading";
import RefreshButton from "../ui/RefreshButton";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { JarvisClient } from "../api";
import { changeDownload, deleteModel, getDownloads, getHub, runBenchmark } from "../aiHub";
import type { Capability, FitClass, HistoryItem, HubModel, HubView, Placement, Purpose, ToolTest } from "../aiHub";
import { confirmAsk } from "../ui/ask";
import Tabs, { type TabRequest } from "../ui/Tabs";
import Brains from "./Models";
import Community from "./Community";
import { AddEngine } from "./SetupPanel";
import { BRAND } from "../branding";

export const purposes: Record<Purpose, [string, string]> = {
  voice: ["Voice", `Fast, natural ${BRAND.live} calls`],
  balanced: ["Everyday", "Chat, tools and automation"],
  lite: ["Lite", "Battery saving and low memory"],
  coding: ["Coding", "Programming and debugging"],
  deep: ["Deep", "Complex reasoning and planning"],
};
const purposeKeys = Object.keys(purposes) as Purpose[];
const capabilities: Capability[] = ["tools", "reasoning", "vision", "coding"];
const fits = new Set<FitClass>(["recommended", "compatible", "compatible_reduced_context", "cpu_fallback"]);
export const blocked = new Set<FitClass>(["insufficient_memory", "insufficient_storage", "incompatible"]);
const number = new Intl.NumberFormat("en", { maximumFractionDigits: 1, useGrouping: false });
export const gb = (n: number) => `${number.format(n)} GB`;
const elapsed = (s: number) => s < 60 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`;
const titleCase = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const message = (e: unknown) => e instanceof Error ? e.message : String(e);
export const size = (m: HubModel) => m.engines.ollama.download_gb;
export const tag = (m: HubModel) => m.engines.ollama.tag;
const placement = { gpu: "GPU", hybrid: "GPU + RAM", cpu: "CPU" };
export const sentences = {
  gpu: "Runs fully on the graphics card", hybrid: "Runs split between the graphics card and RAM",
  cpu: "Runs on the processor",
};

const paths = {
  voice: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 11a7 7 0 0 0 14 0 M12 18v4m-4 0h8",
  balanced: "m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z M20 2v4m-2-2h4",
  lite: "M20 3C9 3 3 8 4 15c1 6 9 7 13 1 3-4 4-10 3-13z M3 22l12-14",
  coding: "m7 6-6 6 6 6m10-12 6 6-6 6m-4-15-3 18",
  deep: "M12 5c-2-5-8-2-7 2-4 1-4 6-2 8-1 5 5 8 9 4 4 4 10 1 9-4 3-2 3-7-2-8 1-4-5-7-7-2z M12 5v14m-6-9 3 2m6 3 3-2",
  refresh: "M20 10a8 8 0 1 0-1 7 M20 3v7h-7",
  pc: "M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M12 11v6m0-11v1",
};

function Icon({ name }: { name: keyof typeof paths }) {
  return <svg className="hub-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]} />
  </svg>;
}

export function Chip({ children, tone = "" }: { children: ReactNode; tone?: string }) {
  return <span className="hub-chip" data-tone={tone}>{children}</span>;
}

function ToolStatus({ verified, test }: { verified?: boolean; test?: ToolTest | null }) {
  if (verified) return <Chip tone="ok">Verified</Chip>;
  if (test) return <Chip tone="warn">Not verified</Chip>;
  return <Chip>Not tested</Chip>;
}

function benchmarkFor(view: HubView, model: HubModel) {
  return model.benchmark === undefined ? view.benchmarks?.[model.id] : model.benchmark;
}

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

const seconds = (value: number) => `${value.toFixed(value < 1 ? 2 : 1)} s`;
const measuredGb = (value: number) => `${value.toFixed(1)} GB`;
const benchmarkKey = (id: string) => `benchmark:${id}`;

function RunsOn({ value }: { value: Placement }) {
  return value ? <Chip tone={value === "hybrid" ? "warn" : "accent"}>{placement[value]}</Chip> : <>—</>;
}

function FitBadge({ fit }: { fit: HubModel["fit"] }) {
  const labels: Record<FitClass, string> = {
    recommended: "Recommended",
    compatible: fit.placement === "cpu" ? "Fits on the processor" : "Fits the GPU",
    compatible_reduced_context: "Fits (2k context)",
    cpu_fallback: fit.placement === "hybrid" ? "GPU + RAM" : "Processor",
    slow: "Slow", experimental: "Experimental", insufficient_memory: "Doesn't fit",
    insufficient_storage: "Not enough disk", incompatible: "Incompatible",
  };
  const tone = blocked.has(fit.class) ? "danger"
    : fits.has(fit.class) && fit.class !== "cpu_fallback" ? "ok" : "warn";
  return <Chip tone={tone}>{labels[fit.class]}</Chip>;
}

export function Bar({ value, total, label }: { value: number; total: number; label: string }) {
  const percent = total > 0 ? Math.max(0, Math.min(100, Math.round(value / total * 100))) : 0;
  return <div className="hub-bar" role="progressbar" aria-label={label}
    aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
    <span style={{ width: `${percent}%` }} />
  </div>;
}

function HardwareCard({ view }: { view: HubView }) {
  const { gpus, primary_gpu, cpu, memory, engines } = view.hardware;
  const primary = primary_gpu === null ? undefined : gpus[primary_gpu];
  const gpu = primary && !primary.integrated ? primary : gpus.find(g => !g.integrated);
  const integrated = gpus.filter(g => g.integrated).map(g => g.name).join(", ");
  const budget = view.models[0]?.fit.gpu_budget_gb;
  return <section className="hub-card">
    <header className="hub-head"><h2><Icon name="pc" /> This PC</h2>
      <Chip tone={engines.ollama.running ? "ok" : "warn"}>
        {engines.ollama.installed === false ? "No local AI engine yet" : engines.ollama.running ? `Ollama ${engines.ollama.version || ""} running` : "Ollama isn't running"}
      </Chip></header>
    <div className="hub-stats">
      <div><h3>Graphics</h3><strong>{gpu?.name || "No dedicated graphics card"}</strong>
        {gpu ? <><small>{gb(gpu.dedicated_vram_gb)} dedicated
          {budget != null && ` · ${gb(budget)} available for AI`}</small>
          {budget != null && <Bar value={budget} total={gpu.dedicated_vram_gb} label="GPU budget" />}</>
          : <small>Models run on the processor</small>}
        {integrated && <small>{integrated} (integrated, not used for AI)</small>}
      </div>
      <div><h3>Memory</h3><strong>{gb(memory.total_gb)} RAM</strong>
        <small data-low={memory.available_gb < 4}>{gb(memory.available_gb)} free right now</small>
        <Bar value={memory.total_gb - memory.available_gb} total={memory.total_gb} label="RAM used" />
      </div>
      <div><h3>Processor</h3><strong>{cpu.name}</strong>
        <small>{cpu.cores_physical} cores · {cpu.cores_logical} threads{cpu.features.avx2 && " · AVX2"}</small>
      </div>
      <div><h3>Storage</h3><strong>{gb(view.storage.free_gb)} free</strong>
        <small>Models use {gb(view.storage.used_by_models_gb)}</small>
      </div>
    </div>
  </section>;
}

interface Actions {
  busy: boolean;
  testing: string | null;
  test: (m: HubModel) => void;
  start: (m: HubModel) => void;
  remove: (name: string, tag: string, size: number) => void;
  control: (action: "cancel" | "retry") => void;
  error: (key: string) => ReactNode;
}
type ContentProps = { view: HubView; actions: Actions };

function DownloadButton({ model, view, actions, detail, primary }: ContentProps & {
  model: HubModel; detail?: boolean; primary?: boolean;
}) {
  return <button className={primary && !model.installed ? "primary" : "small-button"}
    disabled={actions.busy || model.installed || view.download.running || blocked.has(model.fit.class)}
    onClick={() => actions.start(model)}>
    {model.installed ? "Installed" : detail ? `Download ${gb(size(model))}` : "Download"}
  </button>;
}

function EverydayCard({ view, onConfigure }: { view: HubView; onConfigure: () => void }) {
  const current = view.models.find(m => tag(m) === view.selected);
  return <article className="hub-card hub-everyday" aria-label="Everyday profile">
    <span className="hub-tile"><Icon name="balanced" /></span>
    <div className="hub-everyday-copy">
      <div className="hub-wrap"><h2>Everyday</h2><span className="hub-pill" data-tone="accent">Balanced default</span></div>
      <p>{view.selected
        ? <>Everyday replies use <strong>{current?.name ?? view.selected}</strong>. Pick other models per profile under Brains.</>
        : "No everyday model is selected yet. Pick one under Brains."}</p>
    </div>
    <button className="hub-configure" onClick={onConfigure}>Configure Everyday</button>
  </article>;
}

function Recommendations({ view, actions }: ContentProps) {
  return <section><h2 className="hub-label">Recommended for this PC</h2>
    <div className="hub-purposes">{purposeKeys.map(key => {
      const m = view.models.find(entry => entry.id === view.recommendations[key]?.[0]);
      return <article key={key} className="hub-card hub-purpose" aria-label={purposes[key][0]}>
        <div className="hub-between"><Icon name={key} />{m && <RunsOn value={m.fit.placement} />}</div>
        <h3>{purposes[key][0]}</h3><p>{purposes[key][1]}</p>
        <strong>{m?.name || "No model fits this PC yet"}</strong>
        {m && <footer>{m.installed ? <>
          <span className="hub-ok">Installed{tag(m) === view.selected && " · in use"}</span>
          {m.fit.measured && <small>Measured {gb(m.fit.need_gb)} of {gb(m.fit.gpu_budget_gb)}</small>}
        </> : <><small>{gb(size(m))} download
          {(m.fit.class === "slow" || m.fit.placement === "hybrid") && " · slower: runs partly from RAM"}</small>
          <DownloadButton model={m} view={view} actions={actions} primary />
        </>}{actions.error(m.id)}</footer>}
      </article>;
    })}</div>
  </section>;
}

function installedRows(view: HubView) {
  const catalog = view.models.filter(m => m.installed).map(m => ({
    name: m.name, tag: tag(m), subtitle: tag(m), placement: m.fit.placement,
    loaded: m.loaded || view.hardware.loaded.includes(tag(m)),
    size: view.hardware.models.find(local => local.name === tag(m))?.size_gb ?? size(m),
    benchmark: benchmarkFor(view, m), verified: m.tools_verified,
  }));
  return [...catalog, ...view.other_installed.map(local => ({
    name: local.tag, tag: local.tag, subtitle: `Not in ${BRAND.assistant}'s catalog`, placement: null,
    loaded: view.hardware.loaded.includes(local.tag), size: local.size_gb,
    benchmark: undefined, verified: undefined,
  }))];
}

function Installed({ view, actions }: ContentProps) {
  const rows = installedRows(view);
  return <section className="hub-card"><header className="hub-head">
    <h2>Installed models</h2><Chip>{rows.length} models</Chip></header>
    {rows.length ? <div className="hub-scroll"><table><thead><tr>
      {["Model", "Size", "Runs on", "Status", "Tools", "Actions"].map(s => <th key={s}>{s}</th>)}
    </tr></thead><tbody>{rows.map(row => {
      const everyday = row.tag === view.selected;
      const locked = row.loaded || everyday;
      const speed = row.benchmark?.bench?.tokens_per_s;
      return <tr key={row.tag}><td><strong>{row.name}</strong><small>{row.subtitle}</small>
        {finite(speed) && <small>{Math.round(speed)} tok/s</small>}</td>
        <td>{gb(row.size)}</td><td><RunsOn value={row.placement} /></td>
        <td><Chip tone={locked ? "ok" : ""}>{row.loaded ? everyday ? "Loaded · everyday" : "Loaded"
          : everyday ? "Everyday" : "Ready"}</Chip></td>
        <td className="hub-tools-cell"><ToolStatus verified={row.verified} test={row.benchmark?.tool_test} /></td>
        <td><button aria-label={`Delete ${row.name}`} title={locked ? `In use by ${BRAND.assistant}` : `Delete ${row.name}`}
          disabled={locked || actions.busy} onClick={() => actions.remove(row.name, row.tag, row.size)}>
          <Icon name="trash" /></button>{actions.error(row.tag)}</td></tr>;
    })}</tbody></table></div> : <p>No installed models</p>}
    <footer>Models folder: <code>{view.storage.model_dir}</code></footer>
  </section>;
}

function timestamp(time: HistoryItem["time"]) {
  return typeof time === "number" ? (time < 1e12 ? time * 1000 : time) : Date.parse(time);
}

function DownloadCard({ view, actions, full = false }: ContentProps & { full?: boolean }) {
  const d = view.download;
  const history = [...(view.history ?? [])].sort((a, b) => timestamp(b.time) - timestamp(a.time));
  function modelName(item: { name?: string | null; model: string | null; id?: string | null }) {
    return item.name || view.models.find(m => m.id === item.id || m.id === item.model ||
      tag(m) === item.model)?.name || item.model;
  }
  const recent = history[0];
  const percent = d.percent ?? (d.total ? d.completed * 100 / d.total : 0);
  return <div className="hub-stack"><section className="hub-card">
    <header className="hub-head"><h2>Download</h2>{d.running && <Chip>{d.status}</Chip>}</header>
    {d.running ? <div className="hub-stack"><div className="hub-between">
      <strong>{modelName(d)}</strong><code>{number.format(percent)}%</code></div>
      <Bar value={percent} total={100} label="Download progress" />
      <small>{number.format(d.completed / 1e9)} of {gb(d.total / 1e9)}
        {d.speed_bps != null && ` · ${(d.speed_bps / 1e6).toFixed(1)} MB/s`}
        {d.eta_s != null && ` · about ${elapsed(d.eta_s)} left`}</small>
      <button disabled={actions.busy} onClick={() => actions.control("cancel")}>Cancel</button>
    </div> : ["failed", "error", "cancelled"].includes(d.state) || d.error ? <>
      <p>{d.error || (d.state === "cancelled" ? "Cancelled" : d.status)}</p>
      <button disabled={actions.busy} onClick={() => actions.control("retry")}>Retry</button>
    </> : <p>No download running</p>}
    {actions.error("download")}
    {recent && <footer>Recent: {modelName(recent)} · {recent.outcome} · {gb(recent.size_gb)}</footer>}
  </section>
    {full && <section className="hub-card"><h2>Download history</h2>
      {history.length ? <ol className="hub-history">{history.map((item, index) =>
        <li key={`${item.time}-${index}`}><time>{new Date(timestamp(item.time)).toLocaleString()}</time>
          <strong>{modelName(item)}</strong><span>{item.outcome}</span>
          <span>{gb(item.size_gb)}</span><span>{elapsed(item.duration_s)}</span></li>)}</ol>
        : <p>No download history</p>}</section>}
  </div>;
}

function BenchmarkDetail({ model, view, actions }: ContentProps & { model: HubModel }) {
  const benchmark = benchmarkFor(view, model);
  const bench = benchmark?.bench;
  const test = benchmark?.tool_test;
  const date = [bench?.at, benchmark?.at, test?.at].find(value => value && finite(Date.parse(value)));
  const installedDigest = view.hardware.models.find(local => local.name === tag(model))?.digest;
  const changed = !!(installedDigest && benchmark?.digest && installedDigest !== benchmark.digest);
  const stats: [string, string][] = [];

  if (finite(bench?.first_token_s)) stats.push(["First reply", seconds(bench.first_token_s)]);
  if (finite(bench?.tokens_per_s)) stats.push(["Speed", `${Math.round(bench.tokens_per_s)} tokens/s`]);
  const ram = finite(bench?.ram_gb) && bench.ram_gb > 0 ? measuredGb(bench.ram_gb) : "";
  if (finite(bench?.vram_gb)) {
    stats.push(["Graphics memory", measuredGb(bench.vram_gb) + (ram ? ` + ${ram} RAM` : "")]);
  } else if (ram) {
    stats.push(["RAM", ram]);
  }
  if (finite(bench?.cold_load_s)) stats.push(["Cold load", seconds(bench.cold_load_s)]);

  const explanations: string[] = [];
  if (test && !model.tools_verified) {
    const { passes, total, version } = test;
    if (finite(passes) && finite(total) && passes < total) {
      explanations.push(`Failed ${total - passes} of ${total} checks.`);
    }
    if ((version ?? 1) < 2) explanations.push("Tested with an older, easier test: run it again.");
    if (changed) explanations.push("The model changed since the test.");
  }

  const categories = Object.entries(test?.by_category ?? {}).map(([category, counts]) => {
    const [passes, total] = counts ?? [];
    if (!finite(passes) || !finite(total)) return null;
    return <Chip key={category} tone={passes < total ? "warn" : ""}>{category} {passes}/{total}</Chip>;
  }).filter(Boolean);
  const failures = (test?.cases ?? []).map((entry, index) => {
    if (entry?.passed !== false || !entry.case) return null;
    return <li key={`${entry.case}-${index}`}>
      <strong>{entry.case}</strong>{entry.reason && <> · {entry.reason}</>}
    </li>;
  }).filter(Boolean);

  return <section className="hub-benchmark">
    <h3>Measured on this PC</h3>
    {date && <small>Measured <time dateTime={date}>{new Date(date).toLocaleDateString()}</time></small>}
    {stats.length > 0 && <dl>
      {stats.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>}
    <div className="hub-between"><h3>Tool calling</h3>
      <ToolStatus verified={model.tools_verified} test={test} />
    </div>
    {explanations.map(text => <p key={text}>{text}</p>)}
    {categories.length > 0 && <div className="hub-wrap">{categories}</div>}
    {failures.length > 0 && <ul className="hub-test-failures">{failures}</ul>}
    <button className="hub-test-button" disabled={actions.busy || view.download.running}
      onClick={() => actions.test(model)}>Test on this PC</button>
    {actions.testing === model.id && <div className="hub-test-progress" role="status">
      <small>Testing… this takes about a minute</small>
      <div className="hub-bar" aria-hidden="true"><span /></div>
    </div>}
    {actions.error(benchmarkKey(model.id))}
  </section>;
}

function Detail({ model: m, view, actions }: ContentProps & { model: HubModel }) {
  const heading = useId();
  const fit = m.fit;
  const budget = fit.placement === "cpu" ? fit.ram_budget_gb : fit.gpu_budget_gb;
  const local = installedRows(view).find(r => r.tag === tag(m));
  const specs: [string, ReactNode][] = [
    ["Parameters", `${m.params_b} billion${m.active_params_b != null ? ` (${m.active_params_b} billion active)` : ""}`],
    ["Context", `${m.context.max_tokens / 1024}k tokens`],
    ["Quantization", m.engines.ollama.quantization], ["Download size", gb(size(m))],
    ["Licence", <a href={m.license.url} target="_blank" rel="noreferrer">{m.license.name}</a>],
    ["Source", <a href={m.source_url} target="_blank" rel="noreferrer">{m.source_url.replace(/^https?:\/\//, "")}</a>],
  ];
  return <aside className="hub-card hub-detail" aria-labelledby={heading}>
    <header><h2 id={heading}>{m.name}</h2><Chip tone="accent">{tag(m)}</Chip>
      {m.notes && <p>{m.notes}</p>}</header>
    <section className="hub-fit"><div className="hub-between"><strong>Fit on this PC</strong>
      <Chip>{fit.measured ? "Measured" : "Estimate"}</Chip></div>
      <small>{gb(fit.need_gb)} of {gb(budget)} {fit.placement === "cpu" ? "RAM" : "GPU"} budget</small>
      <Bar value={fit.need_gb} total={budget} label="Model memory requirement" />
      {fit.placement && <p>{sentences[fit.placement]}</p>}
      <ul>{fit.reasons.map(reason => <li key={reason}>{reason}</li>)}
        {fit.warnings.map(warning => <li key={warning} className="hub-warning">
          <span aria-label="Warning">⚠</span> {warning}</li>)}</ul>
    </section>
    {m.installed && <BenchmarkDetail model={m} view={view} actions={actions} />}
    <section><h3 className="hub-label">Technical specifications</h3><dl>
      {specs.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl></section>
    <section><h3 className="hub-label">Good for</h3><div className="hub-wrap">
      {m.purposes.map(p => <Chip key={p}>{purposes[p]?.[0] ?? p}</Chip>)}</div></section>
    <DownloadButton model={m} view={view} actions={actions} primary detail />
    {local && !local.loaded && local.tag !== view.selected &&
      <button disabled={actions.busy} onClick={() => actions.remove(m.name, local.tag, local.size)}>Delete</button>}
    {actions.error(m.id)}{actions.error(tag(m))}
    <small>{BRAND.assistant} uses new models for its tools only after they pass a tool-calling test on this PC.</small>
  </aside>;
}

const emptyFilters = { query: "", segment: "All", Purpose: "", Family: "", Size: "", Licence: "", Capability: "" };
type SelectKey = Exclude<keyof typeof emptyFilters, "query" | "segment">;
const buckets = ["<2 GB", "2–8 GB", "8–20 GB", ">20 GB"];
function sizeBucket(n: number) {
  if (n < 2) return buckets[0];
  if (n < 8) return buckets[1];
  return n <= 20 ? buckets[2] : buckets[3];
}

function Explore({ view, actions }: ContentProps) {
  const [filters, setFilters] = useState(emptyFilters);
  const [selection, select] = useState("");
  const update = (key: keyof typeof filters, value: string) => setFilters(old => ({ ...old, [key]: value }));
  const choices: Record<SelectKey, string[]> = {
    Purpose: purposeKeys.map(k => purposes[k][0]),
    Family: [...new Set(view.models.map(m => m.family))].sort(),
    Size: buckets, Licence: ["Commercial use", "Non-commercial"],
    Capability: capabilities.map(titleCase),
  };
  const query = filters.query.trim().toLowerCase();
  const visible = view.models.filter(m =>
    [m.name, m.family, m.publisher, m.license.name].some(s => s.toLowerCase().includes(query)) &&
    (filters.segment !== "Installed" || m.installed) &&
    (filters.segment !== "Fits this PC" || fits.has(m.fit.class)) &&
    (!filters.Purpose || m.purposes.some(p => purposes[p]?.[0] === filters.Purpose)) &&
    (!filters.Family || filters.Family === m.family) &&
    (!filters.Size || filters.Size === sizeBucket(size(m))) &&
    (!filters.Licence || m.license.commercial === (filters.Licence === "Commercial use")) &&
    (!filters.Capability || capabilities.some(c => titleCase(c) === filters.Capability && m.capabilities[c])),
  );
  const current = visible.find(m => m.id === selection) ?? visible[0];
  const fitOrder: FitClass[] = ["recommended", "compatible", "compatible_reduced_context", "cpu_fallback"];
  const best = fitOrder.map(rank => visible.find(m => !m.installed && m.fit.class === rank)).find(Boolean);
  return <div className="hub-stack"><div className="hub-toolbar">
    <input type="search" aria-label="Search models" placeholder="Search models, families, licences…"
      value={filters.query} onChange={e => update("query", e.target.value)} />
    <div className="hub-segments" role="group" aria-label="Filter models">
      {["All", "Fits this PC", "Installed"].map(segment => <button key={segment}
        aria-pressed={filters.segment === segment} onClick={() => update("segment", segment)}>{segment}</button>)}
    </div><small role="status">Showing {visible.length} of {view.models.length} models</small>
  </div><div className="hub-wrap">{(Object.keys(choices) as SelectKey[]).map(key =>
    <label key={key} className="hub-select">{key}
      <select aria-label={key} value={filters[key]} onChange={e => update(key, e.target.value)}>
        <option value="">Any</option>{choices[key].map(s => <option key={s}>{s}</option>)}
      </select></label>)}
    <button className="hub-reset" onClick={() => setFilters(emptyFilters)}>Reset filters</button></div>
    {current ? <div className="hub-explore"><div className="hub-list">{visible.map(m =>
      <article key={m.id} className="hub-card hub-row" data-active={current.id === m.id}>
        <div className="hub-between"><div className="hub-wrap">
          <button className="hub-select-row" aria-pressed={current.id === m.id}
            onClick={() => select(m.id)}>{m.name}</button>
          <small>· {m.publisher}</small>{m.moe && <Chip>MoE</Chip>}</div>
          <FitBadge fit={m.fit} /></div>
        <div className="hub-wrap">{capabilities.filter(c => m.capabilities[c]).map(c =>
          <Chip key={c}>{titleCase(c)}</Chip>)}
          {m.tools_verified && <Chip tone="ok">Tools verified</Chip>}
        </div>
        {m.fit.reasons[0] && <p>{m.fit.reasons[0]}</p>}
        <footer className="hub-between"><span>{gb(size(m))} · {m.license.commercial ? m.license.name
          : <Chip tone="warn">Non-commercial</Chip>}</span>
          <DownloadButton model={m} view={view} actions={actions} primary={best?.id === m.id} /></footer>
        {actions.error(m.id)}
      </article>)}</div><Detail model={current} view={view} actions={actions} /></div>
      : <p className="hub-card">No models match these filters.</p>}
  </div>;
}

const HUB_TAB_IDS = ["overview", "explore", "installed", "downloads", "brains", "community"];

export default function AiHub({ client, requestedTab }: { client: JarvisClient; requestedTab?: TabRequest | null }) {
  const [view, setView] = useState<HubView | null>(null);
  const [tab, setTab] = useState(() => (requestedTab && HUB_TAB_IDS.includes(requestedTab.tab) ? requestedTab.tab : "overview"));
  useEffect(() => { // Help asked for a tab (a fixed registry id): same effect as clicking it
    if (requestedTab && HUB_TAB_IDS.includes(requestedTab.tab)) setTab(requestedTab.tab);
  }, [requestedTab]);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState({ key: "", text: "" });
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState<string | null>(null);
  const locked = useRef(false);
  const lifetime = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted) return false;
    const id = ++generation.current;
    setRefreshing(true);
    try {
      const next = await getHub(client, signal);
      if (!signal.aborted && generation.current === id) {
        setView(old => ({ ...next, history: next.history ?? old?.history }));
        setLoadError("");
        return true;
      }
    } catch (err) {
      if (!signal.aborted && generation.current === id) setLoadError(message(err));
    } finally {
      if (!signal.aborted && generation.current === id) setRefreshing(false);
    }
    return false;
  }, [client]);

  useEffect(() => {
    const life = new AbortController();
    lifetime.current = life;
    locked.current = false;
    setBusy(false);
    setTesting(null);
    setView(null);
    setLoadError("");
    setActionError({ key: "", text: "" });
    void refresh();
    return () => life.abort();
  }, [refresh]);

  const running = view?.download.running;
  const needsHistory = !!view && view.history === undefined;
  useEffect(() => {
    if (refreshing || running === undefined || (!running && !needsHistory)) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      const id = generation.current;
      try {
        const next = await getDownloads(client, controller.signal);
        if (controller.signal.aborted || generation.current !== id) return;
        setView(old => old && ({
          ...old, download: next.download, history: next.history ?? old.history ?? [],
        }));
        setActionError(old => old.key === "poll" ? { key: "", text: "" } : old);
        if (running && !next.download.running) {
          void refresh();
          return;
        }
      } catch (err) {
        if (controller.signal.aborted || generation.current !== id) return;
        setActionError(old => old.key.startsWith("benchmark:") ? old : { key: "poll", text: message(err) });
      }
      if (running && !controller.signal.aborted) timer = setTimeout(read, 1500);
    }
    if (running) timer = setTimeout(read, 1500);
    else void read();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [client, running, needsHistory, refreshing, refresh]);

  async function act(key: string, operation: (signal: AbortSignal) => Promise<boolean>) {
    const signal = lifetime.current?.signal;
    if (locked.current || !signal || signal.aborted) return;
    locked.current = true;
    setBusy(true);
    setActionError({ key: "", text: "" });
    try {
      if (await operation(signal) && !signal.aborted) await refresh();
    } catch (err) {
      if (!signal.aborted) setActionError({ key, text: message(err) });
    } finally {
      if (!signal.aborted) { locked.current = false; setBusy(false); }
    }
  }

  const actions: Actions = {
    busy: busy || refreshing,
    testing,
    test: m => void act(benchmarkKey(m.id), async signal => {
      if (!view || !m.installed || view.download.running || refreshing) return false;
      const text = "Loads the model and runs about 15 short checks (about a minute). " +
        `It may briefly unload the model ${BRAND.assistant} is using. Nothing is changed on your PC.`;
      if (!await confirmAsk(text, { title: `Test ${m.name} on this PC?`, action: "Run test" }) ||
          signal.aborted) return false;
      setTesting(m.id);
      try {
        await runBenchmark(client, m.id, signal);
        return true;
      } finally {
        if (!signal.aborted) setTesting(null);
      }
    }),
    start: m => void act(m.id, async signal => {
      if (!view || m.installed || view.download.running || blocked.has(m.fit.class)) return false;
      const licence = m.license.commercial ? "commercial use allowed" : "non-commercial use only";
      const memory = m.fit.placement === "gpu" ? "graphics memory" : "memory";
      const text = `${gb(size(m))} from the Ollama library. Licence: ${m.license.name} (${licence}). ` +
        `About ${gb(m.fit.need_gb)} of ${memory} when it runs. ${Math.round(view.storage.free_gb)} GB free on this PC.`;
      if (!await confirmAsk(text, { title: `Download ${m.name}?`, action: "Download" }) || signal.aborted) return false;
      await changeDownload(client, { action: "start", model: m.id, confirmed: true }, signal);
      return true;
    }),
    remove: (name, model, amount) => void act(model, async signal => {
      const text = `Delete ${name} (${gb(amount)}) from this PC? You can download it again later.`;
      if (!await confirmAsk(text, { title: "Delete model?", action: "Delete", danger: true }) ||
          signal.aborted) return false;
      await deleteModel(client, model, signal);
      return true;
    }),
    control: action => void act("download", async signal => {
      await changeDownload(client, action === "cancel" ? { action } : { action, confirmed: true }, signal);
      return true;
    }),
    error: key => actionError.key === key && <small className="hub-error" role="alert">{actionError.text}</small>,
  };
  const tabs = [
    { id: "overview", label: "Overview" },
    { id: "explore", label: `Explore models (${view?.models.length ?? 0})` },
    { id: "installed", label: `Installed (${view ? installedRows(view).length : 0})` },
    { id: "downloads", label: view?.download.running ? "Downloads ●" : "Downloads" },
    { id: "brains", label: "Brains" },
    { id: "community", label: "Community" },
  ];
  return <div className="page hub-page">
    <header className="hub-heading"><div><h1>AI Hub</h1>
      <p>Choose, download and manage the AI models on this PC. Nothing goes to the cloud unless you add a key.</p></div>
      <RefreshButton className="hub-refresh" disabled={busy} onRefresh={refresh} />
    </header>
    {loadError && <div className="hub-card hub-error" role="alert">{loadError}{" "}
      <button disabled={refreshing} onClick={() => void refresh()}>Retry</button></div>}
    {actions.error("poll")}
    {view && <AddEngine view={view} onDone={() => void refresh()} />}
    {!view ? !loadError && <Loading announce className="hub-card" label="Loading AI Hub…" lines={3} /> :
      <Tabs active={tab} onChange={setTab} tabs={tabs} label="AI Hub navigation">
        {tab === "overview" && <div className="hub-overview"><EverydayCard view={view} onConfigure={() => setTab("brains")} /><HardwareCard view={view} />
          <Recommendations view={view} actions={actions} /><div className="hub-bottom">
            <Installed view={view} actions={actions} /><DownloadCard view={view} actions={actions} />
          </div><footer className="hub-note"><Icon name="info" />
            Memory figures are estimates until {BRAND.assistant} has run a model on this PC; then it shows the measured value.
          </footer></div>}
        {tab === "explore" && <Explore view={view} actions={actions} />}
        {tab === "installed" && <Installed view={view} actions={actions} />}
        {tab === "downloads" && <DownloadCard view={view} actions={actions} full />}
        {tab === "brains" && <Brains client={client} />}
        {tab === "community" && <Community client={client} />}
      </Tabs>}
  </div>;
}
