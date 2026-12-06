import type { JarvisClient } from "./api";

/** The Companion's per-device personalization (docs/companion/PERSONALIZATION.md). Everything is stored on this PC. */
export interface BriefingConfig { enabled: boolean; time: string; sections: string[]; name?: string }

export interface CompanionPrefs {
  preferred_name: string;
  language: string;
  update_categories: string[];
  notification_frequency: string;
  authorized_sources: string[];
  briefings: { morning: BriefingConfig; evening: BriefingConfig; custom: BriefingConfig[]; speak: boolean; polish: boolean };
  [key: string]: unknown;
}

export interface CompanionRule {
  id: string;
  name: string;
  metric: string;
  op: string;
  threshold: number;
  enabled: boolean;
}

export interface MetricInfo { label: string; unit: string; ops: string[]; min: number; max: number }

export interface CompanionVocabulary {
  update_categories: string[];
  sections: string[];
  frequencies: string[];
  metrics: Record<string, MetricInfo>;
  pc_may_set: string[];
}

export interface CompanionDevice {
  id: string;
  name: string;
  type: string;
  online: boolean;
  paired: boolean;
  grants: string[];
  prefs: CompanionPrefs;
  memory_count: number;
  rules: CompanionRule[];
  stored: boolean;
}

export interface CompanionOverview {
  enabled: boolean;
  devices: CompanionDevice[];
  vocabulary: CompanionVocabulary;
}

export interface CompanionEvent {
  id?: string;
  title?: string;
  body?: string;
  category?: string;
  time?: string | number;
  private?: boolean;
}

type Api = Pick<JarvisClient, "request">;
const post = (client: Api, path: string, body: Record<string, unknown>) =>
  client.request<Record<string, unknown>>(path, { method: "POST", body: JSON.stringify(body) });

export const companionOverview = (client: Api) =>
  client.request<CompanionOverview>("/api/v1/companion/personal/overview", { cache: "no-store" });

export const setCompanionEnabled = (client: Api, on: boolean) =>
  post(client, "/api/v1/companion/personal/feature", { on }) as Promise<{ enabled: boolean }>;

export const saveCompanionPrefs = (client: Api, device: string, prefs: Record<string, unknown>) =>
  post(client, "/api/v1/companion/prefs", { device, prefs });

export const addCompanionRule = (client: Api, device: string, rule: Omit<CompanionRule, "id" | "name" | "enabled"> & { name?: string }) =>
  post(client, "/api/v1/companion/rules", { device, action: "add", rule });

export const removeCompanionRule = (client: Api, device: string, id: string) =>
  post(client, "/api/v1/companion/rules", { device, action: "remove", id });

export const deleteCompanionMemory = (client: Api, device: string, what: "all" | "everything") =>
  post(client, "/api/v1/companion/memory/delete", { device, [what]: true, confirmed: true });

export const companionHistory = (client: Api, device: string) =>
  client.request<{ supported: boolean; events: CompanionEvent[] }>(
    `/api/v1/companion/personal/history?device=${encodeURIComponent(device)}`, { cache: "no-store" });

export const clearCompanionHistory = (client: Api, device: string) =>
  post(client, "/api/v1/companion/personal/history/clear", { device }) as Promise<{ ok: boolean; supported: boolean }>;
