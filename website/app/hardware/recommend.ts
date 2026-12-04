/**
 * A line-for-line port of jarvis_core/recommend.py (and estimate_gb from jarvis_core/model_catalog.py) so the website
 * advisor uses the same rules as Jarvis Desktop. Pure functions, no imports: scripts/check_website_recommend.mjs runs
 * this file in Node against a fixture written by scripts/website_catalog.py from the Python code.
 *
 * Keep it in step with recommend.py; do not "improve" it here.
 */

export type Purpose = "lite" | "voice" | "balanced" | "coding" | "deep";
export const PURPOSES: Purpose[] = ["lite", "voice", "balanced", "coding", "deep"];

export interface CatalogEntry {
  id: string;
  name: string;
  params_b: number;
  active_params_b: number | null;
  engines: { ollama?: { tag: string; download_gb: number } };
  context: { recommended_tokens: number | null };
  memory: { weights_gb: number; kv_gb_per_8k: number; overhead_gb: number };
  capabilities: { tools: boolean | null; voice_conversation: string | null };
  license: { name: string; commercial: boolean };
  purposes: Purpose[];
  status: "supported" | "candidate" | "experimental";
}

export interface Gpu {
  name?: string;
  vendor?: string;
  integrated: boolean;
  dedicated_vram_gb: number;
}

export interface Hardware {
  cpu: { arch: string; features: { avx2: boolean } };
  memory: { total_gb: number | null; available_gb?: number | null };
  gpus: Gpu[];
  primary_gpu: number | null;
  storage: { free_gb: number | null };
}

export interface Workload {
  speech_on_gpu_gb?: number | null;
  tamil_speech?: boolean;
  streaming?: boolean;
  other_model_gb?: number;
}

export type FitClass =
  | "compatible" | "compatible_reduced_context" | "cpu_fallback" | "slow" | "experimental"
  | "insufficient_memory" | "insufficient_storage" | "incompatible";
export type Placement = "gpu" | "hybrid" | "cpu";

export interface Fit {
  id: string;
  class: FitClass | "recommended";
  fit_class?: FitClass;
  placement: Placement | null;
  context_tokens: number;
  need_gb: number;
  estimate: boolean;
  gpu_budget_gb: number;
  ram_budget_gb: number;
  reasons: string[];
  warnings: string[];
}

// Windows and Jarvis keep more RAM on machines with at least 32 GB.
export const RAM_RESERVE_GB = 4.0;
export const LARGE_RAM_THRESHOLD_GB = 32.0;
export const LARGE_RAM_RESERVE_GB = 6.0;
// Dedicated VRAM reserves, in GB. Speech moves to RAM on CPU-only PCs.
export const VRAM_HEADROOM_GB = 0.35;
export const SPEECH_GB = 1.8; // English Whisper and Kokoro
export const TAMIL_EXTRA_GB = 0.8;
export const ENCODER_GB = 0.4;
export const REDUCED_CONTEXT = 2048;

const USABLE = new Set<string>(["compatible", "compatible_reduced_context", "cpu_fallback"]);
const PLACEMENT_ORDER: Record<Placement, number> = { gpu: 0, hybrid: 1, cpu: 2 };

/** Python's round(x, 1): correctly rounded, ties to even. */
function round1(x: number): number {
  // toFixed rounds the exact binary value, like Python, except on exact ties (only x.25 and x.75 are representable
  // ties), where it rounds up and Python rounds to even. Multiplying by 4 is exact, so this test has no false hits.
  const quarters = x * 4;
  if (Number.isInteger(quarters) && Math.abs(quarters) % 2 === 1) {
    const down = Math.floor(x * 10); // x.25 -> x.2, x.75 -> x.7
    return (down % 2 === 0 ? down : down + 1) / 10;
  }
  return Number(x.toFixed(1));
}

/** Python's f"{x:.1f}". */
function fixed1(x: number): string {
  return round1(x).toFixed(1);
}

/** Python's f"{x:g}" for the plain numbers the catalog uses. */
function g(x: number): string {
  return String(Number(x.toPrecision(6)));
}

