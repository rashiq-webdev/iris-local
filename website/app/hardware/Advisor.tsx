"use client";

import { useEffect, useId, useState } from "react";
import catalogData from "../../data/model_catalog.json";
import communityData from "../../data/community_catalog.json";
import {
  advise, classify, communityFit, hardwareFromInputs, PURPOSES,
  type AdvisorInputs, type CatalogEntry, type CommunityEntry, type Fit, type GpuChoice, type Purpose,
} from "./recommend";

// Experimental community models: facts read from their listings (config/community_catalog.json), never ranked.
const community = communityData as unknown as { version: string; updated: string; models: CommunityEntry[] };

const FIT_WORDS: Record<string, string> = {
  compatible: "Probably fits the graphics card",
  compatible_reduced_context: "Probably fits the graphics card with a shorter conversation memory",
  cpu_fallback: "Probably runs, split between the card and RAM or on the processor (slower)",
  slow: "Probably runs, but slowly",
  experimental: "Probably runs",
  insufficient_memory: "Probably too big for this PC",
  insufficient_storage: "Not enough free disk space",
  incompatible: "Not compatible",
};

function CommunitySection({ inputs }: { inputs: AdvisorInputs }) {
  const hw = hardwareFromInputs(inputs);
  const rows = community.models
    .map((model) => ({ model, fit: communityFit(model, hw) }))
    .sort((a, b) => a.model.download_gb - b.model.download_gb);
  return (
    <details className="rounded-xl border border-warn/60 bg-panel p-5">
      <summary className="cursor-pointer text-sm uppercase tracking-wider text-warn">
        Experimental community models (optional, off by default)
      </summary>
      <div className="mt-3 grid gap-3 text-sm text-muted">
        <p>
          Community-modified models (abliterated, uncensored or fine-tuned by people outside the original lab) can be unreliable or
          unsafe. Jarvis never downloads or selects them for you, never recommends one, and starts each in chat-only mode: it cannot
          use Jarvis tools until Jarvis&apos;s own tests pass and you allow it on your PC. The permission checks stay in Jarvis, outside
          the model.
        </p>
        <p>
          Listed here are the facts read from each model&apos;s Ollama page on {community.updated}, and a <strong>rough</strong> fit
          guessed from the download size. Nothing has been measured, so the list is sorted by size, not by quality, and a difference
          between a community model and its original is not a ranking. Check each licence yourself.
        </p>
        <ul className="grid gap-3">
          {rows.map(({ model, fit }) => (
            <li key={model.id} className="rounded-lg border border-line bg-panel-2 p-4">
              <p className="font-semibold text-text">
                {model.name} <span className="ml-1 rounded border border-warn/60 px-1.5 py-0.5 text-xs font-normal text-warn">Experimental</span>
              </p>
              <p className="font-mono text-xs">{model.ollama_tag}</p>
              <p className="mt-1">
                {model.category} · {model.modification} by {model.publisher} · based on {model.base_model} · {model.quantization} ·
                download {gb(model.download_gb)}
              </p>
              <p>
                Licence: {model.license.name}
                {model.license.commercial === true ? " (commercial use allowed)" : model.license.commercial === false ? " (non-commercial)" : " (commercial use not checked)"}
              </p>
              <p className="text-warn">
                {FIT_WORDS[fit.fit_class ?? ""] ?? "Fit unknown"} (rough, ~{gb(fit.need_gb)}; not measured).
              </p>
              <p className="text-xs">
                Tool calling: the listing says {model.tools_claimed === true ? "yes" : model.tools_claimed === false ? "no" : "nothing"}; not verified by Jarvis.
                {" "}<a className="underline" href={model.source_url} rel="noreferrer" target="_blank">Source</a> · checked {model.verified}
              </p>
            </li>
          ))}
        </ul>
      </div>
    </details>
  );
}


// The same versioned catalog Jarvis ships (config/model_catalog.json), copied by scripts/website_catalog.py.
const catalog = catalogData as unknown as { version: string; updated: string; models: CatalogEntry[] };
const entries = catalog.models;
const byId = new Map(entries.map((entry) => [entry.id, entry]));

