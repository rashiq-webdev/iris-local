import type { JarvisClient } from "./api";
import { BRAND } from "./branding";

type Client = Pick<JarvisClient, "request">;

export type Category = "abliterated" | "uncensored" | "community-finetune" | "reasoning" | "coding" | "multimodal";
export type Level = "chat_only" | "read_only" | "tools" | "standard";
export type CheckState = "passed" | "failed" | "untested";
export type Checks = Record<string, CheckState> | null;

export interface CommunityItem {
  id: string;
  /** Ollama tag. The contract names only `id`; the tag is used when present, else the id. */
  tag?: string;
  name: string;
  experimental: true;
  category: Category;
  modification: "abliterated" | "uncensored-finetune" | "fine-tune" | "merge" | "quantization-only";
  publisher: string;
  base_model: { name: string; publisher: string | null; url: string | null };
  license: { name: string; url: string | null; commercial: boolean | null; restrictions: string; upstream: string | null };
  download_gb: number;
  quantization: string;
  memory: object | null;
  engines: string[];
  tool_calling: { claimed_by_listing: boolean | null; verified_by_jarvis: boolean };
  benchmarks: object | null;
  known_limitations: string[];
  may_download_automatically: false;
  starts_in: "chat-only";
  source_url: string;
  verified: { date: string; source: string };
  installed: boolean;
  active: boolean;
  level: Level;
  checks: Checks;
  /** The installed build the owner is looking at; "Allow tools" sends it back so only that build is allowed. */
  digest?: string | null;
}

export interface Imported {
  id: string;
  kind: "gguf" | "ollama" | "endpoint";
  tag: string;
  name: string;
  size_gb?: number;
  architecture?: string;
  quantization?: string;
  parameter_size?: string;
  context_max?: number;
  license?: string;
  warnings: string[];
  url?: string;
  file_name?: string;
  imported_at: string | number;
  experimental: true;
  installed: boolean;
  active: boolean;
  starts_in: "chat-only";
  level: Level;
  checks: Checks;
}

export interface ImportJob {
  state: "idle" | "running" | "done" | "failed" | "cancelled";
  phase?: "hashing" | "uploading" | "creating" | "done";
  done_bytes?: number;
  total_bytes?: number;
  file_name?: string;
  error?: string;
  tag?: string;
}

export interface CommunityView {
  models: CommunityItem[];
  imports: Imported[];
  import_job: ImportJob;
  selected: string;
  required_checks: string[];
  /** Integrity of the stored grants / imports; when `verified` is false every model is chat-only (F3). */
  trust_record?: RecordIntegrity;
  imports_record?: RecordIntegrity;
}

export interface RecordIntegrity { verified: boolean; state: string; can_reconfirm?: boolean; message?: string }

export interface GgufInspection {
  file_name: string;
  size_gb: number;
  architecture?: string;
  name?: string;
  quantization?: string;
  context_max?: number;
  license?: string;
  warnings: string[];
  tensor_count?: number;
}

export interface LabSuiteResult { passes: number; total: number; rate: number; version?: number | string; at?: string | number }
export interface LabSpeed {
  first_token_s: number | null; tokens_per_s: number | null; total_s: number | null;
  vram_gb: number | null; ram_gb: number | null;
}
export interface LabModelResult { digest?: string; speed: LabSpeed | null; suites: Record<string, LabSuiteResult> }
export interface CompareSide { model: string; suites: Record<string, LabSuiteResult>; eligibility?: unknown }
export interface CompareResult { a: CompareSide; b: CompareSide; delta_pass_rate: Record<string, number>; note: string }
export interface LabJob {
  state: "idle" | "running" | "done" | "failed" | "cancelled";
  model?: string; other?: string; phase?: string; error?: string;
  result?: CompareResult | Record<string, unknown> | null;
}
export interface LabView {
  job: LabJob;
  results: Record<string, LabModelResult>;
  suites: string[];
  gating: string[];
}
export interface ImportView { job: ImportJob; imports: Imported[] }

const root = "/api/v1/ai-hub";
const json = { "Content-Type": "application/json" };

