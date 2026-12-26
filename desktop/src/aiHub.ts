import type { JarvisClient } from "./api";
import { BRAND } from "./branding";

type Client = Pick<JarvisClient, "request">;
export type Purpose = "voice" | "balanced" | "lite" | "coding" | "deep";
export type Capability = "tools" | "reasoning" | "vision" | "coding";
export type Placement = "gpu" | "hybrid" | "cpu" | null;
export type FitClass =
  | "recommended" | "compatible" | "compatible_reduced_context"
  | "cpu_fallback" | "slow" | "experimental"
  | "insufficient_memory" | "insufficient_storage" | "incompatible";

interface BenchTiming {
  first_token_s?: number | null;
  tokens_per_s?: number | null;
  total_s?: number | null;
}

interface Bench extends BenchTiming {
  cold_load_s?: number | null;
  vram_gb?: number | null;
  ram_gb?: number | null;
  num_ctx?: number | null;
  was_loaded?: boolean | null;
  at?: string | null;
  prompts?: ({
    prompt?: string | null;
    reply_preview?: string | null;
  } & BenchTiming | null)[] | null;
}

export interface ToolTest {
  passes?: number | null;
  total?: number | null;
  score?: number | null;
  passed?: boolean | null;
  at?: string | null;
  version?: number | null;
  by_category?: Record<string, [number | null, number | null] | null> | null;
  cases?: ({
    case?: string | null;
    passed?: boolean | null;
    reason?: string | null;
    category?: string | null;
  } | null)[] | null;
}

export interface Benchmark {
  tag?: string | null;
  digest?: string | null;
  at?: string | null;
  bench?: Bench | null;
  tool_test?: ToolTest | null;
}

export interface BenchRun {
  model?: string | null;
  digest?: string | null;
  bench?: Bench | null;
  tool_test?: ToolTest | null;
  tools_verified?: boolean | null;
}

export interface HubModel {
  id: string;
  name: string;
  family: string;
  publisher: string;
  params_b: number;
  active_params_b: number | null;
  moe: boolean;
  engines: {
    ollama: { tag: string; quantization: string; download_gb: number };
  };
  source_url: string;
  context: { max_tokens: number; recommended_tokens: number };
  capabilities: Record<Capability, boolean>;
  license: { name: string; url: string; commercial: boolean; restrictions: string };
  purposes: Purpose[];
  recommended_for: Purpose[];
  notes: string;
  installed: boolean;
  loaded: boolean;
  benchmark?: Benchmark | null;
  tools_verified?: boolean;
  fit: {
    class: FitClass;
    placement: Placement;
    context_tokens: number;
    need_gb: number;
    estimate: boolean;
    measured: boolean;
    gpu_budget_gb: number;
    ram_budget_gb: number;
    reasons: string[];
    warnings: string[];
  };
}

/** A model in Ollama that Jarvis's catalog does not list. The server names it `tag` (the hardware inventory uses `name`). */
export interface OtherInstalledModel {
  tag: string;
  size_gb: number;
  parameter_size?: string;
  quantization?: string;
  family?: string;
}

export interface InstalledModel {
  name: string;
  size_gb: number;
  digest?: string;
  parameter_size?: string;
  quantization?: string;
  family?: string;
}

interface GPU {
  name: string;
  vendor_id: number;
  vendor: string;
  integrated: boolean;
  dedicated_vram_gb: number;
  shared_memory_gb: number;
  acceleration: string[];
  driver: string | null;
  free_vram_gb: number | null;
}

export interface Hardware {
  schema: number;
  os: { name: string; version: string; build: number; release: string; arch: string };
  cpu: {
    name: string; vendor: string; arch: string;
    cores_physical: number; cores_logical: number;
    features: Record<string, boolean>;
  };
  memory: { total_gb: number; available_gb: number };
  gpus: GPU[];
  primary_gpu: number | null;
  storage: { model_dir: string; free_gb: number; total_gb: number };
  power: { on_battery: boolean | null; battery_percent: number | null };
  engines: {
    llamacpp: { configured: boolean; endpoint: string | null };
    colibri: { configured: boolean; endpoint: string | null };
    /** `installed` false: Ollama isn't on this PC (missing = an older server). */
    ollama: { endpoint: string; version: string | null; running: boolean; installed?: boolean };
  };
  models: InstalledModel[];
  loaded: string[];
  errors: string[];
}

export interface Download {
  model: string | null;
  id: string | null;
  name: string | null;
  running: boolean;
  state: string;
  status: string;
  completed: number;
  total: number;
  percent: number | null;
  speed_bps: number | null;
  eta_s: number | null;
  error: string | null;
  already_installed: boolean;
  started: number | string | null;
}

export interface HistoryItem {
  time: string | number;
  name?: string;
  model: string;
  outcome: string;
  size_gb: number;
  duration_s: number;
}

export interface HubView {
  catalog: { version: string; updated: string; notes: string };
  hardware: Hardware;
  reflex_only: boolean;
  models: HubModel[];
  recommendations: Record<Purpose, string[]>;
  other_installed: OtherInstalledModel[];
  selected: string | null;
  download: Download;
  storage: { model_dir: string; free_gb: number; used_by_models_gb: number };
  history?: HistoryItem[];
  benchmarks?: Record<string, Benchmark>;
}

export interface Downloads {
  download: Download;
  history?: HistoryItem[];
}

const root = "/api/v1/ai-hub";

export async function getHub(client: Client, signal?: AbortSignal) {
  const hub = await client.request<HubView>(root, { method: "GET", cache: "no-store", signal });
  if (!hub?.hardware?.engines?.ollama || !Array.isArray(hub.models) ||
      !Array.isArray(hub.other_installed) || !hub.recommendations || !hub.storage ||
      typeof hub.download?.running !== "boolean") {
    throw new Error("Cannot read AI Hub data.");
  }
  return hub;
}

export async function getDownloads(client: Client, signal?: AbortSignal): Promise<Downloads> {
  const result = await client.request<Downloads | (Download & { history?: HistoryItem[] })>(
    `${root}/downloads`, { method: "GET", cache: "no-store", signal },
  );
  const download = result && ("download" in result ? result.download : result);
  if (typeof download?.running !== "boolean") throw new Error("Cannot read download status.");
  return { download, history: result.history };
}

type Command = { action: "start"; model: string; confirmed: true }
  | { action: "cancel" } | { action: "retry"; confirmed: true };

async function post(client: Client, path: string, body: object, signal?: AbortSignal) {
  const result = await client.request<{ ok?: boolean; error?: string }>(path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body), signal,
  });
  if (result?.ok === false) throw new Error(result.error || `${BRAND.assistant} could not complete the request.`);
}

export function changeDownload(client: Client, command: Command, signal?: AbortSignal) {
  return post(client, `${root}/downloads`, command, signal);
}

export function deleteModel(client: Client, tag: string, signal?: AbortSignal) {
  return post(client, `${root}/models/delete`, { model: tag, confirmed: true }, signal);
}

export function runBenchmark(client: Client, id: string, signal?: AbortSignal) {
  return client.request<BenchRun>(`${root}/benchmark`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model: id, confirmed: true }), signal,
  });
}