const USES: { purpose: Purpose; label: string; hint: string }[] = [
  { purpose: "balanced", label: "Everyday", hint: "questions, writing, planning" },
  { purpose: "voice", label: "Voice", hint: "spoken conversations and commands" },
  { purpose: "coding", label: "Coding", hint: "code help" },
  { purpose: "deep", label: "Deep", hint: "harder reasoning, slower" },
  { purpose: "lite", label: "Lite", hint: "smallest, fastest commands" },
];
const USE_LABEL = Object.fromEntries(USES.map((use) => [use.purpose, use.label])) as Record<Purpose, string>;

const RAM_OPTIONS = [4, 8, 16, 32, 64, 128];
const VRAM_OPTIONS = [4, 6, 8, 12, 16, 24, 32, 48];
const PLACEMENT = { gpu: "GPU", hybrid: "GPU + RAM", cpu: "CPU" } as const;

function discrete(gpu: GpuChoice) {
  return gpu === "nvidia" || gpu === "amd" || gpu === "intel";
}

function gb(value: number) {
  return `${Number(value.toFixed(1))} GB`;
}

/** The engine's reason, said plainly. */
function plainReason(fit: Fit): string {
  const kind = fit.fit_class;
  const need = gb(fit.need_gb);
  if (fit.placement === "gpu" && kind === "compatible_reduced_context") {
    return `Fits in the graphics card's memory only with a shorter conversation memory (2,000 tokens instead of 4,000): about ${need} of the ${gb(fit.gpu_budget_gb)} left after Jarvis's voices.`;
  }
  if (fit.placement === "gpu") {
    return `Fits entirely in the graphics card's memory: about ${need} of the ${gb(fit.gpu_budget_gb)} left after Jarvis's voices. This is the fastest placement.`;
  }
  if (fit.placement === "hybrid") {
    return kind === "slow"
      ? `Too big for the graphics card, so most of it runs from RAM (about ${need} needed). Expect slow replies.`
      : `Too big for the graphics card alone, so it is split between the card and RAM (about ${need} needed). Slower than fully on the GPU.`;
  }
  return kind === "slow"
    ? `Runs on the processor from RAM (about ${need} of ${gb(fit.ram_budget_gb)} available). It fits, but it is large for a processor, so replies would be slow.`
    : `Runs on the processor from RAM (about ${need} of ${gb(fit.ram_budget_gb)} available). Small enough to answer at a usable speed, but slower than a graphics card.`;
}

function flags(fit: Fit) {
  const out: string[] = [];
  if (fit.context_tokens === 2048) out.push("2k context");
  if (fit.fit_class === "slow") out.push("slow");
  if (fit.fit_class === "experimental") out.push("experimental");
  return out;
}

function ModelCard({ fit, rank }: { fit: Fit; rank: number }) {
  const entry = byId.get(fit.id)!;
  const ollama = entry.engines.ollama!;
  const tags = flags(fit);
  return (
    <li className="rounded-xl border border-line bg-panel p-5">
      <p className="text-xs uppercase tracking-wider text-muted">{rank === 0 ? "Best match" : `Option ${rank + 1}`}</p>
      <h4 className="mt-1 text-lg font-semibold">
        {entry.name}{" "}
        <span className="font-mono text-sm font-normal text-muted">{ollama.tag}</span>
      </h4>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
        <div><dt className="text-muted">Runs on</dt><dd className="font-semibold">{PLACEMENT[fit.placement!]}</dd></div>
        <div><dt className="text-muted">Memory (estimate)</dt><dd className="font-semibold">~{gb(fit.need_gb)}</dd></div>
        <div><dt className="text-muted">Model download</dt><dd className="font-semibold">{gb(ollama.download_gb)}</dd></div>
        <div>
          <dt className="text-muted">Licence</dt>
          <dd className="font-semibold">{entry.license.name}{entry.license.commercial ? "" : " (non-commercial)"}</dd>
        </div>
      </dl>
      {tags.length > 0 && <p className="mt-2 text-sm text-warn">{tags.join(" · ")}</p>}
      <p className="mt-3 text-muted">{plainReason(fit)}</p>
      {fit.warnings.map((warning) => <p key={warning} className="mt-1 text-sm text-warn">{warning}.</p>)}
    </li>
  );
}