async function send<T>(client: Client, path: string, body: object, signal?: AbortSignal) {
  const result = await client.request<T & { ok?: boolean; error?: string }>(path, {
    method: "POST", headers: json, body: JSON.stringify(body), signal,
  });
  if (result?.ok === false) throw new Error(result.error || `${BRAND.assistant} could not complete the request.`);
  return result as T;
}

export async function getCommunity(client: Client, signal?: AbortSignal) {
  const view = await client.request<CommunityView>(`${root}/community`, { method: "GET", cache: "no-store", signal });
  if (!view || !Array.isArray(view.models) || !Array.isArray(view.imports) || !view.import_job) {
    throw new Error("Cannot read community models.");
  }
  return { ...view, required_checks: view.required_checks ?? [] };
}

export function selectCommunity(client: Client, tag: string, signal?: AbortSignal) {
  return send<{ selected: string; experimental: true; level: Level }>(
    client, `${root}/community/select`, { model: tag, acknowledge_experimental: true }, signal);
}

export function grantTools(client: Client, tag: string, digest: string, signal?: AbortSignal) {
  return send<{ level: Level }>(client, `${root}/community/trust`,
    { model: tag, action: "grant", confirmed: true, digest }, signal);
}

export function grantReadOnly(client: Client, tag: string, digest: string, signal?: AbortSignal) {
  return send<{ level: Level }>(client, `${root}/community/trust`,
    { model: tag, action: "grant_read_only", confirmed: true, acknowledged: true, digest }, signal);
}

export function revokeTools(client: Client, tag: string, signal?: AbortSignal) {
  return send<{ level: Level }>(client, `${root}/community/trust`, { model: tag, action: "revoke" }, signal);
}

export async function getImport(client: Client, signal?: AbortSignal) {
  const view = await client.request<ImportView>(`${root}/import`, { method: "GET", cache: "no-store", signal });
  if (!view?.job) throw new Error("Cannot read import status.");
  return view;
}

export function inspectGguf(client: Client, path: string, signal?: AbortSignal) {
  return send<GgufInspection>(client, `${root}/import`, { action: "inspect_gguf", path }, signal);
}

export function importGguf(client: Client, path: string, name: string, signal?: AbortSignal) {
  const body: Record<string, unknown> = { action: "import_gguf", path, confirmed: true };
  if (name) body.name = name;
  return send<ImportJob>(client, `${root}/import`, body, signal);
}

export function registerOllama(client: Client, model: string, signal?: AbortSignal) {
  return send<Imported>(client, `${root}/import`, { action: "register_ollama", model, confirmed: true }, signal);
}

export function registerEndpoint(client: Client, url: string, model: string, signal?: AbortSignal) {
  return send<Imported>(client, `${root}/import`, { action: "register_endpoint", url, model, confirmed: true }, signal);
}

export function removeImport(client: Client, model: string, deleteWeights: boolean, signal?: AbortSignal) {
  const body: Record<string, unknown> = { action: "remove", model, confirmed: true };
  if (deleteWeights) body.delete_weights = true;
  return send<unknown>(client, `${root}/import`, body, signal);
}

export function cancelImport(client: Client, signal?: AbortSignal) {
  return send<unknown>(client, `${root}/import`, { action: "cancel" }, signal);
}

export async function getLab(client: Client, signal?: AbortSignal) {
  const view = await client.request<LabView>(`${root}/lab`, { method: "GET", cache: "no-store", signal });
  if (!view?.job) throw new Error("Cannot read Security Lab status.");
  return { ...view, results: view.results ?? {}, suites: view.suites ?? [], gating: view.gating ?? [] };
}

export function runLab(client: Client, model: string, suites: string[], signal?: AbortSignal) {
  return send<LabJob>(client, `${root}/lab`, { action: "run", model, suites }, signal);
}

export function compareLab(client: Client, model: string, other: string, suites: string[], signal?: AbortSignal) {
  return send<LabJob>(client, `${root}/lab`, { action: "compare", model, other, suites }, signal);
}

export function cancelLab(client: Client, signal?: AbortSignal) {
  return send<unknown>(client, `${root}/lab`, { action: "cancel" }, signal);
}