export function estimateGb(entry: CatalogEntry, contextTokens: number): number {
  const memory = entry.memory;
  return round1(memory.weights_gb + memory.kv_gb_per_8k * contextTokens / 8192 + memory.overhead_gb);
}

function active(entry: CatalogEntry): number {
  return entry.active_params_b == null ? entry.params_b : entry.active_params_b;
}

function primaryDiscrete(hw: Hardware): Gpu | null {
  const index = hw.primary_gpu;
  const gpus = hw.gpus || [];
  if (typeof index === "number" && Number.isInteger(index) && index >= 0 && index < gpus.length) {
    const gpu = gpus[index];
    if (gpu && gpu.integrated === false) return gpu;
  }
  return null;
}

function budgets(hw: Hardware, workload: Workload, gpu: Gpu | null): [number, number] {
  let speech = workload.speech_on_gpu_gb == null ? SPEECH_GB : workload.speech_on_gpu_gb;
  if (workload.tamil_speech) speech += TAMIL_EXTRA_GB;

  const total = hw.memory?.total_gb || 0;
  const reserve = total >= LARGE_RAM_THRESHOLD_GB ? LARGE_RAM_RESERVE_GB : RAM_RESERVE_GB;
  if (gpu === null) return [0.0, Math.max(0.0, total - reserve - speech)];

  const dedicated = gpu.dedicated_vram_gb || 0;
  const encoder = workload.streaming ? ENCODER_GB : 0;
  const other = workload.other_model_gb || 0;
  return [Math.max(0.0, dedicated - VRAM_HEADROOM_GB - speech - encoder - other), Math.max(0.0, total - reserve)];
}

export function classify(entry: CatalogEntry, hw: Hardware, options: { workload?: Workload; installed?: boolean } = {}): Fit {
  const gpu = primaryDiscrete(hw);
  const [gpuBudget, ramBudget] = budgets(hw, options.workload || {}, gpu);
  let tokens = entry.context?.recommended_tokens || 4096;
  // The website has no measurements: every figure is an estimate.
  let need = estimateGb(entry, tokens);
  const ollama = entry.engines?.ollama;
  const cpu = hw.cpu;
  const free = hw.storage?.free_gb;
  let placement: Placement | null = null;
  const act = active(entry);
  let kind: FitClass;
  let reason: string;

  if (!ollama) {
    kind = "incompatible";
    reason = "Jarvis can't run this model with Ollama (0 supported engines).";
  } else if (!options.installed && free != null && ollama.download_gb + 2 > free) {
    kind = "insufficient_storage";
    reason = `The ${g(ollama.download_gb)} GB download needs 2 GB of extra disk space and only ${g(free)} GB is free.`;
  } else if (cpu?.arch === "x86") {
    kind = "incompatible";
    reason = "This PC has a 32-bit processor.";
  } else {
    kind = "insufficient_memory"; // replaced below
    if (gpu !== null && need <= gpuBudget) {
      kind = "compatible";
      placement = "gpu";
    } else if (gpu !== null && tokens > REDUCED_CONTEXT) {
      const reduced = estimateGb(entry, REDUCED_CONTEXT);
      if (reduced <= gpuBudget) {
        kind = "compatible_reduced_context";
        placement = "gpu";
        tokens = REDUCED_CONTEXT;
        need = reduced;
      }
    }

    const amount = `about ${fixed1(need)} GB`;
    if (placement === "gpu" && gpu !== null) {
      const name = gpu.name || gpu.vendor || "dedicated GPU";
      const short = tokens < REDUCED_CONTEXT * 2 ? ` (${Math.floor(tokens / 1024)}k context)` : "";
      reason = `Fits on the ${name}${short}: needs ${amount} of the ${fixed1(gpuBudget)} GB available for AI next to Jarvis's voices.`;
    } else if (need > ramBudget + gpuBudget) {
      kind = "insufficient_memory";
      reason = `Needs ${amount}, exceeding the ${fixed1(ramBudget + gpuBudget)} GB combined memory budget.`;
    } else if (act > 14) {
      placement = gpu === null ? "cpu" : "hybrid";
      kind = "slow";
      reason = `Fits in memory (needs ${amount}), but its ${g(act)}B active parameters don't fit on the GPU, so replies would be very slow.`;
    } else {
      placement = gpu === null ? "cpu" : "hybrid";
      kind = act <= 4.5 ? "cpu_fallback" : "slow";
      const where = placement === "cpu" ? "from RAM on the processor" : "split between the graphics card and RAM";
      reason = `Runs ${where}: needs ${amount} of the ${fixed1(ramBudget + gpuBudget)} GB available for AI (${g(act)}B active parameters).`;
    }

    if (placement && entry.status === "experimental") {
      kind = "experimental";
      reason = `Experimental model. ${reason}`;
    }
  }

  const reasons = [reason];
  if (hw.memory?.total_gb == null) reasons.push("Couldn't read this PC's memory");

  const warnings: string[] = [];
  const available = hw.memory?.available_gb;
  if (available != null && available < need) warnings.push(`Only ${fixed1(available)} GB of RAM is currently available.`);
  if (placement === "cpu" && cpu?.arch === "x64" && cpu.features?.avx2 === false) {
    warnings.push("This CPU lacks AVX2, so the processor runs local models slowly");
  }

  return {
    id: entry.id,
    class: kind,
    placement,
    context_tokens: tokens,
    need_gb: need,
    estimate: true,
    gpu_budget_gb: gpuBudget,
    ram_budget_gb: ramBudget,
    reasons,
    warnings,
  };
}