export default function Advisor() {
  const ids = useId();
  const [ram, setRam] = useState(16);
  const [ramTouched, setRamTouched] = useState(false);
  const [ramHint, setRamHint] = useState<number | null>(null);
  const [gpu, setGpu] = useState<GpuChoice>("nvidia");
  const [vram, setVram] = useState(8);
  const [avx2, setAvx2] = useState(true);
  const [storage, setStorage] = useState("100");
  const [use, setUse] = useState<Purpose>("balanced");
  const [nonCommercial, setNonCommercial] = useState(false);

  // A hint only: browsers round this down to a power of two and cap it at 8, so 8 means "8 or more".
  useEffect(() => {
    const reported = (navigator as Navigator & { deviceMemory?: number }).deviceMemory;
    if (typeof reported !== "number" || !(reported > 0)) return;
    setRamHint(reported);
    if (reported < 8 && !ramTouched) setRam(RAM_OPTIONS.includes(reported) ? reported : 4);
    // Only on first load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const storageGb = storage.trim() === "" || !Number.isFinite(Number(storage)) ? null : Math.max(0, Number(storage));
  const inputs: AdvisorInputs = {
    ram_gb: ram, gpu, vram_gb: discrete(gpu) ? vram : 0, storage_gb: storageGb, avx2, allow_noncommercial: nonCommercial,
  };
  const advice = advise(entries, inputs);
  const picks = advice.picks[use];
  const cpuOnly = !discrete(gpu);
  const smallestDownload = advice.needsDisk
    ? Math.min(...entries
        .filter((entry) => entry.capabilities.tools === true && entry.engines.ollama)
        .filter((entry) => ["compatible", "compatible_reduced_context", "cpu_fallback"].includes(
          classify(entry, hardwareFromInputs({ ...inputs, storage_gb: null })).class))
        .map((entry) => entry.engines.ollama!.download_gb))
    : null;
  const field = "mt-1 w-full rounded-lg border border-line bg-panel-2 px-3 py-2 text-text disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-accent";

  return (
    <div className="grid gap-6">
      <aside className="rounded-xl border border-warn/60 bg-panel p-5" aria-label="About these numbers">
        <p className="font-semibold text-warn">These are estimates, not measurements.</p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-muted">
          <li>Only one PC has been tested for real: a laptop with an 8 GB NVIDIA RTX 4070 and 32 GB of RAM. AMD and Intel graphics and every other size are calculated, not tested.</li>
          <li>A website cannot read your RAM, graphics memory or free disk space exactly, so enter them yourself (Windows: Settings › System › About, and Task Manager › Performance).</li>
          <li>After you install it, Jarvis reads your real hardware, measures how much memory each model actually uses, and adjusts its suggestions.</li>
          <li>Model download sizes are separate from the Jarvis installer itself, which is listed on the Download page.</li>
        </ul>
        <p className="mt-2 text-xs text-muted">Model catalog {catalog.version} (checked {catalog.updated}), the same catalog and rules Jarvis Desktop uses.</p>
      </aside>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
        <form className="grid content-start gap-4 rounded-xl border border-line bg-panel p-5" onSubmit={(event) => event.preventDefault()}
              aria-label="Your PC">
          <div>
            <label htmlFor={`${ids}-ram`} className="text-sm">RAM</label>
            <select id={`${ids}-ram`} className={field} value={ram}
                    aria-describedby={ramHint !== null ? `${ids}-ram-hint` : undefined}
                    onChange={(event) => { setRam(Number(event.target.value)); setRamTouched(true); }}>
              {RAM_OPTIONS.map((value) => <option key={value} value={value}>{value} GB</option>)}
            </select>
            {ramHint !== null && (
              <p id={`${ids}-ram-hint`} className="mt-1 text-xs text-muted">
                Hint only: your browser reports {ramHint >= 8 ? "at least 8 GB" : `about ${ramHint} GB`}{ramHint < 8 && !ramTouched ? ", so the field was pre-filled from it; change it if it's wrong" : ""}. Browsers round this down and never report more than 8, so check the real amount in Windows.
              </p>
            )}
          </div>

          <div>
            <label htmlFor={`${ids}-gpu`} className="text-sm">Graphics card</label>
            <select id={`${ids}-gpu`} className={field} value={gpu} onChange={(event) => setGpu(event.target.value as GpuChoice)}>
              <option value="none">None</option>
              <option value="nvidia">NVIDIA</option>
              <option value="amd">AMD</option>
              <option value="intel">Intel discrete (Arc)</option>
              <option value="integrated">Integrated only</option>
            </select>
          </div>

          <div>
            <label htmlFor={`${ids}-vram`} className="text-sm">Dedicated graphics memory (VRAM)</label>
            <select id={`${ids}-vram`} className={field} value={vram} disabled={cpuOnly}
                    aria-describedby={`${ids}-vram-hint`} onChange={(event) => setVram(Number(event.target.value))}>
              {VRAM_OPTIONS.map((value) => <option key={value} value={value}>{value} GB</option>)}
            </select>
            <p id={`${ids}-vram-hint`} className="mt-1 text-xs text-muted">
              {cpuOnly ? "Not used: without a dedicated card, models run on the processor." : "Dedicated only; \"shared GPU memory\" doesn't count."}
            </p>
          </div>

          <div>
            <label htmlFor={`${ids}-disk`} className="text-sm">Free disk space (GB)</label>
            <input id={`${ids}-disk`} className={field} type="number" inputMode="numeric" min={0} max={100000} step={1}
                   value={storage} aria-describedby={`${ids}-disk-hint`} onChange={(event) => setStorage(event.target.value)} />
            <p id={`${ids}-disk-hint`} className="mt-1 text-xs text-muted">Leave blank if you don&apos;t know.</p>
          </div>

          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1 accent-accent" checked={avx2} onChange={(event) => setAvx2(event.target.checked)} />
            <span>Processor has AVX2 <span className="text-muted">(almost every PC since 2015)</span></span>
          </label>

          <fieldset>
            <legend className="text-sm">Main use</legend>
            <div className="mt-1 grid gap-1">
              {USES.map((item) => (
                <label key={item.purpose} className="flex items-baseline gap-2 text-sm">
                  <input type="radio" name={`${ids}-use`} className="accent-accent" value={item.purpose}
                         checked={use === item.purpose} onChange={() => setUse(item.purpose)} />
                  <span>{item.label} <span className="text-muted">– {item.hint}</span></span>
                </label>
              ))}
            </div>
          </fieldset>

          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1 accent-accent" checked={nonCommercial}
                   onChange={(event) => setNonCommercial(event.target.checked)} />
            <span>Include models with non-commercial licences <span className="text-muted">(personal use only)</span></span>
          </label>
        </form>

        <div className="grid content-start gap-4" aria-live="polite">
          {advice.tooSmall ? (
            <section className="rounded-xl border border-warn/60 bg-panel p-5">
              <h3 className="text-lg font-semibold text-warn">Reflex mode only</h3>
              <p className="mt-2 text-muted">
                No local AI model that can run Jarvis&apos;s commands fits in this PC&apos;s memory after Windows and Jarvis&apos;s voices take their share.
                Jarvis still works: fixed voice commands (Reflex mode), connecting your phone, remote desktop, files and notifications.
                More RAM, a graphics card, or an optional cloud brain would add a conversational AI.
              </p>
            </section>
          ) : advice.needsDisk ? (
            <section className="rounded-xl border border-warn/60 bg-panel p-5">
              <h3 className="text-lg font-semibold text-warn">Free up disk space first</h3>
              <p className="mt-2 text-muted">
                A model would fit in memory, but not on the disk. The smallest suitable model download is {gb(smallestDownload ?? 0)},
                and Jarvis keeps 2 GB spare on top of a download. Until then, Jarvis runs in Reflex mode (fixed commands only).
              </p>
            </section>
          ) : (
            <section>
              <h3 className="text-sm uppercase tracking-wider text-muted">Top picks for {USE_LABEL[use]}</h3>
              {picks.length ? (
                <ol className="mt-2 grid gap-3">
                  {picks.map((fit, index) => <ModelCard key={fit.id} fit={fit} rank={index} />)}
                </ol>
              ) : (
                <p className="mt-2 rounded-xl border border-line bg-panel p-5 text-muted">
                  No {USE_LABEL[use]} model fits this PC
                  {storageGb !== null ? " (memory or disk space)" : ""}.
                  {(() => {
                    const others = PURPOSES.filter((purpose) => advice.picks[purpose].length).map((purpose) => USE_LABEL[purpose]);
                    return others.length ? ` Models that do fit: ${others.join(", ")}.` : "";
                  })()}
                </p>
              )}
            </section>
          )}

          {!advice.reflexOnly && (
            <section className="rounded-xl border border-line bg-panel p-5">
              <h3 className="text-sm uppercase tracking-wider text-muted">Best match for every use</h3>
              <div className="mt-2 overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <caption className="sr-only">The best estimated model for each use on this PC</caption>
                  <thead>
                    <tr className="text-left text-muted">
                      <th scope="col" className="py-1 pr-3 font-normal">Use</th>
                      <th scope="col" className="py-1 pr-3 font-normal">Model</th>
                      <th scope="col" className="py-1 pr-3 font-normal">Runs on</th>
                      <th scope="col" className="py-1 pr-3 font-normal">Memory</th>
                      <th scope="col" className="py-1 font-normal">Download</th>
                    </tr>
                  </thead>
                  <tbody>
                    {USES.map(({ purpose, label }) => {
                      const fit = advice.picks[purpose][0];
                      const entry = fit && byId.get(fit.id);
                      return (
                        <tr key={purpose} className={`border-t border-line ${purpose === use ? "text-text" : "text-muted"}`}>
                          <th scope="row" className="py-1.5 pr-3 text-left font-semibold">{label}</th>
                          {fit && entry ? (
                            <>
                              <td className="py-1.5 pr-3">{entry.name}{flags(fit).length ? <span className="text-warn"> ({flags(fit).join(", ")})</span> : null}</td>
                              <td className="py-1.5 pr-3">{PLACEMENT[fit.placement!]}</td>
                              <td className="py-1.5 pr-3">~{gb(fit.need_gb)}</td>
                              <td className="py-1.5">{gb(entry.engines.ollama!.download_gb)}</td>
                            </>
                          ) : (
                            <td className="py-1.5" colSpan={4}>Nothing fits</td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-muted">
                Memory is an estimate at a 4,000-token conversation. Available for AI here: {cpuOnly ? `${gb(advice.ramBudget)} of RAM` : `${gb(advice.gpuBudget)} on the graphics card, ${gb(advice.ramBudget)} of RAM`}.
              </p>
            </section>
          )}

          <CommunitySection inputs={inputs} />

          {cpuOnly && (
            <section className="rounded-xl border border-line bg-panel p-5">
              <h3 className="text-sm uppercase tracking-wider text-muted">Without a dedicated graphics card</h3>
              <p className="mt-2 text-muted">
                {gpu === "integrated" ? "Integrated graphics share the PC's RAM, so Jarvis doesn't count them as graphics memory. " : ""}
                The AI runs on the processor from RAM. Windows and Jarvis keep {ram >= 32 ? 6 : 4} GB, and Jarvis&apos;s voices (speech recognition
                and speech) use about 1.8 GB more, leaving {gb(advice.ramBudget)} for a model. Small models (up to about 4.5 billion active
                parameters) answer at a usable speed; larger ones work but are slow. It is much slower than a graphics card either way.
              </p>
              {!avx2 && (
                <p className="mt-2 text-sm text-warn">Without AVX2 the processor runs local models slowly. An optional cloud brain may suit this PC better.</p>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