type Rank = [number, boolean, number, number, boolean, boolean];

function compareRank(a: Rank, b: Rank): number {
  for (let i = 0; i < a.length; i++) {
    const x = Number(a[i]);
    const y = Number(b[i]);
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}

export function recommend(
  entries: CatalogEntry[], hw: Hardware,
  options: { purpose: Purpose; workload?: Workload; installed?: string[]; limit?: number; allowNoncommercial?: boolean },
): Fit[] {
  const installed = new Set(options.installed || []);
  const limit = options.limit ?? 3;
  const purpose = options.purpose;
  const candidates: [Rank, Fit][] = [];
  const slow: [Rank, Fit][] = [];
  for (const entry of entries) {
    if (!entry.purposes.includes(purpose)) continue;
    const present = installed.has(entry.id);
    const result = classify(entry, hw, { workload: options.workload, installed: present });
    if (!options.allowNoncommercial && !entry.license.commercial) continue;
    // Voice and Lite run Jarvis's commands, so they need tool calling (Gemma 3 has none).
    if ((purpose === "voice" || purpose === "lite") && entry.capabilities?.tools !== true) continue;
    const kind = result.class;
    if (!USABLE.has(kind) && kind !== "slow") continue;
    const quality = purpose === "lite" || purpose === "voice" ? active(entry) : -entry.params_b;
    const tested = entry.status !== "supported";
    // Voice: a model proven in Jarvis Live calls ("good") stays first until another one proves better.
    const vc = entry.capabilities?.voice_conversation;
    const voice = vc === "good" ? 0 : vc === "untested" ? 1 : 2;
    const rank: Rank = [
      PLACEMENT_ORDER[result.placement as Placement],
      kind === "compatible_reduced_context",
      purpose === "voice" ? voice : 0,
      quality,
      tested,
      !present,
    ];
    (kind === "slow" ? slow : candidates).push([rank, result]);
  }

  // Array.prototype.sort is stable, like Python's sorted: ties keep catalog order.
  const ranked = (candidates.length ? candidates : slow).slice().sort((a, b) => compareRank(a[0], b[0]));
  return ranked.slice(0, Math.max(0, limit)).map(([, result]) => {
    const fit = result.class as FitClass;
    return {
      ...result,
      fit_class: fit,
      class: "recommended" as const,
      reasons: [`Recommended for ${purpose}: ${result.reasons[0]}`, ...result.reasons.slice(1)],
    };
  });
}

export function reflexOnly(entries: CatalogEntry[], hw: Hardware, workload?: Workload): boolean {
  return !entries.some((entry) => entry.capabilities?.tools === true && USABLE.has(classify(entry, hw, { workload }).class));
}

// ---- Website inputs -> the hardware report Jarvis Desktop would build ----

export type GpuChoice = "none" | "integrated" | "nvidia" | "amd" | "intel";

export interface AdvisorInputs {
  ram_gb: number;
  gpu: GpuChoice;
  vram_gb: number;
  storage_gb: number | null;
  avx2: boolean;
  allow_noncommercial: boolean;
}

export const GPU_NAMES: Record<"nvidia" | "amd" | "intel", string> = {
  nvidia: "NVIDIA graphics card",
  amd: "AMD graphics card",
  intel: "Intel graphics card",
};

export function hardwareFromInputs(inputs: AdvisorInputs): Hardware {
  let gpus: Gpu[] = [];
  if (inputs.gpu === "nvidia" || inputs.gpu === "amd" || inputs.gpu === "intel") {
    gpus = [{ name: GPU_NAMES[inputs.gpu], vendor: inputs.gpu, integrated: false, dedicated_vram_gb: inputs.vram_gb }];
  } else if (inputs.gpu === "integrated") {
    // Integrated graphics and shared memory never count as graphics memory.
    gpus = [{ name: "Integrated graphics", vendor: "integrated", integrated: true, dedicated_vram_gb: 0 }];
  }
  return {
    cpu: { arch: "x64", features: { avx2: inputs.avx2 } },
    memory: { total_gb: inputs.ram_gb },
    gpus,
    primary_gpu: gpus.length ? 0 : null,
    storage: { free_gb: inputs.storage_gb },
  };
}

export interface Advice {
  reflexOnly: boolean;
  /** No model with tools fits even ignoring disk space: the PC itself is too small. */
  tooSmall: boolean;
  /** Disk space is what stops it: with enough space, a model would fit. */
  needsDisk: boolean;
  gpuBudget: number;
  ramBudget: number;
  picks: Record<Purpose, Fit[]>;
}

export function advise(entries: CatalogEntry[], inputs: AdvisorInputs): Advice {
  const hw = hardwareFromInputs(inputs);
  const reflex = reflexOnly(entries, hw);
  const tooSmall = reflexOnly(entries, { ...hw, storage: { free_gb: null } });
  const picks = {} as Record<Purpose, Fit[]>;
  for (const purpose of PURPOSES) {
    picks[purpose] = recommend(entries, hw, { purpose, limit: 3, allowNoncommercial: inputs.allow_noncommercial });
  }
  const gpu = primaryDiscrete(hw);
  const [gpuBudget, ramBudget] = budgets(hw, {}, gpu);
  return { reflexOnly: reflex, tooSmall, needsDisk: reflex && !tooSmall, gpuBudget, ramBudget, picks };
}

// ---------------------------------------------------------------------------------------------------------------
// Experimental community models (config/community_catalog.json). They are NEVER part of advise()/recommend(): there is
// no measurement behind them, so the website only shows the facts read from their listings and a rough fit.

export interface CommunityEntry {
  id: string;
  name: string;
  category: string;
  modification: string;
  publisher: string;
  base_model: string;
  params_b: number;
  active_params_b: number | null;
  moe: boolean;
  quantization: string;
  download_gb: number;
  ollama_tag: string | null;
  license: { name: string; commercial: boolean | null };
  tools_claimed: boolean | null;
  verified: string;
  source_url: string;
}

/** A catalog-shaped stand-in so the same fit rules apply: weights about the size of the download, a cache that
 *  grows with parameters, a fixed overhead. Every number is a guess, and the page says so. */
export function roughEntry(model: CommunityEntry): CatalogEntry {
  return {
    id: model.id,
    name: model.name,
    params_b: model.params_b,
    active_params_b: model.active_params_b,
    engines: model.ollama_tag ? { ollama: { tag: model.ollama_tag, download_gb: model.download_gb } } : {},
    context: { recommended_tokens: 4096 },
    memory: {
      weights_gb: model.download_gb,
      kv_gb_per_8k: Math.max(0.3, round1(0.12 * model.params_b)),
      overhead_gb: 0.5,
    },
    capabilities: { tools: null, voice_conversation: null },
    license: { name: model.license.name, commercial: model.license.commercial === true },
    purposes: [],
    status: "experimental",
  };
}

export function communityFit(model: CommunityEntry, hw: Hardware): Fit {
  return classify(roughEntry(model), hw);
}
